# P09 — Self-play e cooperazione

| Field | Value |
|-------|-------|
| ID | P09 |
| Title | Self-play e cooperazione |
| Status | **DONE** (independent review PASS; notes N1–N3 fixed in R1 `1714cdc`; human sign-off 2026-12-01; ADR-0011 Accepted; merged into `main` as `559c8ee`, CI `46673548860` green on `ffd9428`) |
| Depends on | P08 (DONE, merged `a955172`, ADR-0010 Accepted) |
| PRD section | docs/PRD.md §4 P09 |
| Branch | `p09-selfplay` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implementa pool avversari/compagni, checkpoint, valutazione mixed e memoria
pubblica; addestra ASSO Zero.
```

## What was implemented

- `src/asso/sdk/memory_encoder.py` — `asso-memory@0.1.0`: canonical row +
  cards played per relative seat (417 features), stateless, spec digest.
- `src/asso/sdk/encoder.py` — `EncodedBatch.dim` reports the row width.
- `src/asso/runtime/pipeline.py`, `archive.py`, `__init__.py` — official
  encoder registry (`OFFICIAL_ENCODERS`), manifest/encoder.json accept either
  official encoder; canonical packages unchanged.
- `src/asso/lab/dqn.py` — agents/rows parametrised by encoder (default
  canonical; P08 digests unchanged).
- `src/asso/lab/selfplay.py` — `asso-selfplay-0.1.0`: `SelfPlayConfig`,
  pools, `Checkpoint`, `train_selfplay`, `SelfPlayResult`, export.
- `src/asso/lab/mixed_eval.py` — `asso-mixed-dev-0.1.0`: `mixed_evaluation`,
  `check_held_out`.
- `src/asso/lab/__main__.py` — `python -m asso.lab selfplay`.
- `experiments/p09/reference_run.py` — ablation arms + summary.
- Tests: `tests/test_sdk_memory_encoder.py`, `tests/test_runtime_memory_encoder.py`,
  `tests/test_lab_selfplay.py`, `tests/test_lab_mixed_eval.py`,
  `tests/test_lab_selfplay_cli.py`.
- ADR-0011 (Proposed), README section, this doc, report.

## Acceptance / checkpoint

- [x] Ciclo completo: pools → self-play → checkpoints → export → runtime
      validation → contained comparison → mixed evaluation.
- [x] Test di separazione dello stato: per-seat agents never reused; only
      learner seats learn; frozen checkpoints/snapshots read-only; memory
      rows re-derived from the log; memory non-interference.
- [x] Ablation storico: memory vs canonical encoder, 3 seeds each.
- [x] ≥ 3 partners and ≥ 3 opponents excluded from training (4 + 4),
      enforced by `check_held_out`.
- [x] No scope drift into P10 (no official protocol, no ratings).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
.venv/Scripts/python experiments/p09/reference_run.py arm --encoder memory
.venv/Scripts/python experiments/p09/reference_run.py arm --encoder canonical
.venv/Scripts/python experiments/p09/reference_run.py summary
```

## Review

- Independent review 2026-12-01 (`docs/review/P09-selfplay.md`, commit
  `55b265f`, reviewed HEAD `b3c36b9`): **PASS**, no blocking findings; notes
  N1 (empty memory batch width), N2 (held-out claim of the generic mixed
  API), N3 (ablation wording) — all fixed in R1.
- **Final gate 2026-12-01: review PASS and human sign-off** ("Review PASS,
  ADR-0011 approvato"): ADR-0011 **Accepted** (memory encoder, runtime
  encoder registry amending ADR-0005/0007 additively, self-play and
  mixed-evaluation contracts), P09 **APPROVED**; merge to `main` follows.
