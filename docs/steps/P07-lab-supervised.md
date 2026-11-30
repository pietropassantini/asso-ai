# P07 — Dataset e training supervisionato

| Field | Value |
|-------|-------|
| ID | P07 |
| Title | Dataset e training supervisionato |
| Status | WAITING_INDEPENDENT_REVIEW (implemented; local gates and CI run `46493557507` green; no PASS declared) |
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

- `src/asso/lab/dataset.py` — `asso-imitation-0.1.0` datasets:
  - `generate_dataset(DatasetConfig)` plays one seeded deal per config seed
    with a frozen baseline teacher through the real SDK path
    (`MultiAgentAdapter` + `seat_observations`), re-verifying every hand
    with `verify_record`; samples store the canonical encoder rows of **all
    legal actions** plus the teacher's target index, so a sample can only
    contain the acting seat's observation;
  - `DecisionSample`/`DatasetHand`/`ImitationDataset` validate structure
    (dtype, shape, finiteness, unique action ids, target bounds, seat/move
    ranges) and expose a content digest;
  - container `asso-dataset-0.1.0`: deterministic ZIP with `dataset.json`
    plus six `.npy` arrays (rows, offsets, targets, seats, moves, hands),
    `allow_pickle=False`, strict reader (exact member set, no directories or
    encryption, bounded sizes, dtype/shape checks, digest recomputation,
    per-sample structural revalidation, version checks for rules/protocol/
    encoder/baselines);
  - `split(val_fraction, seed)` — **hand-level** split with the frozen
    SplitMix64 stream: zero overlap (asserted on decisions), full coverage,
    deterministic for a given seed, both sides non-empty;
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
  `TrainResult` (digest excludes wall-clock fields), `weights_digest`,
  trainer version constants.
- `src/asso/lab/numpy_train.py` — `train_numpy` (`asso-numpy-train-0.1.0`):
  hand split inside the call, seeded epoch shuffles (`seed + 1_000_003`),
  mini-batches of decisions, plain SGD, per-epoch train/val loss and val
  top-1 accuracy, soft time budget.
- `src/asso/lab/torch_train.py` — `train_torch` (`asso-torch-train-0.1.0`):
  `TorchMlp` mirror of the NumPy network, Adam, same loss; lossless
  weight transfer to/from builder layout; determinism via
  `torch.manual_seed`.
- `src/asso/lab/export.py` — `export_package` (builder graph +
  `write_package`, deterministic and re-validated), `declared_metadata`
  (scalar provenance, no timing), `model_card` (provenance, per-epoch
  metrics, explicit "development, not certified" disclaimer),
  `package_agent_factory` (in-process development agent, NumPy backend).
- `src/asso/lab/compare.py` — `development_comparison` over the frozen
  `asso-paired-dev-0.2.0` harness (descriptive only).
- `src/asso/lab/__init__.py` + `errors.py` — public API, `lab` error
  hierarchy and the lazy `train_torch` wrapper (`TorchUnavailable` with the
  install command, never a silent fallback).
- `src/asso/lab/__main__.py` — `python -m asso.lab generate|train|compare`
  with JSON summaries, exit codes 0/1/2, all arguments validated.
- `pyproject.toml` — new exact-pinned `lab` extra (torch 2.15.0+cpu and
  closure + runtime closure) and a mypy override for torch's missing types.
  No base dependency added.
- `.github/workflows/ci.yml` — install `.[dev,lab]` with the official CPU
  index so the torch path is tested in both matrix entries.
- `experiments/p07/reference_run.py` — the reproducible reference run used
  for the evidence below.
- Tests (55 new): `tests/test_lab_dataset.py` (17),
  `tests/test_lab_numpy.py` (19), `tests/test_lab_torch.py` (10),
  `tests/test_lab_cli.py` (6), `tests/test_lab_compare.py` (3),
  `tests/test_lab_layering.py` (4).
- ADR-0009 (Proposed) and this step doc.

## Acceptance / checkpoint

- [x] CP07 — **Zero overlap fra split**: `split` slices on hand boundaries
      with the frozen SplitMix64 stream; tested for hand keys *and* for the
      `(hand_key, seat, move)` decision triples, plus full coverage,
      determinism per seed and non-empty sides. Datasets reject duplicate
      deal seeds (config validation).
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

- CI run `46493557507` on `6924d8d`: **success** for Quality 3.12,
  Quality 3.14, Secret scan and Dependency inventory (torch installed from
  the official CPU index; the Linux runs also execute the strict-isolation
  tests skipped on Windows).
- Independent review pending: `docs/review/P07-lab-supervised.md`.
- ADR-0009 is **Proposed**: it freezes the dataset/trainer contracts, the
  optional-torch policy and the reproducibility boundary, so it needs an
  independent PASS and a human sign-off. The implementer does not
  self-approve and does not merge.
