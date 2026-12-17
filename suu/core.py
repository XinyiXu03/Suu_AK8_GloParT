"""Validated full-event IO. Diagnostics contain admitted or pre-ownership controls only."""

from collections import Counter, defaultdict
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
import numpy as np
import uproot
from . import selection as sel
from .certification import mask
from .triggers import bits, owner, primary, FLAGS, PATHS

IDS = ["run", "luminosityBlock", "event"]
FIELDS = {
    "HLT": PATHS,
    "Flag": FLAGS,
    "PuppiMET": ["pt", "phi"],
    "Muon": "pt eta phi mass charge highPtId tunepRelPt".split(),
    "Electron": "pt eta phi mass charge mvaNoIso_WP90".split(),
    "FatJet": "pt eta phi mass neHEF neEmEF nConstituents chHEF chMultiplicity globalParT3_TopbWev globalParT3_TopbWmv globalParT3_TopbWq globalParT3_TopbWqq globalParT3_TopbWtauhv globalParT3_QCD".split(),
    "PFCand": ["pdgId", "eta", "phi"],
    "FatJetPFCand": ["jetIdx", "pfCandIdx"],
}
REQUIRED = set(IDS + [f"{g}_{v}" for g, vs in FIELDS.items() for v in vs])


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(value, f, allow_nan=False, sort_keys=True)
    os.replace(f.name, path)


def read(path):
    return json.loads(Path(path).read_text())


def source_id(url):
    return int(hashlib.sha256(url.encode()).hexdigest()[:16], 16)


def channel(i):
    require(i in (0, 1, 2), "bad channel")
    return ("ee", "emu", "mumu")[i]


def describe(a, b, data, dataset):
    n = len(a["event"])
    require(all(np.array_equal(a[k], b[k]) for k in IDS), "identity mismatch")
    require(all(b["Flag_" + k].all() for k in FLAGS), "filter mismatch")
    if data:
        primary(dataset)
        require(mask()(b["run"], b["luminosityBlock"]).all(), "certification mismatch")
        require((a["genWeight"] == 1).all(), "unit weight mismatch")
    else:
        require(np.array_equal(a["genWeight"], b["genWeight"]), "MC weight mismatch")
    rows = []
    for i in range(n):
        q, h = (int(a[f"lep{j}_charge"][i]) for j in range(2))
        require(abs(q) == abs(h) == 1, "charge mismatch")
        sign = 0 if q != h else q
        require(
            (not data or sign in (0, -1)) and sign == a["chargeCategory"][i],
            "charge policy",
        )
        ch = int(a["channel"][i])
        channel(ch)
        require(
            all(0.995 < a[f"AK8_{j}_GloParT"][i] <= 1 for j in range(2)), "tag mismatch"
        )
        require(
            a["deltaPhi_AK8"][i] > 2
            and a["MET_pt"][i] > 50
            and a["mll"][i] > 20
            and not (ch == 0 and 76 < a["mll"][i] < 106),
            "kinematic mismatch",
        )
        triggers = tuple(bool(b["HLT_" + k][i]) for k in PATHS)
        family = owner(ch, *bits(lambda k: triggers[PATHS.index(k)]))
        obj = {
            k: v[i].item()
            for k, v in a.items()
            if k not in IDS + ["sourceEntry", "sourceFileId"]
        }
        rows.append(
            dict(
                key=[int(a[k][i]) for k in IDS],
                sign=sign,
                ch=ch,
                owner=family,
                allowed=not data or primary(dataset).rstrip("01") == family,
                triggers=list(triggers),
                objects=digest(
                    {
                        k: v
                        for k, v in obj.items()
                        if k not in ("mll", "deltaPhi_AK8", "AK8_pair_mass")
                    }
                ),
                derived=[obj[k] for k in ("mll", "deltaPhi_AK8", "AK8_pair_mass")],
                entry=int(a["sourceEntry"][i]),
                source=int(a["sourceFileId"][i]),
                low_lep=max(a["lep0_pt"][i], a["lep1_pt"][i]).item() <= 100,
                low_jet=max(a["AK8_0_pt"][i], a["AK8_1_pt"][i]).item() <= 450,
            )
        )
    return rows


def inspect(path, data, dataset, schema=None, expected=None):
    with uproot.open(str(path), timeout=120) as f:
        t = f["Events"]
        require(schema is None or schema == t.typenames(), "Events schema changed")
        require(
            not data or "genWeight" not in t.keys(), "unexpected data generator branch"
        )
        a = f["Analysis"].arrays(library="np")
        require(
            set(a) == set(sel.EVENT_SCHEMA)
            and all(a[k].dtype == v for k, v in sel.EVENT_SCHEMA.items()),
            "Analysis schema",
        )
        require(t.num_entries == len(a["run"]), "tree length mismatch")
        fields = (
            IDS
            + ["HLT_" + k for k in PATHS]
            + ["Flag_" + k for k in FLAGS]
            + ([] if data else ["genWeight"])
        )
        b = t.arrays(fields, library="np")
        rows = describe(a, b, data, dataset)
        if expected is not None:
            require(rows == expected, "readback mismatch")
        return rows, t.typenames(), a


def select(path, identity, data, dataset, mode, chunk=10000, reference=None):
    require(chunk > 0, "invalid chunk")
    cert = mask() if data else None
    parts = []
    flow = defaultdict(Counter)
    with uproot.open(str(path), array_cache=None) as f:
        t = f["Events"]
        required = REQUIRED | (set() if data else {"genWeight"})
        require(
            required <= set(t.keys()),
            "missing branches: " + str(sorted(required - set(t.keys()))),
        )
        require(("genWeight" in t.keys()) != data, "sample type mismatch")
        for start in range(0, t.num_entries, chunk):
            stop = min(start + chunk, t.num_entries)
            e = sel.NanoEventsFactory.from_root(
                f,
                treepath="Events",
                mode="virtual",
                schemaclass=sel.NanoAODSchema,
                entry_start=start,
                entry_stop=stop,
            ).events()
            e["source_entry"] = np.arange(start, stop, dtype=np.int64)
            if data:
                e["genWeight"] = np.ones(len(e))
                e = e[cert(np.asarray(e.run), np.asarray(e.luminosityBlock))]
            if not len(e):
                continue
            counts, a = sel.select_chunk(e, identity, data=data, mode=mode)
            if reference:
                other = (
                    reference.select_chunk(e, identity, start)
                    if data
                    else reference.select_chunk(e, identity, start, charge_mode=mode)
                )[-1]
                require(
                    set(a) == set(other)
                    and all(np.array_equal(v, other[k]) for k, v in a.items()),
                    "reference mismatch",
                )
            for step, values in counts.items():
                flow[step].update(values)
            if len(a["event"]):
                parts.append(a)
        a = (
            {k: np.concatenate([part[k] for part in parts]) for k in sel.EVENT_SCHEMA}
            if parts
            else sel.empty_branches()
        )
        require(
            (a["sourceFileId"] == source_id(identity)).all(), "file identity mismatch"
        )
        fields = (
            IDS
            + ["HLT_" + k for k in PATHS]
            + ["Flag_" + k for k in FLAGS]
            + ([] if data else ["genWeight"])
        )
        b = {k: v[a["sourceEntry"]] for k, v in t.arrays(fields, library="np").items()}
        return a, describe(a, b, data, dataset), dict(flow), t.typenames()


def rewrite(source, out, entries, analysis=None):
    import ROOT

    src = ROOT.TFile.Open(str(source), "READ")
    dest = ROOT.TFile.Open(str(out), "CREATE")
    require(bool(dest) and not dest.IsZombie(), "output exists or invalid")
    try:
        for name in ["Events"] if analysis is not None else ["Events", "Analysis"]:
            tree = src.Get(name)
            dest.cd()
            clone = tree.CloneTree(0)
            for n in entries:
                require(tree.GetEntry(int(n)) > 0 and clone.Fill() > 0, "copy failure")
            require(clone.Write() > 0, "tree write failure")
    finally:
        dest.Close()
        src.Close()
    if analysis is not None:
        with uproot.update(str(out)) as f:
            tree = f.mktree("Analysis", sel.EVENT_SCHEMA)
            if len(entries):
                tree.extend(analysis)


def copy(src, dst):
    subprocess.run(
        ["xrdcp", "--nopbar", "--posc", "--cksum", "adler32", str(src), str(dst)],
        check=True,
        timeout=1800,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def process(path, out, identity, data, dataset, mode, reference=None):
    a, all_rows, flow, schema = select(
        path, identity, data, dataset, mode, reference=reference
    )
    keep = np.array([r["allowed"] for r in all_rows], dtype=bool)
    accepted = {k: v[keep] for k, v in a.items()}
    rows = [r for r in all_rows if r["allowed"]]
    rewrite(path, out, accepted["sourceEntry"], accepted)
    inspect(out, data, dataset, schema, rows)
    return dict(
        rows=rows,
        diagnostics=[r for r in all_rows if not r["allowed"]],
        pre_ownership_pre_dedup=flow,
        schema_hash=digest(schema),
    )
