# P07 — Dataset e training supervisionato

| Field | Value |
|-------|-------|
| ID | P07 |
| Title | Dataset e training supervisionato |
| Status | **DONE** (independent PASS on the R2 implementation `3b08198`; human sign-off 2026-12-01; ADR-0009 Accepted; merged into `main` as `4d6a6c4`) |
| Depends on | P04 (APPROVED, merged, ADR-0006 Accepted) and P05 (APPROVED, merged, ADR-0007 Accepted) |
| PRD section | docs/PRD.md §4 P07 |
| Branch | `p07-lab-supervised` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Genera dataset da baseline, split per smazzata, rete NumPy didattica e
modello PyTorch esportabile.
```

## What was implemented

- **Rework R2 (re-check B1: samples must be bound to the deal)** — see below.
- **Rework R1 (review FAIL B1/B2, notes N1–N3)** — see below.
- `src/asso/lab/dataset.py` — `asso-imitation-0.3.0` datasets:
  - `generate_dataset(DatasetConfig)` plays one seeded deal per config seed
    with a frozen baseline teacher through the real SDK path
    (`MultiAgentAdapter` + `seat_observations`), re-verifying every hand
    with `verify_record`; samples store the canonical encoder rows of **all
    legal actions** plus the teacher's target index, so a sample can only
    contain the acting seat's observation;
  - `DecisionSample`/`DatasetHand`/`ImitationDataset` validate structure
    (dtype, shape, finiteness, unique action ids, target bounds, seat/move
    ranges) and expose a content digest;
  - container `asso-dataset-0.3.0`: deterministic ZIP with `dataset.json`
    plus six `.npy` arrays (rows, offsets, targets, seats, moves, hands),
    `allow_pickle=False`, strict reader (exact member set, no directories or
    encryption, bounded sizes, dtype/shape checks, digest recomputation,
    per-sample structural revalidation, version checks for rules/protocol/
    encoder/baselines);
  - **deal identity** (review B1): `deal_identity(state)` hashes the canonical
    40-card partition + dealer; `deal_identity_for(seed, hand_number)` derives
    it from the seed; the seed domain is `0 <= seed < 2**64` (`MAX_SEED`) so
    RNG aliases cannot enter a config; every hand carries `deal_id` and an
    `ImitationDataset` rejects duplicate deal ids (renamed clones), seeds
    outside the config, wrong hand numbers and forged deal ids — on
    construction *and* on load; the split compares deal ids, not labels;
  - **trace binding** (re-check B1): `verify_hand_trace` replays the recorded
    actions from the seeded deal, rebuilds and re-encodes every observation
    and requires byte-identical candidate ids and rows; it runs in
    `DatasetHand.__post_init__`, so generation, public construction, the
    container reader, `dataclasses.replace` and the trainers all refuse a
    hand whose samples belong to another deal, whatever its metadata says;
  - `split(val_fraction, seed)` — **hand-level** split with the frozen
    SplitMix64 stream: zero overlap (asserted on decision triples *and* on
    deal ids), full coverage, deterministic for a given seed, both sides
    non-empty;
  - `flatten_samples` — the `(rows, offsets, targets)` layout shared by both
    trainers.
- `src/asso/lab/numpy_net.py` — didactic MLP with manual backprop:
  `MlpSpec`, `NumPyMlp` (`initialize`, `forward`, `loss_and_grad`,
  `apply_gradients`), `segment_softmax`, `cross_entropy`,
  `segment_argmax_matches` (runtime tie-break), `evaluate`; layer layout is
  exactly the `(W [in, out], b [out])` of `asso.runtime.builder.mlp_model`;
  float32 throughout; seeded PCG64 (He/Glorot) initialisation.
- `src/asso/lab/train.py` — `TrainConfig` (seed, epochs, batch, lr, hidden,
  activation, val_fraction, split_seed, time_budget_s), `EpochRecord`,
  `TrainResult` (carries train/val **deal ids** and the **environment
  fingerprint**; the digest excludes wall-clock fields and the environment,
  review N1), `weights_digest`, `environment_fingerprint`, trainer version
  constants (now `…0.2.0`).
- `src/asso/lab/numpy_train.py` — `train_numpy` (`asso-numpy-train-0.2.0`):
  hand split inside the call, seeded epoch shuffles (`seed + 1_000_003`),
  mini-batches of decisions, plain SGD, per-epoch train/val loss and val
  top-1 accuracy, soft time budget.
- `src/asso/lab/torch_train.py` — `train_torch` (`asso-torch-train-0.2.0`):
  `TorchMlp` mirror of the NumPy network, Adam, same loss; lossless
  weight transfer to/from builder layout; determinism via
  `torch.manual_seed`.
- `src/asso/lab/export.py` — `export_package` (builder graph +
  `write_package`, deterministic and re-validated), `declared_metadata`
  (scalar provenance, no timing), `model_card` (provenance, per-epoch
  metrics, explicit "development, not certified" disclaimer), and
  `trusted_teaching_agent_factory` — the in-process helper, renamed in R1 so
  that it can never be mistaken for the execution boundary (review B2).
- `src/asso/lab/compare.py` — `asso-lab-compare-0.1.0`:
  `development_comparison` over the frozen `asso-paired-dev-0.2.0` harness
  (descriptive only), executed in the **P05/P06 isolated worker** with the
  effective budget, strict by default, `strict=False` = explicit diagnostic,
  worker owned and closed on every path, failing closed on timeout/worker
  error, and recording `ExecutionFacts` (backend, isolation mode,
  certification, budgets and their sources, worker pid) with the numbers.
- `src/asso/lab/__init__.py` + `errors.py` — public API, `lab` error
  hierarchy and the lazy `train_torch` wrapper (`TorchUnavailable` with the
  install command, never a silent fallback).
- `src/asso/lab/__main__.py` — `python -m asso.lab generate|train|compare`
  with JSON summaries, exit codes 0/1/2, all arguments validated;
  `compare` exposes `--backend onnx|numpy`, a tighten-only `--timeout-ms`,
  `--diagnostic` (strict is the default) and prints the execution facts.
- `pyproject.toml` — new exact-pinned `lab` extra (torch 2.15.0+cpu and
  closure + runtime closure) and a mypy override for torch's missing types.
  No base dependency added.
- `.github/workflows/ci.yml` — install `.[dev,lab]` with the official CPU
  index so the torch path is tested in both matrix entries.
- `experiments/p07/reference_run.py` — the reproducible reference run used
  for the evidence below.
- Tests: `tests/test_lab_dataset.py` (22), `tests/test_lab_numpy.py` (21),
  `tests/test_lab_torch.py` (8), `tests/test_lab_cli.py` (7),
  `tests/test_lab_compare.py` (10 + 1 Linux-only),
  `tests/test_lab_layering.py` (4) — 72 collected, 17 of them added by the
  R1 rework (B1 provenance/seed-domain/split-by-deal regressions; B2
  worker-boundary/PID/cleanup/timeout/strict-mode regressions; N1
  environment-and-digest; N2 copy semantics).
- ADR-0009 (Proposed) and this step doc.

## Acceptance / checkpoint

- [x] CP07 — **Re-check B1 (trace binding)**: a hand that keeps valid
      `seed`/`hand_number`/`deal_id` but carries another hand's samples is
      rejected at construction and on load; single swapped decisions,
      missing/extra decisions and reordered seats are rejected too; a
      genuine hand still passes and the trainer only ever sees verified
      hands (six regressions in `tests/test_lab_dataset.py`, plus the
      reviewer probe reproduction).
- [x] CP07 — **Zero overlap fra split**: `split` slices on hand boundaries
      with the frozen SplitMix64 stream; tested for hand keys, for the
      `(hand_key, seat, move)` decision triples and for the canonical **deal
      ids**, plus full coverage, determinism per seed and non-empty sides.
      Rework B1: the seed domain is `0 <= seed < 2**64`, every hand proves
      its provenance, duplicate deal ids are rejected on construction and on
      load, and a split that repeats a deal under another label is refused
      (seven B1 regressions in `tests/test_lab_dataset.py`).
- [x] CP07 — **Loss e metriche registrate**: `TrainResult` carries the full
      per-epoch train loss, validation loss and validation top-1 accuracy
      (first-max tie-break = runtime contract), split hand keys, versions,
      dataset digest, weights SHA-256 and the run digest; the CLI writes the
      same record as JSON and the model card renders the table. Reference
      run: NumPy 1.1444 → 0.0264 train loss, 0.7869 → 0.1176 val loss,
      0.751 → 0.964 val accuracy in 20 epochs (5.44 s); torch 1.1118 →
      0.1930 train loss, 0.5666 → 0.1613 val loss, 0.863 → 0.961 val
      accuracy in 4 epochs (12.82 s). Gradient check vs central differences
      passes (float32, documented tolerance).
- [x] CP07 — **Modello esportato gioca legalmente**: exported `.asso` loads
      through the P05 reader (`valid: true`) and plays every seat legally —
      `check_agent(require_deterministic=True, require_stateless=True)` is
      PASS on 6 hands / 240 decisions (NumPy) and 4 hands / 160 decisions
      (torch); the runtime's own `validate` plays 40 moves in an isolated
      worker and reports NumPy/ORT parity `max_abs_diff` 1.53e-05 (NumPy
      model) and 5.72e-06 (torch model), both within `1e-5 + 1e-4·|b|`.
- [x] CP07 — **Confronto con Random e Classic**: `development_comparison`
      over development seeds 100..131 (64 hands per pairing, paired
      orientation swap). Descriptive only — Random 63/0/1, mean diff
      +6.703; Classic 27/7/30, mean diff −0.047. **No strength claim**: the
      official protocol (frozen budget, CIs, permutation tests, reserved
      seeds, ratings) is P10 and is explicitly out of scope.
      Rework B2: the comparison executes in the isolated worker with the
      effective budget (strict by default, diagnostic only on explicit
      request), records the execution facts, closes the worker on every path
      and fails closed on timeout (regressions: worker pid, cleanup,
      timeout, strict-mode platform behaviour, CLI flags).
- [x] No scope drift: only `src/asso/lab/`, tests, `experiments/p07/`, P07
      docs/report/backlog, `pyproject.toml` (new `lab` extra + mypy
      override), CI install line, README usage. No `asso.bench`/`asso.arena`
      code, no engine/protocol/SDK changes.
- [x] Layering: nothing below imports the lab; only `torch_train` imports
      torch; engine/protocol/SDK stay NumPy- and torch-free
      (`tests/test_lab_layering.py`).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pip install -e ".[dev,lab]" \
    --extra-index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
.venv/Scripts/python experiments/p07/reference_run.py
```

## Review

- Independent review 2026-11-30 (`docs/review/P07-lab-supervised.md`,
  reviewed HEAD `7fe3c3a`): **FAIL** — B1 split hygiene compared labels
  instead of the physical deal (seed aliases modulo `2**64` and renamed
  clones could repeat a smazzata across the split); B2 the public `.asso`
  comparison executed in the caller, bypassing the worker and the budgets;
  notes N1 (environment/reproducibility of the run log), N2 (`layers()`
  aliasing), N3 (stale evidence hashes and per-file counts).
- Rework CI: run `46511214648` on `16f0152` (rework tree `b86f249`) — success in
  Quality 3.12, Quality 3.14, Secret scan and Dependency inventory; the Linux
  jobs run the torch trainer, the strict-isolation tests and the new
  contained-comparison regressions.
- Re-check 2026-12-01 (`docs/review/P07-lab-supervised.md`, reviewed HEAD
  `61a1ea7`): **FAIL** — B2, N1 and N2 confirmed resolved; **B1 remains open**
  because the deal id was derived from the claimed metadata and never checked
  against the recorded samples (a valid hand's samples could be relabelled
  under another hand's correct provenance and cross the split). N3 remained
  partially open (hash basis LF/CRLF, stale step hash and push note).
- **Final gate 2026-12-01: PASS on the R2 implementation `3b08198` and human
  sign-off** ("Review PASS ADR 0009 approvato"): ADR-0009 **Accepted**
  (revisions R1/R2 folded into the decision, final version identifiers
  restated, superseded `0.x` references removed), P07 **APPROVED**; merge to
  `main` after this record.
- Rework R2 addressed B1 and N3: `verify_hand_trace` binds the data to the
  deal and runs at every `DatasetHand` construction, so construction, load,
  splits and trainers refuse copied samples (six new regressions); dataset
  contract bumped to `asso-imitation-0.3.0` / container `asso-dataset-0.3.0`;
  evidence hashes recomputed over the committed LF blobs with the basis
  stated. Status stays **WAITING_INDEPENDENT_REVIEW** pending the re-check.
- Rework R1 addressed B1 (identity/provenance), B2, N1 and N2: see
  `reports/P07-lab-supervised.md`
  ("Rework R1") and ADR-0009 revision R1. Status stays
  **WAITING_INDEPENDENT_REVIEW** pending the independent re-check.
- ADR-0009 is **Proposed**: it freezes the dataset/trainer contracts, the
  optional-torch policy and the reproducibility boundary, so it needs an
  independent PASS and a human sign-off. The implementer does not
  self-approve and does not merge.
