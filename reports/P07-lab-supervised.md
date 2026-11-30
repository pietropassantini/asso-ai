# Report — P07 Dataset e training supervisionato

Branch: `p07-lab-supervised` (from `main` @ `dc67e1e`, after the P06 merge
`5aba5e5`)
Implementer: coding agent (P07)
Date: 2026-11-30
Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Encoder:
`asso-canonical@0.1.0` (spec SHA-256 `3f7b0fac…cf918`) · Baselines:
`asso-baselines-0.2.0` · RNG: `asso-splitmix64-1.0.0` · Dataset:
`asso-imitation-0.2.0` / container `asso-dataset-0.2.0` · NumPy trainer:
`asso-numpy-train-0.2.0` · PyTorch trainer: `asso-torch-train-0.2.0` ·
Comparison: `asso-lab-compare-0.1.0` · Format: `asso-format-0.1.0` · Paired
dev harness: `asso-paired-dev-0.2.0`.

**Status: WAITING_INDEPENDENT_REVIEW.** This report records evidence; it does
**not** declare PASS. The first submission (`7fe3c3a`) was reviewed **FAIL**
(B1, B2 + notes N1–N3); this version is the rework and awaits the independent
re-check. ADR-0009 is Proposed (revision R1).

## Context

P04 (baselines, ADR-0006) and P05 (runtime/`.asso`, ADR-0007) are APPROVED
and merged. P07 builds the supervised path: datasets from the baselines,
splits per smazzata, the didactic NumPy network, the optional PyTorch model
and export to `.asso`. No engine, protocol, SDK or runtime file was touched.

## Independent review of the first submission and the rework

Review: `docs/review/P07-lab-supervised.md` (reviewer Codex, reviewed HEAD
`7fe3c3a`, implementation `6924d8d`). Verdict **FAIL**, with the numerical
work accepted (manual backprop agreed with PyTorch autograd to ≤2.4e-07 across
all four activations; ONNX parity ≤7.2e-07; dataset digest and reference
metrics reproduced byte-for-byte).

### Rework R1 — B1 (deal identity, not labels)

Reviewer reproductions:

1. `DatasetConfig(seeds=(0,1,2,3,2**64))` accepted: hand `0:1` and hand
   `18446744073709551616:5` are the *same* smazzata (the frozen RNG keeps
   `seed & (2**64-1)`; hand numbers differing by 4 deal identically), yet the
   split compared labels only → 40 identical decisions on both sides.
2. A hand cloned with `dataclasses.replace`, renamed keys and rebuilt as
   `ImitationDataset(config=original.config, hands=(original, clone))` was
   accepted, saved, digested and loaded; a 50/50 split again shared 40
   decisions, and loaded hand seeds `[0,0]` disagreed with config seeds
   `(0,1)`.

Corrections (all in `src/asso/lab/dataset.py`, ADR-0009 revision R1):

- **Seed domain**: `MAX_SEED = 2**64`, exclusive. Configs and hands outside
  it are rejected with the reason (RNG alias), the P04 RNG is untouched.
- **Canonical deal identity**: `deal_identity(state)` = SHA-256 of the
  canonical 40-card partition (engine-sorted hands) + dealer;
  `deal_identity_for(seed, hand_number)` derives it, cached per pair.
- **Provenance proof**: every hand carries `deal_id`; an `ImitationDataset`
  rejects duplicate deal ids, seeds absent from the config, hand numbers
  that are not the seed's position `+1`, and forged deal ids. The same
  `__post_init__` runs on load, so tampered containers cannot pass.
- **Split hygiene**: `DatasetSplit` compares canonical deal ids (in addition
  to keys); `TrainResult` re-checks the recorded deal ids are disjoint.
- **Versions**: dataset `asso-imitation-0.2.0`, container
  `asso-dataset-0.2.0`; `0.1.0` files are refused by version.
- **Accepted cost**: identity is re-derived per hand (one extra deal per
  hand, cached): 200 hands now generate in 52.5 s instead of 25 s.
- **Explicitly still legal**: two genuinely different deals whose feature
  rows happen to coincide are not policed — only deal identity is.

Regressions (`tests/test_lab_dataset.py`): duplicate deal id rejected;
renamed clone rejected; wrong seed/hand-number rejected; forged deal id
rejected; identity equality across the `2**64` alias and inequality with a
different hand number; seed domain; split built from the same deal under two
labels raises `split overlap on deals`; a valid subset (needed by splits)
still constructs.

Verification after the rework (the exact probes, adapted to assert
rejection):

```
DatasetConfig(seeds=(0,1,2,3,2**64))             -> DatasetError (2**64 alias)
ImitationDataset(config, (hand, renamed_clone))  -> DatasetError (duplicate deal)
hand with seed=0, hand_number=2                  -> DatasetError (provenance)
hand with deal_id="0"*64                         -> DatasetError (declares deal)
DatasetSplit(train, val, same deal, 2 labels)    -> DatasetError (deal overlap)
split of a 10-hand dataset                       -> deal overlap: set() (empty)
```

### Rework R1 — B2 (supplied `.asso` files run contained)

Reviewer probe: a benign package declaring `decision_ms=1` was wrapped so
that `NumpyBackend.score` slept 25 ms; a one-seed comparison completed with
all **40 model calls in the caller PID**, each ≥25.2 ms, no timeout applied.

Corrections (`src/asso/lab/compare.py`, `export.py`, `__main__.py`; ADR-0009
revision R1):

- the public comparison now loads/validates the package, computes the
  **effective budget** (`effective_budget`: stricter of runtime and manifest,
  override may only tighten) and scores through `IsolatedScorer` with that
  decision/memory budget;
- isolation is **strict by default** (fails closed with `IsolationUnavailable`
  where certification is unavailable); `strict=False` is the explicit
  `--diagnostic` opt-in and is reported as `certified: false`;
- the worker is owned by the comparison and closed in `finally` on every
  path; a timeout/worker failure propagates as the runtime error (the SDK's
  `AgentError` wrapper is unwrapped, the agent context stays as the cause)
  and the worker is never restarted;
- the record (`LabComparison`, `asso-lab-compare-0.1.0`) carries
  `ExecutionFacts`: backend, isolation mode, certification, effective
  decision/memory budgets with their sources, worker pid, plus the explicit
  "P10 owns the official protocol" note;
- the in-process helper is renamed `trusted_teaching_agent_factory` and
  documented as trusted-only, so it can never be the implicit path for a
  supplied file;
- CLI: `compare` grew `--backend onnx|numpy`, a tighten-only `--timeout-ms`
  and `--diagnostic`; the summary prints the execution facts.

Regressions (`tests/test_lab_compare.py`): the comparison runs in a child PID
(`execution.worker_pid != os.getpid()`) and leaves no live child; facts and
version recorded; diagnostic mode never certified; a real timeout on the P05
slow graph raises `WorkerTimeout`, kills and closes the worker, and a second
`score` fails closed; an injected scoring failure still closes the worker
exactly once; strict mode certifies on Linux (skipped elsewhere) and fails
closed off Linux; a relaxing `--timeout-ms` is refused. CLI tests cover the
diagnostic flag, `--backend numpy`, the override source and the strict
default failure.

### Rework R1 — notes

- **N1**: `TrainResult` now records `environment` (Python/platform,
  NumPy/torch versions from package metadata, BLAS thread variables, byte
  order) in the log; the environment is **excluded from the run digest**
  (a digest of numbers, not of machines). The docstrings, ADR and this report
  state that reproducibility is conditional on the same completed epoch
  count when the soft wall-clock budget binds (`epochs_run` is in the digest).
- **N2**: `NumPyMlp.layers()` returns detached copies; a regression asserts
  no shared memory and that mutating a snapshot does not change the network.
- **N3**: per-file counts, the hash table and the CI references below are
  regenerated from the reworked tree.

## Commands run (Windows 11, CPython 3.14.0, torch 2.15.0+cpu)

```
.venv/Scripts/python -m pip install -e ".[dev,lab]" \
    --extra-index-url https://download.pytorch.org/whl/cpu
  -> torch 2.15.0+cpu, filelock 4.3.2, fsspec 2026.9.0, jinja2 3.1.6,
     MarkupSafe 3.0.4, mpmath 1.3.0, networkx 3.7, setuptools 84.2.1,
     sympy 1.14.0; `pip check` -> "No broken requirements found."

.venv/Scripts/python -m pytest
  -> 792 passed, 4 skipped in 241.44s
     (before the step: 720 passed, 3 skipped; the 4th skip is the new
      Linux-only strict-certification comparison test; the other three are
      the pre-existing Linux-only runtime skips)

.venv/Scripts/python -m pytest tests/test_lab_*.py
  -> 72 passed + 1 Linux-only skip in 72.56s
     (dataset 22, numpy 21, torch 8, cli 7, compare 10 (+1 skipped),
      layering 4)

.venv/Scripts/python -m ruff check .          -> All checks passed!
.venv/Scripts/python -m ruff format --check . -> 104 files already formatted
.venv/Scripts/python -m mypy                  -> Success: no issues found in 103 source files

.venv/Scripts/python experiments/p07/reference_run.py
  -> dataset, training, package, conformance, comparisons, torch (below)
```

## Dependency inventory (lab extra, exact pins)

```
torch==2.15.0+cpu   filelock==4.3.2   fsspec==2026.9.0   Jinja2==3.1.6
MarkupSafe==3.0.4   mpmath==1.3.0     networkx==3.7      setuptools==84.2.1
sympy==1.14.0       numpy==2.5.5      onnx==1.23.2       onnxruntime==1.32.0
protobuf==7.36.2    ml_dtypes==0.7.0  flatbuffers==25.12.19
packaging==26.4     typing_extensions==4.16.0
```

Wheels verified for Linux (`manylinux_2_28_x86_64`) and Windows
(`win_amd64`) on cp312 and cp314 from the official PyTorch CPU index; the
`+cpu` local version needs `--extra-index-url`, hence `TORCH_INSTALL_HINT`.
No base dependency was added.

## Secret scan

Local: `tests/test_secrets.py` (regex scan of every tracked text file,
patterns built by concatenation) — passed; no gitleaks binary is installed
here. CI: the `Secret scan` (gitleaks) job is part of every run listed below
and green in all of them. No secret material was added.

## CP07 evidence (reworked tree)

### Dataset

200 hands, teacher `classic`, deal seeds 1000..1199:

```
version    asso-imitation-0.2.0 / container asso-dataset-0.2.0
decisions  8000      rows 44003      file 652690 bytes
digest     db406fbd6d8b9d36258ae7ca559900b0d2200158f4b031928e20db06245d34b5
generation 52.49 s   regeneration 45.51 s (identical digest)
deal ids   200 distinct (provenance re-derived and validated on load)
```

The digest covers versions, config, deal ids, action ids/targets and the
exact float32 array bytes. The test suite pins a smaller dataset
(`seeds (0,1,2,3)` → `29b5b2a777bfa623b4e493276aa527e67d8013f777ecd9df84d1478aef295002`,
160 decisions / 880 rows). Binary artifacts are gitignored and regenerated
byte-identically by the reference script.

### Split

160 train / 40 validation hands, `split_overlap: []`; the record carries both
hand-key lists **and** both deal-id lists, and `TrainResult` refuses a split
that shares a deal (`test_train_result_records_deal_ids_and_environment`).

### Training metrics (NumPy, `asso-numpy-train-0.2.0`)

ReLU MLP 257→64→32→1, plain SGD, lr 0.1, batch 64 decisions, seed 0,
20 epochs, 6.77 s (identity validation included):

| epoch | train loss | val loss | val accuracy |
|---|---|---|---|
| 1 | 1.144400 | 0.786854 | 0.7506 |
| 20 | 0.026422 | 0.117558 | 0.9638 |

Run digest `b1dde9b7a52fe256c3bb19704ed3d3644039b3404cf354fe84d017b77143538b`,
weights `d41686a8bdb30fd597b210700c3736b0466ccedbc112061d63b6ed44569abfaf`
(identical to the pre-rework run: the rework changed the record, not the
optimisation). Environment fingerprint present in the log
(`environment: {byteorder, implementation, machine, mkl_num_threads,
numpy, omp_num_threads, openblas_num_threads, platform, python, torch}`).

PyTorch (`asso-torch-train-0.2.0`), same architecture/split, Adam lr 0.001,
batch 64, seed 0, 4 epochs, 10.08 s: train 1.1118 → 0.1930, val 0.5666 →
0.1613, accuracy 0.863 → 0.961; run digest
`44de6c1d969f95ad0b25701006133006b32e9c97a9786b82ab73b0b0617551eb` with a
bit-identical repeat run (`repeat_identical: true`).

Gradient verification: analytic vs central differences (`h=0.05`, float32,
`rel=5e-2, abs=2e-4`) passes on every feasible probe; the NumPy forward
matches the ONNX builder graph within the P05 parity tolerance for both
backends.

### Exported package and protocol conformance

`validate_package` (diagnostic on win32; strict is Linux-only, ADR-0007) on
`supervised-classic-200-numpy.asso`:

```
valid: true      certified: false (diagnostic)      errors: []
bytes 72140      archive_sha256 06df1cb404914672a543d85db729c6c4dbdeb84744ad60830a18d10756745393
model sha256     b1e6b7ed76933019a27eb789c316619c412d80cbce8cfd95842385b964270e5e
operators        Gemm 3, Relu 2, Reshape 1    parameters 18625   opset 17
parity           80 observations / 449 rows, max_abs_diff 1.53e-05,
                 argmax agreement 1.0, within_tolerance true
play             40 legal moves in an isolated worker
strict_mode      valid false — IsolationUnavailable on win32 (documented)
```

`check_agent(trusted_teaching_agent_factory(data), …)` → PASS, 6 hands / 240
decisions; torch package PASS on 4 hands / 160 decisions, parity 5.72e-06.

### Comparison with Random and Classic (descriptive only, now contained)

`development_comparison` (`asso-lab-compare-0.1.0`) over development seeds
100..131 (32 deals × 2 orientations = 64 hands per pairing), executed in the
isolated ONNX worker:

| opponent | W | D | L | mean diff (model − opponent) | decisions in caller | execution |
|---|---|---|---|---|---|---|
| random | 63 | 0 | 1 | +6.703 | none | onnx worker, diagnostic (win32), 100 ms / 512 MiB, pid 54920 |
| classic | 27 | 7 | 30 | −0.047 | none | onnx worker, diagnostic (win32), 100 ms / 512 MiB, pid 29252 |

Comparison digests: `0a6599ae…829dfd` (random) and `1df1d5da…c57f8`
(classic). The statistics are identical to the pre-rework submission — the
rework changed **where** the model runs, not what it plays.

**No playing-strength claim is made.** These are development numbers on
development seeds; the official protocol (frozen budget, CIs, permutation
tests, reserved seeds, ratings) is P10, and no tuning was done on any
evaluation set.

## Limits and known constraints

- **Strict isolation is Linux-only** (ADR-0007). On Windows the comparison
  runs in diagnostic mode (still a separate process with budgets, but not
  certified) or fails closed when strict is requested; CI runs the strict
  tests on Linux.
- **Deal identity costs one deal per hand** at construction/load (cached):
  ~+25 s per 200-hand dataset. Genuine coincidental feature-row equality
  between different deals is allowed by design.
- **Dataset `0.1.0` files are refused** by the new version check; regenerate
  them (`python -m asso.lab generate`).
- **Reproducibility is environment-scoped** and conditional on the same
  completed epoch count; the environment fingerprint is audit data, not part
  of the digest.
- **Development comparison is not the official protocol** (64 hands per
  pairing, no intervals/permutation tests/frozen budget); not admissible for
  selection decisions.
- **The dataset container is local**, not an exchange format: the reader is
  strict and pickle-free, but `.asso` remains the only untrusted-artifact
  boundary.
- **Torch install needs the extra index**; offline labs use the NumPy path.
- **Batch flattening re-copies rows** per mini-batch (fine at this scale;
  a candidate optimisation for P08 throughput).
- **No hyper-parameter search** was performed; the metrics are one declared
  configuration.
- **`--timeout-ms` can only tighten**; a relaxing value is a documented
  error (`LabError`, CLI exit 1).

## Artefacts (reworked tree)

| File | SHA-256 (16) | Lines |
|---|---|---|
| `src/asso/lab/__init__.py` | a54cf64718adf86c | 136 |
| `src/asso/lab/__main__.py` | 15f22fd896dde46a | 283 |
| `src/asso/lab/compare.py` | 1049b1a532f1221b | 252 |
| `src/asso/lab/dataset.py` | 5990f85bce27aa27 | 871 |
| `src/asso/lab/errors.py` | d6eea320a842d26f | 34 |
| `src/asso/lab/export.py` | 0a916e819c7c8381 | 195 |
| `src/asso/lab/numpy_net.py` | 34698737c1356ce6 | 361 |
| `src/asso/lab/numpy_train.py` | 5bd6a1f0b9d65162 | 97 |
| `src/asso/lab/torch_train.py` | e034d91fce072522 | 215 |
| `src/asso/lab/train.py` | 60a347a705eed9f3 | 360 |
| `tests/test_lab_dataset.py` | 990499a850651742 | 443 |
| `tests/test_lab_numpy.py` | f74ac6b1d38bb2dd | 418 |
| `tests/test_lab_torch.py` | 6888798a2a36f146 | 192 |
| `tests/test_lab_cli.py` | f713d73715a8dc5b | 289 |
| `tests/test_lab_compare.py` | 970aaa5bde2bd89e | 223 |
| `tests/test_lab_layering.py` | 33d8afdb8887dc2e | 85 |
| `experiments/p07/reference_run.py` | 0f495653ab561014 | 303 |
| `docs/ADR/0009-lab-datasets-and-training.md` | 74d1bf7b4609c63b | 265 |
| `docs/steps/P07-lab-supervised.md` | ff20097700700ce6 | 186 |

(Run/weights/archive digests are in the CP07 section; generated binaries are
not committed.)

## CI (rework)

Branch `p07-lab-supervised`, run
[`46511214648`](https://github.com/pietropassantini/asso-ai/actions/runs/46511214648)
on `16f0152` (rework tree `b86f249` + probe evidence): **success** in all four
jobs — Quality (Python 3.12), Quality (Python 3.14), Secret scan (gitleaks)
and Dependency inventory. The Linux runs install `.[dev,lab]` from the
official CPU index, so the torch trainer, the strict-isolation tests skipped
on Windows and the new contained-comparison regressions all execute there.
Earlier runs on this branch: `46493557507` (`6924d8d`), `46494439690`
(`0c9d59f`), `46495174624` (`7fe3c3a`) — all success; none of them contains
the rework.

## Reviewer-probe reproduction on the reworked tree

`experiments/p07/reviewer_probes.py` is the reviewer's own bounded probe
(adapted, as the review asked, to assert the corrections). Run:

```
PYTHONPATH=. .venv/Scripts/python experiments/p07/reviewer_probes.py

B1 seed alias             REJECTED: seed must be < 2**64, got 18446744073709551616
B1 normal split           hand keys disjoint: True | duplicate decisions: 0
B1 renamed clone          REJECTED: duplicate deal identity (same smazzata twice)
B2 containment            caller pid 60712 | worker pid 93060
                          | caller-side model calls 0 | completed hands 2
B2 timeout                FAILED CLOSED in 18.24s: worker exceeded 1 ms and was killed
all reviewer probes hold on the reworked tree
```

The B2 probe keeps the reviewer's instrumentation (a 25 ms sleep injected into
`NumpyBackend.score`): on the reworked tree that patch is never reached,
because the graph runs in the worker process — zero caller-side calls, a
different PID, and a killed-and-closed worker when the declared 1 ms budget
is exceeded.

`experiments/p07/reviewer_probes.py` SHA-256 (16): `dc044af8baf03a8b` (169 lines).

## Push status

The rework **code** commit `b86f249` and its evidence commit `16f0152` are
published on `origin/p07-lab-supervised` and covered by the green CI run
`46511214648`. The final docs-only commit recording that run could not be
pushed from the implementer environment: `git push` now fails with
`could not read Username for 'https://github.com'` (the `manager` credential
helper requires an interactive session; read access via `ls-remote` still
works). The operator must push the branch and record the exact-HEAD CI run
before the independent re-check gate. Nothing else is pending.

## Review checklist for the re-check

1. Re-run the five quality commands; compare the digests above.
2. Re-run the reviewer probes of B1 and B2 against the reworked tree: the
   alias config, the renamed clone, the container round-trip and the
   caller-PID instrumentation must now **fail closed** (DatasetError /
   worker PID ≠ caller PID / WorkerTimeout).
3. Verify the split guarantees on deal identity (not labels) and that
   `TrainResult` refuses shared deals.
4. Verify the comparison's execution facts, default strict mode, cleanup on
   the failure path and the CLI flags.
5. Check N1/N2/N3 are addressed as described (environment in the log and out
   of the digest, `layers()` copies, regenerated evidence).
6. Check no scope drift: engine/protocol/SDK/runtime untouched; changes
   confined to `src/asso/lab/`, tests, experiments, docs, CI install line and
   the `lab` extra.
7. Decide the ADR-0009 revision R1 (dataset/trainer identities, optional
   torch closure, reproducibility boundary, contained comparison) — it needs
   human sign-off.
