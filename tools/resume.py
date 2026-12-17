"""Fail-closed continuation. A missing manifest never prepares or submits jobs."""

import argparse
import os
import sys
import time
import subprocess
from pathlib import Path
from catalog import build
from check_storage import check
from suu.core import require, read, save, inspect
from suu.jobs import initialize, plan, submit, receipts, active
from suu.finalize import finish
from suu.release import legacy_fingerprint, fingerprint


def resume(v, monitor, launch):
    os.umask(0o077)
    if not monitor.is_file():
        sys.exit("Pending MuonEG verified manifest. No jobs submitted.")
    settings = read(v / "settings.json")
    base = Path(settings["base"])
    root = Path(__file__).resolve().parents[1]
    catalog = build(base, Path(settings["skim"]), v, monitor)
    old = read(v / "legacy_checked.json")
    require(old["code"] == legacy_fingerprint(), "revalidate historical controls")
    require(
        read(v / "tests.json")["passed"]
        and read(v / "tests.json")["release"] == fingerprint(),
        "clean tests required",
    )
    archive = Path(settings["runtime"])
    cfg = dict(read(root / "configs/data.json"), output=settings["output"])
    recipe = plan(catalog, cfg, "data", "MuonEG")
    files = [(t["file"]["lfn"], t["file"]["bytes"]) for t in recipe["tasks"]]
    require(not check(files, catalog["redirector"]), "UCSD input changes")
    require("MuonEG" in read(v / "coverage.json")["coverage"], "certification evidence")
    if not launch:
        print("Validated inputs for", len(files), "new tasks. No submission.")
        return
    save(root / "inputs/ge2lep_2024.json", catalog)
    run = initialize(v / "runs", recipe)
    save(v / "full.json", dict(run=str(run)))
    print("Run", run, flush=True)
    # Pilot tasks belong to the production plan so their receipts are reused.
    pilot = {}
    for task in recipe["tasks"]:
        pilot.setdefault(task["dataset"], task["id"])
    for only in [set(pilot.values()), None]:
        if not active(recipe):
            submit(run, archive, only=only)
        while active(recipe):
            status = subprocess.check_output(
                [
                    "condor_q",
                    "-constraint",
                    f'SuuCampaign=="{recipe["id"]}"',
                    "-af",
                    "JobStatus",
                ],
                text=True,
            )
            if "5" in status.split():
                sys.exit("Held jobs. Inspect holds before resuming.")
            print("Queued", len(status.split()), flush=True)
            time.sleep(120)
        done = receipts(run, recipe)
        if only is not None:
            require(only <= done.keys(), "pilot incomplete")
            for k in only:
                r = done[k]
                if r["url"]:
                    inspect(r["url"], True, r["dataset"], expected=r["rows"])
        else:
            require(
                len(done) == len(recipe["tasks"]),
                "missing or failed receipts; diagnose before retry",
            )
            finish(run, catalog, v)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("private", type=Path)
    parser.add_argument("monitor", type=Path)
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args()
    resume(args.private, args.monitor, args.launch)
