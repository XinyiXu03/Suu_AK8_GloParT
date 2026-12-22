"""Check certified DAS lumi coverage. Only aggregate statistics leave memory."""

from pathlib import Path
import json
import sys
import collections
import subprocess
from suu.core import read, save, require
from suu.certification import mask
from suu.triggers import primary
from suu.overlap import group, reviewed_failures
from suu.release import legacy_fingerprint


def unresolved(private):
    """Use reclassified controls. Historical receipt labels follow the v1 policy."""
    old = read(private / "legacy_checked.json")
    require(old["code"] == legacy_fingerprint(), "refresh legacy ownership first")
    records = old["records"]
    gaps = group(records, reviewed_failures(private, old["tag"]))[2]
    families = {
        tuple(row["key"]): row["owner"]
        for rec in records.values()
        for row in rec["diagnostics"]
    }
    return {key: families[key] for key in sorted(gaps)}


def pairs(doc):
    values = set()
    for record in doc:
        run = record["run"][0]["run_number"]
        for block in record["lumi"]:
            values.update((int(run), int(lumi)) for lumi in block["number"])
    return values


def certified():
    mask()
    from suu import certification

    good = read(Path(certification.__file__).with_name("golden.json"))
    valid = {
        (int(r), lumi)
        for r, intervals in good.items()
        for start, end in intervals
        for lumi in range(start, end + 1)
    }
    return valid


def fresh(run, directory):
    """Read one DAS run,lumi JSON per planned source. Stream differences are diagnostic."""
    from suu.jobs import check_plan

    plan = check_plan(run)
    require(plan["category"] == "data", "data plan required")
    valid = certified()
    coverage = collections.defaultdict(set)
    datasets = {}
    for ds in plan["data_scope"]["planned"]:
        path = directory / (ds.strip("/").replace("/", "__") + ".json")
        lumis = pairs(read(path)) & valid
        require(lumis, "empty certified DAS inventory")
        datasets[ds] = len(lumis)
        coverage[primary(ds)].update(lumis)
    union = set().union(*coverage.values())
    save(
        run / "coverage.json",
        dict(
            campaign=plan["id"],
            datasets=datasets,
            certified_in_scope=len(union),
            coverage={k: len(v) for k, v in coverage.items()},
            missing_in_scope={k: len(union - v) for k, v in coverage.items()},
        ),
    )


def main(a, v, include_new):
    valid = certified()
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
    gap = None
    if (v / "legacy_checked.json").exists():
        gap = collections.Counter()
        for key, expected in unresolved(v).items():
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
        missing_owner_lumis=gap,
    )
    print(result)
    save(v / "coverage.json", result)


if __name__ == "__main__":
    if sys.argv[1] == "--run":
        fresh(Path(sys.argv[2]).resolve(), Path(sys.argv[3]))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]), "--muoneg" in sys.argv)
