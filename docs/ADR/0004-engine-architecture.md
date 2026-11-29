# ADR-0004 — Engine architecture and state contract

Status: Accepted (P02 human sign-off, 2026-11-29)
Date: 2026-11-29

## Context

P02 implements the authoritative game engine for `rules_version`
`scopone-0.1.0` (frozen by P01/ADR-0003) against the nine approved fixtures.
The PRD (§2) requires a pure, headless, deterministic engine that is the sole
authority on the complete state and on legal moves; it must not depend on the
runtime (P05), and it must expose enough structure for the per-seat protocol
views of P03. CP02 requires 10.000 random deals without card loss or
duplication, exactly 40 moves per hand, identical replay and all fixtures
green.

The engine has no predecessor in the repository, so this ADR records the
implementation contracts that P03..P11 will build on. It changes no rule, no
threshold and no PRD scope.

## Decision

- **Pure standard library.** `src/asso/engine` imports only the Python stdlib
  (no NumPy, no I/O, no network, no logging side effects). Python ≥ 3.12.
- **Immutable state.** `GameState` holds a `MatchState` and a `HandState`;
  both are frozen slotted dataclasses whose collections are tuples (hands
  indexed by position 1–4, piles by team A/B, scope as a pair of ints).
  `apply_action` returns a new state; no function mutates a state in place.
  This makes replay equality a structural comparison and removes aliasing
  bugs.
- **Injected RNG only.** The engine never calls the `random` module directly.
  `deal_hand` and `start_next_hand` take a `Shuffler`; random play takes a
  `RandomSource` (`shuffle` + `randrange`). `random.Random` satisfies both
  protocols; tests also use a fully specified in-repo 64-bit LCG so CP02
  evidence is platform-independent.
- **Two serializations, both explicit.**
  - `GameState.to_dict()` / `from_dict()`: the nested layout of rules §10
    (`rules_version`, `match{hand_number,target_score,game_points,...}`,
    `hand{...}`). `match_over`, `winner` and `hand_scored` are included in
    `match` as engine extensions; they are optional on load.
  - `GameState.to_snapshot()` / `from_snapshot()`: the flat layout of the
    approved P01 fixture states, so fixtures load with zero adapters. The
    snapshot emits hands in canonical order and adds the engine `hand_scored`
    flag, so the round-trip is exact on the engine's canonical form
    (`to_snapshot` of a fixture state equals the fixture snapshot up to hand
    order and that one flag, verified for all nine fixtures).
- **Canonical ordering.** Cards sort by `(capture value, suit)` with suit
  order `B < C < D < S`; captured piles are kept in that order; an `Action`
  always stores its captured cards in that order. Hands are sets, not
  sequences (rules §3), so `HandState` canonicalises every hand with the same
  order on construction: two states with the same card sets are equal and
  share the same `state_digest` regardless of deal/fixture ordering. Action
  ids are `"<card>:<c1>+<c2>..."` and `"<card>:-"` for a deposit, giving
  P03/P04 a stable identifier.
- **Turn model.** `move_number` runs 1..40 and then 41 (hand over). Move 1 is
  played by the seat after the dealer (`dealer % 4 + 1`); the turn advances by
  one seat per move. Dealer rotation is frozen by P01 §11.3
  (`dealer = (hand_number + 2) % 4 + 1`). Hand sizes are derived from
  `move_number` and the opening seat by `validate_state`.
- **Rules enforced here, not in callers.** Capture priority (equal value),
  mandatory capture, scopa (never on move 40), residuals to the last
  capturing team and the full §7 scoring live in the engine. The engine is the
  single source of truth; nothing silently substitutes an illegal move —
  `IllegalActionError` says *why* a move was rejected.
- **Guards on state-entry functions.** `validate_state` also rejects scope
  points beyond the moves played, a `last_capturing_team` whose pile is empty,
  and `hand_scored` on a running hand. `replay` validates its initial state,
  `play_hand` refuses a match already over, and `finish_hand` refuses to score
  a hand twice (`MatchState.hand_scored`), so orchestration cannot silently
  duplicate points.
- **Errors.** Every engine error derives from `EngineError`; rule violations
  also derive from `ValueError` (`RulesError` → `InvalidCardError`,
  `InvalidStateError`, `IllegalActionError`, `HandNotOverError`).
- **Evidence contract.** `validate_state` checks every §12 invariant,
  `state_digest` is a SHA-256 over canonical JSON, and `replay` re-executes a
  recorded action log validating each move. CP02 evidence: all nine fixtures
  replayed exactly, 10.000 random hands with per-move full validation,
  40 moves per hand, every action log replayed to an identical final state.

## Alternatives considered

- **Mutable dict state with in-place updates** (as the PRD §10 JSON suggests):
  rejected — replay identity, rollback and multi-seat reuse become fragile,
  and equality would depend on dict ordering.
- **Passing a seed instead of an RNG object**: rejected — the engine would own
  a global RNG implementation choice; injecting the source keeps the engine
  vendor-neutral and testable with fakes.
- **Storing cards as strings inside the state**: rejected — string ids are the
  wire format, but engine code needs capture/primiera values and suit
  grouping thousands of times per hand; a validated `Card` value object keeps
  lookups cheap and invalid ids impossible.
- **Keeping the table as a set**: rejected — the approved fixtures pin the
  visible table order in `table_after`, and that order is part of the event
  evidence.
- **Duplicating scoring only in tests**: rejected — CP02 scores the fixtures
  through the engine itself (`expected.hand_score`), so tests cannot hide an
  engine scoring bug behind a re-implementation.

## Consequences

- P03 can build per-seat views from `GameState` without touching engine
  internals; it must not expose other hands or RNG state.
- Any change to a rule, a threshold or the `scopone-0.1.0` contract requires a
  new `rules_version`, a new ADR and human sign-off (ADR-0003).
- Serialization is stable enough for P05/P06 but remains "engine + §10
  minimum"; P03 owns the frozen protocol versioning. Canonical hands and the
  `hand_scored` flag are engine-side decisions; a re-check after the
  independent review (N1-N7) tightened validation, canonicalised hands and
  re-pinned the digests.
- The 10.000-deal soak test dominates the suite runtime (~1 minute). It is
  intentional: it is the CP02 checkpoint and validates the partition after
  every single move.
- `src/asso/engine` stays dependency-free, so later steps can reuse it in
  isolated workers without pulling in NumPy/ONNX.

## Notes

- **Independent review of P02 (2026-11-29):** PASS, no blocking findings,
  non-blocking notes N1–N8; the implementer reworked N1–N7 in commit
  `dba8ee9` (state validation, `hand_scored` guard, canonical hands, replay
  validation, `play_hand` guard, fixture move/position assertions, dead code)
  and re-pinned the digests. Re-check of `dba8ee9` and this ADR's contract
  were the open merge-gate items.
- **Human sign-off (2026-11-29):** the repository owner approved P02
  ("Ok P02 Approvato"), covering the engine including the review rework and
  accepting this ADR's state / action-id contract. P02 is APPROVED and merged
  into `main`; any future change to these contracts requires a new ADR and
  human sign-off.
