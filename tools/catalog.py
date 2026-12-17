"""Regenerate the collaboration-private catalog. Do not import selected AK8 samples."""

import argparse
import collections
import csv
from pathlib import Path
from suu.catalog import validate, check
from suu.core import read, save, digest


def lfn(url):
    return "/store/" + url.split("/store/", 1)[1]


def file_record(f, task):
    return dict(
        lfn=lfn(f["url"]) if "url" in f else f["lfn"],
        bytes=f.get("bytes", f.get("size")),
        entries=f.get("entries"),
        uuid=f.get("root_uuid", f.get("uuid")),
        task=task,
    )


def build(base, skim, private, muoneg=None):
    data = base / "AK8_Data_2024"
    mc = base / "AK8_Full_Event_Condor_EOS"
    ext = mc / "dy_ttbar_extension_20261210"
    evidence = read(private / "evidence.json")
    tasks = evidence["tasks"]
    storage = read(private / "storage.json")
    bad = set(storage["bad"])
    known = dict(storage["verified"])
    doc = dict(
        schema_version=1,
        year=2024,
        redirector="root://redir.t2.ucsd.edu:1095",
        skim="ge2lep-v1: >=2 raw e/mu pT>25, abs eta<2.5/2.4",
        samples={},
    )

    def add(
        name,
        kind,
        source,
        family,
        files,
        expected,
        provenance,
        status="verified",
        **more,
    ):
        check(name not in doc["samples"], "duplicate name")
        if any(f["lfn"] in bad for f in files):
            status = "incomplete"
        doc["samples"][name] = dict(
            name=name,
            type=kind,
            family=family,
            stage="ge2lep",
            source=source,
            processing=source.split("/")[2]
            if kind != "signal"
            else more.pop("version"),
            files=files,
            expected=expected,
            provenance=provenance,
            status=status,
            **more,
        )

    def add_data(ds, files, expected, proof, status):
        pd, proc = ds.split("/")[1:3]
        add(
            pd + "_" + proc, "data", ds, pd, files, expected, proof, status, era=proc[7]
        )

    history = collections.defaultdict(list)
    for rec in read(private / "old.json"):
        inp = rec["source"]
        r = rec["receipt"]
        path = lfn(inp["url"])
        task = next(
            (s[5:] for s in path.split("/") if s.startswith("crab_")), "reconstructed"
        )
        f = file_record(dict(inp, entries=r["events"], uuid=r["uuid"]), task)
        if inp.get("lfn"):
            f["original_lfn"] = inp["lfn"]
        f["legacy_index"] = rec["index"]
        check(known[path] == f["bytes"], "storage inventory mismatch")
        history[inp["dataset"]].append(f)
    manifest = read(data / "data_2024_ge2lep_files.json")
    completeness = {
        r["das_dataset"]: r
        for r in csv.DictReader(open(data / "2024-data-two-lepton-completeness.csv"))
    }
    check(
        set(history) == set(manifest) == set(completeness) and len(history) == 32,
        "legacy coverage",
    )
    for ds, files in history.items():
        check(
            [f["lfn"] for f in files] == list(map(lfn, manifest[ds])),
            "legacy order mismatch",
        )
        c = completeness[ds]
        add_data(
            ds,
            files,
            int(c["planned_jobs"]),
            dict(
                inventory="data_2024_ge2lep_files.json",
                sha256=digest(manifest[ds]),
                original_lfn_reconciled=c["archived_job_lfns_verified"] == "True",
                evidence="successful receipt + UCSD size",
            ),
            "verified",
        )
    me = {t["source"]: t for t in tasks.values() if t["source"].startswith("/MuonEG/")}
    check(len(me) == 8, "MuonEG tasks")
    das = read(private / "muoneg_das.json")
    check(set(das) == set(me), "DAS and CRAB disagree")
    supplied = read(muoneg) if muoneg else {}
    if supplied:
        check(set(supplied) == set(me), "MuonEG DAS identity mismatch")
    for ds, t in me.items():
        proof = dict(task=t["task"], producer_sha256=t["producer_sha256"])
        proof.update(expected_lfn_sha256=digest(das[ds]), timestamp=t["timestamp"])
        if not supplied:
            add_data(ds, [], len(das[ds]), proof, "pending")
            continue
        rec = supplied[ds]
        check(
            rec["status"] == "verified"
            and rec["certified_lumi_complete"] is True
            and rec["missing"] == 0,
            "pending MuonEG",
        )
        check(
            sorted(f["original_lfn"] for f in rec["files"]) == das[ds]
            and rec["expected"] == len(das[ds]),
            "MuonEG parent coverage",
        )
        files = [
            dict(file_record(f, t["task"]), original_lfn=f["original_lfn"])
            for f in sorted(rec["files"], key=lambda x: x["original_lfn"])
        ]
        check(
            all(
                f["lfn"].startswith(
                    t["output"]
                    + "/MuonEG/crab_"
                    + t["task"]
                    + "/"
                    + t["timestamp"]
                    + "/"
                )
                for f in files
            ),
            "wrong task",
        )
        check(
            not t["expected"] or t["expected"] == rec["expected"], "task count mismatch"
        )
        proof.update(verified_manifest=digest(rec), certified_lumi_complete=True)
        add_data(ds, files, rec["expected"], proof, "verified")
    norms = read(ext / "das_audit.json")
    for path in (mc / "inputs.recovered.json", ext / "inputs.production.json"):
        for name, x in read(path)["samples"].items():
            task = name + "_skim_ge2lep_v1"
            t = tasks[task]
            check(x.get("dataset", t["source"]) == t["source"], "MC source conflict")
            files = []
            for raw in x["files"]:
                f = file_record(raw, task)
                check(known[f["lfn"]] == f["bytes"], "missing size verification")
                if "/crab_" + task + "/" not in f["lfn"]:
                    f["task"] = next(
                        (
                            s.removeprefix("crab_")
                            for s in f["lfn"].split("/")
                            if s.startswith("crab_")
                        ),
                        "recovery",
                    )
                if raw.get("original_inputs"):
                    f["parents"] = [a["lfn"] for a in raw["original_inputs"]]
                files.append(f)
            check(
                sum(f["entries"] for f in files) == x["n_input"],
                "MC manifest entry mismatch",
            )
            normal = dict(
                original_sumw=None,
                cross_section_pb=None,
                reference="original generator metadata required",
            )
            if name in norms:
                normal.update(
                    original_events=norms[name]["events"],
                    reference=norms[name]["manifest"],
                    manifest_sha256=norms[name]["sha256"],
                )
            proof = dict(
                inventory=path.name,
                sha256=digest(x),
                producer_sha256=t["producer_sha256"],
                coverage=x.get("coverage", {}).get(
                    "status", "archived file assignments"
                ),
                crab_jobs=t["expected"],
            )
            add(
                name,
                "background",
                t["source"],
                name.split("_")[0],
                files,
                len(files),
                proof,
                bin=name,
                normalization=normal,
            )
    for task, ff in evidence["extra"].items():
        if task.startswith("Suu"):
            continue
        t = tasks[task]
        name = task.split("_skim")[0]
        files = [file_record(f, task) for f in ff]
        ready = len(files) == t["expected"] and all(f["uuid"] for f in files)
        add(
            name,
            "background",
            t["source"],
            "single_top",
            files,
            t["expected"],
            dict(
                producer_sha256=t["producer_sha256"],
                timestamp=t["timestamp"],
                inventory="UCSD headers + CRAB task",
            ),
            "verified" if ready else "incomplete",
            bin=name,
            normalization=dict(original_sumw=None, cross_section_pb=None),
        )
    latest = read(skim.parent / "suu_nanoaod_audit_20261116/latest_campaigns.json")
    xs = {
        r["mass_gev"]: float(r["effective_xsec_fb"])
        for r in csv.DictReader(open(mc / "signal_cross_sections.csv"))
    }
    check(set(latest) == set(evidence["signals"]), "private signal inventory changed")
    for mass, x in latest.items():
        source = x["timestamp_dir"]
        proof = dict(
            inventory="latest_campaigns.json",
            source_task=x["campaign"].split("/")[-1],
            original_files=x["files"],
            reason="No complete ge2lep task. Prepare and verify a separate two-lepton skim.",
        )
        if mass == "8000":
            proof["excluded_test_task"] = "Suu_M8000_skim_ge2lep_test2 (one input only)"
        add(
            "Suu_M" + mass,
            "signal",
            source,
            "Suu",
            [],
            None,
            proof,
            "missing",
            mass=int(mass),
            version=x["campaign"].split("_")[-1],
            normalization=dict(
                original_sumw=None,
                effective_xsec_fb=xs.get(mass),
                reference="signal_cross_sections.csv" if mass in xs else None,
            ),
        )
    return validate(doc)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("base", "skim", "private", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--muoneg", type=Path)
    a = p.parse_args()
    doc = build(a.base, a.skim, a.private, a.muoneg)
    save(a.output, doc)
    print(
        collections.Counter((s["type"], s["status"]) for s in doc["samples"].values())
    )
    print(a.output.stat().st_size, "bytes")
