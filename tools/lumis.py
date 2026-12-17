"""Check certified DAS lumi coverage. Only aggregate statistics leave memory."""

from pathlib import Path
import json
import sys
import collections
import subprocess
from suu.core import read, save, require
from suu.certification import mask
from suu.triggers import primary


def pairs(doc):
    values = set()
    for record in doc:
        run = record["run"][0]["run_number"]
        for block in record["lumi"]:
            values.update((int(run), int(l)) for l in block["number"])
    return values


def main(a, v, include_new):
    mask()
    from suu import certification

    good = read(Path(certification.__file__).with_name("golden.json"))
    valid = {
        (int(r), l)
        for r, intervals in good.items()
        for start, end in intervals
        for l in range(start, end + 1)
    }
    coverage = collections.defaultdict(set)
    files = list((a / "das-run-lumis").glob("*__Run2024*__NANOAOD.json"))
    require(len(files) == 32, "missing old DAS evidence")
    for path in files:
        ds = "/" + path.stem.replace("__", "/")
        coverage[primary(ds)] |= pairs(read(path)) & valid
    if include_new:
        for t in read(v / "evidence.json")["tasks"].values():
            if not t["source"].startswith("/MuonEG/"):
                continue
            raw = subprocess.check_output(
                [
                    "dasgoclient",
                    "-query=run,lumi dataset=" + t["source"],
                    "-json",
                    "-limit=0",
                ],
                timeout=180,
            )
            vals = pairs(json.loads(raw)) & valid
            require(
                vals and not coverage["MuonEG"] & vals,
                "overlap or absent lumi coverage",
            )
            coverage["MuonEG"] |= vals
    old = read(v / "old.json")
    grouped = collections.defaultdict(list)
    for x in old:
        for row in x["receipt"]["rows"]:
            grouped[tuple(row[:3])].append((primary(x["source"]["dataset"]), row[5]))
    gap = collections.Counter()
    for key, items in grouped.items():
        expected = items[0][1]
        if all(pd.rstrip("01") != expected for pd, _ in items):
            available = sum(
                key[:2] in s
                for pd, s in coverage.items()
                if pd.rstrip("01") == expected
            )
            gap[expected + " present in " + str(available) + " DAS streams"] += 1
    union = set().union(*coverage.values())
    result = dict(
        certified_in_scope=len(union),
        coverage={k: len(s) for k, s in coverage.items()},
        missing_in_scope={k: len(union - s) for k, s in coverage.items()},
        missing_owner_lumis=dict(gap),
    )
    print(result)
    save(v / "coverage.json", result)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--muoneg" in sys.argv)
