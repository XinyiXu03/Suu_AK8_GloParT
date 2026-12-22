"""Live DBS coverage and official event-key checks for unresolved controls."""

import json
import subprocess
from pathlib import Path

import numpy as np
import uproot

from .core import IDS, digest, require
from .triggers import primary


def das(query):
    rows = json.loads(
        subprocess.check_output(
            ["dasgoclient", "-query=" + query, "-limit=0", "-json"], timeout=120
        )
    )
    require(
        isinstance(rows, list)
        and all(
            r["das"]["instance"] == "prod/global"
            and not r.get("error")
            and r["das"]["record"] == 1
            for r in rows
        ),
        "invalid DBS response",
    )
    return rows


def scan(meta, key, lumis):
    path = Path("/eos/cms" + meta["name"])
    require(path.stat().st_size == meta["size"], "official size mismatch")
    with uproot.open(path) as root:
        tree = root["Events"]
        ids = tree.arrays(IDS, library="np")
        require(
            tree.num_entries == meta["nevents"]
            and all(len(ids[k]) == tree.num_entries for k in IDS),
            "incomplete official read",
        )
        run, lumi, event = key
        in_run = ids["run"] == run
        require(set(ids["luminosityBlock"][in_run]) == lumis, "official lumi mismatch")
        matches = in_run & (ids["luminosityBlock"] == lumi) & (ids["event"] == event)
        require(not np.any(matches), "owner present in official NanoAOD")
        return dict(uuid=str(root.file.uuid), entries=tree.num_entries)


def verify(plan, key, family, checked):
    """Never trust previous absence claims. Reconstruct coverage for this key."""
    run, lumi, _ = key
    scope = plan["data_scope"]
    require(scope["full"], "full data required")
    streams = {"MuonEG"} if family == "MuonEG" else {family + "0", family + "1"}
    covered = set()
    evidence = {}
    for ds in sorted(scope["inventory"]):
        pd = primary(ds)
        if pd not in streams:
            continue
        runs = {x["run_number"] for r in das("run dataset=" + ds) for x in r["run"]}
        require(
            runs and all(type(n) is int and n > 0 for n in runs), "missing DBS runs"
        )
        evidence[ds] = dict(runs_sha256=digest(sorted(runs)))
        query = f" dataset={ds} run={run}"
        run_files = das("file" + query)
        if run not in runs:
            require(not run_files, "inconsistent run coverage")
            continue
        covered.add(pd)
        tasks = [t for t in plan["tasks"] if t["dataset"] == ds]
        by_lfn = {t["file"]["original_lfn"]: t["id"] for t in tasks}
        official = {f["name"] for r in das("file dataset=" + ds) for f in r["file"]}
        require(
            len(by_lfn) == len(tasks) and official == by_lfn.keys(),
            "incomplete official inventory",
        )
        files = {}
        for r in run_files:
            for f in r["file"]:
                require(
                    f["dataset"] == ds
                    and f["run_num"] == run
                    and f["is_file_valid"] == 1
                    and f["name"] in by_lfn,
                    "wrong DBS file",
                )
                files[f["name"]] = f
        blocks = {}
        for r in das("file,lumi" + query):
            [file] = r["file"]
            numbers = {n for b in r["lumi"] for n in b["number"]}
            require(
                numbers and all(type(n) is int and n > 0 for n in numbers),
                "missing lumis",
            )
            blocks.setdefault(file["name"], set()).update(numbers)
        require(files and files.keys() == blocks.keys(), "incomplete run coverage")
        candidates = {name for name, ls in blocks.items() if lumi in ls}
        direct = {
            f["name"] for r in das("file" + query + f" lumi={lumi}") for f in r["file"]
        }
        require(candidates == direct, "inconsistent lumi coverage")
        scans = {}
        for name in sorted(candidates):
            tid = by_lfn[name]
            require(tid in checked, "candidate skim not checked")
            scans[name] = dict(task=tid, **scan(files[name], key, blocks[name]))
        evidence[ds].update(
            run_lumis={k: sorted(v) for k, v in blocks.items()}, scans=scans
        )
    require(covered == streams, "missing owner stream coverage")
    return evidence
