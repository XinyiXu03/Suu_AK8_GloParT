"""Read only four kinematic branches of reference MC outputs."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys
import uproot
import numpy as np


def count(item):
    name, x = item
    with uproot.open(x["final_root_url"], timeout=90) as f:
        a = f["Analysis"].arrays(
            ["lep0_pt", "lep1_pt", "AK8_0_pt", "AK8_1_pt"], library="np"
        )
    l = np.maximum(a["lep0_pt"], a["lep1_pt"]) <= 100
    j = np.maximum(a["AK8_0_pt"], a["AK8_1_pt"]) <= 450
    return name, dict(
        selected=len(l),
        low_lep=int(l.sum()),
        low_jet=int(j.sum()),
        both=int((l & j).sum()),
    )


for path in sys.argv[1:]:
    samples = json.loads(Path(path).read_text())["samples"]
    with ThreadPoolExecutor(3) as pool:
        result = dict(pool.map(count, samples.items()))
    print(json.dumps(result, sort_keys=True), flush=True)
