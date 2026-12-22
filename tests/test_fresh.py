import copy
import shutil
import subprocess
import sys

import pytest

from test_suu import example, fixture, catalog, ds
from suu.core import inspect, read, save
from suu.jobs import plan, initialize, local_run, check_plan, DATA_FAMILIES
from suu.finalize import finish
from suu.legacy import migration_package
from suu.triggers import CROSS, MU
from tools.lumis import fresh, certified


def mixed():
    e = example(trigger=CROSS)
    e["HLT"][MU[0]] = True
    e["Electron"][0]["pt"] = 20.0
    e["Muon"][0].update(pt=180.0, phi=0.0)
    e["PFCand"][0]["pdgId"] = -13
    return e


def campaign(tmp_path, failure=False, absent=False):
    staged = {}
    samples = {}
    for pd in sorted(DATA_FAMILIES):
        event = mixed()
        if pd == "MuonEG":
            event["PuppiMET"]["pt"] = 175.0
        if failure and pd.startswith("Muon") and pd != "MuonEG":
            if pd == "Muon0" and not absent:
                event["PuppiMET"]["pt"] = 40.0
            else:
                event["event"] = 55
        rows = [event, dict(example(1, 1), event=91)]
        if pd == "EGamma0":
            rows.append(dict(example(-1, -1), event=88))
        path = tmp_path / (pd + ".root")
        f = fixture(path, rows, True)
        f["original_lfn"] = "/store/data/" + pd + ".root"
        staged[f["lfn"]] = path
        doc = catalog(f, True)
        samples[pd] = dict(doc["samples"]["sample"], name=pd, family=pd, source=ds(pd))
    doc["samples"] = samples
    cfg = dict(type="data", mode="controls", output=str(tmp_path / "out"))
    p = plan(doc, cfg, "data")
    assert p["data_scope"]["full"]
    assert not plan(doc, cfg, "data", era="C")["data_scope"]["full"]
    pilot = plan(doc, cfg, "data", pilot=1)
    assert not pilot["data_scope"]["full"]
    with pytest.raises(ValueError, match="pilot"):
        finish(initialize(tmp_path, pilot))
    run = initialize(tmp_path, p)
    with pytest.raises(ValueError, match="incomplete receipts"):
        finish(run)
    assert len(read(run / "control_audit.json")["unprocessed_inputs"]) == 5
    local_run(run, staged)
    return run, p, staged


def test_full_data(tmp_path):
    run, p, _ = campaign(tmp_path)
    # Nonidentical certified DAS coverage is diagnostic only.
    pairs = sorted(certified())[:342]
    for pd in DATA_FAMILIES:
        data = [
            dict(run=[dict(run_number=r)], lumi=[dict(number=[lumi])])
            for r, lumi in (pairs[:1] if pd == "MuonEG" else pairs)
        ]
        save(tmp_path / (ds(pd).strip("/").replace("/", "__") + ".json"), data)
    fresh(run, tmp_path)
    assert read(run / "coverage.json")["missing_in_scope"]["MuonEG"] == 341
    report = run / "reports" / (p["tasks"][0]["id"] + ".json")
    save(run / "reports" / "retry.json", read(report))
    finish(run)
    finish(run)
    manifest = read(run / "selected_data_files.json")
    assert len(manifest) == 5 and not (run / "subset_control_files.json").exists()
    keys = []
    for dataset, urls in manifest.items():
        for url in urls:
            rows, _, a = inspect(url, True, dataset)
            keys.extend(tuple(r["key"]) for r in rows)
            assert all(r["sign"] != 1 for r in rows)
            if dataset == ds("Muon0"):
                assert a["MET_pt"].tolist() == [80.0]
    assert len(set(keys)) == len(keys) == 2
    flow = read(run / "data_cutflow.json")
    assert all(
        v == {"OS": 5, "--": 1} for v in flow["pre_ownership_pre_dedup"].values()
    )
    assert flow["reconciliation"]["OS"] == dict(
        selected_copies=5,
        designated_owner_copies=2,
        nonowner_copies=3,
        duplicates_removed=1,
        unresolved_owner_groups=0,
        verified_owner_selection_failures=0,
        verified_upstream_absences=0,
        final_unique_events=1,
    )
    assert flow["final_unique"] == {
        "ee": {"OS": 0, "--": 1},
        "emu": {"OS": 1, "--": 0},
        "mumu": {"OS": 0, "--": 0},
    }
    report.unlink()
    (run / "reports" / "retry.json").unlink()
    with pytest.raises(ValueError, match="incomplete receipts"):
        finish(run)
    assert not (run / "selected_data_files.json").exists()
    bad = copy.deepcopy(p)
    bad["data_scope"]["full"] = False
    save(run / "plan.json", bad)
    with pytest.raises(ValueError, match="data plan changed"):
        check_plan(run)


def test_owner_trace(tmp_path, monkeypatch):
    run, p, staged = campaign(tmp_path, True)
    monkeypatch.setattr(
        "suu.core.copy",
        lambda url, dst: shutil.copyfile(staged["/" + url.split("//")[-1]], dst),
    )
    ids = {t["sample"]: t["id"] for t in p["tasks"]}
    with pytest.raises(ValueError, match="missing owner"):
        finish(run, owner_inputs=[ids["Muon1"]])
    evidence = run / "owner_failures.json"
    trace = read(evidence)
    assert len(trace["insufficient"]) == 1
    # Editing a saved token cannot authorize an exclusion.
    trace["verified_selection_failures"][trace["insufficient"][0]] = []
    save(evidence, trace)
    with pytest.raises(ValueError, match="missing owner"):
        finish(run)
    finish(run, owner_inputs=[ids["Muon0"]])
    assert len(read(evidence)["verified_selection_failures"]) == 1
    assert (
        read(run / "data_cutflow.json")["reconciliation"]["OS"][
            "verified_owner_selection_failures"
        ]
        == 1
    )
    assert not read(run / "selected_data_files.json")[ds("MuonEG")]
    save(evidence, dict(read(evidence), campaign="foreign"))
    with pytest.raises(ValueError, match="stale owner"):
        finish(run)


def test_migration_policy(tmp_path):
    migration_package(tmp_path)
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.path.insert(0,'.'); from suu.triggers import owner; "
            "from suu.release import fingerprint; fingerprint(); "
            "assert owner(1,True,False,True)=='MuonEG'",
        ],
        cwd=tmp_path,
        check=True,
    )


def test_absent_owner(tmp_path, monkeypatch):
    run, p, staged = campaign(tmp_path, True, True)
    monkeypatch.setattr(
        "suu.core.copy",
        lambda url, dst: shutil.copyfile(staged["/" + url.split("//")[-1]], dst),
    )
    ids = [t["id"] for t in p["tasks"] if t["sample"] in ("Muon0", "Muon1")]
    with pytest.raises(ValueError, match="missing owner"):
        finish(run, owner_inputs=ids)
    trace = read(run / "owner_failures.json")
    assert len(trace["absent"]) == 1 and not trace["insufficient"]
    assert not (run / "selected_data_files.json").exists()


def test_legacy_combination(tmp_path):
    """Prepare the original migration plan in isolation and finish through today's CLI."""
    import uuid

    migration_package(tmp_path)
    sources = {}
    staged = {}
    eras = ["C", "D", "E", "F", "G", "H", "I", "I"]
    for i, era in enumerate(eras):
        for pd in sorted(DATA_FAMILIES):
            name = f"{pd}_{i}"
            if pd == "MuonEG":
                event = mixed()
                event["event"] += i
                path = tmp_path / (name + ".root")
                f = fixture(path, [event], True)
                staged[f["lfn"]] = str(path)
            else:
                f = dict(
                    lfn=f"/store/test/nano_skims_leptons_ge2/{name}.root",
                    bytes=1,
                    entries=0,
                    uuid=str(uuid.uuid4()),
                    task=name,
                    legacy_index=len(sources),
                )
            processing = f"Run2024{era}-test{i}"
            sources[name] = dict(
                catalog(f, True)["samples"]["sample"],
                name=name,
                era=era,
                family=pd,
                source=f"/{pd}/{processing}/NANOAOD",
                processing=processing,
            )
    doc = dict(catalog(f, True), samples=sources)
    save(tmp_path / "input.json", doc)
    save(tmp_path / "staged.json", staged)
    code = """
import sys
sys.path.insert(0,'.')
from pathlib import Path
from suu.core import read, save, digest
from suu.jobs import plan,initialize,local_run
from suu.release import legacy_fingerprint
c=read('input.json')
p=plan(c,dict(type='data',mode='controls',output=str(Path('out').resolve())),'data','MuonEG')
run=initialize(Path.cwd(),p)
local_run(run,read('staged.json'))
files={f['legacy_index']:(s['source'],f) for s in c['samples'].values() for f in s['files'] if 'legacy_index' in f}
records={f['lfn']:dict(dataset=ds,original=[],rows=[],diagnostics=[]) for ds,f in files.values()}
save('old.json',[])
save('legacy_checked.json',dict(code=legacy_fingerprint(),tag=digest([legacy_fingerprint(),files,[]]),records=records))
save('coverage.json',dict(coverage={'MuonEG':1},missing_in_scope={'MuonEG':0}))
save('run.json',str(run))
"""
    subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp_path, check=True)
    from pathlib import Path

    run = Path(read(tmp_path / "run.json"))
    finish(run, doc, tmp_path)
    manifest = read(run / "selected_data_files.json")
    assert sum(map(len, manifest.values())) == 8
    assert all(ds.startswith("/MuonEG/") for ds, urls in manifest.items() if urls)
    with pytest.raises(ValueError, match="release or path changed"):
        finish(run)


def test_official_absence(tmp_path, monkeypatch):
    from suu import upstream

    run, p, staged = campaign(tmp_path, True, True)
    ids = {t["sample"]: t["id"] for t in p["tasks"]}
    monkeypatch.setattr(
        "suu.core.copy",
        lambda url, dst: shutil.copyfile(staged["/" + url.split("//")[-1]], dst),
    )
    key = mixed()
    number, lumi = key["run"], key["luminosityBlock"]
    official = tmp_path / "official.root"
    fixture(official, [dict(key, event=55)], True)
    monkeypatch.setattr(upstream, "Path", lambda path: official)

    def query(q):
        pd = "Muon0" if "/Muon0/" in q else "Muon1"
        f = dict(
            name="/store/data/" + pd + ".root",
            dataset=ds(pd),
            run_num=number,
            is_file_valid=1,
            size=official.stat().st_size,
            nevents=1,
        )
        if q.startswith("run "):
            return [dict(run=[dict(run_number=number)])]
        if q.startswith("file,lumi"):
            return [
                dict(
                    file=[f], lumi=[dict(number=[lumi if pd == "Muon0" else lumi + 1])]
                )
            ]
        if " lumi=" in q and pd == "Muon1":
            return []
        return [dict(file=[f])]

    monkeypatch.setattr(upstream, "das", query)
    with pytest.raises(ValueError, match="candidate skim"):
        finish(run, verify_upstream=True)
    finish(run, owner_inputs=[ids["Muon0"]], verify_upstream=True)
    audit = read(run / "control_audit.json")
    assert audit["reconciliation"]["OS"]["verified_upstream_absences"] == 1
    assert not audit["missing_owner_groups"]
    assert not read(run / "selected_data_files.json")[ds("MuonEG")]
    evidence = run / "owner_failures.json"
    assert len(read(evidence)["verified_upstream_absences"]) == 1
    # No saved claim may substitute for a fresh scan.
    fixture(official, [key], True)
    with pytest.raises(ValueError, match="owner present"):
        finish(run, verify_upstream=True)
    assert not (run / "selected_data_files.json").exists()
    monkeypatch.setattr(
        upstream, "das", lambda q: [] if q.startswith("file,lumi") else query(q)
    )
    with pytest.raises(ValueError, match="incomplete run"):
        finish(run, verify_upstream=True)
    monkeypatch.setattr(upstream, "das", lambda q: [] if " lumi=" in q else query(q))
    with pytest.raises(ValueError, match="inconsistent lumi"):
        finish(run, verify_upstream=True)
    monkeypatch.setattr(upstream, "das", query)
    monkeypatch.setattr(
        upstream, "scan", lambda *args: (_ for _ in ()).throw(OSError("read failed"))
    )
    with pytest.raises(OSError, match="read failed"):
        finish(run, verify_upstream=True)
    save(evidence, dict(read(evidence), inventory_sha256="stale"))
    with pytest.raises(ValueError, match="stale owner"):
        finish(run, verify_upstream=True)
