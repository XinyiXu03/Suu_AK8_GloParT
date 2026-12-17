"""Probe DAS availability for missing control owners. Never print keys."""

import sys
import collections
from pathlib import Path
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
sources = read(v / "owner_sources.json")
if not sources:
    raise ValueError("no owner source inventory")
import uproot
import numpy as np

from suu.selection import select_chunk
from coffea.nanoevents import NanoEventsFactory, NanoAODSchema
from suu.triggers import bits

res = collections.Counter()
seen = set()
locations = []
for f, indices in sources.items():
    try:
        with uproot.open("root://cms-xrd-global.cern.ch/" + f, timeout=90) as root:
            t = root["Events"]
            start = 0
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
                        seen.add(i)
                        pos = (
                            start
                            + np.flatnonzero(
                                (b["run"] == r)
                                & (b["luminosityBlock"] == l)
                                & (b["event"] == e)
                            )[0]
                        )
                        ev = NanoEventsFactory.from_root(
                            root,
                            treepath="Events",
                            mode="virtual",
                            schemaclass=NanoAODSchema,
                            entry_start=int(pos),
                            entry_stop=int(pos) + 1,
                        ).events()
                        if int(ev.event[0]) != e:
                            raise ValueError("incorrect source entry")
                        fired = bits(lambda name: bool(ev.HLT[name][0]))
                        res[
                            "single muon routing confirmed"
                            if fired[0]
                            else "single muon bit differs"
                        ] += 1
                        ev["source_entry"] = np.array([pos])
                        ev["genWeight"] = np.ones(1)
                        _, out = select_chunk(
                            ev, "owner-check", data=True, mode="controls"
                        )
                        if len(out["event"]) and out["chargeCategory"][0] == 0:
                            res[
                                "confirmed OS in "
                                + f.split("/")[3]
                                + " "
                                + f.split("/")[4]
                            ] += 1
                            locations.append(f)
                start += len(b["run"])
            res["readable_inputs"] += 1
    except Exception:
        res["unreadable_inputs"] += 1
res["distinct_known_controls_found"] = len(seen)
save(v / "owner_confirmed_files.json", locations)
save(v / "owner_source_verified.json", dict(res))
print(dict(res))
