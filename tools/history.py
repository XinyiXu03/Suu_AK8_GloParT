"""Reconcile the historical blinded receipts in private storage."""

import argparse
import collections
import json
from pathlib import Path


def load(p):
    return json.loads(p.read_text())


def recover(p):
    jobs = load(p / "jobs.json")
    manifests = load(p / "data_2024_ge2lep_files.json")
    done = {i: load(p / f"pilot{i}.json") for i in load(p / "config.json")["pilot"]}
    for path in sorted((p / "reports").glob("*.json")):
        for r in load(path):
            if "error" in r:
                continue
            i = r["index"]
            if i in done and done[i] != r:
                raise ValueError("conflicting receipt")
            done[i] = r
    if set(done) != set(range(len(jobs))):
        raise ValueError("missing receipts")
    actual = collections.defaultdict(list)
    records = []
    for i, j in enumerate(jobs):
        r = done[i]
        if any(x[3] not in ("OS", "--") for x in r["rows"]):
            raise ValueError("blind gate")
        src = r.get("actual_input", j)
        if src["dataset"] != j["dataset"]:
            raise ValueError("wrong dataset")
        actual[src["dataset"]].append(src["url"])
        records.append(dict(index=i, source=src, receipt=r))
    if actual != manifests or len({r["uuid"] for r in done.values()}) != len(jobs):
        raise ValueError("manifest mismatch")
    return records


def explain(records):
    """Reproduce v1 bookkeeping only. New routing requires the stored HLT bits."""
    groups = collections.defaultdict(list)
    for x in records:
        pd = x["source"]["dataset"].split("/")[1]
        for n, row in enumerate(x["receipt"]["rows"]):
            groups[tuple(row[:3])].append(
                (pd.rstrip("01") != row[5], pd, x["index"], n, tuple(row[3:]))
            )
    counts = collections.Counter()
    winning = collections.Counter()
    for copies in groups.values():
        if len({c[-1] for c in copies}) != 1:
            raise ValueError("conflict")
        copies.sort()
        wrong, pd, i, _, (sign, ch, owner) = copies[0]
        winning[i] += 1
        counts["historical " + sign + " " + ch] += 1
        if wrong:
            counts["missing " + owner + " " + sign + " " + ch] += 1
        for rejected, source, *rest in copies[1:]:
            reason = (
                "wrong owner"
                if rejected and not wrong
                else "within owner"
                if not wrong
                else "fallback duplicate"
            )
            counts["excess " + reason + " " + source + " " + sign + " " + ch] += 1
    counts["mixed"] = sum(
        0 < winning[x["index"]] < len(x["receipt"]["rows"]) for x in records
    )
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("original", type=Path)
    p.add_argument("private", type=Path)
    a = p.parse_args()
    rows = recover(a.original)
    (a.private / "old.json").write_text(json.dumps(rows))
    report = explain(rows)
    (a.private / "history.json").write_text(json.dumps(report, indent=2))
    print(report)
