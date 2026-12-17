"""Re-evaluate the selected controls and persist only private diagnostics."""

import sys
import os
from pathlib import Path
from suu.core import read, save, require, digest
from suu.legacy import reuse
from suu.overlap import group
from suu.catalog import choose
from suu.release import legacy_fingerprint as fingerprint


def audit(catalog, private, cache):
    old = read(private / "old.json")
    files = {
        f["legacy_index"]: (s["source"], f)
        for s in choose(catalog, "data", require_ready=False)
        for f in s["files"]
        if "legacy_index" in f
    }
    require(set(files) == set(range(len(old))), "coverage")
    tag = digest([fingerprint(), files, old])
    checkpoint = cache / "checks" / tag
    result = {}
    incomplete = []
    suspect = []
    for i, x in enumerate(old):
        ds, source = files[i]
        marker = checkpoint / (str(i) + ".json")
        if marker.exists():
            r = read(marker)
        elif x["receipt"]["rows"] and not (cache / (str(i) + ".root")).exists():
            incomplete.append(i)
            continue
        else:
            try:
                r = reuse(source, x, ds, cache)
            except ValueError as exc:
                suspect.append((i, str(exc)))
                continue
            if r["original"]:
                save(marker, r)
        result[source["lfn"]] = r
        if i % 1000 == 0:
            print(i, "checked or pending", flush=True)
    save(private / "legacy_pending.json", dict(suspect=suspect, missing=incomplete))
    print("suspect inputs", len(suspect))
    if incomplete or suspect:
        print("Awaiting", len(incomplete), "shards")
        return False
    keep, unique, gaps, counts = group(result)
    save(
        private / "legacy_checked.json",
        dict(tag=tag, code=fingerprint(), records=result),
    )
    save(private / "legacy_summary.json", counts)
    print(counts)
    return True


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(0 if audit(read(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])) else 2)
