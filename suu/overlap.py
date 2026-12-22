"""Control-only global reconciliation. Never invoked for simulation."""

from collections import Counter, defaultdict
from .core import require, channel, digest, read
from .triggers import primary, owner, bits, PATHS


def same_classification(a, b):
    return all(a[k] == b[k] for k in ("ch", "sign", "owner", "triggers"))


def owner_token(key, family):
    """Private link to a verified failed owner, never a replacement for the key."""
    return digest([list(key), family])


def reviewed_failures(private, tag):
    path = private / "owner_failures.json"
    if not path.exists():
        return set()
    review = read(path)
    require(review["legacy_tag"] == tag, "stale owner evidence")
    return set(review["verified_selection_failures"])


def group(records, failed_owners=(), upstream_absences=()):
    """Prefer the routed family, then PD name, stable input LFN and row order."""
    copies = defaultdict(list)
    keep = {k: [] for k in records}
    counts = Counter()
    for filekey, report in sorted(records.items()):
        pd = primary(report["dataset"])
        for label in ("rows", "diagnostics"):
            for i, r in enumerate(report[label]):
                require(r["sign"] in (0, -1), "blind gate")
                require(len(r["triggers"]) == len(PATHS), "missing trigger")
                expected = owner(
                    r["ch"], *bits(lambda k: r["triggers"][PATHS.index(k)])
                )
                allowed = expected == pd.rstrip("01")
                require(
                    expected == r["owner"]
                    and allowed == r["allowed"]
                    and allowed == (label == "rows"),
                    "ownership mismatch",
                )
                copies[tuple(r["key"])].append((not allowed, pd, filekey, i, r))
    unique = {}
    missing = []
    for key, values in copies.items():
        values.sort(key=lambda x: x[:4])
        first = values[0][-1]
        category = ("OS" if first["sign"] == 0 else "--") + " " + channel(first["ch"])
        for j, (wrong, pd, filekey, i, r) in enumerate(values):
            require(same_classification(first, r), "inconsistent classification")
            if wrong:
                counts["not_owned " + pd + " " + category] += 1
            elif j:
                counts["duplicate " + pd + " " + category] += 1
            else:
                keep[filekey].append(i)
                unique[key] = r
                counts["unique " + category] += 1
                for metric in ("low_lep", "low_jet"):
                    if r[metric]:
                        counts[metric + " " + category] += 1
        if values[0][0]:
            family = first["owner"]
            if owner_token(key, family) in failed_owners:
                counts["owner_failed " + family + " " + category] += 1
            elif owner_token(key, family) in upstream_absences:
                counts["owner_absent " + family + " " + category] += 1
            else:
                counts["missing " + family + " " + category] += 1
                missing.append(key)
    return (
        {k: sorted(v) for k, v in keep.items()},
        unique,
        missing,
        dict(sorted(counts.items())),
    )


def compare(old, new):
    counts = Counter()
    for label, keys, lookup in [
        ("gain", new.keys() - old.keys(), new),
        ("loss", old.keys() - new.keys(), old),
    ]:
        for k in keys:
            r = lookup[k]
            counts[
                label
                + " "
                + ("OS" if r["sign"] == 0 else "--")
                + " "
                + channel(r["ch"])
            ] += 1
    for k in old.keys() & new.keys():
        require(
            same_classification(old[k], new[k]),
            "historical control changed",
        )
    return dict(counts)


def investigate(run, plan, records, missing, task_ids, verify_upstream=False):
    """Recheck suggested owner inputs. Saved task IDs are hints, never approvals."""
    from pathlib import Path
    import tempfile
    import numpy as np
    import uproot
    from .core import IDS, copy, save, select
    from .jobs import verify_input

    evidence = run / "owner_failures.json"
    binding = dict(
        campaign=plan["id"], inventory_sha256=digest(plan["data_scope"]["inventory"])
    )
    requested = set(task_ids)
    if evidence.exists():
        previous = read(evidence)
        require(
            all(previous[k] == v for k, v in binding.items()), "stale owner evidence"
        )
        requested.update(previous["checked_tasks"])
    gaps = set(missing)
    targets = {
        tuple(r["key"]): r
        for rec in records.values()
        for r in rec["diagnostics"]
        if tuple(r["key"]) in gaps
    }
    if not targets and not requested:
        return set(), set()
    tasks = {t["id"]: t for t in plan["tasks"]}
    require(requested <= tasks.keys(), "unknown owner input")
    failures = {}
    with tempfile.TemporaryDirectory() as tmp:
        for tid in sorted(requested):
            task = tasks[tid]
            ds, f = task["dataset"], task["file"]
            family = primary(ds).rstrip("01")
            wanted = {k: r for k, r in targets.items() if r["owner"] == family}
            require(wanted, "unrelated owner input")
            url = task["host"].rstrip("/") + "/" + f["lfn"]
            path = Path(tmp) / "input.root"
            copy(url, path)
            verify_input(path, f)
            matches = []
            with uproot.open(path) as root:
                tree = root["Events"]
                ids = tree.arrays(IDS, library="np")
                for key, row in wanted.items():
                    positions = np.flatnonzero(
                        np.logical_and.reduce(
                            [ids[name] == value for name, value in zip(IDS, key)]
                        )
                    )
                    for i in positions:
                        hlt = tree.arrays(
                            ["HLT_" + k for k in PATHS],
                            entry_start=int(i),
                            entry_stop=int(i) + 1,
                            library="np",
                        )
                        require(
                            [bool(hlt["HLT_" + k][0]) for k in PATHS]
                            == row["triggers"],
                            "inconsistent owner triggers",
                        )
                        matches.append((key, int(i)))
            if matches:
                _, selected, flow, _ = select(path, url, True, ds, "controls")
                report = records[f["lfn"]]
                require(
                    [r for r in selected if r["allowed"]] == report["rows"]
                    and [r for r in selected if not r["allowed"]]
                    == report["diagnostics"]
                    and flow == report["pre_ownership_pre_dedup"],
                    "owner replay mismatch",
                )
                require(
                    wanted.keys().isdisjoint(tuple(r["key"]) for r in selected),
                    "passing owner missing from receipts",
                )
                for key, entry in matches:
                    token = owner_token(key, family)
                    failures.setdefault(token, []).append(
                        dict(
                            task=tid,
                            dataset=ds,
                            entry=entry,
                            reason="present in verified input, failed control selection",
                        )
                    )
            path.unlink()
    absent, insufficient, upstream = [], [], {}
    for key, row in targets.items():
        family = row["owner"]
        token = owner_token(key, family)
        if token in failures:
            continue
        if verify_upstream:
            from .upstream import verify

            upstream[token] = verify(plan, key, family, requested)
            continue
        candidates = {
            i for i, t in tasks.items() if primary(t["dataset"]).rstrip("01") == family
        }
        complete = plan["data_scope"]["full"] and candidates and candidates <= requested
        (absent if complete else insufficient).append(token)
    if missing or requested:
        save(
            evidence,
            dict(
                **binding,
                checked_tasks=sorted(requested),
                targets={
                    owner_token(k, r["owner"]): dict(key=list(k), owner=r["owner"])
                    for k, r in targets.items()
                },
                verified_selection_failures=failures,
                verified_upstream_absences=upstream,
                absent=sorted(absent),
                insufficient=sorted(insufficient),
            ),
        )
    return set(failures), set(upstream)
