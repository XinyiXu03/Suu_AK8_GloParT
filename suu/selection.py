"""Shared final selector derived from the frozen December 11 MC selection."""

from __future__ import annotations

import hashlib

import awkward as ak
import numpy as np
import vector
from .triggers import bits, channel_mask, FLAGS
from .weights import weighted
from coffea.nanoevents import NanoEventsFactory as NanoEventsFactory, NanoAODSchema

vector.register_awkward()
NanoAODSchema.warn_missing_crossrefs = False

EVENT_SCHEMA = {
    "run": np.uint32,
    "luminosityBlock": np.uint32,
    "event": np.uint64,
    "sourceEntry": np.int64,
    "sourceFileId": np.uint64,
    "genWeight": np.float64,
    "channel": np.int8,
    "chargeCategory": np.int8,
    "mll": np.float64,
    "MET_pt": np.float64,
    "MET_phi": np.float64,
    "deltaPhi_AK8": np.float64,
    "AK8_pair_mass": np.float64,
    "lep0_pt": np.float64,
    "lep0_eta": np.float64,
    "lep0_phi": np.float64,
    "lep0_mass": np.float64,
    "lep0_charge": np.int8,
    "lep0_pdgIdAbs": np.int8,
    "lep1_pt": np.float64,
    "lep1_eta": np.float64,
    "lep1_phi": np.float64,
    "lep1_mass": np.float64,
    "lep1_charge": np.int8,
    "lep1_pdgIdAbs": np.int8,
    "AK8_0_pt": np.float64,
    "AK8_0_eta": np.float64,
    "AK8_0_phi": np.float64,
    "AK8_0_mass": np.float64,
    "AK8_0_index": np.int32,
    "AK8_0_GloParT": np.float64,
    "AK8_1_pt": np.float64,
    "AK8_1_eta": np.float64,
    "AK8_1_phi": np.float64,
    "AK8_1_mass": np.float64,
    "AK8_1_index": np.int32,
    "AK8_1_GloParT": np.float64,
}


def empty_branches():
    return {name: np.empty(0, dtype=dtype) for name, dtype in EVENT_SCHEMA.items()}


def _np(values, dtype):
    return ak.to_numpy(values, allow_missing=False).astype(dtype, copy=False)


def _emit_selected(
    events, entry_start, source_file, lep0, lep1, jet0, jet1, mll, dphi, channel, charge
):
    n = len(events)
    source_id = int(hashlib.sha256(source_file.encode()).hexdigest()[:16], 16)
    fields = {
        "run": events.run,
        "luminosityBlock": events.luminosityBlock,
        "event": events.event,
        "sourceEntry": events.source_entry,
        "sourceFileId": np.full(n, source_id, dtype=np.uint64),
        "genWeight": events.genWeight,
        "channel": channel,
        "chargeCategory": charge,
        "mll": mll,
        "MET_pt": events.PuppiMET.pt,
        "MET_phi": events.PuppiMET.phi,
        "deltaPhi_AK8": dphi,
        "AK8_pair_mass": (jet0 + jet1).mass,
    }
    for idx, lep in ((0, lep0), (1, lep1)):
        for key in ("pt", "eta", "phi", "mass", "charge"):
            fields[f"lep{idx}_{key}"] = lep[key]
        fields[f"lep{idx}_pdgIdAbs"] = lep.flavor
    for idx, jet in ((0, jet0), (1, jet1)):
        for key in ("pt", "eta", "phi", "mass"):
            fields[f"AK8_{idx}_{key}"] = jet[key]
        fields[f"AK8_{idx}_index"] = jet.originalIdx
        fields[f"AK8_{idx}_GloParT"] = jet.glopart
    return {name: _np(fields[name], dtype) for name, dtype in EVENT_SCHEMA.items()}


def select_chunk(events, source_file, *, data, mode="all"):
    if data and mode != "controls":
        raise ValueError("data requires controls")
    if not data and mode not in ("all", "++", "--", "OS"):
        raise ValueError("unknown MC charge mode")
    glopart_wp = 0.995
    mask = ak.ones_like(events.event, dtype=bool)
    counts = {}
    if not data:
        counts["Final selected mode"] = dict(n=0, sumw=0.0, sumw2=0.0)
    if not data:
        counts["Input"] = weighted(events.genWeight, mask)

    def mark(stage, condition):
        nonlocal mask
        mask = mask & ak.fill_none(condition, False)
        if not data:
            counts[stage] = weighted(events.genWeight, mask)

    t_mu, t_ee, tx = bits(lambda key: events.HLT[key])
    mark("Any trigger", t_mu | t_ee | tx)
    flags = ak.ones_like(events.event, dtype=bool)
    for flag in FLAGS:
        flags = flags & events.Flag[flag]
    mark("MET filters", flags)

    # (3) Reconstructed leptons. The initial raw-pT prefilter is intentional:
    # original AK8 notebook keeps muons >53 and electrons >36 *before* TuneP.
    raw_muons = events.Muon[events.Muon.pt > 53]
    electrons = events.Electron[events.Electron.pt > 36]
    corrected_pt = ak.where(
        raw_muons.pt > 200, raw_muons.pt * raw_muons.tunepRelPt, raw_muons.pt
    )
    muons = ak.with_field(raw_muons, corrected_pt, "pt")

    mark("2 reco leptons", ak.num(events.Muon) + ak.num(events.Electron) >= 2)
    mu_lead = muons.pt > 100
    el_lead = electrons.pt > 100
    mark(
        "at least one lepton with pT >100 GeV",
        ak.any(mu_lead, axis=1) | ak.any(el_lead, axis=1),
    )
    mu_pt = muons.pt > 55
    el_pt = electrons.pt > 55
    mark(
        "at least two leptons with pT >55 GeV",
        (ak.sum(mu_pt, axis=1) + ak.sum(el_pt, axis=1)) >= 2,
    )
    mu_eta = mu_pt & (abs(muons.eta) < 2.4)
    el_eta = (
        el_pt
        & (abs(electrons.eta) < 2.5)
        & ~((abs(electrons.eta) > 1.44) & (abs(electrons.eta) < 1.57))
    )
    mark(
        "2 leptons eta",
        ((ak.sum(mu_eta, axis=1) + ak.sum(el_eta, axis=1)) >= 2)
        & (ak.any(mu_eta & mu_lead, axis=1) | ak.any(el_eta & el_lead, axis=1)),
    )

    muons = muons[mu_eta & (muons.highPtId == 2)]
    electrons = electrons[el_eta & electrons.mvaNoIso_WP90]
    pts = ak.sort(
        ak.concatenate((muons.pt, electrons.pt), axis=1), axis=1, ascending=False
    )
    pass_leptons = (ak.num(pts) >= 2) & ak.fill_none(ak.firsts(pts) > 100, False)
    mark("2 leptons with ID required", pass_leptons)

    # (4) Original AK8 PUPPI jet selection, including explicit Jet ID fields.
    fat = events.FatJet
    fatjets = ak.zip(
        {
            "pt": fat.pt,
            "eta": fat.eta,
            "phi": fat.phi,
            "mass": fat.mass,
            "originalIdx": ak.local_index(fat.pt, axis=1),
            "p_top_e": fat.globalParT3_TopbWev,
            "p_top_mu": fat.globalParT3_TopbWmv,
            "p_top_q": fat.globalParT3_TopbWq,
            "p_top_qq": fat.globalParT3_TopbWqq,
            "p_top_tau": fat.globalParT3_TopbWtauhv,
            "p_qcd": fat.globalParT3_QCD,
        },
        with_name="Momentum4D",
    )
    ak8_id = (
        (fat.neHEF < 0.99)
        & (fat.neEmEF < 0.90)
        & (fat.nConstituents > 1)
        & (fat.chHEF > 0.01)
        & (fat.chMultiplicity > 0)
    )
    mark("2 raw AK8 jets", ak.num(fatjets) >= 2)
    mark("at least one AK8 jets with pT >450 GeV", ak.any(fatjets.pt > 450, axis=1))
    mark(
        "at least two AK8 jets with pT >300 GeV", ak.sum(fatjets.pt > 300, axis=1) >= 2
    )
    pt_eta = (fatjets.pt > 300) & (abs(fatjets.eta) < 2.4)
    mark(
        "2 AK8 jets eta",
        (ak.sum(pt_eta, axis=1) >= 2) & ak.any(pt_eta & (fatjets.pt > 450), axis=1),
    )
    fatjets = fatjets[pt_eta & ak8_id]
    fatjets = fatjets[ak.argsort(fatjets.pt, axis=1, ascending=False)]
    pass_2_ak8 = (ak.num(fatjets) >= 2) & ak.fill_none(
        ak.firsts(fatjets.pt) > 450, False
    )
    mark("2 AK8 jets with ID required", pass_2_ak8)

    # From here, use only events passing every preceding checkpoint.
    # This avoids a costly AK8 x lepton x PF-lepton cartesian product in
    # irrelevant events without changing the original chosen-pair algorithm.
    candidate = mask
    if not bool(ak.any(candidate)):
        return counts, empty_branches()

    e = events[candidate]
    jets = fatjets[candidate]
    mu = muons[candidate]
    ele = electrons[candidate]
    cand_mask = ak.ones_like(e.event, dtype=bool)

    def mark_cand(step, condition):
        nonlocal cand_mask
        cand_mask = cand_mask & ak.fill_none(condition, False)
        if not data:
            counts[step] = weighted(e.genWeight, cand_mask)

    mu_v = ak.zip(
        {
            "pt": mu.pt,
            "eta": mu.eta,
            "phi": mu.phi,
            "mass": mu.mass,
            "charge": mu.charge,
            "flavor": 13 * ak.ones_like(mu.charge),
        },
        with_name="Momentum4D",
    )
    ele_v = ak.zip(
        {
            "pt": ele.pt,
            "eta": ele.eta,
            "phi": ele.phi,
            "mass": ele.mass,
            "charge": ele.charge,
            "flavor": 11 * ak.ones_like(ele.charge),
        },
        with_name="Momentum4D",
    )
    leptons = ak.concatenate((mu_v, ele_v), axis=1)

    # (5) Keep a jet only if it contains a reco lepton at dR<0.8 AND
    # a same-flavor linked PFCand at dR<0.02, in this original AK8 index.
    pf = e.PFCand[e.FatJetPFCand.pfCandIdx]
    pf_links = ak.zip(
        {
            "jetIdx": e.FatJetPFCand.jetIdx,
            "pdgId": pf.pdgId,
            "eta": pf.eta,
            "phi": pf.phi,
        }
    )
    pf_links = pf_links[(abs(pf_links.pdgId) == 11) | (abs(pf_links.pdgId) == 13)]

    pairs = ak.cartesian({"jet": jets, "lep": leptons}, axis=1, nested=True)
    dr = pairs.jet.deltaR(pairs.lep)
    triples = ak.cartesian(
        {"jet": jets, "lep": leptons, "pf": pf_links}, axis=1, nested=True
    )
    dphi_pf = triples.lep.phi - triples.pf.phi
    dphi_pf = np.arctan2(np.sin(dphi_pf), np.cos(dphi_pf))
    dr_pf = np.sqrt(dphi_pf**2 + (triples.lep.eta - triples.pf.eta) ** 2)
    valid_pf = (
        (triples.pf.jetIdx == triples.jet.originalIdx)
        & (abs(triples.pf.pdgId) == triples.lep.flavor)
        & (dr_pf < 0.02)
    )
    matched_leptons = pairs.lep[(dr < 0.8) & ak.any(valid_pf, axis=3)]
    matched_leptons = matched_leptons[
        ak.argsort(matched_leptons.pt, axis=2, ascending=False)
    ]
    has_lepton = ak.num(matched_leptons, axis=2) > 0
    jets_with_lep = jets[has_lepton]
    leptons_in_jets = ak.firsts(matched_leptons[has_lepton], axis=2)
    mark_cand("2 matched AK8", ak.num(jets_with_lep) >= 2)

    # (6) Corrected GloParT v3 discriminator and pair ranking.
    # Match the discriminator study's arithmetic order and native precision.
    # Sentinels, nonfinite values, and probabilities outside [0, 1] fail tags.
    ptop = jets_with_lep.p_top_e + jets_with_lep.p_top_mu
    denominator = (
        ptop
        + jets_with_lep.p_qcd
        + jets_with_lep.p_top_q
        + jets_with_lep.p_top_qq
        + jets_with_lep.p_top_tau
    )
    valid_score = ak.ones_like(denominator, dtype=bool)
    for probability in (
        jets_with_lep.p_top_e,
        jets_with_lep.p_top_mu,
        jets_with_lep.p_qcd,
        jets_with_lep.p_top_q,
        jets_with_lep.p_top_qq,
        jets_with_lep.p_top_tau,
    ):
        valid_score = valid_score & ak.fill_none(
            np.isfinite(probability) & (probability >= 0) & (probability <= 1),
            False,
        )
    valid_score = valid_score & (denominator > 0)
    dscore = ak.where(
        valid_score,
        ptop / ak.where(valid_score, denominator, ak.ones_like(denominator)),
        ak.full_like(denominator, np.nan),
    )
    jets_with_lep = ak.with_field(jets_with_lep, dscore, "glopart")
    top = ak.zip({"jet": jets_with_lep, "lep": leptons_in_jets})
    jpairs = ak.combinations(top, 2, axis=1, fields=("first", "second"))
    delta = jpairs.first.jet.phi - jpairs.second.jet.phi
    pair_dphi = abs(np.arctan2(np.sin(delta), np.cos(delta)))
    mark_cand("DeltaPhi > 2", ak.any(pair_dphi > 2, axis=1))
    good_pair = (
        (pair_dphi > 2)
        & (jpairs.first.jet.glopart > glopart_wp)
        & (jpairs.second.jet.glopart > glopart_wp)
    )
    pass_tag = ak.any(good_pair, axis=1)
    mark_cand("2 GloParT tags", pass_tag)

    if not bool(ak.any(cand_mask)):
        return counts, empty_branches()

    # The input notebook chooses the maximum product among *tagged*, dPhi>2 pairs.
    # All eligible charges remain in competition before the mode filter.
    tagged_e = e[cand_mask]
    good_tagged = jpairs[good_pair][cand_mask]
    product = good_tagged.first.jet.glopart * good_tagged.second.jet.glopart
    best_idx = ak.argmax(product, axis=1, keepdims=True)
    chosen = ak.firsts(good_tagged[best_idx], axis=1)
    l0, l1 = chosen.first.lep, chosen.second.lep
    j0, j1 = chosen.first.jet, chosen.second.jet
    pair_mll = (l0 + l1).mass
    chosen_dphi = abs(np.arctan2(np.sin(j0.phi - j1.phi), np.cos(j0.phi - j1.phi)))

    # Pair flavor code: ee=0, em=1, mm=2; charge OS=0, ++=1, --=-1.
    channel = ak.where(
        (l0.flavor == 11) & (l1.flavor == 11),
        0,
        ak.where((l0.flavor == 13) & (l1.flavor == 13), 2, 1),
    )
    charge = ak.where(l0.charge * l1.charge < 0, 0, ak.where(l0.charge > 0, 1, -1))

    signs = {
        "OS": l0.charge * l1.charge == -1,
        "--": (l0.charge == -1) & (l1.charge == -1),
    }
    take = (signs["OS"] | signs["--"]) if data else ak.ones_like(channel, dtype=bool)

    def mark_tag(step, condition):
        nonlocal take
        take = take & ak.fill_none(condition, False)
        if data:
            counts[step] = {
                region: int(ak.sum(take & allowed)) for region, allowed in signs.items()
            }
        else:
            counts[step] = weighted(tagged_e.genWeight, take)

    mark_tag("Ranked pair", True)
    mark_tag("mll > 20", pair_mll > 20)
    mark_tag("Z veto", ~((channel == 0) & (pair_mll > 76) & (pair_mll < 106)))
    mark_tag("MET > 50", tagged_e.PuppiMET.pt > 50)
    tmu = t_mu[candidate][cand_mask]
    tee = t_ee[candidate][cand_mask]
    cross = tx[candidate][cand_mask]
    mark_tag("Channel trigger", channel_mask(channel, tmu, tee, cross))
    if not data:
        mark_tag(
            "Final selected mode",
            True if mode == "all" else charge == {"OS": 0, "--": -1, "++": 1}[mode],
        )
    final_e = tagged_e[take]
    return counts, _emit_selected(
        final_e,
        0,
        source_file,
        l0[take],
        l1[take],
        j0[take],
        j1[take],
        pair_mll[take],
        chosen_dphi[take],
        channel[take],
        charge[take],
    )
