# Suu AK8 full-event skim

Use this checkout on Linux x86-64 with ROOT, Coffea, CMS credentials and read access to the collaboration's UCSD files. Keep private production state outside Git. Source the host CMS tools where needed for DAS, VOMS and HTCondor. The package runs directly from the checkout.

## Quick start

~~~bash
umask 077
export REPO="$PWD"
conda create -y -p "$HOME/.conda/envs/suu-ak8" --file conda-linux-64.lock
conda activate "$HOME/.conda/envs/suu-ak8"
python -m pip install -r development.txt
export PYTHONPATH="$REPO"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -q
python -m suu validate --catalog inputs/example.json
~~~

The example contains no real inputs. Obtain the private catalog from the project maintainer through authorized storage. Set PRIVATE_CATALOG to its absolute path. Use a separate private working directory, with enough scratch space for a full input file and its selected copy.

~~~bash
export CAT="${PRIVATE_CATALOG:?set the private catalog path}"
export WORK="$(mktemp -d)"
cd "$WORK"
voms-proxy-info --timeleft
python -m suu validate --catalog "$CAT"
python -m suu validate --catalog "$CAT" --dataset Muon0 --era G
python -m snakemake -s "$REPO/Snakefile" -n --cores 1 --config catalog="$CAT" settings="$REPO/configs/background.json" root="$WORK/runs" dataset=DY_HT2500_MLL120
python -m suu local --catalog "$CAT" --root "$WORK/runs" --config "$REPO/configs/background.json" --dataset DY_HT2500_MLL120 --pilot 1
python -m suu local --catalog "$CAT" --root "$WORK/runs" --config "$REPO/configs/data.json" --dataset Muon0 --era G --pilot 1
~~~

Repeat the same local command to reuse successful receipts. The Snakefile runs validation and a one-file-per-sample local pilot when invoked without -n. Submission and finalization use the CLI below. Set X509_USER_PROXY to a private proxy on AFS if needed. Renew with `voms-proxy-init -voms cms -valid 192:00` using the site tools. Never put credentials into configs. Confirm UCSD read and write access before submitting.

## Inputs and provenance

`inputs/schema.json` describes the catalog. `suu/catalog.py` checks cross-record constraints, source stage, UUID and LFN uniqueness and readiness. A file URL is the redirector plus a slash plus its absolute LFN. Override redirector in a private config. Unfiltered validate lists every status. Filters select exact sample name, DAS path or family, category and era. Requested incomplete sets fail. For a new sample supply a verified catalog record with a unique name, ordered files, original source identity, task and normalization evidence. Use `configs/signal.json --dataset Suu_M8000` only after a complete verified skim exists. Category-wide plans include every matching sample.

For the historical campaign, set BASE to the AK8 parent, SKIM to the original CRAB project parent containing crab_projects, and STATE to the private inventory directory. Regenerate from frozen evidence with the last command below. Run the earlier commands only to reconstruct evidence in a fresh private directory with access to the archives, DAS and UCSD.

~~~bash
cd "$REPO"
mkdir -p "$STATE"
python tools/history.py "$BASE/AK8_Data_2024" "$STATE"
python tools/discover.py "$SKIM" "$STATE/evidence.json"
python tools/muoneg_das.py "$STATE"
python tools/check_storage.py "$BASE/AK8_Full_Event_Condor_EOS" "$STATE"
python tools/lumis.py "$SKIM/audit_data_2024" "$STATE" --muoneg
python tools/catalog.py "$BASE" "$SKIM" "$STATE" "$STATE/catalog.json"
~~~

Append `--muoneg "$STATE/muoneg_2024_ge2lep_verified.json"` when verified. The input is keyed by exact DAS dataset. Each record needs status verified, certified_lumi_complete true, missing zero, expected count, and files with original_lfn, lfn, bytes, entries and uuid. Match all parent LFNs and the archived task timestamp. If recovery changes the layout, reconcile the recovery evidence before importing. A monitor with a different format needs conversion. Never assert certification based on file counts alone.

Prepare missing MC separately from the original private signal campaigns or the missing CRAB parent. Verify each parent and file header, preserve original signed sums and cross-section references, reconcile retries, then add the verified rows. Never use a downstream selection, a partial test, or an original unskimmed sample as ge2lep input. Null normalization metadata remains unknown. No luminosity or cross-section scaling happens here.

## Physics and privacy

`suu/selection.py` shares one 37-field Analysis schema and selector. The frozen MC selector digest is `3a26fbe394f6884aede30ab0de0c533b089227108682ae87bbfc19cb89410ef1`. Historical data comparison uses the separately pinned surviving selector. For a staged catalog file run `python tools/compare_pilot.py "$CAT" "$STAGED" "$REFERENCE" "$WORK/check"` with a trusted MC payload.zip or data selector.py. Use a fresh output per test.

Preserve event-level leading thresholds of 100 and 450 GeV. Keep original jet indices and four-vectors, use TuneP above 200 GeV, match a same-flavour PF candidate within 0.02 and lepton within 0.8, and take the hardest matched lepton per jet. The numerator sums TopbWev and TopbWmv. Add QCD, TopbWq, TopbWqq and TopbWtauhv to form the denominator. Reject invalid scores. Both tags must exceed 0.995 and wrapped separation must exceed 2. Rank once by tag product. Apply mll above 20 GeV, the ee Z veto and PuppiMET above 50 GeV. Never rerank after a veto.

`suu/triggers.py` defines the five paths and eight flags. Missing branches fail. Data uses certification, unit weights and only OS and negative same-sign controls, including private diagnostics. MC retains signed genWeight and n, sumw, sumw2. The nominal cutflow precedes ownership and deduplication. Never share receipts, diagnostic rows or event keys. Keep the local catalog private even when Git can accommodate its size.

## Collision ownership and MC weights in v2.2.0

| Channel | MC acceptance | Mandatory collision data owner |
|---|---|---|
| ee | Tee | EGamma0/1 when Tee |
| μμ | Tmu | Muon0/1 when Tmu, regardless of Tx |
| eμ | Tmu OR Tx | MuonEG when Tx, including Tmu AND Tx |
| eμ | Tmu OR Tx | Muon0/1 when Tmu AND NOT Tx |

Tmu = Mu50 OR HighPtTkMu100 OR CascadeMu100. Tee = DoubleEle33_CaloIdL_MW. Tx = Mu37_Ele27_CaloIdL_MW. All other dataset and channel combinations are rejected. Only eμ in Muon0/1 has the Tx veto. MC has no primary dataset restriction.

The v1 receipt owner is historical metadata. Recompute current ownership from the five stored HLT bits after the common pair choice. Use a separate release directory. Verify prior failures only for the same collision and designated owner. A passing nonowner with a pending MuonEG copy remains unresolved until the owner is checked. Rerun the lumi diagnostics after preparing the release-specific legacy records.

For data, group by the full (run, luminosityBlock, event) tuple. Require a passing copy from the trigger owner. Break ties by primary dataset name, input LFN and row position in ascending order. Keep Events and Analysis together from that copy. Never rank streams by reconstruction quality. Numerical differences between copies are diagnostic only. Verify the selected file against its own receipt and check global key uniqueness after readback.

A nonowner cannot rescue a rejected owner. After a private control trace verifies that the owner was in the skim and failed selection, record its evidence in owner_failures.json under the private state directory. Use legacy_tag from the corresponding checked inventory. The verified_selection_failures map uses suu.overlap.owner_token(key, family) as its key, with the trace reference, dataset and reason as its value. Never infer rejection from absence in the selected outputs. Without evidence the case stays unresolved. Full input coverage checks apply independently. Keep this file and the control traces outside Git.

MC bypasses collision deduplication. An empty weighted step contributes zero to n, sumw and sumw2. Nonempty steps retain signed weights and reject nonfinite values. This has no effect on the original normalization.

## Batch, recovery and final audit

Use a fresh private EOS run root and a fresh writable XRootD output prefix. Set EOS_RUNS, DEST and RUNTIME to these paths and the approved EOS environment.tar.gz. Example for one bounded pilot follows.

~~~bash
module load lxbatch/eossubmit
cd "$WORK"
python -c 'import json,sys; print(json.dumps(dict(json.load(open(sys.argv[1])),output=sys.argv[2])))' "$REPO/configs/background.json" "$DEST" > batch.json
RUN=$(python -m suu plan --root "$EOS_RUNS" --catalog "$CAT" --config batch.json --dataset DY_HT2500_MLL120 --pilot 1)
python -m suu submit --run "$RUN" --runtime "$RUNTIME" --dry-run
python -m suu status --run "$RUN"
~~~

For actual submission omit `--dry-run`. For a full approved sample omit `--pilot 1` when planning. Check status and condor_q, inspect holds and private reports, then repeat submit for missing tasks only. An unchanged plan reuses its campaign ID. A new release, input or config gets a different ID. After reviewing source changes run `python tools/pin.py` and repeat tests and comparisons. For a rebuilt conda-pack archive update runtime_sha256 in the private config after review.

Run `python -m suu finish --run "$RUN"` for a complete nonpilot plan. MC merges per sample with hadd. Standalone data writes only subset_control_files.json. For the 2024 migration stage the original control shards using `python tools/stage_controls.py "$STATE/old.json" "$WORK/controls"` and run `python tools/fast_legacy.py "$STATE" "$WORK/controls" "$CAT"`. A legacy_checked file records per-shard checks only. If grouping fails, diagnose with `python tools/control_report.py "$STATE" "$WORK/controls" "$CAT"`. Never publish on a failed check.

The private continuation expects settings.json (base, skim, runtime, output), setup.sh exporting MC_BASE and X509_USER_PROXY, the inventory and coverage files, legacy checks, and tests.json recording the passed release. Run `bash tools/resume.sh "$STATE" "$STATE/muoneg_2024_ge2lep_verified.json"` for preflight. Append `--launch` for the MuonEG pilot, outstanding tasks and combination. To recheck an existing complete MuonEG run use `python -m suu finish --run "$RUN" --catalog "$CAT" --combine "$STATE"`. Full combination requires the exact 2024 source set. Unresolved owners, conflicting classifications or trigger bits, unreviewed lumi gaps and incomplete receipts prevent release. Reopen both trees, verify alignment and uniqueness, and use selected_data_files.json only after successful final readback. No MC event deduplication.

