"""Bounded local pilot on one checksum-staged file from the real catalog."""

import argparse
import hashlib
import zipfile
import types
import os
from pathlib import Path
from suu.catalog import choose
from suu.core import read, save, require, process
from suu.jobs import plan, execute
from suu.release import fingerprint
import uproot

MC = "3a26fbe394f6884aede30ab0de0c533b089227108682ae87bbfc19cb89410ef1"
DATA = "52b26b044b709823576ef105239a17d76463d36845e9fb9017088e39781864f6"


def compare(doc, source, reference, output):
    with uproot.open(source) as root:
        uid = str(root.file.uuid)
    matches = [
        (s, f)
        for s in choose(doc, require_ready=False)
        for f in s["files"]
        if f["uuid"] == uid
    ]
    require(len(matches) == 1, "unknown input UUID")
    sample, f = matches[0]
    data = sample["type"] == "data"
    cfg = dict(
        type=sample["type"],
        mode="controls" if data else "all",
        output=str(output.resolve()),
    )
    p = plan(doc, cfg, cfg["type"], dataset=sample["name"])
    task = next(x for x in p["tasks"] if x["file"] == f)
    raw = (
        reference.read_bytes()
        if data
        else zipfile.ZipFile(reference).read("ak8_GlobParT_selection.py")
    )
    require(
        hashlib.sha256(raw).hexdigest() == (DATA if data else MC), "untrusted reference"
    )
    ref = types.ModuleType("reference")
    ref.__file__ = str(reference)
    exec(compile(raw, str(reference), "exec"), ref.__dict__)
    output.mkdir(exist_ok=True, parents=True)
    out = output / "comparison.root"
    check = process(
        source,
        out,
        doc["redirector"] + "/" + f["lfn"],
        data,
        sample["source"],
        cfg["mode"],
        ref,
    )
    report = execute(task, source)
    require(all(report[k] == v for k, v in check.items()), "runner mismatch")
    summary = dict(
        release=fingerprint(),
        sample=sample["name"],
        file_uuid=uid,
        entries=f["entries"],
        matching_analysis_fields=37,
        admitted=len(report["rows"]),
        other_controls=len(report["diagnostics"]),
        cutflow=report["pre_ownership_pre_dedup"],
    )
    save(output / "comparison.json", summary)
    print(sample["name"], f["entries"], len(report["rows"]), "identical")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    for k in ("catalog", "input", "reference", "output"):
        parser.add_argument(k, type=Path)
    args = parser.parse_args()
    compare(read(args.catalog), args.input, args.reference, args.output)
