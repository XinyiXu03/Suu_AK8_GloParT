"""Check size and namespace membership of the exact requested remote inputs."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import collections
import json
import sys
from XRootD import client
from XRootD.client.flags import DirListFlags


def check(paths, host):
    fs = client.FileSystem(host)
    grouped = collections.defaultdict(dict)
    for lfn, size in paths:
        folder, name = lfn.rsplit("/", 1)
        grouped[folder][name] = size

    def batch(folder):
        st, result = fs.dirlist(folder, DirListFlags.STAT, timeout=120)
        if not st.ok:
            return list(folder + "/" + name for name in grouped[folder])
        actual = {x.name: x.statinfo.size for x in result}
        return [
            folder + "/" + name
            for name, size in grouped[folder].items()
            if actual.get(name) != size
        ]

    with ThreadPoolExecutor(3) as pool:
        return sorted(u for group in pool.map(batch, sorted(grouped)) for u in group)


if __name__ == "__main__":
    base, private = map(Path, sys.argv[1:3])
    files = []
    for name in (
        "inputs.recovered.json",
        "dy_ttbar_extension_20261210/inputs.production.json",
    ):
        for sample in json.loads((base / name).read_text())["samples"].values():
            files.extend(
                ("/store/" + f["url"].split("/store/")[1], f["bytes"])
                for f in sample["files"]
            )
    files.extend(
        ("/store/" + x["source"]["url"].split("/store/")[1], x["source"]["size"])
        for x in json.loads((private / "old.json").read_text())
    )
    print(
        "files",
        len(files),
        "directories",
        len({u.rsplit("/", 1)[0] for u, _ in files}),
        flush=True,
    )
    bad = check(files, "root://redir.t2.ucsd.edu:1095")
    print("missing or mismatched", len(bad))
    (private / "storage.json").write_text(
        json.dumps(dict(bad=bad, verified=sorted(files)))
    )
