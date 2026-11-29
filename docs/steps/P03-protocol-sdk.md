# P03 — Protocol e SDK

| Field | Value |
|-------|-------|
| ID | P03 |
| Title | Protocol e SDK |
| Status | APPROVED (review PASS + human sign-off 2026-11-29; merged into `main`) |
| Depends on | P02 (APPROVED; engine merged into `main` @ `b7e2b5a`, ADR-0004 accepted) |
| PRD section | docs/PRD.md §2 (Protocol, SDK), §4 P03 |
| Branch | `p03-protocol-sdk` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implement per-seat views, serialization, canonical encoder, agent interface
and multi-agent adapter.
```

## What was implemented

- `src/asso/protocol/observation.py` — `PROTOCOL_VERSION`
  (`asso-protocol-0.1.0`), `PublicMove`, `Observation` (frozen, canonical
  JSON, strict `from_dict`/`from_json`, digest), `observe(state, seat,
  history)`, `validate_observation`.
- `src/asso/protocol/actions.py` — canonical action ids (strict parser) and
  rules §10 wire object.
- `src/asso/protocol/errors.py` — `ProtocolError` hierarchy.
- `src/asso/sdk/agent.py` — `Agent`, `AgentFactory`, `SeatContext`,
  `AgentError`.
- `src/asso/sdk/encoder.py` — canonical encoder `asso-canonical@0.1.0`
  (257 features, batch over N candidates, pinned spec digest).
- `src/asso/sdk/adapter.py` — `MultiAgentAdapter` (fresh agent per seat and
  hand, no fallback move), `HandRecord` (verified replay log), `MatchRecord`.
- `src/asso/sdk/replay.py` — `verify_record`, `seat_observations`.
- `src/asso/sdk/conformance.py` — `check_agent` conformance kit.
- Tests: `tests/test_protocol_{actions,observation,noninterference,layering}.py`,
  `tests/test_sdk_{encoder,adapter,conformance}.py`, helpers
  `tests/protocol_support.py`.
- ADR-0005 (Proposed) records the protocol / encoder / SDK contracts.

## Acceptance / checkpoint

- [x] CP03 — **non interferenza**: `test_protocol_noninterference.py`
      re-deals the hidden hands of the other seats for 400 random positions
      × 4 seats × 3 variants (4.800 comparisons, every move number 0..39):
      observation JSON, digest, legal action ids and encoder batch are
      identical; negative controls prove sensitivity to the own hand and to
      public history. `test_no_hidden_card_ever_appears_in_any_seat_view`
      scans every card id in every view.
- [x] CP03 — **azioni stabili**: every legal action of 50 seeded hands
      round-trips id ↔ action ↔ wire; ids unique; non-canonical spellings
      rejected; stream digest pinned; adapter result equals the engine
      `play_hand` with the same choice rule.
- [x] CP03 — **test contratti**: exact observation key set, strict
      versioned parsing with 20 tampering negatives, fixture observations
      pinned, encoder spec digest and row digest pinned, `HandRecord`
      round-trip with tamper detection, layering test.
- [x] Model state separated per seat and per hand; shared or re-used agent
      objects rejected.
- [x] No scope drift: only `src/asso/{protocol,sdk}`, new tests and P03
      docs/report/backlog; engine, rules and fixtures untouched.

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P03-protocol-sdk.md`: commands and outcomes, hashes, pinned
  digests, CP03 mapping and explicit limits.
- ADR-0005 — **Accepted** (human sign-off 2026-11-29).

## Review

- Independent review (`docs/review/P03-protocol-sdk.md`, `52d9594`):
  **FAIL**, blocking B1 (non-adjacent agent reuse), B2 (stateful
  deterministic agents rejected), B3 (impossible history accepted); notes
  N1-N2.
- Rework `9818de7` addresses B1-B3 and N2 (see report); suite `340 passed`, CI run
  #46291864119 success.
- Re-check (`dd713c8`): **FAIL**, B1/B2/N1/N2 resolved, B3 partly open
  (suffix capture arithmetic, last capturer from latest capture).
- Second rework `f3e31b3` enforces every locally decidable suffix
  constraint; suite `347 passed`. An independent re-check is required; the
  implementer does not self-approve.
- Second re-check (`8c4345f`): **FAIL**, B3 still open — suffix capture
  ownership (a capture proven by the suffix could sit in the other team's
  pile; residual cards of a completed hand unchecked).
- Third rework: `_check_history_suffix` now requires every suffix capture's
  played and captured cards to be in the capturing team's advertised pile,
  and the cards known to remain on the table at the end of a completed hand
  to be in the last capturing team's pile (§6 residuals). Regression,
  negative and positive tests added; suite `351 passed`.
- Third re-check (`d5389d2`): **PASS** on `117d218` (code `fac1557`) —
  B1/B2/B3/N1/N2 all resolved; suite, lint, format, mypy, pip check and
  exact-HEAD CI green; independent ownership/residual probes rejected and
  positive controls accepted.
- Human sign-off 2026-11-29 ("review pass e ADR-005 approvato"): ADR-0005
  accepted; P03 APPROVED and merged into `main`. The implementer did not
  self-approve: the reviewer PASS and the human gate are the approving acts.
