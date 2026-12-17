"""Compare one staged two-lepton source to the pinned prior implementation."""

import argparse
import hashlib
import importlib.util
from pathlib import Path
from suu.core import process, require, save, read
import uproot

p = argparse.ArgumentParser()
for name in ["path", "reference", "out", "meta"]:
    p.add_argument(name, type=Path)
p.add_argument("--data", action="store_true")
p.add_argument("--sha256", required=True)
args = p.parse_args()
require(
    hashlib.sha256(args.reference.read_bytes()).hexdigest() == args.sha256,
    "reference hash",
)
spec = importlib.util.spec_from_file_location("ref", args.reference)
ref = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ref)
x = read(args.meta)
with uproot.open(args.path) as f:
    print("entries", f["Events"].num_entries, flush=True)
    require(args.path.stat().st_size == x.get("bytes", x.get("size")), "input size")
    if "root_uuid" in x:
        require(str(f.file.uuid) == x["root_uuid"], "UUID")
result = process(
    args.path,
    args.out,
    x["url"],
    args.data,
    x.get("dataset", "mc"),
    "controls" if args.data else "all",
    ref,
)
save(str(args.out) + ".json", result)
print(
    "all Analysis columns identical; admitted",
    len(result["rows"]),
    "other controls",
    len(result["diagnostics"]),
)
