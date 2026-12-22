"""Immutable plans and reusable local and EosSubmit tasks."""

import os
import json
import hashlib
import tempfile
import uuid
import subprocess
import zipfile
import fcntl
import time
from pathlib import Path
import uproot
from .release import fingerprint, compatible_data_payload
from .core import digest, save, read, require, process, copy, inspect
from .catalog import choose
from .triggers import primary


DATA_FAMILIES = {"Muon0", "Muon1", "MuonEG", "EGamma0", "EGamma1"}


def inventory(samples, pilot=0):
    result = {}
    for sample in samples:
        files = sample["files"][: pilot or None]
        expected = len(files) if pilot else sample["expected"]
        result[sample["source"]] = dict(expected=expected, files_sha256=digest(files))
    return result


def check_data_scope(p):
    scope = p["data_scope"]
    require(
        p["id"]
        == digest([p["identity"], scope, p["pilot"], p["config_sha256"], p["release"]]),
        "data plan changed",
    )
    files = {}
    seen = set()
    for t in p["tasks"]:
        f = t["file"]
        require(
            t["type"] == "data"
            and t["mode"] == "controls"
            and t["release"] == p["release"]
            and t["output"] == p["config"]["output"].rstrip("/")
            and f["lfn"] not in seen,
            "invalid data task",
        )
        seen.add(f["lfn"])
        files.setdefault(t["dataset"], []).append(f)
    actual = {
        ds: dict(expected=len(fs), files_sha256=digest(fs)) for ds, fs in files.items()
    }
    require(actual == scope["planned"], "planned inventory changed")
    if scope["full"]:
        require(
            not p["pilot"]
            and actual == scope["inventory"]
            and {primary(ds) for ds in actual} == DATA_FAMILIES,
            "incomplete data inventory",
        )


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plan(catalog, cfg, category, dataset=None, era=None, pilot=0):
    require(
        set(cfg) <= set(("type", "output", "mode", "runtime_sha256", "redirector")),
        "unknown config key",
    )
    if "redirector" in cfg:
        catalog = dict(catalog, redirector=cfg["redirector"])
    samples = choose(catalog, category, dataset, era)
    data = category == "data"
    require(
        category in ("data", "signal", "background") and category == cfg["type"],
        "category",
    )
    require(
        cfg["mode"] in (("controls",) if data else ("all", "++", "--", "OS")), "mode"
    )
    require(pilot >= 0, "pilot")
    tasks = []
    for s in samples:
        for f in s["files"][: pilot or None]:
            tasks.append(
                dict(
                    file=f,
                    dataset=s["source"],
                    sample=s["name"],
                    type=category,
                    mode=cfg["mode"],
                    host=cfg.get("redirector", catalog["redirector"]),
                )
            )
    release = fingerprint()
    identity = digest(
        dict(
            samples=samples,
            config=cfg,
            release=release,
            pilot=pilot,
            host=tasks[0]["host"],
        )
    )
    metadata = {}
    if data:
        all_data = [s for s in catalog["samples"].values() if s["type"] == "data"]
        full = (
            not (dataset or era or pilot)
            and {s["family"] for s in all_data} == DATA_FAMILIES
        )
        planned = inventory(samples, pilot)
        scope = dict(full=full, inventory=inventory(all_data), planned=planned)
        metadata = dict(identity=identity, data_scope=scope)
        identity = digest([identity, scope, pilot, digest(cfg), release])
    for t in tasks:
        t.update(release=release, campaign=identity, output=cfg["output"].rstrip("/"))
        t["id"] = digest(t)
    return dict(
        **metadata,
        task_list_sha256=digest(tasks),
        config_sha256=digest(cfg),
        id=identity,
        release=release,
        category=category,
        pilot=pilot,
        config=cfg,
        tasks=tasks,
    )


def initialize(root, p):
    run = root / p["id"]
    run.mkdir(parents=True, exist_ok=True)
    path = run / "plan.json"
    if path.exists():
        require(read(path) == p, "plan conflict")
    else:
        save(path, p)
    for name in ("reports", "logs", "submissions", "tasks"):
        (run / name).mkdir(exist_ok=True)
    return run


def publish(local, url, data, ds, schema, rows):
    if url.startswith("root://"):
        copy(local, url)
    else:
        import shutil

        path = Path(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(local, "rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    inspect(url, data, ds, schema, rows)


def verify_input(path, f):
    require(path.stat().st_size == f["bytes"], "size mismatch")
    with uproot.open(path) as z:
        require(
            str(z.file.uuid) == f["uuid"] and z["Events"].num_entries == f["entries"],
            "input identity",
        )
        return z["Events"].typenames()


def execute(task, local=None):
    require(
        task["release"] == fingerprint()
        and task["id"] == digest({k: v for k, v in task.items() if k != "id"}),
        "worker provenance",
    )
    f = task["file"]
    identity = task["host"].rstrip("/") + "/" + f["lfn"]
    data = task["type"] == "data"
    with tempfile.TemporaryDirectory(dir=os.getenv("_CONDOR_SCRATCH_DIR")) as tmp:
        path = Path(local) if local else Path(tmp) / "input.root"
        if not local:
            copy(identity, path)
        schema = verify_input(path, f)
        out = Path(tmp) / "selected.root"
        r = process(path, out, identity, data, task["dataset"], task["mode"])
        url = None
        if r["rows"] or not data:
            url = f"{task['output']}/{task['campaign']}/parts/{task['sample']}/{task['id']}-{uuid.uuid4().hex}.root"
            publish(out, url, data, task["dataset"], schema, r["rows"])
        return dict(
            r,
            id=task["id"],
            dataset=task["dataset"],
            url=url,
            status="ok",
            campaign=task["campaign"],
        )


def receipts(run, p):
    known = {t["id"]: t for t in p["tasks"]}
    done = {}
    for file in sorted((run / "reports").glob("*.json")):
        try:
            r = read(file)
        except json.JSONDecodeError:
            continue
        if r.get("status") != "ok":
            continue
        key = r["id"]
        require(
            key in known
            and r["campaign"] == p["id"]
            and r["dataset"] == known[key]["dataset"],
            "foreign receipt",
        )
        if key in done:
            require(
                all(
                    done[key][k] == r[k]
                    for k in (
                        "rows",
                        "diagnostics",
                        "schema_hash",
                        "pre_ownership_pre_dedup",
                    )
                ),
                "conflicting retry",
            )
        else:
            done[key] = r
    return done


def check_plan(run, *, data_finish=False):
    p = read(run / "plan.json")
    require(
        run.name == p["id"]
        and (
            p["release"] == fingerprint()
            or (
                data_finish
                and p["category"] == "data"
                and compatible_data_payload(run, p["release"])
            )
        ),
        "release or path changed",
    )
    require(digest(p["config"]) == p["config_sha256"], "configuration changed")
    require(digest(p["tasks"]) == p["task_list_sha256"], "task list changed")
    for task in p["tasks"]:
        require(
            task["campaign"] == p["id"]
            and task["id"] == digest({k: v for k, v in task.items() if k != "id"}),
            "modified task",
        )
    require(p["category"] == p["config"]["type"], "campaign category changed")
    if p["category"] == "data":
        check_data_scope(p)
    return p


def active(p):
    q = subprocess.check_output(
        ["condor_q", "-constraint", f'SuuCampaign=="{p["id"]}"', "-af", "SuuTask"],
        text=True,
    )
    return set(q.split())


def pending(p, done, queued):
    return [x for x in p["tasks"] if x["id"] not in done and x["id"] not in queued]


def local_run(run, staged=None):
    p = check_plan(run)
    with (run / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not list((run / "submissions").glob("*.sub")), "batch-owned campaign")
        done = receipts(run, p)
        todo = pending(p, done, set())
        for task in todo:
            r = execute(task, (staged or {}).get(task["file"]["lfn"]))
            save(run / "reports" / (task["id"] + ".json"), r)
        return len(todo)


def submit(run, archive, dry=False, only=None):
    p = check_plan(run)
    with (run / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require("lxbatch/eossubmit" in os.getenv("LOADEDMODULES", ""), "load EosSubmit")
        require(
            str(run).startswith("/eos/") and str(archive).startswith("/eos/"),
            "EosSubmit paths",
        )
        require(
            p["config"]["output"].startswith("root://"), "worker output must be remote"
        )
        require(
            archive.name == "environment.tar.gz"
            and sha(archive) == p["config"]["runtime_sha256"],
            "runtime integrity",
        )
        proxy = subprocess.check_output(["voms-proxy-info", "-path"], text=True).strip()
        require(
            int(subprocess.check_output(["voms-proxy-info", "-timeleft"])) > 3600,
            "renew proxy",
        )
        queued = active(p)
        todo = pending(p, receipts(run, p), queued)
        if only is not None:
            todo = [t for t in todo if t["id"] in only]
        if not todo:
            return 0
        tag = str(time.time_ns())
        source = Path(__file__).with_name("batch.sh")
        wrapper = run / "batch.sh"
        if not wrapper.exists():
            wrapper.write_bytes(source.read_bytes())
            wrapper.chmod(0o700)
        require(sha(wrapper) == sha(source), "wrapper changed")
        payload = run / "payload.zip"
        if not payload.exists():
            with zipfile.ZipFile(payload, "x") as z:
                for path in sorted(source.parent.iterdir()):
                    if path.suffix in (".py", ".json", ".sh"):
                        z.write(path, "suu/" + path.name)
        with zipfile.ZipFile(payload) as frozen:
            require(
                all(
                    frozen.read("suu/" + path.name) == path.read_bytes()
                    for path in source.parent.iterdir()
                    if path.suffix in (".py", ".json", ".sh")
                ),
                "payload changed",
            )
        for task in todo:
            save(run / "tasks" / (task["id"] + ".json"), task)
        for path in (wrapper, archive, run, proxy):
            require(not any(c in str(path) for c in ' "$,;\n'), "unsafe path")
        sub = run / "submissions" / (tag + ".sub")
        sub.write_text(
            f"""universe = vanilla
initialdir = {run}
executable = {wrapper}
arguments = "$(task).json {sha(payload)} {p["config"]["runtime_sha256"]}"
should_transfer_files = YES
when_to_transfer_output = ON_EXIT
transfer_input_files = {archive},{payload},{run}/tasks/$(task).json
transfer_output_files = report.json
transfer_output_remaps = "report.json=reports/{tag}.$(task).json"
output = logs/{tag}.$(task).out
error = logs/{tag}.$(task).err
log = logs/{tag}.log
request_cpus = 1
request_memory = 4000MB
request_disk = 16000MB
+WantOS = "el9"
+JobFlavour = "tomorrow"
+SuuCampaign = "{p["id"]}"
+SuuTask = "$(task)"
use_x509userproxy = True
x509userproxy = {proxy}
queue task from (
"""
            + "\n".join(t["id"] for t in todo)
            + "\n)\n"
        )
        command = ["condor_submit"]
        if dry:
            command += ["-dry-run", str(sub) + ".ads"]
        result = subprocess.check_output(command + [str(sub)], text=True)
        save(str(sub) + ".json", dict(dry=dry, result=result, task_count=len(todo)))
        print(result)
        return len(todo)


if __name__ == "__main__":
    import sys

    os.umask(0o077)
    try:
        save("report.json", execute(read(sys.argv[1])))
    except Exception as error:
        save("report.json", dict(status="failed", error=type(error).__name__))
        sys.exit(1)
