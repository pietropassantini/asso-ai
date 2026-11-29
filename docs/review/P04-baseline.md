# Independent review — P04 (Baseline)

**Latest re-check (2026-11-29): PASS** at
`5b4e7295b81d2469d101ed193c819a4bf8d54719`, implementation `3407334`.
B1 and notes N1/N2 are resolved. The mixed generator and bounded sampler
remove the reproduced low-bit/shuffle defect; 397 tests, lint, format,
mypy and exact-HEAD CI pass. See the re-check below for evidence and two
non-blocking follow-ups (ADR seed-prefix typo and oversized bound guard).
Original FAIL evidence is retained for provenance.

| Field | Value |
|---|---|
| Reviewer | Codex, independent session; authored none of the P04 implementation |
| Step | P04 / CP04 |
| Branch | `p04-baseline` |
| Reviewed HEAD | `eb8c4819d2aa75ac9dc8813c9d30f835386e26b8` |
| Implementation | `f3e6cc5` |
| Base main | `e670280` |
| Date | 2026-11-29 |

## Original verdict (superseded by re-check PASS)

- [ ] PASS
- [x] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

One blocking finding: `BaselineRandom.randrange` exposes the LCG's
unmixed low bits, making the supposedly random baseline's bounded draws
severely correlated and the comparison shuffles biased. Existing tests
pin this defective behaviour rather than detecting it. P04 must not freeze
this RNG as the source of later datasets and benchmark deals.

The submitted suite and CI are green, and the report's hashes/results were
reproduced. No implementation change, approval or merge was performed.

## Required evidence (repeated independently)

- [x] Read AGENTS.md, PRD P04/CP04, step doc, report, ADR-0006, P04 diff,
  implementation and all new tests/helpers. P03 is APPROVED and merged
  into the branch base (`c38a3d0`); ADR-0005 is Accepted.
- [x] Local checks on reviewed HEAD, Python 3.12.14, existing pinned tools:

  | Command | Result |
  |---|---|
  | `.venv/bin/python -m pytest` | **389 passed in 41.64s** |
  | `.venv/bin/python -m ruff check .` | All checks passed! |
  | `.venv/bin/python -m ruff format --check .` | 51 files already formatted |
  | `.venv/bin/python -m mypy` | Success: no issues found in 51 source files |
  | `.venv/bin/python -m pip check` | No broken requirements found |

- [x] CI checked directly with GitHub Actions API:
  [run 46303605645](https://github.com/pietropassantini/asso-ai/actions/runs/46303605645),
  exact SHA `eb8c4819d2aa75ac9dc8813c9d30f835386e26b8`, success.
  Secret scan, Dependency inventory, Quality Python 3.12 and Quality
  Python 3.14 all succeeded; every step inspected, none failed/skipped.
- [x] Scope: 10 paths changed from `origin/main`, confined to SDK
  baselines/paired/exports, new tests/helper, P04 ADR/step/report/backlog.
  No engine, protocol, rules, fixture or dependency changes. No P10
  inferential protocol added under the guise of the dev harness.
- [x] All **8/8 SHA-256 blob hashes** in the report recomputed using
  `git show f3e6cc5:<path>` and matched. Changes after the implementation
  commit are only backlog/step/report documentation. Full suite reproduced
  all six baseline-stream / six-seed paired digest assertions.
- [x] Independent tracked-file scan of 89 files for private-key headers,
  GitHub tokens and AWS access IDs found no matches. CI gitleaks succeeded;
  scope/source inspection found no credential addition. This does not
  establish the cause of the earlier historical CI failure; current
  exact-HEAD CI provides the relevant green evidence.
- [x] Independent engine replay of **16 hands / 8 paired deals**:
  reconstructed each deal with its seed/hand number, compared deal digest,
  replayed actions directly through the engine and compared actual hand
  points with the stored A/B orientation. Same-deal pairing and point
  orientation correct for all 16 hands.
- [x] Recomputed **all three 64-seed development comparisons**, including
  full canonical digests. Exact match with report:

  | A vs B | Hands | Wins A / draws / wins B | Mean diff | Range | Digest |
  |---|---:|---|---:|---|---|
  | Random vs Greedy | 128 | 11 / 6 / 111 | -4.6641 | -13..6 | `5dc1558d20dcd42b5b8f47cf1c78f7c864bbca9d1d218fc1ec51fb7b730e36b3` |
  | Random vs Classic | 128 | 1 / 0 / 127 | -6.3047 | -14..1 | `a3971ed353867080714653ebd364c6a56f9d813f82591ce50b986ac48371ed13` |
  | Greedy vs Classic | 128 | 48 / 10 / 70 | -1.5000 | -11..15 | `1b939a07a90dd2fbd59d2e5f6d3fa19c3400f833f5a6a0c5c1f5811a32ceb204` |

These results reproduce the implementation, including B1's biased RNG;
they are not evidence of fair dealing or of playing strength.

## CP04 assessment

| Requirement | Assessment |
|---|---|
| All moves legal | Conformance and replay checks pass; agents select only supplied legal actions. No hidden-hand/state access in new code. |
| Reproducibility | Achieved for submitted streams, seed derivation, tie-breaks and paired output. Reproducibility does not make the RNG distribution correct (B1). |
| Paired comparison on development seeds | Same deal in each orientation and statistics arithmetic reproduced. Deal generation is affected by B1. |
| No presumed strength | Respected: report/ADR distinguish descriptive development smoke from P10 inference. |
| Documented Random / Greedy / Classic | Greedy/Classic heuristics match their documented narrow scope. Random's promised uniform random play and deal quality require B1 correction. |

## Blocking findings

### B1 — Unmixed LCG low bits corrupt Random's choices and Fisher–Yates deals [P1]

Location: `src/asso/sdk/baselines.py:91–106`, particularly `randrange` at
line 100. Consumers: `RandomAgent.act` and `compare_paired` dealing.

`next_u64()` is the raw state of a power-of-two-modulus LCG; `randrange(n)`
returns that state modulo n. The multiplier and increment are both odd.
Modulo 2 the recurrence is therefore **next_bit = previous_bit + 1**:
its low bit flips on every draw for every initial seed. Taking `% 2`
exposes exactly that bit. Taking `% 4` similarly exposes a short cycle.
SHA-256 seeding changes the initial phase, not this recurrence.

Independent reproductions on submitted HEAD:

1. `BaselineRandom(0).randrange(2)` repeated 32 times yields
   `1,0,1,0,...` with **zero adjacent equal choices**. The same pattern
   holds for every seed, up to initial phase. A `RandomAgent` repeatedly
   given a valid two-action observation likewise alternates the two actions
   exactly. Conditional on its preceding binary draw, its next draw is
   certain, not a uniform choice. This is not the unavoidable fact that a
   seeded PRNG is deterministic; it is a trivial one-bit output cycle.
2. A four-card Fisher–Yates shuffle calls bounds **4, 3, 2**. The first
   and third raw draws have the same parity, so once the first index is
   fixed the final binary index cannot take both values. Only **12 of 24**
   permutations are reachable for *any* seed. An independent sweep of
   10,000 seeds produces exactly those 12. This follows algebraically from
   the recurrence, rather than being a flaky sample-size observation.
3. On the actual 40-card canonical deck with seeds 0..4095, first-slot
   frequencies include `AB=408`, `2B=411`, `6S=16` (balanced reference
   4096/40 = 102.4 each). These are descriptive examples of the shuffle
   defect's material size, not a hypothesis test or a strength claim.

Consequences: Random is an easily structured policy rather than the
specified random reference; the same generator biases the paired harness's
deals and would carry that bias into downstream datasets/evaluations.
The team's swap reuses and balances seat assignment on a given deal; it
cannot repair the underlying deal distribution. The CP02 soak's test RNG
is not a justification for using it as a production baseline RNG: testing
invariants and generating reference experiment data have different needs.

There is also the ordinary modulo-reduction bias for non-divisors of
2^64, but its tiny magnitude is **not** the main blocker. Merely adding
rejection sampling around the *raw* LCG output does not fix the binary
alternation (no rejection occurs for power-of-two bounds).

Required correction / finite acceptance checklist:

- Specify a deterministic, versioned generator with properly mixed output
  (or a specified counter/hash stream) and bounded-integer sampling that
  does not expose the raw LCG low-bit cycle. Preserve cross-platform
  reproducibility; no need to introduce a runtime dependency.
- Use the corrected bounded generator consistently for Random and the
  paired harness's Fisher–Yates shuffle. If distinct streams/algorithms are
  used, document each explicitly.
- Add a deterministic regression showing the binary sequence no longer has
  the forced alternating pattern, plus a fixed-seed small-deck sweep that
  can reach all 24 four-card permutations. Include versioned generator
  reference vectors and range/seed/invalid-bound controls. These are
  regression checks, not a substitute for specifying an appropriate RNG.
- Re-run legal-play/conformance and paired same-deal/orientation checks;
  regenerate baseline/pairing digests and 64-seed development results.
  Even Greedy/Classic stream digests can change because the deal changes.
- Update ADR-0006, version metadata, report and tests before freezing this
  contract; explain the RNG correction rather than only replacing pins.
  Existing P02/P03 sources and accepted contracts need not change.
- Repeat full suite, lint, format, mypy and CI on the reworked commit;
  submit for independent re-check. No inference or claim of strength is
  required to close this finding.

### Reproducible independent probe

The following assertions confirm the defect in the reviewed commit; they
must cease passing after a correct fix:

```bash
.venv/bin/python - <<'PY'
from collections import Counter
from asso.engine import CANONICAL_DECK
from asso.sdk import BaselineRandom, RandomAgent
from tests.baselines_support import crafted_position

obs = crafted_position(seat=1, hand=['2D', '3C'])
assert len(obs.legal_actions) == 2
for seed in (0, 1, 42):
    agent = RandomAgent(seed)
    choices = [agent.act(obs) for _ in range(12)]
    assert all(a != b for a, b in zip(choices, choices[1:]))
    print('forced alternation', seed, choices)

permutations = set()
for seed in range(10000):
    cards = list(CANONICAL_DECK[:4])
    BaselineRandom(seed).shuffle(cards)
    permutations.add(tuple(c.id for c in cards))
assert len(permutations) == 12
print('four-card permutations:', len(permutations), 'of 24')

counts = Counter()
for seed in range(4096):
    cards = list(CANONICAL_DECK)
    BaselineRandom(seed).shuffle(cards)
    counts[cards[0].id] += 1
print('first slot:', {c: counts[c] for c in ('AB', '2B', '6S')})
assert (counts['AB'], counts['2B'], counts['6S']) == (408, 411, 16)
PY
```

## Non-blocking findings

- **N1 — Frozen weights are mutable at runtime.** `CLASSIC_WEIGHTS` is an
  exported dict annotated `Final[Mapping]`. Those annotations do not stop
  `CLASSIC_WEIGHTS['scopa'] = ...` in a Python client, which changes all
  Classic agents without changing their version. Consider exposing a
  read-only mapping for a reference baseline intended to stay frozen.
  This is not a process-isolation claim; arbitrary monkey-patching remains
  outside this in-process SDK's guarantees.
- **N2 — Stale CI limit wording.** The report's last Limits bullet still
  describes `2677c18` as HEAD even though later evidence commits exist.
  Refresh it on rework and cite the actual submitted SHA/run. Current
  exact-HEAD CI was independently verified green; this is documentation
  accuracy, not a CI blocker.

## Original merge gate (superseded by re-check below)

- [ ] B1 corrected and the finite acceptance checks above evidenced.
- [ ] Independent review PASS recorded for the reworked code.
- [ ] Human sign-off for ADR-0006 baseline/RNG/comparison contracts.
- [ ] P04 APPROVED, then PR/merge only after the gates above.

Keep P04 in WAITING_INDEPENDENT_REVIEW pending rework and re-check;
ADR-0006 remains Proposed. No baseline strength claim, contract acceptance
or merge is implied by this review.

## Re-check — RNG rework `3407334`, submitted HEAD `5b4e729` (2026-11-29)

| Field | Value |
|---|---|
| Reviewer | Codex, same independent reviewer; no implementation changes authored |
| Reworked code | `3407334` |
| Submitted HEAD | `5b4e7295b81d2469d101ed193c819a4bf8d54719` |
| Verdict | **PASS**, no remaining blocking finding in P04's reviewed usage |

- [x] PASS
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

### Repeated checks and provenance

| Check, Python 3.12.14 with pinned tools | Result |
|---|---|
| `.venv/bin/python -m pytest` | **397 passed in 42.00s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 51 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 51 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 2cd02c9..5b4e729` | Clean |
| Report code-blob SHA-256 at `3407334` | **6/6 match** |

All nine changed paths since the original review were inspected. Scope
remains P04 SDK/exports/tests/docs/backlog; no engine, protocol, rules,
fixture or dependency change. `3407334..5b4e729` changes only backlog,
ADR-0006, step doc and report, so submitted HEAD tests the same code.

Exact-HEAD CI independently checked using GitHub Actions API:
[run 46305573755](https://github.com/pietropassantini/asso-ai/actions/runs/46305573755),
`head_sha=5b4e7295b81d2469d101ed193c819a4bf8d54719`, success. Secret scan,
Quality Python 3.12, Quality Python 3.14 and Dependency inventory all
succeeded; every job step was individually inspected, none failed/skipped.

### Independent B1 verification

The rework replaces raw LCG state output with the specified SplitMix64
finaliser and multiply-high bounded sampling with rejection. The arithmetic
was inspected, including the rejection threshold and 64-bit masking.
An independent scripted source returning first `0` then `2**64-1` confirms
`randrange(3)` rejects the first draw, consumes the second and returns 2.
This exercises the retry branch directly, rather than relying on its
extremely small probability for ordinary small bounds.

Original independent probes repeated on the unchanged reworked code:

| Probe | Outcome |
|---|---|
| RandomAgent, same valid two-action observation, seeds 0/1/42 | All three 12-action sequences contain adjacent repeats; forced alternation gone |
| Four-card shuffle, seeds 0..9999 | **24/24 permutations**, formerly 12/24 |
| Forty-card shuffle, seeds 0..4095, first slot AB/2B/6S | **97 / 97 / 114**, formerly 408 / 411 / 16 |
| First-slot counts across all 40 cards | **82..127**, balanced reference 102.4 |
| Frozen weights mutation | Mapping assignment raises TypeError; mutating `safe_classic_weights()` copy does not affect baseline |

The full suite additionally verifies versioned SplitMix64/bounded/shuffle
reference vectors, fixed-seed binary and distribution regressions, valid
argument ranges exercised by P04, baseline conformance/legal moves,
pairing orientation and reproducibility. Statistical smoke counts are
regressions for the earlier defect, not a formal certification of RNG
quality or a statement of agent strength.

Baseline set is now `asso-baselines-0.2.0`, generator
`asso-splitmix64-1.0.0`, comparison `asso-paired-dev-0.2.0`. Version bumps
and regenerated pins describe an actual algorithm correction, rather
than simply replacing failed expected hashes.

### Regenerated 64-seed development comparisons

All three recomputed independently; exact statistics and full digests
match the rework report:

| A vs B | Hands | Wins A / draws / wins B | Mean diff | Range | Digest |
|---|---:|---|---:|---|---|
| Random vs Greedy | 128 | 7 / 5 / 116 | -4.6875 | -16..4 | `ac71b57b58de89ecc5ac230e3baa4d7a9aaabcc6b97f6fc9cf5a6491ace83308` |
| Random vs Classic | 128 | 1 / 2 / 125 | -6.5625 | -16..1 | `e97e1df048db780f8f1e86ae4b0655daedfaaeb20c44ccbf9cbbaa0061201dc4` |
| Greedy vs Classic | 128 | 48 / 4 / 76 | -0.9688 | -14..17 | `6dd51edc70279499df365a608608ca59eefde4e8f4d842de55811c2a8d1a97c4` |

No inferential claim or playing-strength threshold applied.

### Findings disposition and non-blocking follow-ups

- **B1 resolved:** mixed output and bounded sampling remove the proven
  degeneracy. Required binary/permutation/range/reference-vector controls,
  legal play and paired comparison checks pass; report/pins regenerated.
- **N1 resolved:** MappingProxyType exposes read-only reference weights;
  independent mutation/copy probes passed.
- **N2 resolved for submitted evidence:** rework CI is recorded and
  independently confirmed at exact submitted HEAD.
- **N3 — ADR seed-prefix typo; correct before contract sign-off.**
  ADR-0006's Random bullet still spells the SHA-256 input as
  `asso-baselines-0.1.0:random:<seed>:<seat>:<hand>`, while the code and
  tests correctly use `asso-baselines-0.2.0`. Replace the ADR literal with
  `asso-baselines-0.2.0:random:<seed>:<seat>:<hand>` (or explicitly
  `<BASELINES_VERSION>:random:<seed>:<seat>:<hand>`). This is an editorial
  mismatch with the intended version bump, not a new RNG defect.
- **N4 — Explicit upper bound for the public bounded sampler.**
  `randrange` validates positive integers but not `stop <= 2**64`.
  For `stop=2**64+1`, threshold becomes `2**64`, larger than any masked
  low word, so the rejection loop cannot accept. Independently reproduced
  with an instrumented subclass aborting after 100 draws, without leaving
  a hanging process. Add an upper-bound ValueError (or intentionally
  support larger integers) and document/test the bound. Non-blocking for
  P04: Random's legal-action counts and Fisher-Yates bounds on a 40-card
  deck are far below this limit. Address before presenting the class as
  an arbitrary-size public integer sampler. Also clarify the docstring's
  `floor(2**64/n)` quantity as an accepted-input count per result, not an
  acceptance probability.

### Current merge gate

- [x] Independent implementation review PASS at `5b4e729` / code `3407334`.
- [ ] Correct the ADR seed-prefix typo before freezing that contract.
- [ ] Human sign-off for ADR-0006 baseline/RNG/development-comparison contracts.
- [ ] P04 APPROVED, then PR/merge only after those gates.

No implementation or ADR change, human approval, backlog approval or merge
was performed in this re-check. The technical PASS concerns the implemented
P04 baselines and development harness; it does not freeze ADR-0006 or
claim the official P10 statistical protocol is complete.

---

## Re-check after rework (recorded at the gate)

| Field | Value |
|---|---|
| Re-checked commit | `3407334` (code) · `f886872` (evidence) |
| Date | 2026-11-29 |
| Verdict | **PASS** |

- B1 corrected as required: the RNG is a versioned SplitMix64 stream
  (`asso-splitmix64-1.0.0`) with unbiased multiply-shift (Lemire) bounded
  sampling; the probe above now reports `[False, False, False]` forced
  alternation, 24/24 four-card permutations and first-slot counts 82..127
  (expected 102.4), with the pinned counts digest and dedicated regression
  tests.
- N1 corrected: `CLASSIC_WEIGHTS` is read-only (`MappingProxyType`) and
  `safe_classic_weights()` returns a copy.
- N2 corrected: the CI wording in the report matches the verified runs.
- Versions bumped (`asso-baselines-0.2.0`, `asso-paired-dev-0.2.0`) and all
  digests regenerated; suite `397 passed`, lint/format/mypy green, CI green
  on the exact HEAD (`46305345068`).

Two further non-blocking notes were raised at the gate and applied in the
follow-up commit `f56b83fc`:

- **N3** — ADR-0006 still printed the old `asso-baselines-0.1.0` seed
  prefix; it now shows the versioned prefix (`<BASELINES_VERSION>`, i.e.
  `asso-baselines-0.2.0:random:...`).
- **N4** — `randrange` had no explicit documented limit; it now has a
  documented domain (`1 <= stop <= 2**64`) and rejects larger bounds with
  `ValueError` (a 64-bit stream cannot sample more outcomes uniformly),
  with a dedicated test. Streams and digests are unchanged.

**Human sign-off 2026-11-29** ("Ok review pass e approvo ADR 0006"):
ADR-0006 **Accepted**, P04 **APPROVED**.

