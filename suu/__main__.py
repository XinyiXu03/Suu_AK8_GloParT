import argparse
import os
from pathlib import Path
from .catalog import choose
from .core import read, require
from .jobs import plan, initialize, local_run, submit, receipts, check_plan, active
from .finalize import finish


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(prog="python -m suu")
    p.add_argument(
        "action", choices=["validate", "plan", "local", "submit", "status", "finish"]
    )
    p.add_argument("--catalog", type=Path, default=Path("inputs/ge2lep_2024.json"))
    p.add_argument("--config", type=Path)
    p.add_argument("--category", choices=["data", "background", "signal"])
    p.add_argument("--dataset")
    p.add_argument("--era")
    p.add_argument("--pilot", type=int, default=0, help="files per dataset")
    p.add_argument("--root", type=Path)
    p.add_argument("--run", type=Path)
    p.add_argument("--runtime", type=Path)
    p.add_argument("--combine", type=Path)
    p.add_argument(
        "--owner-input",
        action="append",
        default=[],
        metavar="TASK_ID",
        help="replay a candidate owner input during data finish (repeatable)",
    )
    p.add_argument(
        "--verify-upstream",
        action="store_true",
        help="verify remaining owner gaps against live DBS and official NanoAOD",
    )
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--offline", action="store_true")
    args = p.parse_args()
    require(
        not (args.owner_input or args.verify_upstream)
        or (args.action == "finish" and not args.combine),
        "owner verification requires fresh finish",
    )
    if args.action == "validate":
        for s in choose(
            read(args.catalog),
            args.category,
            args.dataset,
            args.era,
            require_ready=bool(args.category or args.dataset or args.era),
        ):
            print(s["name"], s["status"], len(s["files"]))
        return
    if args.action in ("plan", "local"):
        require(args.config and args.root, "specify --root and --config")
        cfg = read(args.config)
        if not cfg["output"].startswith("root://"):
            cfg["output"] = str(Path(cfg["output"]).resolve())
        recipe = plan(
            read(args.catalog),
            cfg,
            args.category or cfg["type"],
            args.dataset,
            args.era,
            args.pilot,
        )
        if args.dry_run:
            print(recipe["id"], len(recipe["tasks"]), "input files")
            return
        run = initialize(args.root.resolve(), recipe)
        print(run, flush=True)
        if args.action == "local":
            print("executed", local_run(run))
        return
    require(args.run, "specify --run")
    run = args.run.resolve()
    if args.action == "finish":
        require(not args.dry_run, "finish does not support dry run")
        return finish(
            run,
            read(args.catalog) if args.combine else None,
            args.combine,
            owner_inputs=args.owner_input,
            verify_upstream=args.verify_upstream,
        )
    recipe = check_plan(run)
    if args.action == "submit":
        require(args.runtime, "specify --runtime")
        print("tasks", submit(run, args.runtime.resolve(), args.dry_run))
    elif args.action == "status":
        done = receipts(run, recipe)
        print("successful", len(done), "expected", len(recipe["tasks"]))
        if not args.offline:
            print("queued including holds", len(active(recipe)))


if __name__ == "__main__":
    main()
