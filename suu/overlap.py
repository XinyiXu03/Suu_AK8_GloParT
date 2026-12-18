"""Control-only global reconciliation. Never invoked for simulation."""

from collections import Counter, defaultdict
from .core import require, channel, digest, read
from .triggers import primary, owner, bits, PATHS


def same_classification(a, b):
    return all(a[k] == b[k] for k in ("ch", "sign", "owner", "triggers"))


def owner_token(key, family):
    """Private link to a verified failed owner, never a replacement for the key."""
    return digest([list(key), family])


def reviewed_failures(private, tag):
    path = private / "owner_failures.json"
    if not path.exists():
        return set()
    review = read(path)
    require(review["legacy_tag"] == tag, "stale owner evidence")
    return set(review["verified_selection_failures"])


def group(records, failed_owners=()):
    """Prefer the routed family, then PD name, stable input LFN and row order."""
    copies = defaultdict(list)
    keep = {k: [] for k in records}
    counts = Counter()
    for filekey, report in sorted(records.items()):
        pd = primary(report["dataset"])
        for label in ("rows", "diagnostics"):
            for i, r in enumerate(report[label]):
                require(r["sign"] in (0, -1), "blind gate")
                require(len(r["triggers"]) == len(PATHS), "missing trigger")
                expected = owner(
                    r["ch"], *bits(lambda k: r["triggers"][PATHS.index(k)])
                )
                allowed = expected == pd.rstrip("01")
                require(
                    expected == r["owner"]
                    and allowed == r["allowed"]
                    and allowed == (label == "rows"),
                    "ownership mismatch",
                )
                copies[tuple(r["key"])].append((not allowed, pd, filekey, i, r))
    unique = {}
    missing = []
    for key, values in copies.items():
        values.sort(key=lambda x: x[:4])
        first = values[0][-1]
        category = ("OS" if first["sign"] == 0 else "--") + " " + channel(first["ch"])
        for j, (wrong, pd, filekey, i, r) in enumerate(values):
            require(same_classification(first, r), "inconsistent classification")
            if wrong:
                counts["not_owned " + pd + " " + category] += 1
            elif j:
                counts["duplicate " + pd + " " + category] += 1
            else:
                keep[filekey].append(i)
                unique[key] = r
                counts["unique " + category] += 1
                for metric in ("low_lep", "low_jet"):
                    if r[metric]:
                        counts[metric + " " + category] += 1
        if values[0][0]:
            family = first["owner"]
            if owner_token(key, family) in failed_owners:
                counts["owner_failed " + family + " " + category] += 1
            else:
                counts["missing " + family + " " + category] += 1
                missing.append(key)
    return (
        {k: sorted(v) for k, v in keep.items()},
        unique,
        missing,
        dict(sorted(counts.items())),
    )


def compare(old, new):
    counts = Counter()
    for label, keys, lookup in [
        ("gain", new.keys() - old.keys(), new),
        ("loss", old.keys() - new.keys(), old),
    ]:
        for k in keys:
            r = lookup[k]
            counts[
                label
                + " "
                + ("OS" if r["sign"] == 0 else "--")
                + " "
                + channel(r["ch"])
            ] += 1
    for k in old.keys() & new.keys():
        require(
            same_classification(old[k], new[k]),
            "historical control changed",
        )
    return dict(counts)
