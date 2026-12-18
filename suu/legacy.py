"""Validate v1 pre-cleaning controls. No use of the cleaned manifest as input."""

import numpy as np
import awkward as ak
import uproot
from .core import inspect, source_id, require, FIELDS, IDS, digest, channel
from .selection import select_chunk
from .triggers import PATHS, bits


def matches_receipt(row, old):
    """The immutable v1 receipt records Muon-first ownership, even after rerouting."""
    mu, _, _ = bits(lambda k: row["triggers"][PATHS.index(k)])
    previous = "Muon" if row["ch"] == 1 and mu else row["owner"]
    return old == row["key"] + [
        "OS" if row["sign"] == 0 else "--", channel(row["ch"]), previous
    ]


def reselect(path, identity, dataset, record):
    rows, schema, a = inspect(path, True, dataset)
    require(len(rows) == len(record["rows"]), "receipt length mismatch")
    for row, old in zip(rows, record["rows"]):
        require(
            matches_receipt(row, old),
            "historical receipt mismatch",
        )
        require(
            row["source"] == source_id(identity)
            and 0 <= row["entry"] < record["events"],
            "legacy source mismatch",
        )
    with uproot.open(str(path)) as f:
        t = f["Events"]
        arrays = t.arrays(
            IDS + [k + "_" + v for k, vs in FIELDS.items() for v in vs], how=dict
        )
        fields = {
            k: ak.zip({v: arrays[k + "_" + v] for v in vs}) for k, vs in FIELDS.items()
        }
        fields.update({k: arrays[k] for k in IDS})
        fields.update(genWeight=np.ones(len(rows)), source_entry=a["sourceEntry"])
        e = ak.zip(fields, depth_limit=1)
        _, selected = select_chunk(e, identity, data=True, mode="controls")
        # SIMD kernels for trigonometric functions can vary with chunk length.
        # Keep all source quantities, tags and candidate membership exact.
        for k in a:
            if k in ("mll", "deltaPhi_AK8", "AK8_pair_mass"):
                require(
                    np.allclose(a[k], selected[k], rtol=1e-5, atol=1e-5),
                    "derived quantity mismatch: " + k,
                )
            else:
                require(np.array_equal(a[k], selected[k]), "candidate mismatch: " + k)
    return rows, digest(schema)


def reuse(source, report, dataset, cache):
    r = report["receipt"]
    require(
        source["legacy_index"] == report["index"]
        and source["uuid"] == r["uuid"]
        and source["entries"] == r["events"]
        and source["bytes"] == report["source"]["size"]
        and report["source"]["url"].endswith("/" + source["lfn"])
        and report["source"]["dataset"] == dataset,
        "unverified legacy source",
    )
    rows = []
    schema_hash = None
    if r["rows"]:
        path = cache / (str(report["index"]) + ".root")
        require(path.stat().st_size == r["bytes"], "shard size")
        rows, schema_hash = reselect(path, report["source"]["url"], dataset, r)
    return dict(
        dataset=dataset,
        rows=[x for x in rows if x["allowed"]],
        diagnostics=[x for x in rows if not x["allowed"]],
        original=rows,
        url=r.get("url"),
        schema_hash=schema_hash,
        pre_ownership_pre_dedup=r["cutflow"],
    )
