"""Batch cross-check of private v1 shards. Only read selected control columns."""

import sys
import hashlib
from pathlib import Path
import ROOT
import numpy as np
import awkward as ak
from suu.core import (
    read,
    save,
    digest,
    require,
    describe,
    source_id,
    channel,
    IDS,
    FIELDS,
)
from suu.selection import select_chunk, EVENT_SCHEMA
from suu.release import legacy_fingerprint
from suu.catalog import choose
from suu.overlap import group

TYPES = {
    "Float_t": "f4",
    "Int_t": "i4",
    "Short_t": "i2",
    "UChar_t": "u1",
    "UInt_t": "u4",
    "Bool_t": "?",
    "Long64_t": "i8",
    "ULong64_t": "u8",
    "Double_t": "f8",
    "Char_t": "i1",
    "UShort_t": "u2",
}


def extract(path, r):
    f = ROOT.TFile.Open(str(path), "READ")
    t = f.Get("Events")
    a = f.Get("Analysis")
    require(
        not t.GetBranch("genWeight")
        and a.GetEntries() == t.GetEntries() == len(r["rows"]),
        "alignment",
    )
    require(a.GetListOfBranches().GetEntries() == len(EVENT_SCHEMA), "analysis schema")
    leaves = {}
    for name in IDS + [g + "_" + k for g, fields in FIELDS.items() for k in fields]:
        leaf = t.GetLeaf(name)
        require(bool(leaf), "missing branch")
        leaves[name] = leaf
    result = []
    for i in range(t.GetEntries()):
        require(t.GetEntry(i) > 0 and a.GetEntry(i) > 0, "read failure")
        row = {}
        for name, leaf in leaves.items():
            typ = TYPES[leaf.GetTypeName()]
            if leaf.GetLeafCount():
                value = np.fromiter(
                    (leaf.GetValue(j) for j in range(leaf.GetLen())),
                    dtype=typ,
                    count=leaf.GetLen(),
                )
            else:
                value = np.dtype(typ).type(getattr(t, name))
            row[name] = value
        rec = {}
        for name, typ in EVENT_SCHEMA.items():
            leaf = a.GetLeaf(name)
            require(np.dtype(TYPES[leaf.GetTypeName()]) == typ, "analysis type")
            value = leaf.GetValueLong64() if typ == np.int8 else getattr(a, name)
            if isinstance(value, str):
                value = ord(value)
            if typ == np.int8 and value > 127:
                value -= 256
            rec[name] = typ(value)
        result.append((row, rec))
    f.Close()
    return result


def batch(pairs):
    data = [e for _, entries in pairs for e in entries]
    a = {k: np.array([v[k] for _, v in data]) for k in EVENT_SCHEMA}
    fields = {}
    for group_name, names in FIELDS.items():
        values = {}
        for k in names:
            raw = [v[group_name + "_" + k] for v, _ in data]
            if isinstance(raw[0], np.ndarray):
                values[k] = ak.unflatten(
                    np.concatenate(raw), np.array(list(map(len, raw)))
                )
            else:
                values[k] = np.array(raw)
        fields[group_name] = ak.zip(values)
    fields.update({k: np.array([v[k] for v, _ in data]) for k in IDS})
    fields.update(source_entry=a["sourceEntry"], genWeight=np.ones(len(data)))
    e = ak.zip(fields, depth_limit=1)
    _, new = select_chunk(e, "validation", data=True, mode="controls")
    for k in a:
        if k == "sourceFileId":
            continue
        if k in ("mll", "deltaPhi_AK8", "AK8_pair_mass"):
            require(
                np.allclose(new[k], a[k], rtol=1e-5, atol=1.0e-5),
                "derived mismatch " + k,
            )
        else:
            require(np.array_equal(new[k], a[k]), "historical mismatch " + k)
    out = {}
    for x, entries in pairs:
        ds = x["source"]["dataset"]
        part = {k: np.array([r[k] for _, r in entries]) for k in EVENT_SCHEMA}
        b = {
            k: np.array([r[k] for r, _ in entries])
            for k in entries[0][0]
            if k in IDS or k.startswith(("HLT_", "Flag_"))
        }
        rows = describe(part, b, True, ds)
        for row, old in zip(rows, x["receipt"]["rows"]):
            require(
                row["key"] == old[:3]
                and [
                    "OS" if row["sign"] == 0 else "--",
                    channel(row["ch"]),
                    row["owner"],
                ]
                == old[3:],
                "receipt mismatch",
            )
            require(
                row["source"] == source_id(x["source"]["url"])
                and 0 <= row["entry"] < x["receipt"]["events"],
                "source provenance",
            )
        out[str(x["index"])] = rows
    return out


if __name__ == "__main__":
    private, cache = map(Path, sys.argv[1:3])
    old = read(private / "old.json")
    checked = cache / "validated"
    tag = digest([legacy_fingerprint(), old, Path(__file__).read_text()])
    available = [x for x in old if x["receipt"]["rows"]]
    for start in range(0, len(available), 50):
        marker = checked / tag / (str(start) + ".json")
        if marker.exists():
            continue
        pairs = []
        for x in available[start : start + 50]:
            path = cache / (str(x["index"]) + ".root")
            if not path.exists():
                break
            require(path.stat().st_size == x["receipt"]["bytes"], "wrong size")
            pairs.append((x, extract(path, x["receipt"])))
        if len(pairs) != len(available[start : start + 50]):
            continue
        save(marker, batch(pairs))
        print(start + len(pairs), flush=True)
    results = {}
    for marker in sorted((checked / tag).glob("*.json")):
        results.update(read(marker))
    print("validated shards", len(results))
    if len(results) != len(available):
        sys.exit(2)
    catalog = read(sys.argv[3])
    files = {
        f["legacy_index"]: (s["source"], f)
        for s in choose(catalog, "data", require_ready=False)
        for f in s["files"]
        if "legacy_index" in f
    }
    require(set(files) == set(range(len(old))), "legacy coverage")
    records = {}
    for i, x in enumerate(old):
        ds, src = files[i]
        r = x["receipt"]
        require(
            src["uuid"] == r["uuid"]
            and src["entries"] == r["events"]
            and src["bytes"] == x["source"]["size"]
            and ds == x["source"]["dataset"]
            and x["source"]["url"].endswith("/" + src["lfn"]),
            "legacy provenance",
        )
        rows = results.get(str(i), [])
        require(len(rows) == len(r["rows"]), "missing controls")
        records[src["lfn"]] = dict(
            dataset=ds,
            original=rows,
            rows=[q for q in rows if q["allowed"]],
            diagnostics=[q for q in rows if not q["allowed"]],
            url=r.get("url"),
            content_sha256=hashlib.sha256(
                (cache / (str(i) + ".root")).read_bytes()
            ).hexdigest()
            if rows
            else None,
            pre_ownership_pre_dedup=r["cutflow"],
        )
    save(
        private / "legacy_checked.json",
        dict(
            tag=digest([legacy_fingerprint(), files, old]),
            code=legacy_fingerprint(),
            records=records,
        ),
    )
    stats = group(records)[3]
    save(private / "legacy_summary.json", stats)
    print(stats)
