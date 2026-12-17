"""Freeze expected CRAB input assignments from the CMS catalog."""

from pathlib import Path
import sys
import subprocess
from suu.core import read, save, require

v = Path(sys.argv[1])
out = {}
for t in read(v / "evidence.json")["tasks"].values():
    ds = t["source"]
    if not ds.startswith("/MuonEG/"):
        continue
    files = subprocess.check_output(
        ["dasgoclient", "-query=file dataset=" + ds, "-limit=0"], text=True, timeout=180
    ).splitlines()
    require(
        files
        and all(x.startswith("/store/data/") for x in files)
        and len(set(files)) == len(files),
        "DAS inventory",
    )
    require(not t["expected"] or t["expected"] == len(files), "task size changed")
    out[ds] = sorted(files)
save(v / "muoneg_das.json", out)
