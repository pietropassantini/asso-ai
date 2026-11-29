# Report — P03 Protocol e SDK

Branch: `p03-protocol-sdk` (from `main` @ `879abeb`, after the P02 merge `b7e2b5a`)
Code commit: `f536d5b` — `feat(p03): per-seat protocol views, canonical encoder and multi-agent SDK`;
rework after independent review FAIL: `9818de7` — `fix(p03): rework after independent review (B1-B3, N2)`;
rework after re-check FAIL: `f3e31b3` — `fix(p03): enforce every locally decidable suffix-history constraint (B3 re-check)`;
rework after second re-check FAIL: `fac1557` — `fix(p03): tie suffix captures and residuals to the advertised piles (B3 re-check)`
Implementer: Claude Code agent (P03)
Date: 2026-11-29
Rules version: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Encoder: `asso-canonical@0.1.0`

## Context

P02 is APPROVED (ADR-0004 accepted, merged into `main`). P03 implements the
per-seat views, serialization, canonical encoder, agent interface and
multi-agent adapter (PRD §4 P03). At submission time the status was
**WAITING_INDEPENDENT_REVIEW** and the report claimed **no PASS**; the
independent review (three FAIL re-checks then PASS after three reworks) and
the human sign-off closed the gate — see "Sign-off and merge" below. ADR-0005
(contracts) is **Accepted**.

## What was done

- `asso.protocol` — `observe(state, seat, history)` builds an immutable
  `Observation` with exactly: own hand, table, public captured piles, scope,
  last capturing team, hand sizes, dealer, move number, turn, match score and
  target, ordered public history of the hand, seat and (only for the seat in
  turn) legal actions. Canonical JSON (`to_json`), SHA-256 digest, strict
  `from_dict`/`from_json` with full consistency validation. Strict canonical
  action ids and §10 wire objects.
- `asso.sdk` — `Agent`/`AgentFactory`/`SeatContext`; encoder
  `asso-canonical@0.1.0` (257 seat-relative features, `encode_batch` over N
  candidates); `MultiAgentAdapter` (fresh agent per seat and hand, rejects
  shared/re-used agents, raises `AgentError` and never substitutes a move);
  `HandRecord` (re-verified on load), `verify_record`, `seat_observations`;
  `check_agent` conformance kit.
- No engine, rule or fixture change. No new dependency (stdlib only).

## CP03 mapping (evidence, not claims)

| CP03 requirement | Evidence |
|---|---|
| Non-interference: different hidden hands, same observation → identical input | `tests/test_protocol_noninterference.py::test_hidden_redistribution_never_changes_observation_or_encoder_input`: 400 LCG positions (each move number 0..39 ×10, hand numbers 1..7) × 4 seats × 3 random re-deals of the other seats' hands = **4.800 comparisons**; JSON, digest, legal ids and every encoder row identical; >90% of variants really changed the hidden hands; aggregate digest pinned. Negative controls: own-hand swap changes the view of the seat (and not of the two blind seats); different public history changes the view. `test_no_hidden_card_ever_appears_in_any_seat_view` scans every card id (incl. inside action ids) of every seat's view at moves 0/1/7/20/39/40. |
| Stable actions | `tests/test_protocol_actions.py`: every legal action of 50 seeded hands round-trips id ↔ `Action` ↔ wire, ids unique, legal-id stream digest pinned; 12 malformed/non-canonical ids and 6 bad wire objects rejected. `test_sdk_adapter.py`: adapter action log equals engine `play_hand` with the same choice rule; seeded match reproducible, digest pinned. |
| Contract tests | `tests/test_protocol_observation.py`: exact key sets, versions, JSON round-trip, 20 tampering negatives (versions, seat, dealer, turn, hand sizes, cards, scope, team, legal actions, extra/missing keys, duplicate card, hand order, truncated history, scope vs complete history), all 9 P01 fixtures × 4 seats observed and pinned. `tests/test_sdk_encoder.py`: layout 175+82=257, spec digest pinned, rows finite and aligned, block semantics, scopa flag (FIX-004 yes / FIX-005 move 40 no), illegal/duplicate candidates rejected, float32 row digest pinned. `tests/test_sdk_adapter.py`: per-seat/per-hand separation, `HandRecord` tamper detection, `AgentError` cases. `tests/test_sdk_conformance.py`. `tests/test_protocol_layering.py`: engine ↛ protocol/sdk/runtime, stdlib-only. |

## Commands and outcomes (real output, run on the committed tree)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`315 passed in 132.55s (0:02:12)`** (217 pre-existing + 98 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `46 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 46 source files` |

Environment: Python 3.14.0 (`.venv`, Windows). Dev dependencies unchanged
(`pytest==9.0.2`, `ruff==0.15.15`, `mypy==2.4.1`). Slowest tests: P02 soak
~75 s, P03 non-interference ~7 s, everything else < 1 s.

### CI

- Branch `p03-protocol-sdk` pushed to `origin` (owner approval 2026-11-29).
- Run **#46290395640** on commit `5c9aed8`: conclusion **success**; jobs
  `Quality (Python 3.12)`, `Quality (Python 3.14)`, `Secret scan`,
  `Dependency inventory` — all success (verified via GitHub API).

## Pinned digests

| What | SHA-256 |
|---|---|
| Encoder spec (`encoder_spec_digest()`) | `3f7b0facb178729bb120edbdd0e54f7c4c5853f393522b68635e3b383cabf918` |
| Encoder float32 rows, 120 seeded positions | `8cad6c2c8e65fbcfd2c8d95a395af60aafb8549de44ad4000f58981cf25b052a` |
| Fixture observations (9 fixtures × 4 seats) | `d16a70ce8b8caa281cf2f95359dd5d0612e8298414e8075501b6fd44d1de496f` |
| Non-interference run (1.600 base observations) | `6c75a15aec66462db63b64870134e0ade2d11995c7ffac3776b4d4956af6983d` |
| Legal action id stream, 50 seeded hands | `94778d8afb00a71119f56840908d679c9fa2dd01bf7add8fc06b4a00965f300b` |
| Seeded match final digests (LCG 99, first vs last legal) | `daa092a29b335dc36ac182eb101f91caf439f8437a7b34c36ef2d4d7e59282c3` |

## SHA-256 of committed blobs (commit `f536d5b`)

| File | SHA-256 |
|---|---|
| `src/asso/protocol/__init__.py` | `a90711e2c4353e31dce6e8d461c49c0b0c101413c387af187b6563ad9a9aea46` |
| `src/asso/protocol/actions.py` | `c7956d29c7395286ddfd67bbe205813ef4c760e7a0487fb5b4c8c3c75ce2f379` |
| `src/asso/protocol/errors.py` | `7b8bedc198355055fb99005d52e2942082804189dbec2fc8324bc399825031b3` |
| `src/asso/protocol/observation.py` | `e0a1820b4a612d122b367ad431ad0921c613e667e8ca66a752a7e81b5e4fe180` |
| `src/asso/sdk/__init__.py` | `0d8df80d073a58fb09fb09071e3574aa7f38f59501e79e13e593d5812536e762` |
| `src/asso/sdk/adapter.py` | `cf04fbbef5a9766bd0888f3d69cfa99a38812025229595201cd3de388229d33f` |
| `src/asso/sdk/agent.py` | `69928488bb00e3f8b6d55dd5b3bda49fda0814d7d9c1eb9d9dd0d39d17b815ad` |
| `src/asso/sdk/conformance.py` | `4b7411d05f64bbf082163a1a3d1eaa81d99459e8b52c2c6f6374d8ac511cbaa8` |
| `src/asso/sdk/encoder.py` | `5683a5080c2266729c3018dda5457095e4b7c57eeeec854aa83787e2a80ba260` |
| `src/asso/sdk/replay.py` | `9a39b97b6601bb4720fd0aeac71cd7b7670bc98009dee7a71aa0b4f723ddf20c` |
| `tests/protocol_support.py` | `137a87e07951f333095f529613d0d6f1d069655f422647185191d4043f36ba7c` |
| `tests/test_protocol_actions.py` | `61173d6318f732acc2c10dc166459548f412d6e490268f96f10cb497c5018da5` |
| `tests/test_protocol_layering.py` | `a9e517d960d60adcdb9be1e3138cf88293d8d4da8b01a77e38a3a0f5060176f1` |
| `tests/test_protocol_noninterference.py` | `693cf405d76cc5744a9f3c46ab1b3938b33a272a27e969dcae2b65f5759eeb75` |
| `tests/test_protocol_observation.py` | `d28efae46f00b5c75f66900439f20e729263b1bb8f560e4bb68511f199d1198e` |
| `tests/test_sdk_adapter.py` | `f6050ba4bb752f18504349c8b87e80f807239360775e88e72f4ac11e2074a3bd` |
| `tests/test_sdk_conformance.py` | `3486acce65a893176e2fcf37dbb59b0310f0e53b54acf02392dd1801ca01de1e` |
| `tests/test_sdk_encoder.py` | `a047ab088090dd7f6e08d8638f99f207608c894cd3cce6fd9c123c345270a495` |

Hashes are `sha256` of the committed blobs (`git show f536d5b:<path>`).

## Secret scan / dependency inventory

- No secret, credential, token or `.env` file added; pure Python and docs.
  `tests/test_secrets.py` passes in the suite.
- No dependency added; `tests/test_protocol_layering.py` asserts that
  engine/protocol/sdk import only `asso` and the standard library.

## Limits (explicit)

- Non-interference is tested empirically (4.800 randomized comparisons +
  exhaustive card-id scan) and by construction (the encoder reads only the
  `Observation`); it is not a formal proof.
- The adapter runs agents in-process: it guarantees *protocol* separation
  (fresh objects, immutable views) but not *process* isolation — a malicious
  Python agent could still read module globals. Sandboxed workers are P05/P11.
- The conformance determinism probes (repeat hand, ordered-prefix replay)
  detect dependence on anything outside the ordered observation sequence for
  the sampled deals only; they cannot prove determinism in general.
- Suffix histories (mid-hand snapshots) get every locally decidable check
  listed in ADR-0005; reachability of an arbitrary snapshot (whether the
  unknown earlier moves could have produced it) is not verified.
- Encoder v0.1.0 does not encode history order (memory features → P08/P09,
  new encoder version). Points/scope scalars can exceed 1.0 in rare cases
  (oltranza above target, > 10 scope).
- `.asso` export, argmax tie-break, declarative encoder customisation and
  NumPy conversion are P05; technical-forfeit policy is P10/P11; Random /
  Greedy / Classic baselines are P04 (tests use local first/last-legal
  agents only).
- Observations are only built for the current hand; earlier hands appear as
  `game_points` only.

## Rework after independent review (commit `9818de7`)

The independent review (`docs/review/P03-protocol-sdk.md`, commit `52d9594`)
recorded **FAIL** with blocking findings B1-B3 and notes N1-N2. All are
addressed; no engine, rule, fixture or dependency change; all six earlier
pinned digests are unchanged.

| Finding | Correction | Regression tests |
|---|---|---|
| B1 — agent reuse on non-adjacent hands; conformance misses caches | `AgentLifetimeGuard` (`sdk/agent.py`): weak refs keyed by `id()` + identity check; every issued object admitted once for the guard's lifetime; adapter owns one or takes a shared one; `check_agent` uses one guard and one adapter for all hands/repeats/probes, hand numbers increasing | `test_alternating_agent_pools_are_rejected_on_non_adjacent_hands` (3 hands), `test_guard_shared_across_adapters_catches_reuse`, `test_guard_identity_semantics` (no false positive after GC), `test_fresh_agents_over_many_hands_never_trip_the_guard` (30 hands), `test_cached_per_seat_factory_fails_even_without_determinism`, `test_fresh_factory_passes_with_and_without_determinism` |
| B2 — deterministic stateful agents falsely fail | default probe replays the same ordered prefix of JSON-round-tripped observations into a fresh agent per seat; old per-decision probe kept as explicit `require_stateless` (default off); stochastic-agent policy documented in ADR-0005 | `test_deterministic_stateful_agent_passes_default_contract`, `test_stateful_agent_fails_explicit_stateless_contract`, `test_stateless_agents_pass_stateless_contract`, `test_stochastic_agent_seeded_by_factory_passes`; global-state and illegal agents still fail |
| B3 — impossible complete history accepted | `_check_complete_history`: public replay from the empty table (single use, §4 legal capture, exact scopa never on move 40, residuals at move 40, final table order/piles/scope/last capturer must match); `_check_history_suffix`: locally decidable checks; completed hand requires a last capturer. Runs in `observe` and `from_dict`; public data only | reviewer forgery (`test_forged_duplicate_play_in_complete_history_is_rejected`), null last capturer, illegal capture, scopa on move 40, missing scopa flag, wrong last capturer, wrong piles, wrong table order, all seats × moves 0..40 accepted, valid suffix accepted, 4 suffix negatives |
| N1 — report CI evidence | CI recorded for the rework commit below | — |
| N2 — rotation test overstated | renamed to `test_self_hand_size_slot_matches_own_hand`; new `test_metamorphic_seat_rotation_preserves_every_feature`: 80 positions × 4 seats rotated by one seat (teams/piles/scope/points/last capture swapped, dealer advanced) → identical 257-feature rows and legal ids | itself |

Reviewer probes from the review, re-run on `9818de7`: all four now fail
their "defect present" assertions — `alternating_reuse` raises `AgentError`
("factory re-used an agent object"), `cached_conformance` reports
`passed=False`, `deterministic_memory` reports `passed=True`,
`forged_history` raises `ProtocolError` ("history move 2: AD was already
played").

### Commands and outcomes (rework commit `9818de7`)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`340 passed in 121.38s (0:02:01)`** (315 + 25 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `46 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 46 source files` |

### SHA-256 of blobs changed by the rework (commit `9818de7`)

| File | SHA-256 |
|---|---|
| `src/asso/protocol/observation.py` | `574bd503683db87598d5a0e9268e8cac46ca26890aedebce4136d84e03402bd7` |
| `src/asso/sdk/__init__.py` | `9fea5af161325a99673a0cca775c2feaf0de96d903ed8f8bf1b0d9122e5d5992` |
| `src/asso/sdk/adapter.py` | `0132c997882a6fdf6c6197d24bcfa1997982bcc0c939a999438de322034d6f31` |
| `src/asso/sdk/agent.py` | `60f08376f17ae1ca654ddf1dbbc3d687f9898bf0de67510e06891c5e3a931cca` |
| `src/asso/sdk/conformance.py` | `4aa57bb6be8016a60f2dc25887a86d3c11564ebeb27f21bc2957e4ac6b84577e` |
| `tests/test_protocol_observation.py` | `0485fe2d941cde533c7b167e0f6af44098db520e9b348f499f1b13ddcd04793e` |
| `tests/test_sdk_adapter.py` | `98457e72814cff412ef8ee4e482fede714d7627d8c983b24d2884f2a825439b6` |
| `tests/test_sdk_conformance.py` | `90a1606d6078454b5af01f9baf8cc608065e7ab9e712eb97742c7aa7224436f4` |
| `tests/test_sdk_encoder.py` | `f8aaa03b17369477bdb6a44bb7be3a281a361bfb01a4eba198cd41ecf4247df3` |

Other blobs are unchanged from the table above (`f536d5b`).

### CI (rework)

Run **#46291864119** on rework commit `9818de7`: jobs `Quality (Python 3.12)`,
`Quality (Python 3.14)`, `Secret scan`, `Dependency inventory` — all
**success** (verified via GitHub API).

## Second rework after re-check FAIL (commit `f3e31b3`)

The re-check (`docs/review/P03-protocol-sdk.md`, commit `dd713c8`) resolved
B1, B2, N1 and N2 and kept **B3 partly open**: suffix histories accepted
(1) a capture with impossible arithmetic (`8S:AC`, 8 ≠ 1) and (2) a last
capturing team contradicted by an earlier capture in the suffix
(`10S:10D` by pos3, then `10B:-`, advertised `team_b`).

`_check_history_suffix` now enforces every locally decidable constraint
(ADR-0005 "History validation boundary"): single use; deposit-before-capture;
capture arithmetic; known table cards from suffix deposits (no deposit when
they offer a capture, no sum capture over a known equal-value card, a scopa
takes all of them); after a scopa the table is fully known (exact §4
legality, exact final table); remaining deposits are the most recent table
cards; no scopa on move 40; suffix scopas ≤ advertised scope; last capturing
team = team of the latest capture in the suffix. Public data only.

| Re-check item | Regression tests |
|---|---|
| (1) capture arithmetic | `test_recheck_suffix_capture_arithmetic_is_enforced` (exact reviewer example, positive control first) |
| (2) last capturer from latest capture | `test_recheck_suffix_last_capturer_comes_from_latest_capture` (exact reviewer example, positive control first) |
| no false positives | `test_valid_suffixes_ending_in_a_deposit_are_accepted`, `test_every_valid_suffix_of_random_hands_is_accepted` (every suffix length of 12 complete and 12 mid hands) |
| other decidable facts | `test_suffix_deposit_while_known_table_offers_capture_is_rejected`, `test_suffix_scopa_must_take_known_table_cards`, `test_suffix_table_after_scopa_is_exact` |

The reviewer's re-check script, run on `f3e31b3`: example 1 raises
`ProtocolError: history move 40: 8S:AC captures value 1, not 8`; example 2
raises `ProtocolError: last_capturing_team must be the team of the latest
capture`. All previously pinned digests unchanged.

| Command (commit `f3e31b3`) | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`347 passed in 139.82s (0:02:19)`** (340 + 7 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `46 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 46 source files` |

| File (commit `f3e31b3`) | SHA-256 |
|---|---|
| `src/asso/protocol/observation.py` | `02a6d3c4de8206ea26b68cef1153cc838f48ccd0099f8aefb0ca5837b8e71286` |
| `tests/test_protocol_observation.py` | `a0fd7064e89dbb26662f031a1b5a8a95d126e81cba9ceae1bbe269e8007fd688` |

Other blobs unchanged from `9818de7`.

### CI (second rework)

- Run **#46293216538** on `f3e31b3`: `Quality (Python 3.12)`, `Quality
  (Python 3.14)`, `Dependency inventory` success; **`Secret scan` failure**,
  not a finding: the gitleaks action annotation reads "missing gitleaks
  license" after "Get user [...] failed with error [HttpError: API rate
  limit exceeded ...]. License key validation will be enforced" — the
  action could not classify the account because of a GitHub API rate limit
  and therefore required a license. No secret was reported.
- Run **#46293512823** on `eb151d5` (docs-only on top of `f3e31b3`, same
  code and tests): all four jobs — `Quality (Python 3.12)`, `Quality (Python
  3.14)`, `Secret scan`, `Dependency inventory` — **success** (verified via
  GitHub API). The secret scan on the same tree is therefore green.

Status remains **WAITING_INDEPENDENT_REVIEW**: an independent re-check of
`f3e31b3` is required; no self-approval, no merge.

## Third rework after second re-check FAIL (commit `fac1557`)

The second re-check (`docs/review/P03-protocol-sdk.md`, commit `8c4345f`)
resolved the arithmetic and last-capturer cases and kept **B3 open on pile
ownership**: a capture proven by the suffix could be advertised in the other
team's pile (total count, uniqueness and canonical order preserved), and
the residual cards of a completed hand were unchecked against the last
capturing team's pile.

`_check_history_suffix` now additionally enforces, with public data only:

- **capture ownership**: for every capture of the suffix, the played card
  and every captured card must be in the capturing team's advertised pile
  (a card never changes owning team after a capture);
- **§6 residual collection**: on a completed hand, the cards known to remain
  on the table after the last move (the deposits of the suffix, not
  captured) must be in the last capturing team's pile.

The mid-hand snapshot boundary is unchanged: no unseen earlier history and
no hidden hands are used; unknown table cards before the suffix stay out of
scope. B1/B2 and all prior B3 regressions are retained in the suite.

| Second re-check acceptance item | Tests |
|---|---|
| played card moved to the wrong team (exact reviewer example) | `test_recheck_suffix_capture_ownership_is_enforced_played_card` (positive control first) |
| one captured card moved to the wrong team | `test_recheck_suffix_capture_ownership_is_enforced_captured_card` |
| residual card moved to the wrong team (completed hand ending in a deposit) | `test_recheck_suffix_residual_belongs_to_last_capturing_team` (positive control first) |
| mid-hand ownership forgery sweep | `test_mid_hand_suffix_capture_ownership_is_enforced` (≥ 5 real suffixes rejected, none accepted) |
| positive unchanged suffixes | inside the three regressions above plus the existing `test_every_valid_suffix_of_random_hands_is_accepted` / `test_valid_suffixes_ending_in_a_deposit_are_accepted` (unchanged, still green) |

The reviewer's second re-check script, re-run on `fac1557`: the final
assertion now raises
`ProtocolError: history move 40: 8S:8C must place the played card and the
captured cards in team_b's captured pile` — the forged message is rejected.

| Command (commit `fac1557`) | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`351 passed in 84.16s (0:01:24)`** (347 + 4 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `46 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 46 source files` |

Environment: Python 3.14.0 (`.venv`, Windows); pinned dev dependencies
unchanged. Scope of `8c4345f..fac1557`: exactly 2 paths
(`src/asso/protocol/observation.py`, `tests/test_protocol_observation.py`);
no engine, rule, fixture or dependency change; all previously pinned
blobs/digests unchanged.

| File (commit `fac1557`) | SHA-256 |
|---|---|
| `src/asso/protocol/observation.py` | `579f1759ca38609f32959831ba0de7c197cc72dc06044adea7ae6b75a9c1abc9` |
| `tests/test_protocol_observation.py` | `5bb3f4558f44469caa62f537f788b3e8dbcfa1f3b65cc1633db633635ef6908b` |

Other blobs unchanged from `f3e31b3`.

### CI (third rework)

Run **#46295606079** on rework commit `fac1557`: all four jobs —
`Quality (Python 3.12)`, `Quality (Python 3.14)`, `Secret scan`,
`Dependency inventory` — **success**, every step verified individually via
the GitHub Actions API. Run **#46295904475** on the docs-only follow-up
`123e03f` (same code and tests): all four jobs **success** as well.

Status at submission of `fac1557`: **WAITING_INDEPENDENT_REVIEW** (no
self-approval, no merge). The third re-check PASS and the human sign-off
are recorded in the next section; ADR-0005 is now Accepted.

## Sign-off and merge

- **Independent third re-check (2026-11-29, `d5389d2`):** **PASS** on
  submitted HEAD `117d218` (code `fac1557`) — B1, B2, B3, N1 and N2 all
  resolved; suite 351 passed, lint/format/mypy/pip check green, exact-HEAD
  CI run #46296108255 success; the reviewer's independent ownership/residual
  probes reject all three forgeries and accept the untouched suffixes.
- **Human sign-off (2026-11-29):** repository owner approved P03 ("review
  pass e ADR-005 approvato"): ADR-0005 accepted, P03 **APPROVED**, branch
  `p03-protocol-sdk` merged into `main` as `c38a3d0` (no force, history
  preserved). The implementer did not self-approve.
- Post-merge gate: **main green** — CI run **#46297265208** on merge commit
  `c38a3d0`: `Quality (Python 3.12)`, `Quality (Python 3.14)`, `Secret scan`,
  `Dependency inventory` all success (verified via GitHub Actions API);
  full suite re-run locally on `main`: **351 passed**, ruff lint/format and
  mypy clean.
