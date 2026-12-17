"""Private validation cache. Never cache an unverified or unrestricted data file."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import io
import json
import sys
import os
from XRootD import client
import uproot


def stage(x):
    r = x["receipt"]
    if not r["rows"]:
        return True
    dest = root / (str(x["index"]) + ".root")
    if dest.exists():
        return True
    handle = client.File()
    try:
        st, _ = handle.open(r["url"], timeout=45)
        if not st.ok:
            return False
        st, raw = handle.read(timeout=60)
        if not st.ok or len(raw) != r["bytes"]:
            return False
        with uproot.open(io.BytesIO(raw)) as f:
            a = f["Analysis"].arrays(
                ["chargeCategory", "lep0_charge", "lep1_charge"], library="np"
            )
            if f["Events"].num_entries != len(r["rows"]) or len(
                a["chargeCategory"]
            ) != len(r["rows"]):
                return False
            q, h = a["lep0_charge"], a["lep1_charge"]
            if not (
                ((q * h == -1) & (a["chargeCategory"] == 0))
                | ((q == -1) & (h == -1) & (a["chargeCategory"] == -1))
            ).all():
                return False
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(dest)
        return True
    except Exception:
        return False
    finally:
        if handle.is_open():
            handle.close()


if __name__ == "__main__":
    os.umask(0o077)
    root = Path(sys.argv[2])
    root.mkdir(exist_ok=True, mode=0o700)
    rows = json.load(open(sys.argv[1]))
    with ThreadPoolExecutor(4) as pool:
        failed = 0
        for i, ok in enumerate(pool.map(stage, rows)):
            failed += not ok
            if i % 1000 == 0:
                print(i, failed, flush=True)
    print("failed", failed)
