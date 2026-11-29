# Report — P02 Engine

Branch: `p02-engine` (from `main` @ `763a5d2`, P01 merge)
Code commits: `d018486` — `feat(p02): pure deterministic Scopone engine (rules scopone-0.1.0)`;
rework after independent review: `dba8ee9` — `fix(p02): rework after independent review (N1-N7)`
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
| `.venv/Scripts/python -m pytest` | first submission: `210 passed in 61.68s`; after rework `dba8ee9`: **`217 passed in 65.07s (0:01:05)`** (soak alone ~59 s) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `30 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 30 source files` |

Environment: Python 3.14.0 (`.venv`); CI matrix 3.12/3.14 runs the same
commands. No new runtime dependency was added; dev dependencies remain the
pinned P00 set (`pytest==9.0.2`, `ruff==0.15.15`, `mypy==2.4.1`).

### CI (GitHub Actions, verified via API — no `gh` CLI in the environment)

- Branch `p02-engine` pushed to `origin`.
- Run **#46285825245** on commit `3efb911` (pre-rework code): conclusion
  **success**; jobs: `Quality (Python 3.12)`, `Quality (Python 3.14)`,
  `Secret scan`, `Dependency inventory` — all success.
- Post-rework commit `dba8ee9`: run **#46287322750**, conclusion **success**
  (see "Rework after independent review").

## Digest evidence

Full fixture aggregate (SHA-256 over `"<id>:<final state digest>"` in
FIX-001..009 order): **`a3f941e3897c00068a60f3688fa4eeb4b46e0bdc672b3adad352439cd4f2f526`**
(pre-rework value was `69bd54d428786c538e63a09c3bc2707336c8cdec076c48f3c116a67c0447dfdc`).

Per-fixture final-state digests:

| Fixture | Digest (commit `dba8ee9`) |
|---|---|
| FIX-001 | `ca5ef11167c67c628bb2ba32dba6cb237b712f29f27f1bc405633ab317293f51` |
| FIX-002 | `65c773038c93019891fc4aac890a9867956e935442551a73a1f29b932ba7d8ba` |
| FIX-003 | `49363c8dd82a64eda2ee1dd60f7fee8660a9a4da1fd08961ad12408061d17f0d` |
| FIX-004 | `720232111d5bd634af512f20d143e56cc56e570388a500eb76262deeb2323d42` |
| FIX-005 | `8d1b0c56b7b1bf3cfd2e69e5d5115265830cb4ffbf77195bc3fc9a28c3e7dc0e` |
| FIX-006 | `063629e26343cf8ddb7063ef9dcd4c8a864fd15115783ff8cad8658a30bb38b0` |
| FIX-007 | `8804da5639bf3fb9bd9e8cced9f46741e73b5887098e5ec5dcb458422c9e2db1` |
| FIX-008 | `b1845971f06ecfe5cdfc9fc7d7b92813295c6c663d22e87cf43f9fcaf1a5cc5c` |
| FIX-009 | `8e84bafed16843ffd6a2b73a95bccb8d4fd51cfa17dfb32c019c1ee92dabe5f6` |

Soak aggregate (10.000 final state digests, LCG seed 20261129, one digest
appended per hand), post-rework:
**`6b81641ba649dc55e885a3a89dc0f2c284ea9208d818c87029b3b39a1171abc7`**
(7.552 scopas across 400.000 moves, pinned by the test). Pre-rework value was
`9ebb7c6eb9c9f8d8334fe44d30b7ded9996fd3a619bb200d8b226cf3cb3401e5`.

## SHA-256 of committed blobs (rework commit `dba8ee9`)

| File | SHA-256 |
|---|---|
| `src/asso/engine/__init__.py` | `2080dd3dd7a603feef1db13987d7c7809f7f8fcb9a36853b3dfa392b32792436` |
| `src/asso/engine/actions.py` | `a7faa5c9e26a432059d65a541ea433cd216df2b4f387d353c1d4e7fb75ab05e6` |
| `src/asso/engine/cards.py` | `102ef475f87b2d5886256bf347d7b3b67921244f603a6d14eef4038ab999d36d` |
| `src/asso/engine/errors.py` | `5bbd3b3ba4670afe23e3c8c6cd35ff15335633db983693966903a04d1bb3b361` |
| `src/asso/engine/legal.py` | `d4f5940411024d2234faaaa403a7a73c142ff3cec5a9f06935991860a0edc58e` |
| `src/asso/engine/match.py` | `0ffc70e1b7f30ef1e069d13be245750c6239a84af9c9a08bd4aa2e04734c6019` |
| `src/asso/engine/replay.py` | `6cac2c5f56e0a5d18ebdef8115f83f730e43cd57d86530854547be593749b731` |
| `src/asso/engine/scoring.py` | `499b029c6c66591e4f27230a291cffeb7b0bf62a9dcb8c7ae87006e8a6969bd1` |
| `src/asso/engine/state.py` | `e237ef36bd033b722763693313d05ead1af951dfa99b673c1b6fe55962f4e23c` |
| `tests/engine_support.py` | `b7bb91c3613fe026dc8e3f29cc58fcc08cb01917c8eddc4ed1e410bc9696af1c` |
| `tests/__init__.py` | `10b032561df6715ee6b960c7ed7c307126799d7e395339a894560417c0f44dc2` |
| `tests/test_engine_actions.py` | `a869cceb915a909e94027c05a961a6ac864676420e1a228f55e19384c9533914` |
| `tests/test_engine_cards.py` | `ed21babfe448d172f2829053570d944c7c2bd0b8df8535b65824dc6e2fcfd093` |
| `tests/test_engine_fixtures.py` | `acd52ae47de724e47ffbc933ab4337894ea16644d28ccaec1633ed56c3a27f71` |
| `tests/test_engine_legal.py` | `9546a255a659c9b836b5a7ab4af85a88fa187e959e283997b01d7200a92f44b0` |
| `tests/test_engine_match.py` | `67959248da809cdf6726753201be755ad983e6bd3adb7308ad22485a52f7a3fe` |
| `tests/test_engine_scoring.py` | `52419e4517711efa9cf56f3f7b05c51268e7aae79c88f98da78aeb2c5d26f7cd` |
| `tests/test_engine_soak.py` | `979b8b3d69090b2e5bde18d15ac700f7781e7531d13c22c9465e09c0aa22da0b` |
| `tests/test_engine_state.py` | `6ad703a899c4a136298f82769d01200cec7721f1f3ede4b00c570134f73a1ca3` |

Hashes are `sha256` of the committed blobs (`git show dba8ee9:<path>`), so
they are independent of Windows/Linux line-ending checkout.

## Secret scan / dependency inventory

- No secret, credential, token or `.env` file added; the diff is pure Python,
  docs and JSON-free test data. `tests/test_secrets.py` passes in the suite.
- No dependency added (engine imports stdlib only). Dev dependency set is
  unchanged and exactly pinned; `python -m pip check` status is unchanged
  from P01 (CI inventory job).

## Rework after independent review (commit `dba8ee9`)

The independent review (`docs/review/P02-engine.md`) recorded PASS with no
blocking findings and non-blocking notes N1-N8. The implementer addressed
N1-N7 (N8 was a report detail, fixed here):

| Finding | Resolution |
|---|---|
| **N1** `validate_state` accepted impossible scope / last-capture data | `validate_state` now rejects scope points beyond the moves played, `last_capturing_team` with an empty pile, and `hand_scored` on a running hand; negative tests added |
| **N2** `finish_hand` was not idempotent | `MatchState.hand_scored` marks a scored hand (§10 and snapshot serialization) and `finish_hand` raises `EngineError("... already been scored")` on a second call; `start_next_hand`/`deal_hand` reset it |
| **N3** hand card order leaked into equality/digest | `HandState` canonicalises hands by `(capture value, suit)` on construction, so equal card sets are equal states with equal digests; test added; all fixture/soak digests re-pinned |
| **N4** `replay` did not validate its initial state | `replay` calls `validate_state(initial_state)`; negative test added |
| **N5** `play_hand` allowed a finished match | `play_hand` raises `EngineError("cannot play a hand: the match is over")`; negative test added |
| **N6** fixture `moves[].pos` unasserted | `test_engine_fixtures.py` now asserts `(event.move, event.position) == (move["move"], move["pos"])` for every move of every fixture |
| **N7** dead move-count check in `play_hand` | removed; the loop terminates only when every hand is empty |
| **N8** CI evidence on a previous commit | post-rework CI run recorded below |

The reviewer must re-check `dba8ee9` before the merge gate opens (no
self-approval). CP02 evidence above (10.000 deals, 40 moves, replay identity,
9/9 fixtures) still holds after the rework, with the new digests.

### Post-rework CI

- Commit `dba8ee9` pushed to `origin/p02-engine`.
- Run **#46287322750** on `dba8ee9`: conclusion **success**; jobs
  `Quality (Python 3.12)`, `Quality (Python 3.14)`, `Secret scan`,
  `Dependency inventory` — all success. Final docs-only commits after it do
  not touch `src/` or `tests/`.

## Limits

- **Fixtures are state snapshots**, not games played from a deal (declared in
  P01 §14); the engine accepts them because they satisfy the same invariants,
  and it additionally plays complete deals from move 1 in the soak and match
  tests. Snapshot round-trip is exact on the engine's canonical form: hands
  are emitted sorted (rules §3: hands are sets) and `hand_scored` is added.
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

## Sign-off and merge

- **Independent review (2026-11-29):** PASS, no blocking findings, notes
  N1-N8; rework `dba8ee9` resolved N1-N7 (see above).
- **Human sign-off (2026-11-29):** repository owner approved P02
  ("Ok P02 Approvato"): ADR-0004 accepted, P02 **APPROVED**, branch
  `p02-engine` merged into `main` as merge commit **`b7e2b5a`**. The
  implementer did not self-approve.
- **Post-merge gate:** CI run **#46287992773** on `main` / `b7e2b5a`:
  conclusion **success** (Quality 3.12, Quality 3.14, Secret scan,
  Dependency inventory).

## Not done

- Per-seat views/observation encoding and protocol versioning (P03).
- Baselines (P04), `.asso` runtime (P05), CLI/server (P06).

