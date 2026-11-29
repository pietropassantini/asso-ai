# ADR-0003 — Scopone scientifico rules approval and rules_version freeze

Status: Accepted
Date: 2026-11-29 (human/expert sign-off)

## Context

P01 formalizes the game rules for the whole project (PRD §2, §4 P01; gate
PRD §7: "Regolamento locale: approvazione esperto P01; nessuna variante
implicita"). The first submission failed independent review (B1–B6: wrong
game, invalid fixtures, red lint); it was reworked into
`docs/rules/001-scopone-rules.md` (Scopone scientifico as a capture game)
plus 8 fixtures partitioning the 40-card deck, with content-level tests.
CP01 requires fixtures approved and `rules_version` frozen by the expert.

## Decision

- The rules document `docs/rules/001-scopone-rules.md` is **approved** as the
  project's game regulation, including its local-variant defaults (§11):
  target 21 points; counterclockwise play order with positions numbered in
  play order; first dealer pos 4 rotating per hand; no scopa on the final
  move (mossa 40); primiera with a missing suit scores 0; asso piglia tutto,
  napola and re bello excluded; capture mandatory when possible; tie at
  target resolved by extra hands (oltranza).
- `rules_version` is **frozen** to `scopone-0.1.0` (the `-draft` suffix is
  dropped). All fixtures, state snapshots and engine output (P02) must
  declare this version.
- The 8 fixtures in `docs/rules/fixtures/fixtures.json` are approved as
  DRAFT→APPROVED reference vectors: `approved_by` / `approved_at` are set and
  the file's `fixture_version` is frozen to `scopone-0.2.0`.

## Alternatives considered

- Keeping `rules_version` at `-draft` until P02: rejected — CP01 explicitly
  requires the freeze before the engine step, and P02 must target a stable
  contract.
- Approving with alternative variants (11/31 target, napola included,
  optional capture): rejected by the expert; any future change requires a new
  `rules_version` and a new human sign-off.

## Consequences

- P02 (engine) implements against `scopone-0.1.0` and must replay the
  approved fixtures as acceptance tests; the fixture validators in
  `tests/test_fixtures.py` remain as data-level guards.
- Any change to the regulation (including §11 defaults) requires a new
  `rules_version` bump, ADR and human approval; no silent variants.
- The independent review re-check of the reworked P01 is still required
  before merge (AGENTS.md: merge only after reviewer PASS); this ADR records
  the human/expert gate only.

## Notes

- **Human/expert sign-off (2026-11-29):** the expert approved the rules and
  the fixture set ("Ok APPROVATO da esperto"); decision accepted, status
  Accepted.
- Post-approval note (review re-check R4, 2026-11-29): fixture `FIX-009`
  (`match_over` / `target_reached`) was added to the approved fixture set at
  the independent reviewer's request, under the same frozen `rules_version`
  `scopone-0.1.0`; the set now counts 9 fixtures. No rule was changed.
