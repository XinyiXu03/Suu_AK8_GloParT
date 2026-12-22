"""Publication gates. Validate trees on both sides of every transfer."""

import tempfile
import uuid
import subprocess
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from .core import require, save, read, digest, inspect, rewrite, copy, source_id
from .jobs import publish, receipts, check_plan
from .overlap import group, investigate
from .release import fingerprint


def checked(report, data):
    rows = report["rows"]
    actual, schema, _ = inspect(report["url"], data, report["dataset"], expected=rows)
    require(digest(schema) == report["schema_hash"], "schema changed")
    return schema


def clean(run, key, r, ns, base):
    selected = [r["rows"][i] for i in ns]
    if len(ns) == len(r["rows"]):
        checked(r, True)
        return r
    marker = run / "cleaned" / (digest([base, key, r["url"], selected]) + ".json")
    if marker.exists():
        result = read(marker)
        require(result["rows"] == selected, "stale cache")
        require(result["url"].startswith(base + "/cleaned/"), "foreign cleaned output")
        checked(result, True)
        return result
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "source.root"
        if r["url"].startswith("root://"):
            copy(r["url"], src)
        else:
            src = Path(r["url"])
        schema = checked(dict(r, url=str(src)), True)
        out = Path(tmp) / "clean.root"
        rewrite(src, out, ns)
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


STAGES = ("Ranked pair", "mll > 20", "Z veto", "MET > 50", "Channel trigger")


def data_cutflow(records, unique, stats):
    pre = {stage: {"OS": 0, "--": 0} for stage in STAGES}
    counts = {}
    yields = {ch: {"OS": 0, "--": 0} for ch in ("ee", "emu", "mumu")}
    for report in records.values():
        flow = report["pre_ownership_pre_dedup"]
        require(not flow or flow.keys() == pre.keys(), "unexpected data stages")
        for label, sign in (("OS", 0), ("--", -1)):
            selected = sum(
                r["sign"] == sign for r in report["rows"] + report["diagnostics"]
            )
            require(
                flow.get("Channel trigger", {}).get(label, 0) == selected,
                "receipt cutflow mismatch",
            )
        for stage, values in flow.items():
            require(values.keys() == pre[stage].keys(), "unexpected control categories")
            for sign, n in values.items():
                require(type(n) is int and n >= 0, "invalid control count")
                pre[stage][sign] += n
    for label, sign in (("OS", 0), ("--", -1)):

        def count(kind):
            return sum(
                n
                for key, n in stats.items()
                if key.startswith(kind + " ") and key.split()[-2] == label
            )

        for ch in yields:
            yields[ch][label] = stats.get(f"unique {label} {ch}", 0)
        final = sum(row["sign"] == sign for row in unique.values())
        owners = sum(row["sign"] == sign for r in records.values() for row in r["rows"])
        total = pre["Channel trigger"][label]
        require(
            total == owners + count("not_owned")
            and owners == final + count("duplicate")
            and final == count("unique"),
            "data cutflow accounting mismatch",
        )
        counts[label] = dict(
            selected_copies=total,
            designated_owner_copies=owners,
            nonowner_copies=count("not_owned"),
            duplicates_removed=count("duplicate"),
            unresolved_owner_groups=count("missing"),
            verified_owner_selection_failures=count("owner_failed"),
            verified_upstream_absences=count("owner_absent"),
            final_unique_events=final,
        )
    return dict(pre_ownership_pre_dedup=pre, reconciliation=counts, final_unique=yields)


def finish(run, catalog=None, private=None, *, owner_inputs=(), verify_upstream=False):
    if private:
        from .legacy import combine

        require(
            catalog is not None and not owner_inputs and not verify_upstream,
            "legacy combination requires catalog",
        )
        return combine(run, catalog, private)
    p = check_plan(run, data_finish=True)
    require(not p["pilot"], "pilot cannot publish")
    data = p["category"] == "data"
    if data:
        # Invalidate a previous publication before rechecking mutable receipts/evidence.
        for name in (
            "selected_data_files.json",
            "subset_control_files.json",
            "data_cutflow.json",
        ):
            (run / name).unlink(missing_ok=True)
    done = receipts(run, p)
    missing_tasks = {t["id"] for t in p["tasks"]} - done.keys()
    if missing_tasks and data:
        save(
            run / "control_audit.json",
            dict(campaign=p["id"], unprocessed_inputs=sorted(missing_tasks)),
        )
    require(not missing_tasks, "incomplete receipts")
    records = {t["file"]["lfn"]: done[t["id"]] for t in p["tasks"]}
    base = p["config"]["output"].rstrip("/") + "/" + p["id"]
    if not data:
        require(not owner_inputs and not verify_upstream, "owner input requires data")
        return merge_mc(run, records, base)
    full = p["data_scope"]["full"]
    for task in p["tasks"]:
        r = done[task["id"]]
        f = task["file"]
        expected = source_id(task["host"].rstrip("/") + "/" + f["lfn"])
        require(
            all(
                row["source"] == expected and 0 <= row["entry"] < f["entries"]
                for row in r["rows"] + r["diagnostics"]
            ),
            "receipt source mismatch",
        )
        prefix = f"{base}/parts/{task['sample']}/{task['id']}-"
        require(
            r["url"].startswith(prefix) if r["rows"] else r["url"] is None,
            "foreign output",
        )
    keep, unique, missing, stats = group(records)
    failed, absent = investigate(
        run, p, records, missing, owner_inputs, verify_upstream
    )
    if failed or absent:
        keep, unique, missing, stats = group(records, failed, absent)
    flow = data_cutflow(records, unique, stats)
    summary = dict(
        campaign=p["id"],
        full=full,
        production_release=p["release"],
        finalizer_release=fingerprint(),
        distinct_selected_keys=len(unique) + len(missing) + len(failed) + len(absent),
        counts=stats,
        missing_owner_groups=len(missing),
        files=len(records),
        datasets=len(p["data_scope"]["planned"]),
        reconciliation=flow["reconciliation"],
    )
    save(run / "control_audit.json", summary)
    require(not missing, "missing owner copies; inspect private owner_failures.json")
    manifest = {r["dataset"]: [] for r in records.values()}
    seen = set()

    def readback(key):
        r = records[key]
        result = clean(run, key, r, keep[key], base)
        # Unchanged shards already passed checked(), including exact row equality.
        if result is not r:
            inspect(result["url"], True, r["dataset"], expected=result["rows"])
        return result

    keys = [k for k in sorted(records) if keep[k]]
    # Overlap remote I/O only. Reconcile validated rows in deterministic order.
    with ThreadPoolExecutor(max_workers=8 if base.startswith("root://") else 1) as pool:
        for result in pool.map(readback, keys):
            for row in result["rows"]:
                k = tuple(row["key"])
                require(
                    k not in seen and row["allowed"], "duplicate or disallowed output"
                )
                seen.add(k)
            manifest[result["dataset"]].append(result["url"])
    require(seen == unique.keys(), "incomplete final readback")
    if full:
        save(run / "data_cutflow.json", flow)
    save(
        run / ("selected_data_files.json" if full else "subset_control_files.json"),
        manifest,
    )
