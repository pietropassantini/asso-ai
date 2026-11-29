# ADR-0005 — Protocol, canonical encoder and SDK contracts

Status: Accepted (P03 human sign-off, 2026-11-29)
Date: 2026-11-29

## Context

P03 (PRD §4) implements per-seat views, serialization, a canonical encoder,
the agent interface and a multi-agent adapter on top of the P02 engine
(ADR-0004, rules `scopone-0.1.0`). PRD §2 fixes the content of an
observation (own hand, table, ordered public history, public scores,
position, legal actions; never other hands, evaluation seeds or RNG state),
the action identity (card played + set of captured cards, canonical id),
the separation of model state per seat and per hand, and the runtime input
(observation + candidate move, batch of N moves, N finite scores). CP03
requires non-interference tests, stable actions and contract tests.

## Decision

- **Layering.** `asso.engine` ← `asso.protocol` ← `asso.sdk`. All three are
  pure standard library; none imports a runtime/ML package. Enforced by
  `tests/test_protocol_layering.py`.
- **Protocol version `asso-protocol-0.1.0`.** An `Observation` is a frozen
  dataclass of tuples, serialized to canonical JSON (sorted keys, compact)
  with exactly these fields:
  `protocol_version, rules_version, seat, match{hand_number, target_score,
  game_points}, hand{dealer, move_number, turn, my_hand, table, captured,
  scope, last_capturing_team, hand_sizes, history}, legal_actions`.
  Parsing is strict (exact key sets, version match) and fully validated
  (dealer/turn rotation, hand sizes, card uniqueness, table invariants,
  history numbering/positions, legal actions recomputed from `my_hand` +
  `table`, a completed hand always has a last capturing team).
- **What is public.** Table (engine order), captured piles of both teams
  (every capture is face up and derivable from the history), scope, last
  capturing team, hand sizes, dealer, move number, turn, match score and
  target. `my_hand` and piles are sets and are listed in canonical card
  order. Legal actions are listed only for the seat in turn.
- **History.** The orchestrator supplies the public history of the current
  hand as `PublicMove(move, position, action, scopa)`; it may be a
  consecutive suffix (mid-hand snapshots such as the P01 fixtures have no
  earlier log) but must end at the last played move. Earlier hands are
  summarised by `game_points` only.
- **History validation boundary (review rework B3).** A *complete* history
  (starting at move 1) is replayed from the empty initial table using public
  information only: each card is played once, each capture must be in the
  §4 legal set for the replayed table, the scopa flag must be exact (never on
  move 40), residuals go to the last capturer at move 40, and the replayed
  table (order included), piles, scope and last capturing team must equal
  the advertised ones. A *suffix* history gets every locally decidable
  check (re-check rework): single use of each card; a card played in the
  suffix is capturable later only if it was deposited; capture arithmetic
  (captured values sum to the played value); cards deposited in the suffix
  and not yet captured are known table cards, so a deposit is illegal if
  they offer any capture, a sum capture is illegal if one of them has equal
  value, and a scopa must take all of them; after a scopa inside the suffix
  the table is fully known, legality is exact (§4) and the advertised table
  must equal it; known table cards remaining must be the most recent cards
  of the advertised table; no scopa on move 40; suffix scopas never exceed
  the advertised scope; the last capturing team is the team of the latest
  capture in the suffix; every capture of the suffix must be recorded in the
  capturing team's advertised pile (played card and captured cards — a card
  never changes owning team after a capture); on a completed hand, cards
  known to remain on the table after the last move were collected by the
  last capturing team (§6 residuals) and must be in that team's pile.
  Reachability of an
  arbitrary snapshot and sender authentication are out of scope. The same
  checks run in `observe` and on received messages; none uses hidden hands.
- **Actions.** Canonical ids from ADR-0004 (`7D:-`, `7D:3C+4S`); the parser
  rejects any non-canonical spelling instead of normalising it. The rules §10
  wire object `{"card", "capture"}` is accepted with exact keys and canonical
  capture order.
- **Encoder `asso-canonical@0.1.0`.** Reads only an `Observation`.
  257 features: 4×40 card blocks (hand, table, pile mine, pile theirs),
  15 seat-relative scalars (move progress, scope, game points, hand sizes in
  order self/next/partner/prev, last capture mine/theirs, dealer relative
  one-hot), then 82 action features (played-card one-hot, captured cards,
  is_capture, is_scopa). Cards in `DECK_IDS` order; values are finite
  floats (in [0, 1] except points beyond target in oltranza or more than
  10 scope). `encode_batch` emits one row per candidate in canonical
  legal-action order and rejects illegal or duplicate candidates. The spec
  (`encoder_spec()`) and its SHA-256 are pinned; any layout or scale change
  requires a new encoder version. History order is not encoded in v0.1.0.
- **Agent interface.** `Agent.act(observation) -> action id` and optional
  `on_hand_end(final_observation)`. Agents are created by an `AgentFactory`
  with a `SeatContext(seat, team, hand_number)`.
- **State separation (review rework B1).** `MultiAgentAdapter` calls the
  factory once per seat per hand. An `AgentLifetimeGuard` admits each agent
  object once for its whole lifetime: issuing the same *live* object again —
  other seat, next hand or any later hand — is an `AgentError`. The guard
  holds weak references keyed by `id()` and checks identity, so recycled ids
  of collected agents are never reported, while factory caches (which keep
  agents alive) always are. A guard can be shared across adapters (the
  conformance kit does). Shared read-only resources (weights) live in the
  factory.
- **No fallback.** An agent that raises, returns a non-string or an id not in
  `legal_actions` produces `AgentError(seat, move, reason)`; no move is
  substituted (PRD §5). The tournament forfeit rule is out of scope (P10/P11).
- **Records.** `HandRecord` (`asso-hand-record-0.1.0`) stores the full
  initial state, the action ids and the final digest; loading re-plays and
  re-verifies it. A record contains every hand and is an audit/replay
  artifact only, never an agent input.
- **Conformance kit (review rework B2).** `check_agent` always reports
  illegal/raising agents and lifetime violations (one guard for every hand,
  repeat and probe of the run; hand numbers increase across seeds). With
  `require_deterministic` (default) it also requires an identical action log
  on a repeated hand and, per seat, identical choices from a fresh agent fed
  the *same ordered prefix* of JSON-round-tripped observations: deterministic
  per-hand memory is legal. Stochastic agents pass only if their randomness
  is derived from the factory/`SeatContext`; otherwise use
  `require_deterministic=False` (mandatory checks still apply). The stricter
  `require_stateless` (default off) demands that a fresh agent given only the
  latest observation agrees, for agents that claim to be pure functions.

## Alternatives considered

- **Dropping captured piles from the view** (force agents to rebuild them
  from history): rejected — piles are public, mid-hand snapshots have no
  full history, and the encoder needs them.
- **Absolute seat/team encoding**: rejected — seat-relative features let one
  model play any seat without learning four mappings.
- **Reusing one agent object per seat for the whole match**: rejected — PRD
  §2 requires state separated per seat and per hand; memory across hands
  would also leak information between evaluation deals.
- **Lenient action-id parsing** (normalise capture order): rejected — one
  action must have exactly one identifier on the wire, so logs and caches
  compare by string equality.
- **NumPy arrays from the encoder**: deferred to P05 (runtime); P03 adds no
  dependency.

- **Encoder rotation invariance (review N2).** Verified metamorphically: the
  same situation rotated by one seat (teams, piles, scope, points, last
  capture swapped, dealer advanced) encodes to identical rows for all 257
  features.

## Consequences

- P04 baselines implement `Agent`; P05 consumes `encoder_spec()` for
  `encoder.json` and converts `EncodedBatch.rows` to float32 arrays; P06/P11
  speak the observation JSON on the wire; P07 builds datasets with
  `seat_observations`.
- A change to the observation fields, the action id grammar, the encoder
  layout or the separation policy requires a new version, an ADR and human
  sign-off.
- `.asso` export, argmax tie-break and declarative encoder customisation
  belong to P05 and are not decided here.

## Notes

- **Independent review (2026-11-29):** FAIL with blocking findings B1
  (non-adjacent agent reuse), B2 (stateful deterministic agents rejected by
  conformance), B3 (impossible complete history accepted) and notes N1-N2.
  The rework records the decisions above; status stays Proposed until the
  re-check PASS and human sign-off.
- **Re-check (2026-11-29):** B1, B2, N1, N2 resolved; B3 partly open —
  suffix histories accepted impossible capture arithmetic and a last
  capturer contradicted by an earlier capture in the suffix. The second
  rework enforces all locally decidable suffix constraints listed above.
- **Second re-check (2026-11-29):** the arithmetic and last-capturer fixes
  verified; B3 still open on pile ownership — a capture proven by the
  suffix could be advertised in the other team's pile, and residual cards
  of a completed hand were unchecked. The third rework adds the two pile
  constraints listed above (capture ownership and §6 residual collection).
- **Third re-check (2026-11-29, `117d218` / code `fac1557`):** **PASS** —
  B1, B2, B3, N1 and N2 all resolved; full suite, lint, format, mypy and
  exact-HEAD CI green; independent ownership/residual probes rejected and
  positive controls accepted.
- **Human sign-off (2026-11-29):** the repository owner approved P03
  ("review pass e ADR-005 approvato"), accepting this ADR's protocol,
  encoder and SDK contracts, including the reworks `9818de7`, `f3e31b3`
  and `fac1557`. P03 is APPROVED and merged into `main`; any future change
  to these contracts requires a new ADR and human sign-off.
