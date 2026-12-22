# Suu AK8 dilepton selection

This package selects 2024 CMS events with two lepton-matched, GloParT-tagged AK8 jets. It writes the original selected NanoAOD entries and an aligned analysis tree. Data processing is restricted to opposite-sign (OS) and negative-negative (--) controls. Simulation retains signed generator weights.

## Repository

| Path | Purpose |
|---|---|
| `suu/selection.py`, `triggers.py`, `weights.py` | Object selection, pair ranking, HLT routing and weight sums |
| `suu/core.py`, `certification.py`, `golden.json` | ROOT I/O, readback checks and certified luminosity sections |
| `suu/catalog.py`, `jobs.py`, `batch.sh`, `__main__.py` | Catalog validation, immutable plans, workers and CLI |
| `suu/overlap.py`, `finalize.py` | Ownership, deduplication and publication |
| `suu/release.py`, `pins.json` | Source integrity checks |
| `configs/`, `inputs/` | Configuration templates, catalog schema and sanitized example |
| `tests/`, `tools/`, `Snakefile` | Automated tests, utilities and an optional local pilot |

## Setup and tests

Use a full Git clone on Linux x86-64. Start in the repository root. The explicit Conda lock supplies Python 3.12, PyROOT, Coffea, Uproot and XRootD. `environment.yml` lists the main dependencies. Installing the Python package alone does not supply ROOT or CERN batch tools.

```bash
umask 077
export REPO="$PWD"
conda create -y -n suu-ak8 --file conda-linux-64.lock
conda activate suu-ak8
python -m pip install -r development.txt
export PYTHONPATH="$REPO"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -q
python -m suu --help
python -c 'from suu.release import fingerprint; print(fingerprint())'
python tools/schema.py inputs/example.json
python -m suu validate --catalog inputs/example.json
```

The example deliberately lists a missing sample. Tests use fixtures. Migration tests also need the Git object described below. Use a separate environment and import path for any other package named `suu`.

## Inputs and configuration

Use a private 2024 catalog matching `inputs/schema.json`. The upstream two-lepton skim requires at least two electrons or muons with raw pT > 25 GeV and |η| < 2.5 or 2.4 respectively. Keep the NanoAOD branches listed in `suu/core.py` as `REQUIRED`, including PF links, GloParT probabilities, HLT and event flags. MC requires `genWeight`. Data must omit it.

- Set `schema_version` to 1, `year` to 2024, and provide `skim`, a `root://` redirector and a `samples` mapping keyed by sample name.
- Each sample needs a unique source, processing version, family, type, `stage: ge2lep`, provenance and file inventory. Data also needs the matching Run2024C–I era and DAS identity.
- Mark a sample `verified` only after confirming coverage. Its positive `expected` count must match the file list. Each file needs a unique `lfn`, task, byte size, entry count and unique ROOT UUID. LFNs must contain `/nano_skims_leptons_ge2/` or, for recovered data with `original_lfn`, `/recovered_ge2lep/`.

Example local data configuration with a working-directory-relative output

```json
{"type": "data", "mode": "controls", "output": "./private-output"}
```

Use `configs/background.json` or `configs/signal.json` for MC. The CLI accepts an optional redirector override in the config. Batch jobs also require the runtime archive digest.

## Physics selection

All momenta and masses below are in GeV. Data must pass the pinned golden JSON. Require at least one trigger below and all eight flags in `suu/triggers.py`.

1. **Leptons.** Require at least two reconstructed leptons. Prefilter muons at raw pT > 53 and electrons at pT > 36. For muons above 200 multiply pT by `tunepRelPt`. Require pT > 55, with at least one selected lepton above 100. Muons need |η| < 2.4 and `highPtId == 2`. Electrons need |η| < 2.5 and `mvaNoIso_WP90`. Exclude 1.44 < |η| < 1.57 for electrons.
2. **AK8 jets.** Require at least two FatJets with pT > 300 and |η| < 2.4, including one above 450. Require `neHEF < 0.99`, `neEmEF < 0.90`, `nConstituents > 1`, `chHEF > 0.01` and `chMultiplicity > 0`.
3. **Matching.** A lepton must lie within ΔR < 0.8 of the jet and ΔR < 0.02 of a same-flavor PF candidate linked through `FatJetPFCand` to that original jet index. Keep the highest-pT matched lepton per jet. Require two matched jets.
4. **Tagging and ranking.** Use the six `FatJet_globalParT3_*` probabilities below. Each must be finite and in [0, 1], with positive denominator.

```text
pTop = TopbWev + TopbWmv
D = pTop / (pTop + QCD + TopbWq + TopbWqq + TopbWtauhv)
```

Require |Δφ| > 2 radians and **D > 0.995 on both jets**. Choose the eligible pair maximizing D₁ × D₂ across all charges. The 100 and 450 thresholds apply to the event before ranking. The winning pair need not contain the leading objects.

**Controls and event cuts.** Blind positive-positive data immediately after ranking, without choosing another pair. Require mℓℓ > 20, veto 76 < mℓℓ < 106 for ee, require PuppiMET pT > 50 and apply the channel trigger.

### Triggers and ownership

The names below omit the NanoAOD `HLT_` prefix.

- **M** = `Mu50` OR `HighPtTkMu100` OR `CascadeMu100`
- **E** = `DoubleEle33_CaloIdL_MW`
- **X** = `Mu37_Ele27_CaloIdL_MW`

| Channel | Passing condition | Data owner |
|---|---|---|
| ee | E | EGamma0 or EGamma1 |
| μμ | M | Muon0 or Muon1 |
| eμ | M, including M and X | Muon0 or Muon1 |
| eμ | X and no M | MuonEG |

Reject all other combinations. MC uses the same channel triggers without dataset ownership. MC modes are `all`, `OS`, `--` and `++`.

For data, group copies by `(run, luminosityBlock, event)`. Channel, sign, owner and all five trigger decisions must agree. Keep the first passing designated owner copy by primary dataset name, input LFN and row position. Exclude groups with a verified owner-selection failure or verified upstream owner absence. Insufficient evidence blocks finalization. Never promote a nonowner copy.

## Local pilot

Use a valid CMS proxy, XRootD access and scratch space for the input and selected copy. Set `CAT` to a private catalog and `SAMPLE` to one verified data sample name. Run the following blocks in the same Bash session.

```bash
: "${CAT:?Set the absolute catalog path}" "${SAMPLE:?Set a data sample name}"
WORK=$(mktemp -d)
cd "$WORK"
python "$REPO/tools/schema.py" "$CAT"
python -m suu validate --catalog "$CAT" --category data --dataset "$SAMPLE"
python -m suu local --catalog "$CAT" --config "$REPO/configs/data.json" \
  --root "$WORK/runs" --dataset "$SAMPLE" --pilot 1 --dry-run
```

Remove `--dry-run` to process one file per matching dataset. Repeating the same local command reuses successful receipts. Pilot plans cannot publish.

## CERN HTCondor

Use a fresh, private EOS directory `EOS_RUNS`, a fresh writable XRootD prefix `DEST` and a reviewed Conda-pack archive `RUNTIME` named `environment.tar.gz` on EOS. The worker checks its SHA-256, activates it and runs `conda-unpack`. The example verifies the digest pinned in the template. For a different reviewed archive, point the snippet at a private template with its reviewed digest.

```bash
module load lxbatch/eossubmit
export X509_CERT_DIR=/cvmfs/grid.cern.ch/etc/grid-security/certificates
voms-proxy-info -timeleft
: "${EOS_RUNS:?Set EOS run root}" "${DEST:?Set fresh root:// prefix}" "${RUNTIME:?Set archive path}"
export DEST RUNTIME
python - <<'PY'
import hashlib, json, os
from pathlib import Path
cfg = json.loads((Path(os.environ["REPO"]) / "configs/data.json").read_text())
with open(os.environ["RUNTIME"], "rb") as f:
    if hashlib.file_digest(f, "sha256").hexdigest() != cfg["runtime_sha256"]:
        raise SystemExit("Runtime digest mismatch")
cfg["output"] = os.environ["DEST"]
Path("batch.json").write_text(json.dumps(cfg))
PY
RUN=$(python -m suu plan --category data --catalog "$CAT" \
  --config batch.json --root "$EOS_RUNS")
python -m suu submit --run "$RUN" --runtime "$RUNTIME" --dry-run
```

Check `plan.json` for full scope, all five families and the expected inventory. Submit dry runs write task and submission files and query the scheduler. Use separate local and batch run roots. The CLI submits all pending tasks together. Check scheduler limits before using it for large campaigns.

```bash
# Submit only after reviewing the plan and dry run.
python -m suu submit --run "$RUN" --runtime "$RUNTIME"
python -m suu status --run "$RUN"
condor_q -constraint "SuuCampaign==\"${RUN##*/}\"" -totals
```

Use `python -m suu status --run "$RUN" --offline` for receipts alone. Inspect failures and holds before repeating submission. Only missing tasks outside the active queue are eligible. Once every input has succeeded and the queue is empty, finalize the run.

```bash
python -m suu finish --run "$RUN"
```

If blocked, inspect `control_audit.json` and private `owner_failures.json` when present. Rechecking data invalidates previous manifests and cutflow before validation. Keep the run directory private.

For fresh data runs, repeat `--owner-input` for each candidate owner skim task ID from `plan.json`. A verified selection failure requires a matching collision key and trigger decisions in a verified input. Replay must reproduce the receipt and reject the collision.

```bash
python -m suu finish --run "$RUN" --owner-input "$TASK_ID"
python -m suu finish --run "$RUN" --owner-input "$TASK_ID" --verify-upstream
```

Only full data runs can verify upstream absence. Live DBS queries via `dasgoclient` must cover every owner stream, match the planned original file inventory and agree on run and lumi coverage. Check every candidate skim and scan each corresponding official NanoAOD file for the full collision key. File sizes, entry counts and lumi coverage must match DBS, with no matching key. Skim absence alone is insufficient. Each retry replays saved task IDs. Repeat `--verify-upstream` to recheck upstream evidence.

## Outputs and limitations

- `reports/*.json` holds per-input receipts. ROOT files pair original `Events` with entry-aligned `Analysis` containing source references, leptons, jet indices and scores, masses, MET, channel, charge and weight. Empty data selections have no ROOT URL.
- Full data finalization verifies readback and global uniqueness, reuses intact shards and writes cleaned copies where needed. Use `selected_data_files.json` for analysis. Filtered nonpilot data plans write `subset_control_files.json`.
- `data_cutflow.json` gives raw OS and -- counts from ranked pair through channel trigger before ownership and deduplication, reconciliation and unique yields. Data weights are one.
- MC bypasses collision deduplication. Receipts store `n`, signed `sumw` and `sumw2` by stage under `pre_ownership_pre_dedup`. Finalization uses `hadd` per dataset and writes `selected_mc_files.json`. Preserve original pre-skim generator sums separately. Cross sections and integrated luminosity are external inputs. No normalization is applied here.

## Historical migration

`suu/legacy.py` and the history, staging, comparison and resume tools support archived workflows. They require private provenance or previous releases. The migration tests use `git archive` on commit `f8ef63ca38b0de3f6f0d02b2ba8d375c578a5a5e`. A source ZIP or shallow clone may lack it. Fresh campaigns use the workflow above.
