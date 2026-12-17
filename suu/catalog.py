"""Strict catalog validation and dataset selection."""

import re
import uuid
from urllib.parse import urlsplit
from .triggers import primary


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def validate(doc):
    check(
        doc["schema_version"] == 1 and doc["year"] == 2024 and doc["samples"],
        "catalog version or year",
    )
    url = urlsplit(doc["redirector"])
    check(
        url.scheme == "root"
        and url.hostname
        and not url.username
        and not url.query
        and not url.fragment
        and url.path in ("", "/"),
        "redirector",
    )
    names = set()
    ids = set()
    sources = set()
    for key, x in doc["samples"].items():
        kind = x["type"]
        check(
            key == x["name"]
            and re.fullmatch("[A-Za-z0-9_.-]+", key)
            and key not in (".", ".."),
            "name",
        )
        check(
            kind in ("background", "signal", "data") and x["stage"] == "ge2lep",
            "type/stage",
        )
        check(x["source"] and x["source"] not in sources, "duplicate dataset identity")
        sources.add(x["source"])
        if kind == "data":
            check(
                primary(x["source"]) == x["family"]
                and x["source"].split("/")[2] == x["processing"]
                and x["era"] == x["processing"][7],
                "DAS mismatch",
            )
        else:
            check(
                not x["source"].endswith("/NANOAOD") and "/Run2024" not in x["source"],
                "data labeled MC",
            )
        check(x["status"] in ("verified", "pending", "incomplete", "missing"), "status")
        if x["status"] == "verified":
            check(
                len(x["files"]) == x["expected"] > 0 and x["provenance"],
                "incomplete coverage",
            )
        for f in x["files"]:
            lfn = f["lfn"]
            check(
                re.fullmatch(r"/store/[a-zA-Z0-9_/+.=-]+\.root", lfn)
                and ".." not in lfn
                and "//" not in lfn,
                "unstable LFN",
            )
            check(
                "/nano_skims_leptons_ge2/" in lfn
                or (
                    kind == "data"
                    and "/recovered_ge2lep/" in lfn
                    and f.get("original_lfn")
                ),
                "not a two-lepton source",
            )
            check(
                lfn not in names and f["bytes"] > 0 and f["task"],
                "conflicting file or missing provenance",
            )
            names.add(lfn)
            if x["status"] == "verified":
                check(type(f["entries"]) is int and f["entries"] >= 0, "entries")
                uid = str(uuid.UUID(f["uuid"]))
                check(uid not in ids, "repeated ROOT UUID")
                ids.add(uid)
    return doc


def choose(doc, category=None, dataset=None, era=None, require_ready=True):
    validate(doc)
    out = [
        s
        for s in doc["samples"].values()
        if (not category or s["type"] == category)
        and (not dataset or dataset in (s["name"], s["source"], s["family"]))
        and (not era or s.get("era") == era)
    ]
    check(out, "empty selection")
    bad = [s["name"] for s in out if s["status"] != "verified"]
    if require_ready:
        check(not bad, "unavailable samples: " + ", ".join(bad))
    return sorted(out, key=lambda s: s["name"])
