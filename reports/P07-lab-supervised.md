# Report — P07 Dataset e training supervisionato

Branch: `p07-lab-supervised` (from `main` @ `dc67e1e`, after the P06 merge
`5aba5e5`)
Implementer: coding agent (P07)
Date: 2026-12-01 (revision R2)
Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Encoder:
`asso-canonical@0.1.0` (spec SHA-256 `3f7b0fac…cf918`) · Baselines:
`asso-baselines-0.2.0` · RNG: `asso-splitmix64-1.0.0` · Dataset:
`asso-imitation-0.3.0` / container `asso-dataset-0.3.0` · NumPy trainer:
`asso-numpy-train-0.2.0` · PyTorch trainer: `asso-torch-train-0.2.0` ·
Comparison: `asso-lab-compare-0.1.0` · Format: `asso-format-0.1.0` · Paired
dev harness: `asso-paired-dev-0.2.0`.

**Status: WAITING_INDEPENDENT_REVIEW.** This report records evidence; it does
**not** declare PASS. History: first submission `7fe3c3a` → review **FAIL**
(B1, B2, N1–N3); rework R1 `b86f249`/`61a1ea7` → re-check **FAIL** (B2/N1/N2
closed, **B1 open**: samples not bound to the claimed deal, N3 partial);
this revision R2 closes B1 and N3 and awaits the independent re-check.
ADR-0009 revisions R1/R2 are Proposed.

## Context

P04 (baselines, ADR-0006) and P05 (runtime/`.asso`, ADR-0007) are APPROVED
and merged. P07 builds the supervised path: datasets from the baselines,
splits per smazzata, the didactic NumPy network, the optional PyTorch model
and export to `.asso`. No engine, protocol, SDK or runtime file was touched.

## Review history and reworks

| Round | Reviewed HEAD | Verdict | Findings |
|---|---|---|---|
| Review | `7fe3c3a` | FAIL | B1 labels vs deals; B2 caller-side comparison; N1–N3 |
| Re-check 2026-12-01 | `61a1ea7` (rework `b86f249`) | FAIL | B2, N1, N2 closed; **B1 open** (metadata vs data); N3 partial |
| R2 (this revision) | pending | — | `verify_hand_trace`; dataset `0.3.0`; N3 hash basis |

### R2 — B1: the samples must be the deal's play, not just its label

Re-check reproduction (`docs/review/P07-lab-supervised.md`): keep hand 5's
correct `seed=4`, `hand_number=5`, `deal_id` and `hand_key`, replace only its
samples with copies of hand 1's; construction, digest, save, load and a split
accepted it, and a NumPy epoch ran with **40 identical decisions** on both
sides while the trainer reported no deal overlap. The metadata check compared
metadata with metadata; the data itself was never verified.

Correction (`src/asso/lab/dataset.py`, ADR-0009 revision R2):

- **`verify_hand_trace(hand)`** replays the recorded actions from the seeded
  deal (`deal_hand(BaselineRandom(seed), hand_number)`), rebuilds each
  observation with `asso.protocol.observe`, re-encodes it with the official
  encoder and requires **byte-identical candidate ids and rows** for every
  decision, in the order the hand was played (each acting seat consumes its
  own decisions chronologically). Missing, extra, reordered or foreign
  decisions raise `DatasetError`.
- It runs in **`DatasetHand.__post_init__`**, the single construction point of
  every hand: generation, public construction, `dataclasses.replace`, the
  container reader and the trainers (splits reuse verified hand objects) all
  refuse a hand whose rows belong to another deal. The binding holds by
  construction, not by an optional check.
- **Version bump** to `asso-imitation-0.3.0` / `asso-dataset-0.3.0`: the
  acceptance contract changed, so `0.2.0` files (which cannot prove the
  binding) are refused by the version check. Trainers stay `0.2.0` (their
  record format is unchanged; they pin the dataset digest).
- **Cost**: one extra replay+encode pass per hand — 200-hand generation
  52.5 s → 66.9 s; load/verify the same order (~0.07 s/hand). Accepted and
  documented.
- **Not policed** (as the reviewer required): coincidental equality of
  individual rows between genuinely different deals. Only the rows of the
  claimed deal's real play can pass, so feature coincidences stay legal while
  a copied smazzata cannot be relabelled into a split.

Regressions (`tests/test_lab_dataset.py`, six new): whole-hand copy with valid
metadata rejected; one swapped decision rejected; missing/extra decisions
rejected; the container round-trip path rejects the copy; a genuine hand is
accepted (`verify_hand_trace` public helper); the trainer only ever sees
verified hands with disjoint deal ids. The reviewer's re-check probe is
reproduced in `experiments/p07/reviewer_probes.py` asserting rejection at
construction **and** after save/load.

### R1 (closed in the previous round) — B2, N1, N2

B2: the public comparison runs the supplied `.asso` in `IsolatedScorer` with
the effective budget, strict by default, `--diagnostic` opt-in, owned and
closed on every path, failing closed on timeout, with `ExecutionFacts`
recorded. N1: environment fingerprint in the log, excluded from the run
digest, time-budget reproducibility conditional on the completed epoch count.
N2: `NumPyMlp.layers()` returns detached copies. All three were confirmed
resolved by the re-check.

### N3 — evidence hygiene (basis now explicit)

The artefact hashes below are computed over the **committed blobs**
(`git cat-file blob :<path>`, i.e. the LF-normalised repository content), not
over the Windows working-tree bytes; the basis is stated so a reviewer can
reproduce it on any platform. The stale step-document hash and the stale
"pending push" note of the previous report are replaced by the published
state and the CI run below.

## Commands run (Windows 11, CPython 3.14.0, torch 2.15.0+cpu)

```
.venv/Scripts/python -m pytest
  -> 798 passed, 4 skipped in 293.42s
     (720 before this step; 4th skip = the Linux-only strict-comparison test)

.venv/Scripts/python -m pytest tests/test_lab_*.py
  -> 78 passed + 1 Linux-only skip
     (dataset 28, numpy 21, torch 8, cli 7, compare 10 (+1 skipped),
      layering 4)

.venv/Scripts/python -m ruff check .          -> All checks passed!
.venv/Scripts/python -m ruff format --check . -> 105 files already formatted
.venv/Scripts/python -m mypy                  -> Success: no issues found in 103 source files

.venv/Scripts/python experiments/p07/reference_run.py
.venv/Scripts/python experiments/p07/reviewer_probes.py
  -> both complete (evidence below)
```

## Dependency inventory (lab extra, exact pins)

```
torch==2.15.0+cpu   filelock==4.3.2   fsspec==2026.9.0   Jinja2==3.1.6
MarkupSafe==3.0.4   mpmath==1.3.0     networkx==3.7      setuptools==84.2.1
sympy==1.14.0       numpy==2.5.5      onnx==1.23.2       onnxruntime==1.32.0
protobuf==7.36.2    ml_dtypes==0.7.0  flatbuffers==25.12.19
packaging==26.4     typing_extensions==4.16.0
```

No base dependency; the `+cpu` local version needs
`--extra-index-url https://download.pytorch.org/whl/cpu` (`TORCH_INSTALL_HINT`).
Wheels verified for Linux `manylinux_2_28_x86_64` and Windows `win_amd64`,
cp312 and cp314.

## Secret scan

Local: `tests/test_secrets.py` (regex scan of every tracked text file) —
passed. CI: the gitleaks job is green in every run listed below. No secret
material was added.

## CP07 evidence (revision R2)

### Dataset

200 hands, teacher `classic`, deal seeds 1000..1199:

```
version    asso-imitation-0.3.0 / container asso-dataset-0.3.0
decisions  8000      rows 44003      file 652694 bytes
digest     4d1a0dfaa4048bbb6e6b6ee850c9d0b77bdfba5dbdb69a7601ac34384a91fee3
generation 66.86 s   regeneration 36.82 s (identical digest)
deal ids   200 distinct; every hand's rows replayed and re-encoded on load
```

Pinned fixture (`seeds (0,1,2,3)`, 160 decisions / 880 rows):
`980aec06ea15afb6da970aded853e3a976302128bd6e8b0e31231ef5ed9a1c95`.

### Split

160 train / 40 validation hands, `split_overlap: []`; the run record carries
the hand-key lists **and** the deal-id lists, and `TrainResult` refuses a
split that shares a deal.

### Training (NumPy, `asso-numpy-train-0.2.0`)

ReLU MLP 257→64→32→1, plain SGD, lr 0.1, batch 64, seed 0, 20 epochs, 5.38 s:

| epoch | train loss | val loss | val accuracy |
|---|---|---|---|
| 1 | 1.144400 | 0.786854 | 0.7506 |
| 20 | 0.026422 | 0.117558 | 0.9638 |

Run digest `a278c0a75b88a0e05488b77394beca2ff4df00371b1a7a0aeef0da66e1a48e60`,
weights `d41686a8bdb30fd597b210700c3736b0466ccedbc112061d63b6ed44569abfaf`
(identical to both previous rounds: R2 changed the dataset contract, not the
optimisation). The log carries the environment fingerprint.

PyTorch (`asso-torch-train-0.2.0`), same architecture/split, Adam lr 0.001,
batch 64, seed 0, 4 epochs, 9.79 s: train 1.1118 → 0.1930, val 0.5666 →
0.1613, accuracy 0.863 → 0.961; run digest
`3e2de689851a1086f56e012649c9240291a0471b57c2d9d626848e62fc0e7405` with a
bit-identical repeat run (`repeat_identical: true`).

Gradient check (analytic vs central differences, float32, `h=0.05`,
`rel=5e-2, abs=2e-4`) passes; the NumPy forward matches the builder graph
within the P05 parity tolerance on both backends.

### Exported packages

`validate_package` (diagnostic on win32; strict is Linux-only, ADR-0007):

```
NumPy model   valid: true, certified: false (diagnostic), errors: []
              bytes 72138  archive 5ef594c2ef41aa040ba3db5c2e7b077a63544ea008cdf7e091e49be4b4161744
              model b1e6b7ed76933019a27eb789c316619c412d80cbce8cfd95842385b964270e5e
              Gemm 3, Relu 2, Reshape 1 — 18 625 parameters, opset 17
              parity 80 observations / 449 rows, max_abs_diff 1.53e-05,
              argmax agreement 1.0, within tolerance
              40 legal moves in an isolated worker
strict_mode   valid false — IsolationUnavailable on win32 (documented)
torch model   valid: true, parity max_abs_diff 5.72e-06, 40 isolated moves
```

Conformance: NumPy model PASS on 6 hands / 240 decisions, torch model PASS on
4 hands / 160 decisions (`require_deterministic=True, require_stateless=True`).

### Comparison with Random and Classic (descriptive, contained)

Development seeds 100..131 (32 deals × 2 orientations = 64 hands per pairing),
executed in the isolated ONNX worker:

| opponent | W | D | L | mean diff | comparison digest | execution |
|---|---|---|---|---|---|---|
| random | 63 | 0 | 1 | +6.703 | `466bdd04…f400fa` | onnx worker, diagnostic (win32), 100 ms / 512 MiB |
| classic | 27 | 7 | 30 | −0.047 | `6cfd502c…91efee` | onnx worker, diagnostic (win32), 100 ms / 512 MiB |

Zero caller-side model calls (asserted). **No playing-strength claim**: these
are development numbers; the official protocol (frozen budget, CIs,
permutation tests, reserved seeds, ratings) is P10, and no tuning was done on
any evaluation set.

## Reviewer probes reproduced (original + re-check)

```
PYTHONPATH=. .venv/Scripts/python experiments/p07/reviewer_probes.py

B1 seed alias             REJECTED: seed must be < 2**64, got 18446744073709551616
B1 normal split           hand keys disjoint: True | duplicate decisions: 0
B1 renamed clone          REJECTED: duplicate deal identity (same smazzata twice)
B1 copied hand            REJECTED: candidate moves of pos1 at move 1 do not match
                          the deal (rows copied?)
B1 copied hand (loaded)   REJECTED: (same binding through the container path)
B1 genuine split          duplicate decisions: 0 | deal overlap: 0
B2 containment            caller pid 124412 | worker pid 129964
                          | caller-side model calls 0 | completed hands 2
B2 timeout                FAILED CLOSED in 1.39s: worker exceeded 1 ms
all reviewer probes hold on the reworked tree
```

The B2 probe keeps the reviewer instrumentation (a 25 ms sleep injected into
`NumpyBackend.score`): on this tree that patch is never reached because the
graph runs in the worker process.

## Limits and known constraints

- **Strict isolation is Linux-only** (ADR-0007); on Windows the comparison is
  diagnostic (separate process, budgets enforced, not certified) or fails
  closed under strict. CI runs the strict tests on Linux.
- **Trace verification costs one replay+encode pass per hand** (~0.07 s/hand;
  200-hand generation 66.9 s, load the same order). A hand object is verified
  once and splits reuse it.
- **`0.2.0` datasets are refused** by the new version check; regenerate with
  `python -m asso.lab generate`.
- **Reproducibility is environment-scoped** and conditional on the same
  completed epoch count; the environment fingerprint is audit data, not part
  of the digest.
- **Development comparison is not the official protocol**; not admissible for
  selection decisions.
- **The dataset container is local**, not an exchange format: the reader is
  strict and pickle-free, but `.asso` remains the only untrusted-artifact
  boundary.
- **Torch install needs the extra index**; offline labs use the NumPy path.
- **Batch flattening re-copies rows** per mini-batch (fine at this scale).
- **No hyper-parameter search**; the metrics are one declared configuration.
- **`--timeout-ms` can only tighten**; a relaxing value is a `LabError`
  (CLI exit 1).

## CI

| Run | Commit | Result |
|---|---|---|
| `46493557507` | `6924d8d` | success (Quality 3.12/3.14, Secret scan, inventory) |
| `46494439690` | `0c9d59f` | success |
| `46495174624` | `7fe3c3a` | success |
| `46511214648` | `16f0152` (rework tree `b86f249`) | success |
| `46587692086` | `61a1ea7` | success (verified by the reviewer) |
| `46601484389` | `40fecec` (main: merge + reviewer PASS record + human gate) | **success** (Quality 3.12/3.14, Secret scan, inventory) |

Earlier versions of this report carried a "pending push" note; the branch is
published (the reviewer fetched `61a1ea7` from origin), so that note is gone.

### Push status (R2) — resolved

The R2 implementation commit is **local only**: `git push` now fails with
`could not read Username for 'https://github.com'` and
`git credential fill` blocks waiting for an interactive prompt, i.e. the
`manager` credential helper has no cached credential in the implementer
environment (`git ls-remote` still works, so read access is anonymous).
`origin/p07-lab-supervised` is therefore at the reviewer's re-check commit
`5f9ef55`; the operator must push `3b08198` (R2) and this docs commit, then
record the exact-HEAD CI run. Nothing else is pending: the suite and both
experiment scripts were run locally on the committed tree.

## Artefacts (committed blobs, LF-normalised; basis stated for N3)

| File | SHA-256 (16) | Lines |
|---|---|---|
| `src/asso/lab/__init__.py` | 2e18bd8aaa4190f6 | 138 |
| `src/asso/lab/__main__.py` | 02df72104845505d | 283 |
| `src/asso/lab/compare.py` | d4840dc485fecf1b | 252 |
| `src/asso/lab/dataset.py` | c6a29eaaf5bf1c36 | 984 |
| `src/asso/lab/errors.py` | d6eea320a842d26f | 34 |
| `src/asso/lab/export.py` | 106ca08b5ee6c810 | 195 |
| `src/asso/lab/numpy_net.py` | 34698737c1356ce6 | 361 |
| `src/asso/lab/numpy_train.py` | 01c1819c8907a942 | 97 |
| `src/asso/lab/torch_train.py` | 3c25645a9d2d0203 | 215 |
| `src/asso/lab/train.py` | 36ebb1b7cccd6038 | 360 |
| `tests/test_lab_dataset.py` | 7aec95d5f376996f | 535 |
| `tests/test_lab_numpy.py` | 16810f7428caf662 | 418 |
| `tests/test_lab_torch.py` | 11661b9c2a1e9233 | 192 |
| `tests/test_lab_cli.py` | fb87cc4beda821fb | 289 |
| `tests/test_lab_compare.py` | 87919f6f127bedcb | 223 |
| `tests/test_lab_layering.py` | 33d8afdb8887dc2e | 85 |
| `experiments/p07/reference_run.py` | cfe6dc56fe7b34a8 | 303 |
| `experiments/p07/reviewer_probes.py` | 00e36afaca9fc356 | 223 |
| `docs/ADR/0009-lab-datasets-and-training.md` | c13378ee7e41a089 | 321 |
| `docs/steps/P07-lab-supervised.md` | 38d710c25318a4d2 | 217 |

(Run/weights/archive digests are in the CP07 section; generated binaries —
`.assodset`, `.asso` — are gitignored and regenerated byte-identically by the
reference script.)

## Review checklist for the re-check

1. Re-run the five quality commands and both experiment scripts; compare the
   digests above.
2. Run the reviewer's re-check probe: the copied-hand hand must be rejected at
   `dataclasses.replace`, and the same must hold after save/load.
3. Confirm the binding runs in `DatasetHand.__post_init__` (single
   construction point) and that splits/trainers only see verified hands.
4. Confirm dataset/container versions are `0.3.0` and that `0.2.0` files are
   refused; verify the pinned fixtures.
5. Re-verify N3: hashes are of committed blobs (LF), the step-doc hash is
   current, and no stale push note remains.
6. Check no scope drift: engine/protocol/SDK/runtime untouched; changes
   confined to `src/asso/lab/`, tests, experiments, docs, CI install line and
   the `lab` extra.
7. Decide ADR-0009 revisions R1/R2 (dataset/trainer identities, optional torch
   closure, reproducibility boundary, contained comparison, trace binding) —
   human sign-off required.
