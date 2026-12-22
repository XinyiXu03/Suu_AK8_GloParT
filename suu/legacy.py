"""Validate v1 pre-cleaning controls. No use of the cleaned manifest as input."""

import numpy as np
import awkward as ak
import uproot
from .core import inspect, source_id, require, FIELDS, IDS, digest, channel
from .selection import select_chunk
from .triggers import PATHS, bits, owner


def matches_receipt(row, old):
    """The immutable v1 receipt records Muon-first ownership, even after rerouting."""
    previous = owner(row["ch"], *bits(lambda k: row["triggers"][PATHS.index(k)]))
    return old == row["key"] + [
        "OS" if row["sign"] == 0 else "--",
        channel(row["ch"]),
        previous,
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


def migration_package(root):
    """Extract the exact v2.2.0 package, including its original release lock."""
    import hashlib
    import io
    import subprocess
    import zipfile
    from pathlib import Path

    revision = "f8ef63ca38b0de3f6f0d02b2ba8d375c578a5a5e"
    expected = "70df435851ba9e9b2a07909b09b6c274b21539c9c81798ba0dd6d1d835dbdfc2"
    raw = subprocess.check_output(
        ["git", "archive", "--format=zip", revision, "suu"],
        cwd=Path(__file__).resolve().parents[1],
    )
    h = hashlib.sha256()
    package = root / "suu"
    package.mkdir()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for path in sorted(archive.namelist()):
            name = Path(path)
            if name.parent != Path("suu") or name.suffix not in (".py", ".json", ".sh"):
                continue
            content = archive.read(path)
            h.update(name.name.encode() + b"\0" + content)
            (package / name.name).write_bytes(content)
    require(h.hexdigest() == expected, "historical release mismatch")


def combine(run, catalog, private):
    """Keep historical selectors, receipts and release checks in a separate process."""
    import subprocess
    import sys
    import tempfile
    from pathlib import Path
    from .core import save

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        migration_package(root)
        save(root / "catalog.json", catalog)
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys; sys.path.insert(0, '.'); from suu.__main__ import main; main()",
                "finish",
                "--run",
                str(run.resolve()),
                "--catalog",
                "catalog.json",
                "--combine",
                str(private.resolve()),
            ],
            cwd=root,
            check=True,
        )
