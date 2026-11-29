# Report — P02 Engine

Branch: `p02-engine` (from `main` @ `763a5d2`, P01 merge)
Code commit: `d018486` — `feat(p02): pure deterministic Scopone engine (rules scopone-0.1.0)`
Implementer: pi coding agent (P02)
Date: 2026-11-29
Rules version: `scopone-0.1.0` (frozen by P01 / ADR-0003)

## Context

P01 is APPROVED: rules formalized and frozen, 9 fixtures approved by the
expert gate. P02 implements the authoritative engine, legal-action generator,
scoring, replay and injected RNG against those fixtures. Status is
**WAITING_INDEPENDENT_REVIEW**; this report claims **no PASS**.

## What was done

- `src/asso/engine/cards.py` — canonical Italian 40-card deck (`rank+suit`
  ids, A=1..10=10 capture values, primiera table 7=21/6=18/A=16/5=15/4=14/
  3=13/2=12/figures=10), canonical order `(value, suit B<C<D<S)`.
- `src/asso/engine/state.py` — immutable `MatchState` / `HandState` /
  `GameState`; dealer rotation (`(hand_number+2)%4+1`), opening seat
  (`dealer%4+1`), turn/move mapping, hand-size derivation; §10 nested
  serialization; flat P01 fixture snapshot serialization; `validate_state`
  implementing every §12 invariant.
- `src/asso/engine/legal.py` — `Action` (played card + captured cards,
  canonical order, stable id `7D:3C+4S` / `7D:-`), capture priority
  (equal value → sum subsets → deposit), mandatory capture, full
  `legal_actions` enumeration, `validate_action` with rule-specific errors.
- `src/asso/engine/actions.py` — validated `apply_action`, event stream,
  scopa on table-emptying captures (never on move 40), residual cards to the
  last capturing team, hand-over at move 41.
- `src/asso/engine/scoring.py` — carte, denari, settebello, primiera
  (missing suit = 0), scope points, hand/match accumulation, target 21 with
  strict-lead closure and oltranza on a tie at the target.
- `src/asso/engine/match.py` — `deal_hand` (40 cards, 10 per seat, empty
  table), `play_hand`, `finish_hand`, `start_next_hand`, `play_match`;
  randomness only through the injected `Shuffler` / `RandomSource`.
- `src/asso/engine/replay.py` — validating `replay` and SHA-256
  `state_digest` over canonical JSON.
- `src/asso/engine/errors.py` — `EngineError`/`RulesError` hierarchy.
- Tests: 8 new engine test modules + `tests/engine_support.py` (fixture
  loader, action keys, 64-bit LCG); `tests/__init__.py` makes helpers
  importable and type-checked.
- ADR-0004 (Proposed) records the engine architecture/state-contract
  decisions for P03+.

## CP02 mapping (evidence, not claims)

| CP02 requirement | Evidence |
|---|---|
| 10.000 random deals, no card loss/duplication | `tests/test_engine_soak.py::test_ten_thousand_random_hands_preserve_every_card_and_replay_identically`: 10.000 hands, 400.000 moves, full `validate_state` after **every** move (40 unique cards across hands/table/piles, hand sizes, turn, table invariants); aggregate digest pinned |
| 40 moves per hand | soak asserts `moves == 40`, `move_number == 41`, `hand_over`, `turn is None`, table empty, 40 captured cards for every hand; fixture replays assert move numbering/event streams |
| Identical replay | soak replays all 10.000 action logs → identical state and digest; `test_engine_fixtures.py` replays each fixture twice; `tests/test_engine_match.py` replays a played hand; `state_digest` equality pinned for fixtures |
| All fixtures PASS | 9/9 fixtures: events, final state (table/piles/scope/last capture/residuals) and 7 scored `hand_score` values match exactly; snapshot round-trip byte-for-byte; `test_regression_fixture_final_digests_are_stable` pins the aggregate fixture digest |

Additional invariants covered by tests: equal-value priority over sums/drop
(FIX-002), both sum combinations (FIX-003), scopa before move 40 (FIX-004),
no scopa on move 40 (FIX-005), residuals to the last capturing team
(FIX-001/004/006), primiera with missing suit and 20–20 carte (FIX-007),
2–2 tie and tie at target → oltranza (FIX-008), target reached with strict
lead → match over (FIX-009).

## Commands and outcomes (real output, run on the committed tree)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | `210 passed in 61.68s (0:01:01)` (repeat run; first run `53.81s`; soak alone ~47 s) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `30 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 30 source files` |

Environment: Python 3.14.0 (`.venv`); CI matrix 3.12/3.14 runs the same
commands. No new runtime dependency was added; dev dependencies remain the
pinned P00 set (`pytest==9.0.2`, `ruff==0.15.15`, `mypy==2.4.1`).

### CI (GitHub Actions, verified via API — no `gh` CLI in the environment)

- Branch `p02-engine` pushed to `origin`.
- Run **#46285825245** on commit `3efb911` (`p02-engine`): conclusion
  **success**; jobs: `Quality (Python 3.12)` success, `Quality (Python 3.14)`
  success, `Secret scan` success, `Dependency inventory` success.

## Digest evidence

Fixture aggregate (SHA-256 over `"<id>:<final state digest>"` in FIX-001..009
order): `69bd54d428786c538e63a09c3bc2707336c8cdec076c48f3c116a67c0447dfdc`.

Per-fixture final-state digests:

| Fixture | Digest |
|---|---|
| FIX-001 | `38f0937372e79db0e3b664032076db759f089e265361fc573684126c544ee626` |
| FIX-002 | `6a1048315208caf522ac0f02ed36d4a5b8a4fa6ca7f0ffbc9a55c7d59b03afc8` |
| FIX-003 | `12413d95f701bf0bfbdf2bfe8c50a2457d304a8b238994c9e3fb7e0d37767eef` |
| FIX-004 | `e2901a7cc9fb4aea823c2dcbf0a2f7233d16269305703508ac350c8c1228af47` |
| FIX-005 | `1140b0257256e6b286ee80024905c51fa47ec6564c1bfd984591f9ffd0501cb9` |
| FIX-006 | `6c4c323bbb37f9230b35984e440c632748695f00eced5493cb28a716494daf83` |
| FIX-007 | `9ab9c051631efb5c3fd5ac86b332081dbda9416385ca5a3a09be9be8aa6702dd` |
| FIX-008 | `746466d29e58342b80b4f014e9dcc2071f5bd105de74048cd12305862184a078` |
| FIX-009 | `b5e08f256cc1ff5a4ecd08905f82ec38c5fb2a626b08cbb14e727a4ee87046b3` |

Soak aggregate (10.000 final state digests, LCG seed 20261129, one digest
appended per hand): `9ebb7c6eb9c9f8d8334fe44d30b7ded9996fd3a619bb200d8b226cf3cb3401e5`
(7.552 scopas across 400.000 moves).

## SHA-256 of committed blobs (code commit `d018486`)

| File | SHA-256 |
|---|---|
| `src/asso/engine/__init__.py` | `2080dd3dd7a603feef1db13987d7c7809f7f8fcb9a36853b3dfa392b32792436` |
| `src/asso/engine/actions.py` | `a7faa5c9e26a432059d65a541ea433cd216df2b4f387d353c1d4e7fb75ab05e6` |
| `src/asso/engine/cards.py` | `102ef475f87b2d5886256bf347d7b3b67921244f603a6d14eef4038ab999d36d` |
| `src/asso/engine/errors.py` | `5bbd3b3ba4670afe23e3c8c6cd35ff15335633db983693966903a04d1bb3b361` |
| `src/asso/engine/legal.py` | `d4f5940411024d2234faaaa403a7a73c142ff3cec5a9f06935991860a0edc58e` |
| `src/asso/engine/match.py` | `5752d03f99cda4a42e3280bcc8f6312f9458f4cf0efac4510b402c2acebb1bf9` |
| `src/asso/engine/replay.py` | `ca97c264199622e546b4af1529f5a771f6b21a6e2a2f5ac0e9aa48d091647969` |
| `src/asso/engine/scoring.py` | `499b029c6c66591e4f27230a291cffeb7b0bf62a9dcb8c7ae87006e8a6969bd1` |
| `src/asso/engine/state.py` | `c1bb8a68510d954f7d970db68c241d7e73fc2551d60cdeafbdcc482a0616439e` |
| `tests/engine_support.py` | `b7bb91c3613fe026dc8e3f29cc58fcc08cb01917c8eddc4ed1e410bc9696af1c` |
| `tests/__init__.py` | `10b032561df6715ee6b960c7ed7c307126799d7e395339a894560417c0f44dc2` |
| `tests/test_engine_actions.py` | `a869cceb915a909e94027c05a961a6ac864676420e1a228f55e19384c9533914` |
| `tests/test_engine_cards.py` | `ed21babfe448d172f2829053570d944c7c2bd0b8df8535b65824dc6e2fcfd093` |
| `tests/test_engine_fixtures.py` | `e17e9587fcc72db8eab5a4d2e7e5ac584016a65b79b923d2a8ac69027a04d9b8` |
| `tests/test_engine_legal.py` | `9546a255a659c9b836b5a7ab4af85a88fa187e959e283997b01d7200a92f44b0` |
| `tests/test_engine_match.py` | `d5030d47020da973d58f2d6ca68dcfa27d31a70b51bce8549cc8a87bb99ed7f1` |
| `tests/test_engine_scoring.py` | `6b73981644f8277480b03771e9e18617ce1ecd190108cd3b9574b637a582586e` |
| `tests/test_engine_soak.py` | `69d2e3be44efefbc2f84b30571dfc1feb5a36eebbe5dd1d866e1b77ef52a2cbf` |
| `tests/test_engine_state.py` | `826a772653524b0c90bc494fdaf3205c7ca41d0ac85d9dab6c7a322ab8865e2f` |

Hashes are `sha256` of the committed blobs (`git show d018486:<path>`), so
they are independent of Windows/Linux line-ending checkout.

## Secret scan / dependency inventory

- No secret, credential, token or `.env` file added; the diff is pure Python,
  docs and JSON-free test data. `tests/test_secrets.py` passes in the suite.
- No dependency added (engine imports stdlib only). Dev dependency set is
  unchanged and exactly pinned; `python -m pip check` status is unchanged
  from P01 (CI inventory job).

## Limits

- **Fixtures are state snapshots**, not games played from a deal (declared in
  P01 §14); the engine accepts them because they satisfy the same invariants,
  and it additionally plays complete deals from move 1 in the soak and match
  tests.
- **Serialization is not yet a frozen protocol**: `to_dict` covers the §10
  minimum plus `match_over`/`winner`; per-seat views, observation encoding,
  action serialization versioning and hiding rules are P03. The snapshot
  layout is the P01 fixture layout, used here for acceptance only.
- **No seed is stored in the engine state** (PRD §2 forbids exposing
  evaluation seeds/RNG state). Reproducibility relies on the caller logging
  its seed and the action log; `state_digest` and `replay` are the building
  blocks for that in P04–P06.
- **Soak RNG is the in-repo LCG**, chosen so the pinned aggregate digest is
  independent of the CPython `random` implementation; `random.Random` is also
  exercised (dealing, hand and match play) but its digest is not pinned.
- **Performance**: legal action generation enumerates every sum-combination
  subset (≤ 1023 subsets on a 10-card table); it is comfortably fast for
  Scopone but not memoized. The soak dominates the suite (~1 minute); no
  other performance claim is made.
- **No runtime/bench/arena/CLI work** — P04–P06 own baselines, runtime and
  serving. The engine exposes primitives only (`play_hand` accepts a
  `Chooser`).
- **No expert re-approval was needed**: no rule, fixture, threshold or PRD
  contract changed; the engine targets the frozen `scopone-0.1.0`.

## Not done

- Per-seat views/observation encoding and protocol versioning (P03).
- Baselines (P04), `.asso` runtime (P05), CLI/server (P06).
- Any merge on `main`: branch `p02-engine` stops at
  `WAITING_INDEPENDENT_REVIEW`; the reviewer re-runs the four commands and
  independently checks CP02.

**PASS is not declared by the implementer.**
