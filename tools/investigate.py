"""Probe DAS availability for missing control owners. Never print keys."""

import sys
import collections
import subprocess
from pathlib import Path
from lumis import pairs
from suu.core import read, save
from suu.triggers import primary

a, v = map(Path, sys.argv[1:3])
groups = collections.defaultdict(list)
for x in read(v / "old.json"):
    for row in x["receipt"]["rows"]:
        groups[tuple(row[:3])].append((primary(x["source"]["dataset"]), row[5]))
missing = [
    key
    for key, c in groups.items()
    if c[0][1] == "Muon" and not any(pd.rstrip("01") == "Muon" for pd, _ in c)
]
sources = collections.defaultdict(list)
for path in sorted((a / "das-run-lumis").glob("Muon[01]__Run2024*__NANOAOD.json")):
    ds = "/" + path.stem.replace("__", "/")
    lumis = pairs(read(path))
    for i, key in enumerate(missing):
        if key[:2] not in lumis:
            continue
        try:
            query = f"file dataset={ds} run={key[0]} lumi={key[1]}"
            data = subprocess.check_output(
                ["dasgoclient", "-query=" + query, "-limit=0"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=90,
            )
            files = [x for x in data.splitlines() if x.startswith("/store/data/")]
            print(ds, "candidate LFNs", len(files), flush=True)
            if len(files) <= 10:
                for f in files:
                    sources[f].append(i)
        except Exception:
            print(ds, "DAS query unavailable")
save(v / "owner_sources.json", sources)
import uproot
import numpy as np

res = collections.Counter()
for f, indices in sources.items():
    try:
        with uproot.open("root://cms-xrd-global.cern.ch/" + f, timeout=90) as root:
            t = root["Events"]
            for b in t.iterate(
                ["run", "luminosityBlock", "event"], step_size=200000, library="np"
            ):
                for i in indices:
                    r, l, e = missing[i]
                    if np.any(
                        (b["run"] == r)
                        & (b["luminosityBlock"] == l)
                        & (b["event"] == e)
                    ):
                        res["controls_found_in_original_muon"] += 1
            res["readable_inputs"] += 1
    except Exception:
        res["unreadable_inputs"] += 1
save(v / "owner_source_summary.json", dict(res))
print(dict(res))
