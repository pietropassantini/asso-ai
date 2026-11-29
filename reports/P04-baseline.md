# Report — P04 Baseline

Branch: `p04-baseline` (from `main` @ `e670280`, after the P03 merge `c38a3d0`)
Code commit: `f3e6cc5` — `feat(p04): baseline agents Random/Greedy/Classic + development paired comparison`
Implementer: Claude Code agent (P04)
Date: 2026-11-29
Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Baselines: `asso-baselines-0.1.0` · Paired dev harness: `asso-paired-dev-0.1.0`

**Status: WAITING_INDEPENDENT_REVIEW. This report claims NO PASS.** The
independent reviewer must repeat the commands below; ADR-0006 (Proposed)
additionally requires human sign-off because it freezes contracts that P07
datasets and P10 benchmarks will pin.

## Context

P03 is APPROVED (ADR-0005 accepted, merged into `main`). P04 implements the
PRD §4 P04 baseline agents — Random, Greedy, Classic — with documented
heuristics and controlled seeds, plus the development paired comparison
that CP04 requires. Engine, protocol, rules and fixtures are untouched.

## What was done

- `src/asso/sdk/baselines.py` — `asso-baselines-0.1.0`:
  - `RandomAgent`/`random_factory(seed)`: uniform choice among the current
    legal actions; the stream is seeded per `(seed, seat, hand)` with the
    documented formula `derive_seed` (first 8 bytes, big endian, of
    `sha256("asso-baselines-0.1.0:random:<seed>:<seat>:<hand>")`); never
    global state.
  - `GreedyAgent`: lexicographic material ranking (cards entering the pile
    → Denari → primiera gain → smallest canonical action id); documented
    limits (no scope, no move-40 residuals, no deposit safety).
  - `ClassicAgent`: integer half-point scoring with the public weight table
    `CLASSIC_WEIGHTS` — scopa +200 (never on move 40), settebello +80,
    +6/card, +8/denaro, +1/primiera point, +4/residual card at move 40,
    deposits −10 −2·rank −2·rank if Denaro; ties on the canonical id.
  - `BaselineRandom`: fully specified 64-bit LCG (Numerical Recipes
    constants, descending Fisher-Yates) implementing the engine's
    `Shuffler`/`RandomSource` surface, so pinned digests do not depend on
    the CPython `random` module.
  - `baseline_factory(name, *, seed)` registry (`classic`, `greedy`,
    `random`).
- `src/asso/sdk/paired.py` — `asso-paired-dev-0.1.0`: `compare_paired`
  plays each development seed's *same deal* twice (factory A on seats 1/3,
  then the teams swapped), records per hand the deal digest, the full
  action log and the oriented points (A's team minus B's, the PRD §5
  primary unit), and exposes descriptive statistics (wins/draws/losses,
  mean diff) plus a canonical SHA-256 digest. One `AgentLifetimeGuard`
  spans the whole comparison and every hand is re-verified through
  `verify_record`. Explicitly **not** the P10 statistical protocol.
- `src/asso/sdk/__init__.py`: new exports (baselines, paired).
- Tests: 38 new tests in `tests/test_sdk_baselines.py` (25) and
  `tests/test_sdk_paired.py` (13), helper `tests/baselines_support.py`
  (`crafted_position`: valid mid-hand engine positions observed through the
  real protocol path with an empty suffix history).
- Docs: ADR-0006 (Proposed), `docs/steps/P04-baseline.md`, this report.
- No new dependency; standard library only (`hashlib`, `json`).

## CP04 mapping (evidence, not claims)

| CP04 requirement | Evidence |
|---|---|
| Tutte mosse legali | `check_agent` on every baseline (greedy/classic: 4 seeds, deterministic + stateless; random: 4 seeds, deterministic) — the adapter rejects illegal/raising agents and every hand is replayed/verified. `test_every_action_of_every_baseline_is_legal_on_seeded_hands` re-walks the recorded logs through `observe` and asserts each action id is legal at its move. Crafted-position tests assert the exact documented choices (scopa taken, settebello taken, move-40 behaviour). |
| Riproducibilità | Pinned action-stream digests (20 seeded hands × clone setup, three agents) in `test_action_stream_digests_are_pinned`; `derive_seed` pinned to the documented SHA-256 formula in `test_derive_seed_follows_the_documented_formula` (12 combos); Random replays identical streams for the same seed; `compare_paired` runs are byte-identical (dataclass equality + digest) and the three baseline pairings over dev seeds 0..5 are pinned. |
| Confronto paired su seed di sviluppo | `compare_paired` over dev seeds 0..63 (128 hands per pairing) — output below; every assertion in the test suite is structural (same deal per seed, orientation antisymmetry, statistics arithmetic); the numbers are recorded as descriptive smoke only. |
| Nessuna forza presunta | No test, doc or code claims a winner; ADR-0006 and this report state that any strength measurement is P10's frozen protocol (CI, permutation tests, ratings, reserved seeds). The dev numbers below carry no inferential claim. |

## Development paired comparison (descriptive smoke, NOT a strength claim)

Command (see `compare_paired`): dev seeds `range(64)` (64 deals × 2
orientations = 128 hands per pairing), deal RNG `BaselineRandom(seed)`,
random baseline seeded with 5. Output:

```
random  vs greedy  | hands=128 | wins_a=11 draws=6 wins_b=111 | mean_diff=-4.6641 | range=(-13,6) | digest=5dc1558d20dcd42b5b8f47cf1c78f7c864bbca9d1d218fc1ec51fb7b730e36b3
random  vs classic | hands=128 | wins_a=1 draws=0 wins_b=127 | mean_diff=-6.3047 | range=(-14,1) | digest=a3971ed353867080714653ebd364c6a56f9d813f82591ce50b986ac48371ed13
greedy  vs classic | hands=128 | wins_a=48 draws=10 wins_b=70 | mean_diff=-1.5000 | range=(-11,15) | digest=1b939a07a90dd2fbd59d2e5f6d3fa19c3400f833f5a6a0c5c1f5811a32ceb204
```

These are development-seed smoke numbers proving the harness works and the
agents differ; they are not confidence intervals, not a rating and not a
statement about playing strength (P10 owns that, with its frozen protocol).

## Commands and outcomes (real output, run on the committed tree)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`389 passed in 91.14s (0:01:31)`** (351 pre-existing + 38 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `51 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 51 source files` |

Environment: Python 3.14.0 (`.venv`, Windows). Dev dependencies unchanged
(`pytest==9.0.2`, `ruff==0.15.15`, `mypy==2.4.1`). Suite timing is
dominated by the pre-existing P02 soak (~75 s); the 38 new tests add
~5 s (conformance, pinned streams and pairings included). The 64-seed dev
comparison above runs in ~15 s total for the three pairings.

### CI

- Branch `p04-baseline` pushed to `origin` (2026-11-29).
- Run **#39 (`46301795289`)** on code commit `b0b0718`: conclusion
  **success**; jobs `Quality (Python 3.12)`, `Quality (Python 3.14)`,
  `Secret scan`, `Dependency inventory` — all success (verified via the
  GitHub API).
- Run `46302269596` on the docs-only commit `c938774`: the **Secret scan**
  job failed in 8 s (no annotation, no logs without admin rights).
  Investigated: gitleaks **8.28.0** run locally over the exact commit range
  (`b0b0718..c938774`, 1 commit) and over the **whole 45-commit history**
  reports `no leaks found`; `tests/test_secrets.py` is green. Conclusion:
  transient infrastructure failure of `gitleaks-action`, **not** a
  finding (the same diff-only docs change contains no candidate secret).
- Re-run **`46302569571`** on `2677c18` (empty re-trigger commit):
  conclusion **success**; all four jobs success, `Secret scan` included.
- Run **`46303069535`** on `6193ee6` and run **`46303272594`** on
  `8604d7b` (the evidence commits): both conclusion **success**, all four
  jobs success, `Secret scan` included. The final documentation-only commit
  that records these runs changes no code; the reviewer re-runs the four
  local commands on the exact HEAD as usual.

## Pinned digests

| What | SHA-256 |
|---|---|
| Greedy action stream, 20 seeded hands (deals 1000..1019, clone) | `def46f319cbbb23911344f7b09f3ade6dffa2e7c0f8623dbd9f249b41b73dfd0` |
| Classic action stream, same 20 deals | `ff61895d451d3dff461db8492c9eeb7f21412c0447b5365b71e4b603e308f389` |
| Random (seed 0) action stream, same 20 deals | `54b1652127359c00bc08b11cec65610d30f2766c281065860a3cd976d18a4778` |
| Paired comparison, random vs greedy, dev seeds 0..5 | `c1199c0cebb896bc9550f8b474cf28c17d41a8dca4ecae90467aedc2f6d685c8` |
| Paired comparison, random vs classic, dev seeds 0..5 | `1d1933b37cb1f167787db77eebd219e3e7da5c2bd3a1d6ed7bd5c43752e121e8` |
| Paired comparison, greedy vs classic, dev seeds 0..5 | `b4c14193b902a5a91c5a3fd36e7f0d9916af6851dedfd376b117e3e88a89a4a5` |
| Paired comparison, random vs greedy, dev seeds 0..63 | `5dc1558d20dcd42b5b8f47cf1c78f7c864bbca9d1d218fc1ec51fb7b730e36b3` |
| Paired comparison, random vs classic, dev seeds 0..63 | `a3971ed353867080714653ebd364c6a56f9d813f82591ce50b986ac48371ed13` |
| Paired comparison, greedy vs classic, dev seeds 0..63 | `1b939a07a90dd2fbd59d2e5f6d3fa19c3400f833f5a6a0c5c1f5811a32ceb204` |

Any change to a heuristic weight, tie-break, seed formula or LCG constant
breaks the first six and requires a new baseline version + ADR.

## SHA-256 of committed blobs (commit `f3e6cc5`)

| File | SHA-256 |
|---|---|
| `src/asso/sdk/baselines.py` | `e8a63a94dc877f42eb18b41a75eb789a8f63a04e735e3abb9ae882d8cf0591ee` |
| `src/asso/sdk/paired.py` | `a5aae11502281b98c7edd0e0c6e151e75efc3f6de48460292527a6577bf3fd2e` |
| `src/asso/sdk/__init__.py` | `0d7e5e8117333a2392e19259d7f2934036c8c671d5ce36479dc250a6e63491d9` |
| `tests/baselines_support.py` | `ade3caef9d7490e479ad2ff98c745955f0cc16b8f4bbe86c8052c37a2e08f46b` |
| `tests/test_sdk_baselines.py` | `1d7d1904aa81270b97f360cd21af2471afea187588a2350ca6b878fb384a965f` |
| `tests/test_sdk_paired.py` | `2f6fbfc9ea28815e84e7bf988c85a92b120967a4f1360ba158b931c43888242b` |
| `docs/ADR/0006-baseline-agents.md` | `15e655fe06c3630d029c3c6aff620a3ea113ec25a971d2d73dc9f6e3e03bc471` |
| `docs/steps/P04-baseline.md` | `f959d47b35d9cbe3d401a6fb6131a17f0f533b4e8017ab4a0dcb4036c18dcfbc` |

Hashes are `sha256` of the committed blobs (`git show f3e6cc5:<path>`).

## Secret scan / dependency inventory

- No secret, credential, token or `.env` file added; pure Python and docs.
  `tests/test_secrets.py` passes in the suite.
- No dependency added: `baselines.py`/`paired.py` import only `asso` and
  the standard library (`hashlib`, `json`, `collections.abc`, `typing`),
  asserted by the pre-existing `tests/test_protocol_layering.py` and by
  `pyproject.toml` (dependencies unchanged, dev pins unchanged).

## Scope check (no drift)

Added: `src/asso/sdk/{baselines,paired,__init__}.py` (the last one only
extended), `tests/{baselines_support,test_sdk_baselines,test_sdk_paired}.py`,
`docs/ADR/0006-baseline-agents.md`, `docs/steps/P04-baseline.md`,
`reports/P04-baseline.md`, `BACKLOG.md` (status note). Nothing else: no
engine/protocol/rules/fixture change, no runtime/lab/bench/arena content
(the empty scaffold test still passes), no CLI, no `.asso` format.

## Limits (explicit)

- The baselines are one-ply heuristics over the observation only: no
  partner modelling, no opponent modelling, no planning. The Classic
  weights are plausible and documented, not tuned; the dev numbers above
  are smoke evidence of a working harness, not a strength measurement.
- `compare_paired` is a development harness: two orientations per seed,
  descriptive statistics only, no confidence intervals, no multiple-
  comparison correction, no rotation schema beyond the team swap, no
  rating. The frozen statistical protocol (paired deals, rotation,
  permutation tests, reserved seeds, budget) is P10.
- Agent streams are reproducible by construction (fully specified LCG +
  SHA-256 seed derivation) and pinned by digests on 20 deals; this is
  empirical pinning, not a formal proof of determinism.
- The stateless-probe negative for `RandomAgent`
  (`test_random_is_not_stateless_and_the_kit_reports_it`) relies on the
  recorded hand's choices diverging from a fixed first draw; the divergence
  is virtually certain (dozens of decisions per probe set) but not formally
  guaranteed.
- Crafted test positions are valid engine states observed with an empty
  suffix history (a legal mid-hand protocol view); history *reachability*
  of such snapshots is not verified (same limit already recorded in P03).
- CI: green on the code commit `b0b0718` (run #39 `46301795289`) and on
  HEAD `2677c18` (run `46302569571`); the single intermediate
  secret-scan failure (`46302269596`) was reproduced locally as clean and
  is recorded as transient above.
- `.asso` export, technical-forfeit policy, Elo/rating and the official
  bench remain P05/P10/P11 scope.
