import itertools
import copy
import awkward as ak
import numpy as np
import pytest
import uproot
from suu.triggers import (
    PATHS,
    MU,
    CROSS,
    EE,
    FLAGS,
    primary,
    bits,
    channel_mask,
    accepts,
)
from suu.selection import select_chunk
from suu.overlap import group, compare, owner_token
from suu.jobs import plan, initialize, local_run, receipts, pending
from suu.core import inspect, process, read, save
from suu.finalize import finish
from suu.catalog import validate, choose


def ds(pd):
    return "/" + pd + "/Run2024C-MINIv6NANOv15-v1/NANOAOD"


def example(q=1, r=-1, score=1.0, trigger=EE):
    e = dict(
        run=378985,
        luminosityBlock=57,
        event=10,
        genWeight=-2.0,
        source_entry=0,
        Flag=dict.fromkeys(FLAGS, True),
        HLT={k: k == trigger for k in PATHS},
        PuppiMET=dict(pt=80.0, phi=0.2),
        Muon=[
            dict(
                pt=10.0,
                eta=0.0,
                phi=1.0,
                mass=0.1,
                highPtId=2,
                charge=1,
                tunepRelPt=1.0,
            )
        ],
        Electron=[],
        FatJet=[],
        PFCand=[],
        FatJetPFCand=[],
    )
    for i, ch in enumerate((q, r)):
        p = i * 3.0
        e["Electron"].append(
            dict(pt=150.0, eta=0.0, phi=p, mass=0.0005, charge=ch, mvaNoIso_WP90=True)
        )
        e["PFCand"].append(dict(eta=0.0, phi=p, pdgId=-11 * ch))
        e["FatJetPFCand"].append(dict(jetIdx=i, pfCandIdx=i))
        e["FatJet"].append(
            dict(
                pt=500.0,
                eta=0.0,
                phi=p,
                mass=150.0,
                neHEF=0.1,
                neEmEF=0.1,
                nConstituents=10,
                chHEF=0.2,
                chMultiplicity=3,
                globalParT3_TopbWev=score,
                globalParT3_TopbWmv=0.0,
                globalParT3_QCD=abs(1 - score),
                globalParT3_TopbWq=0.0,
                globalParT3_TopbWqq=0.0,
                globalParT3_TopbWtauhv=0.0,
            )
        )
    return e


def fixture(path, rows, data):
    # Explicit counter branches are created by uproot for each jagged collection.
    arrays = {
        k: np.array([x[k] for x in rows], dtype=t)
        for k, t in [("event", "u8"), ("run", "u4"), ("luminosityBlock", "u4")]
    }
    for k in ["Electron", "Muon", "FatJet", "PFCand", "FatJetPFCand"]:
        arrays[k] = ak.Array([x[k] for x in rows])
    for g in ["Flag", "HLT", "PuppiMET"]:
        for k in rows[0][g]:
            arrays[g + "_" + k] = np.array([x[g][k] for x in rows])
    if not data:
        arrays["genWeight"] = np.array([x["genWeight"] for x in rows])
    arrays["extra"] = np.arange(len(rows), dtype=np.int32)
    with uproot.recreate(path) as f:
        f.mktree("Events", arrays)
    with uproot.open(path) as f:
        return dict(
            uuid=str(f.file.uuid),
            entries=len(rows),
            bytes=path.stat().st_size,
            lfn="/store/test/nano_skims_leptons_ge2/" + path.name,
            task="synthetic",
        )


def catalog(file, data):
    s = dict(
        name="sample",
        stage="ge2lep",
        source=ds("EGamma0") if data else "/DY/test/NANOAODSIM",
        family="EGamma0" if data else "DY",
        processing="Run2024C-MINIv6NANOv15-v1" if data else "test",
        type="data" if data else "background",
        era="C",
        provenance={"test": True},
        files=[file],
        expected=1,
        status="verified",
    )
    return dict(
        schema_version=1,
        year=2024,
        redirector="root://example.org",
        samples={"sample": s},
        skim="synthetic",
    )


@pytest.mark.parametrize("fired", list(itertools.product((False, True), repeat=5)))
def test_triggers(fired):
    m, e, x = bits(dict(zip(PATHS, fired)).__getitem__)
    assert (m, e, x) == (any(fired[:3]), fired[3], fired[4])
    for c, ok in enumerate((e, m or x, m)):
        assert channel_mask(c, m, e, x) == ok
        winners = {
            pd for pd in ("EGamma0", "EGamma1", "Muon0", "Muon1", "MuonEG")
            if accepts(ds(pd), c, m, e, x)
        }
        expected = set()
        if c == 0 and e:
            expected = {"EGamma0", "EGamma1"}
        elif c == 1 and x and not m:
            expected = {"MuonEG"}
        elif (c == 2 and m) or (c == 1 and m):
            expected = {"Muon0", "Muon1"}
        assert winners == expected
        assert bool(winners) == ok


@pytest.mark.parametrize("bad", ["MuonEG0", "Muon", "EGamma", "MuonEG1", "Muon1Extra"])
def test_pd(bad):
    with pytest.raises(ValueError):
        primary(ds(bad))


def test_selection():
    events = [example(), example(-1, -1), example(1, 1), example(trigger=CROSS)]
    for score in [0.995, 0.994, 1.01, np.nan, np.inf, -1.0]:
        events.append(example(score=score))
    for k in ["TopbWq", "TopbWqq", "TopbWtauhv"]:
        e = example()
        e["FatJet"][1]["globalParT3_" + k] = 0.01
        events.append(e)
    for field, cut in [("Electron", 55), ("FatJet", 300)]:
        e = example()
        e[field][1]["pt"] = cut
        events.append(e)
    for field, cut in [("Electron", 100), ("FatJet", 450)]:
        e = example()
        for obj in e[field]:
            obj["pt"] = cut
        events.append(e)
    for k in FLAGS:
        e = example()
        e["Flag"][k] = False
        events.append(e)
    for i, e in enumerate(events):
        e["source_entry"] = i
    counts, a = select_chunk(ak.Array(events), "fixture", data=True, mode="controls")
    assert list(a["sourceEntry"]) == [0, 1] and list(a["chargeCategory"]) == [0, -1]
    assert all(set(v) == {"OS", "--"} for v in counts.values())
    with pytest.raises(ValueError):
        select_chunk(ak.Array(events), "fixture", data=True)
    for mode, n in [("++", 1), ("OS", 1), ("--", 1), ("all", 3)]:
        c, a = select_chunk(ak.Array(events), "fixture", data=False, mode=mode)
        assert c["Final selected mode"] == dict(n=n, sumw=-2 * n, sumw2=4 * n)


def test_competition_no_rerank():
    e = example(1, 1)
    for g in ["Electron", "FatJet", "PFCand", "FatJetPFCand"]:
        e[g].append(copy.deepcopy(e[g][1]))
    for g in ["Electron", "FatJet", "PFCand"]:
        e[g][2]["phi"] = -2.6
    e["FatJet"][2]["globalParT3_QCD"] = 0.002
    e["Electron"][2]["charge"] = -1
    e["FatJetPFCand"][2].update(jetIdx=2, pfCandIdx=2)
    _, a = select_chunk(ak.Array([e]), "fixture", data=True, mode="controls")
    assert not len(a["event"])
    e["Electron"][0]["charge"] = -1
    e["FatJet"][0]["pt"] = e["FatJet"][1]["pt"] = 420.0
    e["Electron"][0]["pt"] = e["Electron"][1]["pt"] = 90.0
    _, a = select_chunk(ak.Array([e]), "fixture", data=True, mode="controls")
    assert len(a["event"]) == 1 and a["AK8_1_pt"][0] == 420 and a["lep1_pt"][0] == 90


def test_pf_tunep():
    rows = []
    for raw in [53.0, 200.0, 201.0]:
        e = example(trigger=MU[0])
        e["Muon"][0].update(pt=raw, phi=0.0, tunepRelPt=0.2)
        e["Electron"][0]["pt"] = 20.0
        e["PFCand"][0]["pdgId"] = 13
        rows.append(e)
    _, a = select_chunk(ak.Array(rows), "fixture", data=True, mode="controls")
    assert list(a["lep0_pt"]) == [200.0]
    for change in [dict(pdgId=11), dict(eta=0.021)]:
        e = copy.deepcopy(rows[1])
        e["PFCand"][0].update(change)
        _, a = select_chunk(ak.Array([e]), "fixture", data=True, mode="controls")
        assert not len(a["event"])


def test_overlap():
    row = dict(
        key=[1, 2, 3],
        sign=0,
        ch=1,
        owner="Muon",
        allowed=True,
        triggers=[True, False, False, False, True],
        objects="same",
        low_jet=False,
        low_lep=False,
    )
    records = {
        "b": dict(dataset=ds("Muon1"), rows=[row, row], diagnostics=[]),
        "a": dict(
            dataset=ds("MuonEG"), rows=[], diagnostics=[dict(row, allowed=False)]
        ),
    }
    keep, unique, gaps, counts = group(records)
    assert keep == {"a": [], "b": [0]} and len(unique) == 1 and not gaps
    assert len(group({"a": records["a"]})[2]) == 1
    changed = dict(row, objects="different", derived=[200, 3, 2000])
    records["b"]["rows"][1] = changed
    records["a"]["diagnostics"][0].update(objects="third", derived=[100, 2.8, 1600])
    assert group(records)[0] == keep
    assert compare({(1, 2, 3): changed}, unique) == {}
    for change in [
        dict(sign=-1),
        dict(ch=2),
        dict(triggers=[True, True, False, False, True]),
    ]:
        bad = copy.deepcopy(records)
        bad["b"]["rows"][1] = dict(row, **change)
        with pytest.raises(ValueError):
            group(bad)


@pytest.mark.parametrize("data", [True, False])
def test_end_to_end(tmp_path, data):
    path = tmp_path / "in.root"
    rows = [example(), example(), example(-1, -1)]
    rows[2]["event"] = 20
    j = catalog(fixture(path, rows, data), data)
    cfg = dict(
        type="data" if data else "background",
        mode="controls" if data else "all",
        output=str(tmp_path / "out"),
    )
    p = plan(j, cfg, cfg["type"])
    run = initialize(tmp_path, p)
    assert not pending(p, {}, [p["tasks"][0]["id"]])
    save(run / "reports" / "failed.json", dict(status="failed"))
    assert local_run(run, {j["samples"]["sample"]["files"][0]["lfn"]: path}) == 1
    assert local_run(run) == 0
    r = next(iter(receipts(run, p).values()))
    assert len(r["rows"]) == 3
    finish(run)
    dest = run / ("subset_control_files.json" if data else "selected_mc_files.json")
    first = read(dest)
    finish(run)
    assert first == read(dest)
    url = next(iter(first.values()))[0]
    actual, schema, a = inspect(url, data, r["dataset"])
    assert len(actual) == (2 if data else 3) and len(a) == 37
    assert ("genWeight" in schema) != data and "extra" in schema
    with pytest.raises(ValueError):
        inspect(url, data, r["dataset"], expected=[])
    bad = copy.deepcopy(j)
    bad["samples"]["sample"]["files"] *= 2
    bad["samples"]["sample"]["expected"] = 2
    with pytest.raises(ValueError):
        validate(bad)
    j["samples"]["sample"]["status"] = "pending"
    with pytest.raises(ValueError):
        choose(j)


def test_empty(tmp_path):
    src = tmp_path / "empty.root"
    fixture(src, [example(1, 1)], True)
    r = process(src, tmp_path / "out.root", "fixture", True, ds("EGamma0"), "controls")
    assert r["rows"] == r["diagnostics"] == []


def test_owner_failure_and_unresolved_gap():
    row = dict(key=[1, 2, 3], sign=0, ch=1, owner="MuonEG", allowed=False,
               triggers=[False, False, False, False, True])
    records = {"f": dict(dataset=ds("Muon1"), rows=[], diagnostics=[row])}
    key = tuple(row["key"])
    assert group(records, {owner_token(key, "Muon")})[2] == [key]
    keep, unique, gaps, counts = group(records, {owner_token(key, "MuonEG")})
    assert keep == {"f": []} and not unique and not gaps
    assert counts["owner_failed MuonEG OS emu"] == 1
    assert group(records)[3]["missing MuonEG OS emu"] == 1


def test_full_key_and_order():
    row = dict(key=[1, 2, 3], sign=-1, ch=0, owner="EGamma", allowed=True,
               triggers=[False, False, False, True, False], low_jet=False, low_lep=False)
    rows = [dict(row, key=k) for k in ([1, 2, 3], [1, 3, 3], [2, 2, 3], [1, 2, 4])]
    records = {
        "a": dict(dataset=ds("EGamma1"), rows=[dict(row, objects="a")], diagnostics=[]),
        "z": dict(dataset=ds("EGamma0"), rows=[dict(row, objects="z")], diagnostics=[]),
        "b": dict(dataset=ds("EGamma0"), rows=rows, diagnostics=[]),
    }
    for order in itertools.permutations(records):
        keep, unique, gaps, counts = group({k: records[k] for k in order})
        assert keep == {"a": [], "z": [], "b": [0, 1, 2, 3]}
        assert len(unique) == 4 and not gaps
        assert unique[(1, 2, 3)] is rows[0]


def test_complete_owner_copy(tmp_path):
    # The preferred stream has the lower score and a different MET.
    owner = example(score=0.996)
    owner["PuppiMET"]["pt"] = 64.0
    alt = example(score=0.999)
    alt["PuppiMET"]["pt"] = 177.0
    third = example(-1, -1)
    third["event"] = 99
    paths = [tmp_path / name for name in ("z.root", "a.root")]
    first = fixture(paths[0], [example(1, 1), owner, alt], True)
    second = fixture(paths[1], [alt, third], True)
    doc = catalog(first, True)
    other = catalog(second, True)["samples"]["sample"]
    other.update(name="other", family="EGamma1", source=ds("EGamma1"))
    doc["samples"]["other"] = other
    cfg = dict(type="data", mode="controls", output=str(tmp_path / "out"))
    recipe = plan(doc, cfg, "data")
    run = initialize(tmp_path, recipe)
    local_run(run, {first["lfn"]: paths[0], second["lfn"]: paths[1]})
    finish(run)
    manifest = read(run / "subset_control_files.json")
    seen = set()
    for dataset, urls in manifest.items():
        for url in urls:
            rows, _, a = inspect(url, True, dataset)
            with uproot.open(url) as root:
                events = root["Events"]
                assert len(rows) == events.num_entries == 1
                key = tuple(rows[0]["key"])
                assert key not in seen and rows[0]["sign"] in (0, -1)
                seen.add(key)
                assert events["extra"].array(library="np")[0] == a["sourceEntry"][0] == 1
                if dataset == ds("EGamma0"):
                    assert events["PuppiMET_pt"].array(library="np")[0] == a["MET_pt"][0] == 64
                    assert a["AK8_0_GloParT"][0] == pytest.approx(0.996)
                    assert rows[0]["sign"] == 0
                else:
                    assert rows[0]["sign"] == -1
    assert len(seen) == 2


def test_both_triggers_root_routing(tmp_path):
    from suu.legacy import matches_receipt

    # Mixed flavour, with the muon matched to jet zero.
    e = example(trigger=CROSS)
    e["HLT"][MU[0]] = True
    e["Electron"][0]["pt"] = 20.0
    e["Muon"][0].update(pt=180.0, phi=0.0)
    e["PFCand"][0]["pdgId"] = -13
    src = tmp_path / "control.root"
    fixture(src, [e], True)
    records = {}
    for pd in ("Muon0", "Muon1", "MuonEG", "EGamma0", "EGamma1"):
        out = tmp_path / (pd + ".root")
        r = process(src, out, "fixture", True, ds(pd), "controls")
        records[pd] = dict(r, dataset=ds(pd))
        rows, _, _ = inspect(out, True, ds(pd))
        assert len(rows) == int(pd in ("Muon0", "Muon1"))
    keep, unique, gaps, _ = group(records)
    assert not gaps and len(unique) == 1 and keep["Muon0"] == [0]
    assert group(dict(reversed(list(records.items()))))[0] == keep
    row = next(iter(unique.values()))
    assert matches_receipt(row, row["key"] + ["OS", "emu", "Muon"])
    assert not matches_receipt(row, row["key"] + ["OS", "emu", "MuonEG"])
    # Without a passing Muon copy, no fallback to MuonEG.
    del records["Muon0"], records["Muon1"]
    assert not group(records)[1] and len(group(records)[2]) == 1

    fixture(tmp_path / "mc.root", [e], False)
    result = process(tmp_path / "mc.root", tmp_path / "selected.root",
                     "fixture", False, "/DY/test/NANOAODSIM", "all")
    assert len(result["rows"]) == 1 and not result["diagnostics"]
    assert result["pre_ownership_pre_dedup"]["Final selected mode"] == {
        "n": 1, "sumw": -2.0, "sumw2": 4.0
    }
