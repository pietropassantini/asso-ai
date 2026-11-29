# Report — P04 Baseline

Branch: `p04-baseline` (from `main` @ `e670280`, after the P03 merge `c38a3d0`)
Code commit: `f3e6cc5` (first submission) — rework after the independent
review FAIL (`docs/review/P04-baseline.md`, B1): `3407334` —
`fix(p04): rework B1 — versioned SplitMix64 stream with Lemire bounded sampling`
Implementer: Claude Code agent (P04)
Date: 2026-11-29
Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0` · Baselines: `asso-baselines-0.2.0` · RNG: `asso-splitmix64-1.0.0` · Paired dev harness: `asso-paired-dev-0.2.0`

**Status: APPROVED (independent re-check PASS + human sign-off 2026-11-29;
ADR-0006 accepted) after the reworked submission below.** The report body
records the evidence; the PASS belongs to the reviewer and the approval to
the human gate, not to the implementer. The reviewer found one blocking finding (B1,
RNG low-bit cycle) and two notes (N1, N2); all three are corrected below
with fresh evidence, and the digests were regenerated. ADR-0006 (Proposed)
still requires an independent PASS and human sign-off because it freezes
contracts that P07 datasets and P10 benchmarks will pin.

## Context

P03 is APPROVED (ADR-0005 accepted, merged into `main`). P04 implements the
PRD §4 P04 baseline agents — Random, Greedy, Classic — with documented
heuristics and controlled seeds, plus the development paired comparison
that CP04 requires. Engine, protocol, rules and fixtures are untouched.

## What was done

- `src/asso/sdk/baselines.py` — `asso-baselines-0.2.0` (reworked):
  - `RandomAgent`/`random_factory(seed)`: uniform choice among the current
    legal actions; the stream is seeded per `(seed, seat, hand)` with the
    documented formula `derive_seed` (first 8 bytes, big endian, of
    `sha256("<BASELINES_VERSION>:random:<seed>:<seat>:<hand>")`); never
    global state.
  - `GreedyAgent`: lexicographic material ranking (cards entering the pile
    → Denari → primiera gain → smallest canonical action id); documented
    limits (no scope, no move-40 residuals, no deposit safety).
  - `ClassicAgent`: integer half-point scoring with the public weight table
    `CLASSIC_WEIGHTS` — scopa +200 (never on move 40), settebello +80,
    +6/card, +8/denaro, +1/primiera point, +4/residual card at move 40,
    deposits −10 −2·rank −2·rank if Denaro; ties on the canonical id.
  - `BaselineRandom`: versioned `asso-splitmix64-1.0.0` — SplitMix64
    bit-mixing plus unbiased multiply-shift (Lemire 2019) bounded
    sampling and a descending Fisher-Yates shuffle, implementing the
    engine's `Shuffler`/`RandomSource` surface, so pinned digests do not
    depend on the CPython `random` module or on raw low-bit classes.
  - `baseline_factory(name, *, seed)` registry (`classic`, `greedy`,
    `random`); `CLASSIC_WEIGHTS` is a read-only mapping and
    `safe_classic_weights()` returns a copy for experiments (N1).
- `src/asso/sdk/paired.py` — `asso-paired-dev-0.2.0`: `compare_paired`
  plays each development seed's *same deal* twice (factory A on seats 1/3,
  then the teams swapped), records per hand the deal digest, the full
  action log and the oriented points (A's team minus B's, the PRD §5
  primary unit), and exposes descriptive statistics (wins/draws/losses,
  mean diff) plus a canonical SHA-256 digest. One `AgentLifetimeGuard`
  spans the whole comparison and every hand is re-verified through
  `verify_record`. Explicitly **not** the P10 statistical protocol.
- `src/asso/sdk/__init__.py`: new exports (baselines, paired).
- Tests: 47 new tests in `tests/test_sdk_baselines.py` (34, including the
  B1 regression battery, RNG reference vectors and the `randrange` domain
  test) and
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
random  vs greedy  | hands=128 | wins_a=7 draws=5 wins_b=116 | mean_diff=-4.6875 | range=(-16,4) | digest=ac71b57b58de89ecc5ac230e3baa4d7a9aaabcc6b97f6fc9cf5a6491ace83308
random  vs classic | hands=128 | wins_a=1 draws=2 wins_b=125 | mean_diff=-6.5625 | range=(-16,1) | digest=e97e1df048db780f8f1e86ae4b0655daedfaaeb20c44ccbf9cbbaa0061201dc4
greedy  vs classic | hands=128 | wins_a=48 draws=4 wins_b=76 | mean_diff=-0.9688 | range=(-14,17) | digest=6dd51edc70279499df365a608608ca59eefde4e8f4d842de55811c2a8d1a97c4
```

These are development-seed smoke numbers proving the harness works and the
agents differ; they are not confidence intervals, not a rating and not a
statement about playing strength (P10 owns that, with its frozen protocol).

## Commands and outcomes (real output, run on the committed tree)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **`398 passed in 96.36s (0:01:36)`** (351 pre-existing + 47 new) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `51 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 51 source files` |

Environment: Python 3.14.0 (`.venv`, Windows). Dev dependencies unchanged
(`pytest==9.0.2`, `ruff==0.15.15`, `mypy==2.4.1`). Suite timing is
dominated by the pre-existing P02 soak (~75 s); the 46 new tests add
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
  `8604d7b` (the first-submission evidence commits): both conclusion
  **success**, all four jobs success, `Secret scan` included.
- Rework runs: **`46303988416`** on `2cd02c9` (the review commit) and
  **`46305345068`** on `f886872` (rework + evidence): both conclusion
  **success**, all four jobs success, `Secret scan` included. The final
  documentation-only commit that records these runs changes no code; the
  reviewer re-runs the four local commands on the exact HEAD as usual.

## Pinned digests

| What | SHA-256 |
|---|---|
| SplitMix64 reference outputs, seeds 0/1/42 (8 draws each) | test vectors in `tests/test_sdk_baselines.py` |
| `randrange` reference streams, seeds 0/7 (bounds 2, 6, 40) | test vectors in `tests/test_sdk_baselines.py` |
| Dealt first-slot counts, 4096 seeds (40 cards) | `745ebc9f9c6f72eb1540fbc9c7ee63cae1eddd50076ed45d0b8ff9d1414e5f06` |
| Greedy action stream, 20 seeded hands (deals 1000..1019, clone) | `4d7bf51fd4b90c3bd42e3ba8953bf430fd374e53658390b52957e043bc0e4302` |
| Classic action stream, same 20 deals | `3ee091c2a8d81b0db72a15394ac61ad5db32807d779f1e9dd689276a9c271f7c` |
| Random (seed 0) action stream, same 20 deals | `f1e53cdb794357ea83695c7e432ff3e00b20ae1c4b76ae80bd4853d68a674783` |
| Paired comparison, random vs greedy, dev seeds 0..5 | `a515a5d28ea66dbe4bb8bf9deef464a8340408d6f8809bd279071333850364f9` |
| Paired comparison, random vs classic, dev seeds 0..5 | `84067d4d105bb3fdb8d7ed9b47e568503e0bed188b7157fec84782c33ba1864d` |
| Paired comparison, greedy vs classic, dev seeds 0..5 | `33451348aa9500fc0f3403662240611c03ebb9ba13129cac130b93d5791c9ebf` |
| Paired comparison, random vs greedy, dev seeds 0..63 | `ac71b57b58de89ecc5ac230e3baa4d7a9aaabcc6b97f6fc9cf5a6491ace83308` |
| Paired comparison, random vs classic, dev seeds 0..63 | `e97e1df048db780f8f1e86ae4b0655daedfaaeb20c44ccbf9cbbaa0061201dc4` |
| Paired comparison, greedy vs classic, dev seeds 0..63 | `6dd51edc70279499df365a608608ca59eefde4e8f4d842de55811c2a8d1a97c4` |

Any change to a heuristic weight, tie-break, seed formula or RNG constant
breaks these pins and requires a new baseline version + ADR.

## SHA-256 of committed blobs (commit `f3e6cc5`)

| File | SHA-256 |
|---|---|
| `src/asso/sdk/baselines.py` | `3d56e99e5f03eb5f1fb4028c6b0c75c0d3d57b3aff1c39e9456867ed463a0986` |
| `src/asso/sdk/paired.py` | `9af9ad054f6a1c888fa84d7e3c6802f01041d4623db6ee874796621fa06b25bc` |
| `src/asso/sdk/__init__.py` | `f6c89a7e5965a680a35cad7e83c365c1099019ed6e00b422dee574302c249620` |
| `tests/baselines_support.py` | `ade3caef9d7490e479ad2ff98c745955f0cc16b8f4bbe86c8052c37a2e08f46b` |
| `tests/test_sdk_baselines.py` | `0bb22b2c8d7fa3376cf2d7c0c61b38dbd1e37babb0d75b63a9723f9f112ebdf3` |
| `tests/test_sdk_paired.py` | `978fbb27375b22c12fe4e74686ac1ef7c8d13a369cdea24cc37eedbd39837a19` |

Hashes are `sha256` of the committed code blobs at the final code state
(`src/asso/sdk/baselines.py` after the N4 docstring clarification,
`git show 8a5bc59:<path>` for it and the pre-clarification code commit for
the rest).
The ADR/step/report blobs are documentation and are hashed by the reviewer
from the final evidence commit.

## Secret scan / dependency inventory

- No secret, credential, token or `.env` file added; pure Python and docs.
  `tests/test_secrets.py` passes in the suite.
- No dependency added: `baselines.py`/`paired.py` import only `asso` and
  the standard library (`hashlib`, `json`, `collections.abc`, `types`,
  `typing`),
  asserted by the pre-existing `tests/test_protocol_layering.py` and by
  `pyproject.toml` (dependencies unchanged, dev pins unchanged).

## Scope check (no drift)

Added: `src/asso/sdk/{baselines,paired,__init__}.py` (the last one only
extended), `tests/{baselines_support,test_sdk_baselines,test_sdk_paired}.py`,
`docs/ADR/0006-baseline-agents.md`, `docs/steps/P04-baseline.md`,
`reports/P04-baseline.md`, `BACKLOG.md` (status note). Nothing else: no
engine/protocol/rules/fixture change, no runtime/lab/bench/arena content
(the empty scaffold test still passes), no CLI, no `.asso` format.

## Rework after the independent review FAIL (commit `3407334`)

Review: `docs/review/P04-baseline.md` (independent reviewer, verdict FAIL,
one blocking finding B1 and notes N1/N2). It reproduced the whole submission
(suite, hashes, digests, 16-hand engine replay, three 64-seed comparisons)
and then proved the RNG defect with a probe. Nothing in the engine/protocol
layer changed; the heuristics (Greedy/Classic) are unchanged; two version
identifiers were bumped because the RNG is part of the frozen set.

| Finding | Correction | Regression tests |
|---|---|---|
| **B1** — unmixed LCG low bits: `% 2` on the raw state alternated on every call for every seed (modulo-2 recurrence `next_bit = previous_bit + 1` with odd multiplier/increment); only 12 of 24 four-card permutations reachable; one card opened 16/4096 deals | `BaselineRandom` is now versioned SplitMix64 (`RNG_VERSION` `asso-splitmix64-1.0.0`): every output is bit-mixed; `randrange` uses **unbiased multiply-shift (Lemire 2019)** sampling, which depends on the top bits of the mixed output, and Fisher-Yates keeps using it. `BASELINES_VERSION` → `asso-baselines-0.2.0`, `COMPARISON_VERSION` → `asso-paired-dev-0.2.0`; all digests regenerated | `test_binary_draws_are_not_forced_to_alternate` (1000 seeds: at most 5 repeat-free 12-draw sequences, observed 1; every position 400..600 ones), `test_random_agent_draws_are_not_forced_to_alternate` (200 seeds × 16 agent decisions), `test_four_card_shuffle_reaches_all_twenty_four_permutations` (all 24 over 10 000 seeds), `test_dealt_doubles_first_slot_is_not_skewed` (4096 seeds: every card opens a deal, per-card counts 82..127 vs expected 102.4, pinned counts digest), `test_randrange_is_unbiased_and_well_bounded`, `test_seeds_are_masked_to_64_bits`, `test_baseline_random_reference_vectors`, `test_shuffle_reference_vectors` |
| **N1** — `CLASSIC_WEIGHTS` was a mutable dict under a `Final[Mapping]` annotation | exposed as `MappingProxyType` (read-only); `safe_classic_weights()` returns a `dict` copy for experiments | `test_classic_weights_are_read_only` (assignment raises, copy mutation does not leak) |
| **N2** — stale CI wording in the Limits section | CI section and Limits now refer to the rework commit and the runs actually verified, including the investigated transient secret-scan failure | — |

### Reviewer probe re-run on the rework (defect must be gone)

```text
forced alternation per seed (must be all False): [False, False, False]
4-card permutations (must be 24, was 12): 24
first slot AB,2B,6S (was 408,411,16): 97 97 114     # expected 102.4 each
min/max over 40 cards: 82 127
```

Note on the first rework attempt (recorded for honesty): adding rejection
sampling around the *raw* LCG output, as a literal reading of the finding
would allow, still left seed 0 with twelve alternating binary draws because
the rejected set is empty for power-of-two bounds. That attempt was
discarded (see ADR-0006, "Alternatives considered") in favour of mixing the
output and sampling from its top bits. This is why the fix is algorithmic
rather than a re-pin.

### Local checks on the rework

| Command | Result |
|---|---|
| `.venv/Scripts/python -m pytest` | **`398 passed in 96.36s (0:01:36)`** (+1 domain test) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `51 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 51 source files` |

No inference, strength claim or contract acceptance is implied: ADR-0006
stays **Proposed**, the step stays **WAITING_INDEPENDENT_REVIEW**, and a new
independent reviewer must reproduce the evidence above.

## Sign-off and merge

- Independent re-check (recorded in `docs/review/P04-baseline.md`): **PASS**
  on the rework (`3407334` code, `f886872` evidence) - B1/N1/N2 resolved.
- Two further non-blocking gate notes applied in `97f0ef4` (+ docstring
  clarification in `8a5bc59`): **N3** ADR-0006 seed prefix corrected to the
  versioned `<BASELINES_VERSION>` (`asso-baselines-0.2.0:random:...`);
  **N4** explicit `randrange` domain (`1 <= stop <= 2**64`, larger bounds
  rejected) documented, guarded and tested, with `floor(2**64 / n)`
  clarified as an accepted-input count per result - streams and digests
  unchanged.
- **Human sign-off 2026-11-29** ("Ok review pass e approvo ADR 0006"):
  ADR-0006 **Accepted**, P04 **APPROVED**. Merge `p04-baseline` -> `main`
  is merge commit `45154c7`; CI run `46307992978` on that merge commit is
  green (Quality 3.12/3.14, secret scan, dependency inventory). The
  implementer did not self-approve.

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
- Agent streams are reproducible by construction (fully specified
  SplitMix64 + Lemire sampler + SHA-256 seed derivation) and pinned by
  digests on 20 deals; this is empirical pinning, not a formal proof of
  determinism. Statistical quality is evidenced empirically
  (binary/permutation/first-slot checks in the suite), not proved.
- `randrange` has an explicit domain: `1 <= stop <= 2**64`, larger bounds
  raise `ValueError` (a 64-bit stream cannot sample more outcomes
  uniformly). Every baseline call site uses at most 40, so the guard is
  documentation plus a defensive check, not a practical restriction.
- The stateless-probe negative for `RandomAgent`
  (`test_random_is_not_stateless_and_the_kit_reports_it`) relies on the
  recorded hand's choices diverging from a fixed first draw; the divergence
  is virtually certain (dozens of decisions per probe set) but not formally
  guaranteed.
- Crafted test positions are valid engine states observed with an empty
  suffix history (a legal mid-hand protocol view); history *reachability*
  of such snapshots is not verified (same limit already recorded in P03).
- CI: green on the rework commit `3407334` and on the evidence HEAD
  `f886872` (run `46305345068`, all four jobs; see the CI section). The one
  intermediate documentation-only run whose secret-scan job failed in 8 s
  was investigated and recorded as transient (local gitleaks 8.28.0 clean
  on the exact range and on all 45 commits; the re-run passed).
- `.asso` export, technical-forfeit policy, Elo/rating and the official
  bench remain P05/P10/P11 scope.
