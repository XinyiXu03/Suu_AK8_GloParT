"""Capture point-in-time evidence from the CRAB project and UCSD. No submission."""

import argparse
import ast
import hashlib
import json
import re
import tarfile
from pathlib import Path
from XRootD import client
from XRootD.client.flags import DirListFlags
import uproot


def read(path):
    return json.loads(path.read_text())


def grab(project, host, output):
    fs = client.FileSystem(host)

    def listing(path):
        st, rs = fs.dirlist(path, DirListFlags.STAT, timeout=90)
        if not st.ok:
            raise OSError(path)
        return {path + "/" + e.name: e.statinfo.size for e in rs}

    # Use the recorded output location, independent of the local project mount.
    tasks = {}
    for folder in sorted((project / "crab_projects").glob("crab_*")):
        if re.match("crab_(Muon[01]|Egamma)", folder.name):
            continue
        text = (folder / "crab.log").read_text(errors="replace")

        def value(name):
            return ast.literal_eval(
                re.search(r"^config\." + name + r" = (.+)$", text, re.M)[1]
            )

        name = value("General.requestName")
        ds = value("Data.inputDataset")
        dest = value("Data.outLFNDirBase")
        base = dest.split("/nano_skims_leptons_ge2")[0]
        stamp = re.search(r"Task name:\s*(\d+_\d+)", text)[1]
        counts = re.findall(r"Jobs status:.*?\(\s*\d+/(\d+)\)", text)
        entry = dict(
            source=ds,
            task=name,
            timestamp=stamp,
            output=dest,
            expected=int(counts[-1]) if counts else None,
        )
        for tgz in sorted((folder / "inputs").glob("*.tgz")):
            with tarfile.open(tgz) as ar:
                for member in ar:
                    if member.name.split("/")[-1] == "skim_crab.py":
                        raw = ar.extractfile(member).read()
                        entry["producer_sha256"] = hashlib.sha256(raw).hexdigest()
                        entry["cut"] = [
                            l.strip()
                            for l in raw.decode().splitlines()
                            if "Sum$(" in l
                            or "jsonInput=" in l
                            and not l.strip().startswith("#")
                        ]
        tasks[name] = entry
    result = dict(
        tasks=tasks,
        extra={},
        signals={},
        directories=sorted(listing(base + "/nano_skims_leptons_ge2")),
    )
    for d in sorted(listing(base)):
        m = re.search(r"/SuuToTT_TTtoBLNu_M-(\d+)_", d)
        if m:
            result["signals"][m[1]] = sorted(listing(d))
    for name, t in tasks.items():
        if not name.startswith(("TB", "Tbar", "TW", "Suu")):
            continue
        parent = t["output"] + "/" + t["source"].split("/")[1]
        if parent not in result["directories"] and name.startswith("Suu"):
            continue
        path = parent + "/crab_" + name + "/" + t["timestamp"]
        files = []
        for group in sorted(listing(path)):
            if group.split("/")[-1].isdigit():
                for lfn, size in sorted(listing(group).items()):
                    if lfn.endswith(".root"):
                        files.append(dict(lfn=lfn, bytes=size))
        result["extra"][name] = files
        print(name, len(files), t["expected"], flush=True)
    output.write_text(json.dumps(result, sort_keys=True))
    from concurrent.futures import ThreadPoolExecutor

    def header(f):
        try:
            with uproot.open(host + "/" + f["lfn"], timeout=45) as z:
                f.update(entries=z["Events"].num_entries, root_uuid=str(z.file.uuid))
        except Exception:
            pass

    with ThreadPoolExecutor(4) as pool:
        for i, _ in enumerate(
            pool.map(header, [f for group in result["extra"].values() for f in group])
        ):
            if i % 50 == 0:
                print(i, flush=True)
    output.write_text(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--host", default="root://redir.t2.ucsd.edu:1095")
    a = p.parse_args()
    grab(a.project, a.host, a.output)
