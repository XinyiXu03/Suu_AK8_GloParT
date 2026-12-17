"""Publication gates. Validate trees on both sides of every transfer."""

import tempfile
import uuid
import subprocess
from pathlib import Path
from collections import defaultdict
from .core import require, save, read, digest, inspect, rewrite, copy
from .jobs import publish, receipts, check_plan, sha
from .release import legacy_fingerprint
from .overlap import group, compare
from .catalog import choose


def checked(report, data, original=False):
    rows = report["original"] if original else report["rows"]
    actual, schema, _ = inspect(report["url"], data, report["dataset"], expected=rows)
    if original and report.get("content_sha256"):
        require(sha(report["url"]) == report["content_sha256"], "v1 content changed")
    else:
        require(digest(schema) == report["schema_hash"], "schema changed")
    return schema


def clean(run, key, r, ns, base):
    old = "original" in r
    selected = [r["rows"][i] for i in ns]
    if not old and len(ns) == len(r["rows"]):
        checked(r, True)
        return r
    marker = run / "cleaned" / (digest([base, key, r["url"], selected]) + ".json")
    if marker.exists():
        result = read(marker)
        require(result["rows"] == selected, "stale cache")
        checked(result, True)
        return result
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "source.root"
        if r["url"].startswith("root://"):
            copy(r["url"], src)
        else:
            src = Path(r["url"])
        schema = checked(dict(r, url=str(src)), True, old)
        indices = (
            [i for i, x in enumerate(r["original"]) if x["allowed"]]
            if old
            else list(range(len(r["rows"])))
        )
        out = Path(tmp) / "clean.root"
        rewrite(src, out, [indices[i] for i in ns])
        inspect(out, True, r["dataset"], schema, selected)
        url = base + "/cleaned/" + uuid.uuid4().hex + ".root"
        publish(out, url, True, r["dataset"], schema, selected)
        result = dict(
            url=url, rows=selected, dataset=r["dataset"], schema_hash=digest(schema)
        )
        save(marker, result)
        return result


def merge_mc(run, records, base):
    by = defaultdict(list)
    for key, r in sorted(records.items()):
        by[r["dataset"]].append(r)
    manifest = {}
    for ds, shards in by.items():
        expected = [row for r in shards for row in r["rows"]]
        marker = run / "merged" / (digest([ds, [r["url"] for r in shards]]) + ".json")
        if marker.exists():
            result = read(marker)
            require(result["rows"] == expected, "merge receipt changed")
            checked(result, False)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                inputs = []
                schema = None
                for i, r in enumerate(shards):
                    path = Path(tmp) / f"{i}.root"
                    if r["url"].startswith("root://"):
                        copy(r["url"], path)
                    else:
                        path = Path(r["url"])
                    current = checked(dict(r, url=str(path)), False)
                    require(
                        schema is None or schema == current, "incompatible MC branches"
                    )
                    schema = current
                    inputs.append(str(path))
                out = Path(tmp) / "merged.root"
                subprocess.run(["hadd", "-v", "0", str(out), *inputs], check=True)
                inspect(out, False, ds, schema, expected)
                url = base + "/merged/" + uuid.uuid4().hex + ".root"
                publish(out, url, False, ds, schema, expected)
                result = dict(
                    url=url, rows=expected, dataset=ds, schema_hash=digest(schema)
                )
                save(marker, result)
        manifest[ds] = [result["url"]]
    save(run / "selected_mc_files.json", manifest)


def finish(run, catalog=None, private=None):
    p = check_plan(run)
    require(not p["pilot"], "pilot cannot publish")
    done = receipts(run, p)
    require(set(done) == {t["id"] for t in p["tasks"]}, "incomplete receipts")
    records = {t["file"]["lfn"]: done[t["id"]] for t in p["tasks"]}
    base = p["config"]["output"].rstrip("/") + "/" + p["id"]
    if p["category"] != "data":
        return merge_mc(run, records, base)
    history = {}
    failed_owners = set()
    if private:
        require(catalog is not None, "catalog required")
        samples = choose(catalog, "data")
        require(
            len(samples) == 40 and sum(x["family"] == "MuonEG" for x in samples) == 8,
            "2024 inventory incomplete",
        )
        require(
            {
                f["lfn"]: f
                for s in samples
                if s["family"] == "MuonEG"
                for f in s["files"]
            }
            == {t["file"]["lfn"]: t["file"] for t in p["tasks"]},
            "MuonEG plan changed",
        )
        old = read(private / "legacy_checked.json")
        require(old["code"] == legacy_fingerprint(), "legacy selector changed")
        files = {
            f["legacy_index"]: (s["source"], f)
            for s in samples
            for f in s["files"]
            if "legacy_index" in f
        }
        require(
            old["tag"]
            == digest([legacy_fingerprint(), files, read(private / "old.json")]),
            "legacy inventory changed",
        )
        require(not records.keys() & old["records"].keys(), "overlapping attempts")
        for r in old["records"].values():
            for row in r["original"]:
                history[tuple(row["key"])] = row
        records.update(old["records"])
        require(
            set(records) == {f["lfn"] for s in samples for f in s["files"]},
            "combined coverage",
        )
        require(
            {s["family"] for s in samples}
            == {"EGamma0", "EGamma1", "Muon0", "Muon1", "MuonEG"},
            "missing primary dataset",
        )
        coverage = read(private / "coverage.json")
        require("MuonEG" in coverage["coverage"], "missing lumi audit")
        base += "/combined-" + digest([old["tag"], coverage])[:16]
        evidence = private / "owner_failures.json"
        if evidence.exists():
            review = read(evidence)
            require(review["legacy_tag"] == old["tag"], "stale owner evidence")
            failed_owners = set(review["verified_selection_failures"])
    keep, unique, missing, stats = group(records, failed_owners)
    summary = dict(counts=stats, missing_owner_groups=len(missing), files=len(records))
    if history:
        summary["change"] = compare(history, unique)
    save(run / "control_audit.json", summary)
    require(
        not missing, "missing owner copies; inspect private coverage before publication"
    )
    if private:
        require(
            not any(coverage["missing_in_scope"].values())
            or (private / "coverage_review.json").exists()
            and read(private / "coverage_review.json")
            == dict(approved=True, coverage_sha256=digest(coverage)),
            "lumi discrepancies require documented review",
        )
    manifest = {r["dataset"]: [] for r in records.values()}
    seen = set()
    for key, r in sorted(records.items()):
        if not keep[key]:
            continue
        result = clean(run, key, r, keep[key], base)
        rows, _, _ = inspect(result["url"], True, r["dataset"], expected=result["rows"])
        for row in rows:
            k = tuple(row["key"])
            require(k not in seen and row["allowed"], "duplicate or disallowed output")
            seen.add(k)
        manifest[r["dataset"]].append(result["url"])
    require(seen == unique.keys(), "incomplete final readback")
    save(
        run / ("selected_data_files.json" if private else "subset_control_files.json"),
        manifest,
    )
