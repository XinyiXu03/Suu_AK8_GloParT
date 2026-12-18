"""Report historical control conflicts without approving or rewriting any copy."""

import sys
from collections import Counter, defaultdict
from pathlib import Path
from suu.core import IDS, channel, read, require, save
import math
from suu.selection import EVENT_SCHEMA
from lumis import unresolved


# Historical numerical diagnostic only. Never used to select a copy.
def agree(a, b):
    return all(
        a[k] == b[k] for k in ("ch", "sign", "owner", "triggers", "objects")
    ) and all(
        math.isclose(x, y, rel_tol=1.0e-5, abs_tol=1.0e-5)
        for x, y in zip(a.get("derived", []), b.get("derived", []), strict=True)
    )


def values(cache, index, entry):
    import ROOT

    f = ROOT.TFile.Open(str(cache / f"{index}.root"))
    try:
        t = f.Get("Analysis")
        require(t.GetEntry(entry) > 0, "control read failed")
        return {
            k: t.GetLeaf(k).GetValue()
            for k in EVENT_SCHEMA if k not in IDS + ["sourceEntry", "sourceFileId"]
        }
    finally:
        f.Close()


def audit(private, cache, catalog):
    index = {
        f["lfn"]: f["legacy_index"] for s in read(catalog)["samples"].values()
        for f in s["files"] if "legacy_index" in f
    }
    lfns = {i: path for path, i in index.items()}
    groups = defaultdict(list)
    records = read(private / "legacy_checked.json")["records"]
    require(records.keys() == index.keys(), "inventory changed")
    for path, rec in records.items():
        for j, r in enumerate(rec["original"]):
            require(r["sign"] in (-1, 0), "charge policy")
            groups[tuple(r["key"])].append(
                (not r["allowed"], rec["dataset"].split("/")[1], index[path], j, r)
            )
    hist, provisional, excluded, conflicts, fields, maximum = (Counter() for _ in range(6))
    residual = inconsistent = 0
    gaps = unresolved(private)
    missing = len(gaps)
    failed = 0
    for copies in groups.values():
        copies.sort(key=lambda item: (item[0], item[1], lfns[item[2]], item[3]))
        wrong, pd, idx, n, a = copies[0]
        failed += int(wrong and tuple(a["key"]) not in gaps)
        any_conflict = False
        for i, (other, family, src, entry, b) in enumerate(copies):
            label = channel(b["ch"]) + (" OS" if b["sign"] == 0 else " --")
            if other:
                excluded[family + " " + label] += 1
            elif i:
                residual += 1
            if not i:
                for target in ([hist] if wrong else [hist, provisional]):
                    target[label] += 1
                    for metric in ("low_lep", "low_jet"):
                        target[metric] += int(b[metric])
            elif not agree(a, b):
                any_conflict = True
                conflicts[pd + " / " + family] += 1
                x, y = values(cache, idx, n), values(cache, src, entry)
                for k in x:
                    if x[k] != y[k]:
                        fields[k] += 1
                        maximum[k] = max(maximum[k], abs(x[k] - y[k]))
        inconsistent += int(any_conflict)
    result = dict(historical=hist, provisional=provisional, excluded=excluded,
                  conflicts=conflicts, inconsistent_groups=inconsistent,
                  residual=residual, missing=missing, owner_failed=failed, differing_fields=fields,
                  max_absolute_difference=maximum)
    save(private / "control_diagnostics.json", result)
    print("Inconsistent groups", inconsistent, "missing owners", missing, "residual", residual)


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))

