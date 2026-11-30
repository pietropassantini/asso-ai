# Report — P07 Dataset e training supervisionato

Branch: `p07-lab-supervised` (from `main` @ `dc67e1e`, after the P06 merge
`5aba5e5`)
Implementer: coding agent (P07)
Date: 2026-11-30
Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Encoder:
`asso-canonical@0.1.0` (spec SHA-256 `3f7b0fac…cf918`) · Baselines:
`asso-baselines-0.2.0` · RNG: `asso-splitmix64-1.0.0` · Dataset:
`asso-imitation-0.1.0` / container `asso-dataset-0.1.0` · NumPy trainer:
`asso-numpy-train-0.1.0` · PyTorch trainer: `asso-torch-train-0.1.0` ·
Format: `asso-format-0.1.0` · Paired dev harness: `asso-paired-dev-0.2.0`.

**Status: WAITING_INDEPENDENT_REVIEW.** This report records evidence; it does
**not** declare PASS. The PASS belongs to the independent reviewer and the
approval to the human gate (ADR-0009 is Proposed).

## Context

P04 (baselines, ADR-0006) and P05 (runtime/`.asso`, ADR-0007) are APPROVED
and merged, so P07's dependencies are satisfied. P07 builds the supervised
path of the course: datasets from the baselines, splits per smazzata, the
didactic NumPy network, the optional PyTorch model, and export to `.asso`.
No engine, protocol or SDK file was touched.

## What was done

- `src/asso/lab/` (new package, 9 modules ≈ 1 200 lines):
  `dataset.py` (contract, container, split, flatten), `numpy_net.py`
  (MLP + manual backprop + losses), `numpy_train.py`, `torch_train.py`,
  `train.py` (config/record/digests), `export.py`, `compare.py`,
  `errors.py`, `__init__.py` (lazy torch wrapper), `__main__.py` (CLI).
- `pyproject.toml`: new `lab` extra with exact pins for `torch==2.15.0+cpu`
  and its closure; mypy override for torch's missing type information. **No
  base dependency added.**
- `.github/workflows/ci.yml`: `pip install -e ".[dev,lab]"
  --extra-index-url https://download.pytorch.org/whl/cpu` in Quality and
  inventory jobs, so the torch path is exercised on Linux for 3.12 and 3.14.
- `experiments/p07/reference_run.py`: the reproducible reference run behind
  the numbers below.
- Tests: 6 new files, 55 tests. Docs: ADR-0009 (Proposed), step doc,
  README usage section, BACKLOG.

## Commands run (local, Windows 11, CPython 3.14.0, torch 2.15.0+cpu)

```
.venv/Scripts/python -m pip install -e ".[dev,lab]" \
    --extra-index-url https://download.pytorch.org/whl/cpu
  -> torch 2.15.0+cpu, filelock 4.3.2, fsspec 2026.9.0, jinja2 3.1.6,
     MarkupSafe 3.0.4, mpmath 1.3.0, networkx 3.7, setuptools 84.2.1,
     sympy 1.14.0; `pip check` -> "No broken requirements found."

.venv/Scripts/python -m pytest
  -> 775 passed, 4 skipped in 215.65s
     (baseline before this step: 720 passed, 3 skipped; +55 tests, +1 skip
      is the pre-existing Linux-only set, unchanged)

.venv/Scripts/python -m pytest tests/test_lab_*.py
  -> 55 passed in 23.04s
     (dataset 17, numpy 19, torch 10, cli 6, compare 3, layering 4)

.venv/Scripts/python -m ruff check .
  -> All checks passed!

.venv/Scripts/python -m ruff format --check .
  -> 104 files already formatted

.venv/Scripts/python -m mypy
  -> Success: no issues found in 103 source files

.venv/Scripts/python experiments/p07/reference_run.py
  -> dataset, training, package, conformance, comparisons, torch (below)
```

Skipped tests (unchanged, platform-scoped, not P07):
`test_runtime_server.py:902`, `test_runtime_worker.py:209/230/387` — all
"strict certified isolation is Linux-only" / seccomp `/proc` checks.

## Dependency inventory (lab extra, exact pins; `pip freeze` excerpt)

```
torch==2.15.0+cpu   filelock==4.3.2   fsspec==2026.9.0   Jinja2==3.1.6
MarkupSafe==3.0.4   mpmath==1.3.0     networkx==3.7      setuptools==84.2.1
sympy==1.14.0       numpy==2.5.5      onnx==1.23.2       onnxruntime==1.32.0
protobuf==7.36.2    ml_dtypes==0.7.0  flatbuffers==25.12.19
packaging==26.4     typing_extensions==4.16.0
```

Wheels verified for Linux (`manylinux_2_28_x86_64`) and Windows
(`win_amd64`) on cp312 and cp314 from the official PyTorch CPU index; the
`+cpu` local version requires `--extra-index-url`, which is why the install
command is part of the contract (and why `TORCH_INSTALL_HINT` exists).

## Secret scan

Local: no gitleaks binary is installed in this environment, so the local
check is `tests/test_secrets.py` (regex scan of every tracked text file,
patterns built by concatenation so the test file itself stays clean):
`pytest tests/test_secrets.py` -> passed.

CI: the branch `p07-lab-supervised` was pushed and CI run
[`46493557507`](https://github.com/pietropassantini/asso-ai/actions/runs/46493557507)
on `6924d8d` is **success** in all four jobs — Quality 3.12, Quality 3.14,
`Secret scan` (gitleaks) and `Dependency inventory` (`pip check` clean). No
secret material, token or key was added by this step (the new files contain
only code, docs and numeric constants).

## CI (branch `p07-lab-supervised`, commit `6924d8d`)

| Job | Result |
|---|---|
| Quality (Python 3.12) | success — Install `.[dev,lab]`, Ruff lint, Ruff format, mypy, pytest |
| Quality (Python 3.14) | success — same steps |
| Secret scan (gitleaks) | success |
| Dependency inventory | success |

The Linux runs are the ones that exercise the torch path (installed from
`https://download.pytorch.org/whl/cpu`) **and** the strict-isolation tests
that are skipped on Windows, so the torch trainer, the layering rules and
the strict worker checks are all covered by CI.

The follow-up docs commit `0c9d59f` (this report, step doc, backlog) also
ran: CI run `46494439690` -> **success** in all four jobs (Quality 3.12,
Quality 3.14, Secret scan, Dependency inventory).

## CP07 evidence

### Zero overlap between splits

`ImitationDataset.split(val_fraction, seed)` shuffles hand keys with the
frozen `BaselineRandom` stream and slices, so a deal is entirely on one
side. Asserted in `tests/test_lab_dataset.py`:
`test_split_has_zero_overlap_full_coverage_and_determinism` checks hand-key
disjointness, full coverage, determinism per seed, and — on the decision
triples `(hand_key, seat, move)` — that no decision appears on both sides;
`test_split_keeps_at_least_one_hand_per_side` and
`test_split_rejects_bad_arguments` cover the boundary cases;
`DatasetConfig` rejects duplicate deal seeds (without that, hand-level
disjointness would be nominal).

Reference run: 200 hands, split 160 train / 40 validation,
`"split_overlap": []`.

### Loss and metrics recorded

The training log (CLI `<out-model>.train.json`, or
`experiments/p07/reference-run.json`) is `TrainResult.to_dict()` plus the
run digest: versions, full `TrainConfig`, dataset digest, both hand-key
lists, every epoch's `train_loss`/`val_loss`/`val_accuracy`,
`weights_sha256`, `stopped_early` and `elapsed_s`. The model card renders
the same table.

NumPy trainer (`asso-numpy-train-0.1.0`), ReLU MLP 257→64→32→1, plain SGD,
lr 0.1, batch 64 decisions, seed 0, 20 epochs, 5.44 s:

| epoch | train loss | val loss | val accuracy |
|---|---|---|---|
| 1 | 1.144400 | 0.786854 | 0.7506 |
| 20 | 0.026422 | 0.117558 | 0.9638 |

(monotone-ish decrease; the full curve is in `reference-run.json`.)

PyTorch trainer (`asso-torch-train-0.1.0`), same architecture and split,
Adam lr 0.001, batch 64, seed 0, 4 epochs, 12.82 s:

| epoch | train loss | val loss | val accuracy |
|---|---|---|---|
| 1 | 1.111841 | 0.566628 | 0.8631 |
| 4 | 0.193033 | 0.161309 | 0.9606 |

Reproducibility (environment-scoped, ADR-0009):
NumPy run digest `6fc4bf864ea3719d6cf8353d05f200749ae6925582edf51393e0915b7e0930c8`,
weights `d41686a8bdb30fd597b210700c3736b0466ccedbc112061d63b6ed44569abfaf`
(identical on re-run, `test_train_numpy_is_deterministic_in_process`);
torch run digest `2550b76f8e3f7812c9695bc91b8079ab9028d08925594e846607b5cf0d5592dc`
with `repeat_identical: true` (a second identical run reproduced the digest
and weights `3a914690…7a40`).

Gradient verification (day-4 checkpoint,
`test_gradient_check_with_finite_differences`): analytic gradients vs
central differences (`h = 0.05`, float32, `rel=5e-2, abs=2e-4`) pass on all
five feasible probes of a `257→4→1` tanh network. The `NumPyMlp` forward
matches the ONNX builder graph within the P05 parity tolerance for both
backends (`test_forward_matches_builder_graph_within_parity`).

### Exported model plays legally

`validate_package` (diagnostic mode on win32; strict is Linux-only per
ADR-0007) on `supervised-classic-200-numpy.asso`:

```
valid: true      certified: false (diagnostic)      errors: []
bytes 72134      archive_sha256 c38cb5246d983768b2f8c298811e2345d41e496c8c40dd91efc90e6b37b5c187
model sha256      b1e6b7ed76933019a27eb789c316619c412d80cbce8cfd95842385b964270e5e
operators         Gemm 3, Relu 2, Reshape 1    parameters 18625   opset 17
parity            80 observations / 449 rows, max_abs_diff 1.53e-05,
                  argmax agreement 1.0, within_tolerance true
play              40 moves in an isolated worker, final digest 2e99fe95…efdcb
strict_mode       valid false — IsolationUnavailable: strict isolation
                  unavailable on win32 (expected, documented; not a P07 defect)
```

`check_agent(package_agent_factory(data), seeds=0..5,
require_deterministic=True, require_stateless=True)` -> PASS, 6 hands, 240
decisions, no failures (the adapter never substituted a move). Torch model:
PASS on 4 hands / 160 decisions, parity `max_abs_diff` 5.72e-06, play digest
`2e99fe95…efdcb` (identical to the NumPy model's smoke hand — same seed,
same isolated player).

### Comparison with Random and Classic (descriptive only)

`development_comparison` / `asso-paired-dev-0.2.0`, development seeds
100..131 (32 deals × 2 orientations = 64 hands per pairing), model on seats
1/3 then 2/4:

| opponent | W | D | L | mean diff (model − opponent) | digest |
|---|---|---|---|---|---|
| random | 63 | 0 | 1 | +6.703 | `7184de057694f91eedc7e0b86a1abcca38a4c0d3c71a2c8df40f5913dc27cae1` |
| classic | 27 | 7 | 30 | −0.047 | `cf4daae6aaec93f399a1c41cabeefec36f577c74fdb171c8d0f41a74628361a4` |

**No playing-strength claim is made.** These are development numbers on
development seeds with a 6.4k-decision imitation dataset; they show that the
exported model plays legally and that the harness works, not that it is
stronger than any baseline. The official protocol (frozen budget, CIs,
permutation tests, reserved seeds, ratings) is P10; no tuning was done on any
evaluation set.

## Dataset reference artifact

200 hands, teacher `classic`, deal seeds 1000..1199:

```
decisions  8000      rows 44003      file 642165 bytes
digest     84a6731e7e286f289a74929d6084741e337789f3fb8c5d4b3759efce263d0929
generation 25.35 s   regeneration 24.25 s (identical digest)
```

The digest covers versions (rules, protocol, encoder, baselines), the config
and the exact float32 array bytes, so it is a real content hash; the `numpy`
test suite pins a smaller dataset
(`seeds (0,1,2,3)` → `e3ff5319406a3373fed790b246eff193852af6c49b5ead6623fdf94d261ac67a`,
160 decisions / 880 rows). Binary artifacts are gitignored: the reference
script regenerates them byte-identically.

## Limits and known constraints

- **Strict isolation is Linux-only** (ADR-0007); on Windows `validate
  --strict` reports `IsolationUnavailable`. P07 does not change or weaken
  that; CI runs the strict checks on Linux.
- **Reproducibility is environment-scoped.** Weight digests are stable
  within one NumPy/BLAS and torch build for a fixed thread count; no
  cross-build bit-equality is claimed (ADR-0009). P08+ must treat weights as
  artifacts of a declared environment.
- **Development comparison is not the official protocol.** 64 hands per
  pairing with no intervals, no permutation test, no frozen budget; P10 owns
  the science. Not admissible for any selection decision.
- **The dataset is local, not an exchange format.** The reader is strict
  (exact members, no directories/encryption, bounded sizes, dtype/shape
  checks, digest recomputation, structural revalidation) and uses
  `allow_pickle=False`, but `.asso` remains the only untrusted-artifact
  boundary hardened for tournament input.
- **Dataset construction cost** is ~0.125 s/hand (teacher play dominates);
  10 000 hands would be ~20 min single-core, still inside a session but a
  candidate for caching in P13/P14.
- **Torch install needs the extra index**, an offline/air-gapped lab must use
  the NumPy trainer (the base path is complete for the course).
- **Flattening samples per batch** re-copies rows on every mini-batch; fine
  at this scale (5 s/20 epochs), a candidate optimisation if P08 needs more
  throughput.
- Sampling is per decision with a softmax over the candidate set; the model
  sees only the acting seat's observation (inherited from the encoder and
  asserted by the dataset tests), so no hidden-hand leakage is possible by
  construction.
- No hyper-parameter search was performed; the numbers are one declared
  configuration, and no claim is derived from them.

## Artefacts

| File | SHA-256 (16) | Lines |
|---|---|---|
| `src/asso/lab/__init__.py` | 2bc09fe6d1a5858c | 112 |
| `src/asso/lab/__main__.py` | 4ef60c738d035792 | 255 |
| `src/asso/lab/compare.py` | 9720d6af8dadf5a5 | 43 |
| `src/asso/lab/dataset.py` | 514c876ff4709bba | 727 |
| `src/asso/lab/errors.py` | d6eea320a842d26f | 34 |
| `src/asso/lab/export.py` | 591e321988ddc4b3 | 182 |
| `src/asso/lab/numpy_net.py` | 09b3f4129cb837b3 | 362 |
| `src/asso/lab/numpy_train.py` | c528dfe6e69ca58c | 93 |
| `src/asso/lab/torch_train.py` | 9130fcdbb374f904 | 211 |
| `src/asso/lab/train.py` | dc564ce5fc0ca1f0 | 269 |
| `tests/test_lab_dataset.py` | 4392370c7392ec13 | 348 |
| `tests/test_lab_numpy.py` | 700bc1a8fe8f7b61 | 377 |
| `tests/test_lab_torch.py` | 7f77ff16ffabdb09 | 192 |
| `tests/test_lab_cli.py` | 37c46d5cbfff4bdd | 201 |
| `tests/test_lab_compare.py` | d19dd6093ad5a931 | 72 |
| `tests/test_lab_layering.py` | 33d8afdb8887dc2e | 85 |
| `experiments/p07/reference_run.py` | ca446a9f4922d7e4 | 296 |
| `docs/ADR/0009-lab-datasets-and-training.md` | e080c9dad18afbc4 | 171 |
| `docs/steps/P07-lab-supervised.md` | 5011ec11a65175a4 | 147 |

(Run digests/weights/archives of the reference models are listed in the CP07
section above; the `.asso` and `.assodset` binaries are regenerable and not
committed.)

## Review checklist for the reviewer

1. Re-run the five quality commands and the reference script; compare the
   digests above.
2. Verify CP07 boxes against `docs/steps/P07-lab-supervised.md`, especially
   split disjointness (decisions, not only hands) and conformance of the
   exported model.
3. Check no scope drift: only `src/asso/lab/`, tests, `experiments/p07/`,
   P07 docs/report/backlog, `pyproject.toml` `lab` extra + mypy override,
   CI install line, README.
4. Re-scan for secrets independently (gitleaks in CI) and verify the
   dependency pins (exact, CPU wheels only, transitive closure complete).
5. Verify ADR-0009's claims: torch optional and lazy, digest excluding
   wall-clock fields, byte-deterministic export, environment-scoped
   reproducibility.
6. Decide whether the PyTorch extra (install command, CI cost) and the
   dataset container are acceptable contracts — both need human sign-off.
