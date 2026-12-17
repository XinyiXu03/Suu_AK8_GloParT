import pytest
import uproot
from test_suu import example, fixture, catalog, ds
from suu.core import process, save
from suu.catalog import choose, validate
from suu.jobs import plan, initialize, receipts, check_plan


def test_missing_trigger(tmp_path):
    e = example()
    e["HLT"].pop("Mu37_Ele27_CaloIdL_MW")
    fixture(tmp_path / "a.root", [e], True)
    with pytest.raises(ValueError, match="missing branches"):
        process(
            tmp_path / "a.root",
            tmp_path / "b.root",
            "test",
            True,
            ds("EGamma0"),
            "controls",
        )


def test_golden_and_ownership(tmp_path):
    a = example()
    b = example()
    b["run"] = 1
    fixture(tmp_path / "a.root", [a, b], True)
    r = process(
        tmp_path / "a.root", tmp_path / "b.root", "test", True, ds("Muon0"), "controls"
    )
    assert len(r["diagnostics"]) == 1 and not r["rows"]
    with uproot.open(tmp_path / "b.root") as f:
        assert f["Events"].num_entries == 0


def test_bad_mode_and_conflicts(tmp_path):
    j = catalog(fixture(tmp_path / "a.root", [example()], True), True)
    cfg = dict(type="data", mode="controls", output=str(tmp_path))
    with pytest.raises(ValueError):
        plan(j, dict(cfg, mode="all"), "data")
    with pytest.raises(ValueError):
        plan(j, dict(cfg, redirector="root://example.org/?token=secret"), "data")
    with pytest.raises(ValueError):
        choose(j, era="D")
    p = plan(j, cfg, "data")
    run = initialize(tmp_path, p)
    task = p["tasks"][0]
    row = dict(
        status="ok",
        id=task["id"],
        campaign=p["id"],
        dataset=task["dataset"],
        rows=[],
        diagnostics=[],
        schema_hash="abc",
        pre_ownership_pre_dedup={},
    )
    for i in range(2):
        save(run / "reports" / f"{i}.json", row)
    assert len(receipts(run, p)) == 1
    save(run / "reports" / "2.json", dict(row, schema_hash="conflict"))
    with pytest.raises(ValueError):
        receipts(run, p)
    p["tasks"].clear()
    save(run / "plan.json", p)
    with pytest.raises(ValueError):
        check_plan(run)


def test_no_selected_inputs(tmp_path):
    j = catalog(fixture(tmp_path / "a.root", [example()], False), False)
    j["samples"]["sample"]["files"][0]["lfn"] = (
        "/store/user/example/selected_events.root"
    )
    with pytest.raises(ValueError):
        validate(j)
