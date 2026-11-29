# Review — P01 (Regolamento e specifiche)

Independent review per `docs/review/TEMPLATE.md`. Produced by a separate agent
session (Claude Code) that authored none of the implementation commits under
review.

| Field | Value |
|-------|-------|
| Reviewer | Claude Code — independent review session (distinct from the implementer "pi coding agent") |
| Step | P01 |
| Branch | p01-rules |
| Commit | 2a7c33a (re-check, branch HEAD = `origin/p01-rules`); original review targeted `ff5d9b7` |
| Date | 2026-11-29 (first review) · 2026-11-29 (re-check) |

## Verdict

- [x] PASS *(after re-check — see "Re-check" section; original FAIL preserved below and in git history)*
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

*Original verdict (ff5d9b7):* the step cannot proceed to the expert gate in its current form: the
specification does not describe Scopone scientifico (PRD §1/§2), the fixtures
contradict the specification and the deck, and the report claims a green lint
that is not reproducible.

## Required evidence (repeated, not trusted from the report)

| Command | Report claim | Reviewer outcome |
|---|---|---|
| `.venv/Scripts/python -m pytest -q` | 20 passed | 20 passed — **OK** |
| `.venv/Scripts/python -m ruff check .` | All checks passed! | **FAIL** — `I001` import block un-sorted (`tests/test_fixtures.py:3`), `E501` line 106 > 100 (`tests/test_fixtures.py:27`) |
| `.venv/Scripts/python -m ruff format --check .` | 13 files already formatted | **FAIL** — `Would reformat: tests\test_fixtures.py` (1 would be reformatted, 11 already formatted) |
| `.venv/Scripts/python -m mypy` | Success, 12 files | Success, 12 files — **OK** |
| `sha256sum` of the 4 files in the report | listed | all 4 hashes **match** |
| CI on `p01-rules` | not mentioned | not verified (no `gh` CLI in reviewer env); with ruff red locally, CI is expected red |

- [x] Re-run suite — 2 of 4 gates red
- [x] PRD/CP01 verified — not met (see B1–B4)
- [x] Scope drift — none: diff `main..HEAD` touches only the 6 declared files
- [x] Secrets — none added (diff is docs/JSON/test only, manually inspected)
- [x] Report honesty — **false claims** on ruff check / ruff format (B5)

## Findings

### Blocking findings (must fix before merge)

**B1 — Wrong game.** `docs/rules/001-scopone-rules.md` specifies a
trick-taking game (lead, follow suit, highest card of led suit wins the trick,
10 tricks of 4 cards). Scopone scientifico is a *fishing/capture* game: a card
played captures a card of equal value from the table, or a combination of
table cards summing to its value; otherwise it is laid on the table. PRD §2
line 11 itself says "tavolo inizialmente vuoto" — a concept absent from the
spec. Every downstream step (P02 engine, P03 protocol, P07 dataset) would be
built on the wrong rules.

**B2 — PRD-mandated topics missing or misdefined** (PRD §2: "priorità presa di
pari valore, combinazioni, ultima presa, scope finali, primiera, pareggi, carte
residue e fine partita"):
- *Priorità pari valore*: must be the rule "if a single card of equal value is
  on the table it must be taken in preference to a sum combination" (and choice
  among several equal-value cards). Spec redefines it as a tie-break between
  trick cards.
- *Combinazioni*: absent (sum captures, choice among multiple combinations).
- *Scope / scope finali*: absent entirely (clearing the table = 1 point; whether
  the last-play scopa counts).
- *Ultima presa*: absent (cards left on the table go to the last capturer).
- *Carte residue*: declared "nessuna" — wrong; residual table cards at end of
  hand are exactly the case to formalize.
- *Primiera*: redefined as "+5 to the team winning the first trick". Primiera is
  the comparison of best card per suit with the standard table (7=21, 6=18,
  A=16, 5=15, 4=14, 3=13, 2=12, figures=10). Missing also: carte (most cards),
  denari/ori (most of the money suit), settebello.
- *Punteggi / partita*: "sum of card values" is not Scopone scoring; target
  score of the match (e.g. 11/21/31) and tie rule at the target are undefined.
- *Contratti*: PRD prompt asks to formalize contracts (card encoding, state,
  legal-move output); nothing is defined.

**B3 — Deck inconsistent and internally contradictory.**
- French suits with ranks 2..10 + Assi: Scopone uses Italian 40-card deck
  (Denari/Coppe/Spade/Bastoni, A–7 + Fante/Cavallo/Re = 8/9/10; Asso = 1).
- Line 10 says Asso "valore 11", line 11 says "Assi → 14", §6.1 says "14 vs
  rank 11". Three values for one card.
- Fixture suit names use `Spazi` (not `Spade`) and two card formats
  (`"Spazi 10"` vs `"Assi Spazi"`).

**B4 — Fixtures invalid and unverifiable.**
- Duplicate cards in a 40-unique-card deck (checked by script):
  FIX-001 `Spazi 2`×3, `Spazi 5`×2, `Cuori 2`×2, `Fiori 2`×2, `Quadri 2`×2;
  FIX-002 `Spazi 10`×2; FIX-005 `Spazi 2`×4.
- FIX-001 hands are 10 cards each but not a valid partition of the deck.
- FIX-005 "tie": with the spec's own rules one player wins all 4 cards, so it is
  not a tie.
- FIX-004 has 1 card per player yet expects `tricks_after_last: 10` without the
  prior state.
- FIX-001 `expected.captures` is free prose ("pos1 vinca la maggior parte delle
  prese"), not a checkable expectation; FIX-006 has no input at all.
- No fixture covers combinations, priority of equal value over sum, scope,
  last-capture of residual cards, or primiera calculation — i.e. CP01 coverage
  is not achievable from this set even after approval.

**B5 — Report claims not reproducible.** `reports/P01-rules.md` states
`ruff check` "All checks passed!" and `ruff format --check` "13 files already
formatted" (also arithmetically wrong: "10 pre-existing + 1 new" ≠ 13). Both
gates are red at the reviewed commit. AGENTS.md: "Never declare PASS without
evidence."

**B6 — Tests are structural only.** `tests/test_fixtures.py` checks keys/IDs,
not content. No test enforces: 40 unique cards in the declared deck, no
duplicates across hands, valid card identifiers, hand sizes, machine-readable
`expected`. B3/B4 would have been caught by such tests. Required "negative"
tests should include a fixture with a duplicate card being rejected.

### Non-blocking findings

- N1: literal `\n` at `docs/rules/001-scopone-rules.md:22`.
- N2: Italian/terminology errors ("dello semi", "prese vinti", "cartezzo",
  "Intercambi tetto", "Positiv"); "Mazziere" is the dealer, not the trick
  leader. Hurts expert review.
- N3: Markdown has no blank lines before headings; renders poorly.
- N4: Hand-rolled `try/except AssertionError` in negative tests → use
  `pytest.raises(AssertionError)`.
- N5: Fixture `owner: "expert-approval-pending"` mixes owner and status; add
  explicit `approved_by` / `approved_at` fields for the gate.
- N6: Report says gitleaks "not applicable without remote" — remote exists
  (`origin/p01-rules`); CI secret scan should be cited.

## Required for re-check

1. Rewrite the spec for Scopone scientifico (Italian deck, empty table, capture
   by equal value / sum, priority rule, scope, last capture, scoring: carte,
   denari, settebello, primiera, scope; match target and ties; turn order and
   dealer rotation). List every local-variant choice explicitly as DRAFT
   decisions for the expert (e.g. scopa on last play, Napola/re bello
   excluded/included, asso piglia tutto excluded).
2. Define minimal contracts (card ID encoding, state fields, legal-move set).
3. Rebuild fixtures with valid unique cards, full initial state, explicit
   move sequence and machine-checkable expected outputs, covering every CP01
   category plus combinations and residual cards.
4. Add content-level tests (deck validity, no duplicates, schema of expected).
5. Make ruff check / ruff format green; correct the report with real outputs.


## Re-check (commits 534d03d, 2a7c33a)

### Evidence (repeated by reviewer)

| Check | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest -q` | 35 passed — **OK** |
| `.venv/Scripts/python -m ruff check .` | All checks passed! — **OK** |
| `.venv/Scripts/python -m ruff format --check .` | 12 files already formatted — **OK** |
| `.venv/Scripts/python -m mypy` | Success, 12 source files — **OK** |
| `sha256sum` of the 4 files in the report | all 4 match (`f717c40c…`, `8167b723…`, `ad426b8d…`, `7e975c83…`) |
| CI (GitHub Actions API, reviewer query) | run #7 `ff5d9b7` failure · run #8 `534d03d` **success** · run #9 `2a7c33a` **success** |
| Scope | `ff5d9b7..HEAD` touches only the declared P01 files + this review file |
| Secrets | none: diff is Markdown/JSON/test only, inspected |

**Independent reference simulation.** The reviewer wrote a separate
replay/scoring script (outside the repo, not derived from
`tests/test_fixtures.py`) implementing spec §4–§8: 40-card partition,
distinct table values, hand size vs `move_number`, turn order, equal-value
priority, sum combinations, mandatory capture, scopa (not on move 40),
residuals to last capturer, carte/denari/settebello/primiera/scope, game
points and match end. Result on all 8 fixtures: **ALL FIXTURES CONSISTENT
WITH REFERENCE**, including `legal_actions`/`forbidden` of FIX-002/003.

**Mutation check of the in-repo validator:** sum capture chosen over an
equal-value card (FIX-002), an invalid sum (FIX-005) and a tampered `scopa`
flag (FIX-004) are all detected.

### Findings disposition

| Finding | Status |
|---|---|
| B1 wrong game | **Resolved** — spec is Scopone scientifico (capture game, empty table) |
| B2 PRD topics | **Resolved** — priority, combinations, scope/scope finali, ultima presa, residue, primiera table, carte/denari/settebello, ties, target, contracts (§10), invariants (§12); local variants listed in §11 |
| B3 deck | **Resolved** — Italian deck D/C/S/B, A=1…Re=10, canonical `rank+suit` ID |
| B4 fixtures | **Resolved** — 8 fixtures, exact partitions, explicit moves, machine-checkable expectations, verified by reference sim |
| B5 report honesty | **Resolved** — report outputs reproduced exactly |
| B6 content tests | **Resolved** — replay + scoring validation, 8 negative tests with `pytest.raises` |
| N1–N6 | **Resolved** |

### New non-blocking findings (fix before the expert gate, not merge-blocking)

- R1: FIX-007 `summary` says team B has the "7 di coppe" — wrong, `7C` is in
  team A; B's coppe best is `6C` = 18. Numbers (78) are correct; text only.
- R2: FIX-008 `summary` says "Punti partita 20-20: entrambe raggiungono il
  target" — 20-20 is the *initial* score; the target is reached at 22-22.
- R3: spec §8 wording is ambiguous for e.g. 22-21 (both over target, one
  ahead). Tests treat it as `match_over` (strict lead at end of hand); state
  this explicitly in §8 for the expert.
- R4: no fixture exercises `match_over: true` / `reason: "target_reached"`;
  that path in the validator is untested. Add one (e.g. 20-18 → 23-19).
- R5: no explicit negative test for "sum chosen instead of equal-value
  card"; validator catches it (verified by mutation), add a pinned test.

### Re-check verdict

**PASS** for the implementation review. CP01 itself is **not** yet met: PRD
requires fixtures *approved by an expert* and `rules_version` frozen. Both
are human gates.

## Merge gate

- [x] At least one independent reviewer PASS recorded (re-check)
- [ ] Human sign-off — expert approval of rules/fixtures (incl. §11 DRAFT
      decisions) + `rules_version` freeze (PRD §7, CP01)
- [ ] PR/merge only after APPROVED — **do not merge before the expert gate**
