# P02 — Engine

| Field | Value |
|-------|-------|
| ID | P02 |
| Title | Engine |
| Status | APPROVED (review PASS + human sign-off 2026-11-29; merged into `main`) |
| Depends on | P01 (APPROVED; rules `scopone-0.1.0` frozen, 9 fixtures approved) |
| PRD section | docs/PRD.md §4 P02 |
| Branch | `p02-engine` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implement a pure engine, legal-action generator, scoring, replay and injected
RNG for Scopone scientifico (rules_version scopone-0.1.0, approved P01
fixtures as acceptance vectors).
```

## What was implemented

- `src/asso/engine/cards.py` — canonical 40-card deck, card id contract,
  capture/primiera value tables, canonical sort order.
- `src/asso/engine/state.py` — immutable `MatchState`/`HandState`/`GameState`,
  dealer/turn rotation, §10 nested serialization, P01 fixture snapshot
  layout, `validate_state` (§12 invariants).
- `src/asso/engine/legal.py` — `Action`, capture priority (equal value →
  sum combinations → deposit), mandatory capture, canonical action ids,
  `legal_actions`, `validate_action`.
- `src/asso/engine/actions.py` — validated transitions, scopa (not on move
  40), residual collection to the last capturing team, `MoveEvent`/`MoveResult`.
- `src/asso/engine/scoring.py` — carte/denari/settebello/primiera/scope,
  match accumulation, target 21 + oltranza decision.
- `src/asso/engine/match.py` — injected-RNG dealing, `play_hand`,
  `finish_hand`, `start_next_hand`, `play_match`.
- `src/asso/engine/replay.py` — `replay` and SHA-256 `state_digest`.
- `src/asso/engine/errors.py` — engine error hierarchy.
- Tests: `tests/test_engine_{cards,state,legal,actions,scoring,match,fixtures,soak}.py`
  plus shared helpers `tests/engine_support.py`; `tests/__init__.py` makes the
  helpers importable and type-checkable.

## Acceptance / checkpoint

- [x] CP02 — **10.000 smazzate casuali senza perdita/duplicazione carte**:
      `tests/test_engine_soak.py` deals 10.000 hands with a fully specified
      in-repo LCG and calls the full `validate_state` (40-card partition,
      unique ids, hand sizes, turn rotation, table invariants) after **every
      move**; 400.000 moves validated.
- [x] CP02 — **40 mosse per smazzata**: the soak asserts exactly 40 moves and
      `move_number == 41` / `hand_over` for every hand; fixtures replay the
      move sequences 33..40 / 1..40 exactly.
- [x] CP02 — **replay identico**: every soak action log is replayed to an
      identical final state and digest; a pinned aggregate digest
      (`9ebb7c6e…`) makes the 10.000-hand run a reproducible regression;
      each hand is also replayed twice in `test_engine_fixtures.py`.
- [x] CP02 — **fixture tutte PASS**: all 9 approved P01 fixtures replay with
      identical events, final state (table, piles, scope, last capture,
      residuals) and hand scores (7 scored fixtures); the fixture snapshot
      round-trips byte-for-byte.
- [x] Review rework N1-N7 applied in `dba8ee9` (state validation, scored
      hand guard, canonical hands, replay validation, `play_hand` guard,
      fixture move/position assertions, dead code); digests re-pinned.
- [x] Human sign-off 2026-11-29 ("Ok P02 Approvato"): ADR-0004 accepted;
      P02 APPROVED and merged into `main`.
- [x] No scope drift: only `src/asso/engine/*`, `tests/*` and the P02 docs/
      report/backlog entries are touched; no rule, fixture, threshold or
      protocol contract is modified.

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P02-engine.md`: commands and outcomes, hashes (git blobs),
  dependency inventory, secret-scan note, CP02 mapping, digest evidence and
  explicit limits.
- ADR-0004 records the engine architecture/state contract decisions
  (Proposed, pending this review).

## Review

- Independent review (`docs/review/P02-engine.md`): **PASS**, no blocking
  findings, non-blocking notes N1-N8. Merge gate still needs human sign-off
  for ADR-0004 (engine state / action-id contract).
- Implementer rework `dba8ee9` addresses N1-N7 (state validation, scored-hand
  guard, canonical hands, replay validation, play_hand guard, fixture
  move/position assertions, dead code) and re-pins all digests; suite
  `217 passed`, CI run #46287322750 success (3.12/3.14, secret scan,
  inventory). An independent re-check of `dba8ee9` is required before the
  merge gate opens; no self-approval.
- **Human sign-off 2026-11-29:** P02 APPROVED (ADR-0004 Accepted, this step
  APPROVED, merge into `main`). The implementer did not self-approve: the
  review PASS and the human gate are the approving acts.
