# P04 — Baseline

| Field | Value |
|-------|-------|
| ID | P04 |
| Title | Baseline |
| Status | APPROVED (re-check PASS + human sign-off 2026-11-29; ADR-0006 accepted) |
| Depends on | P03 (APPROVED; merged into `main` @ `c38a3d0`, ADR-0005 accepted) |
| PRD section | docs/PRD.md §4 P04 |
| Branch | `p04-baseline` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Create Random, Greedy and Classic with documented heuristics and controlled
seeds.
```

## What was implemented

- `src/asso/sdk/baselines.py` — baseline set `asso-baselines-0.2.0`
  (reworked; RNG `asso-splitmix64-1.0.0`):
  - `RandomAgent` / `random_factory(seed)`: uniform legal play, stream
    derived per `(seed, seat, hand)` by the documented SHA-256 formula
    (`derive_seed`);
  - `GreedyAgent` / `greedy_factory()`: material lexicographic ranking
    (cards → denari → primiera → canonical id), documented in the class;
  - `ClassicAgent` / `classic_factory()`: integer half-point heuristic with
    the weight table `CLASSIC_WEIGHTS` (scopa, settebello, cards, denari,
    primiera, move-40 residuals, deposit penalties), tie-break on the
    canonical id;
  - `BaselineRandom`: versioned SplitMix64 stream with unbiased
    multiply-shift (Lemire 2019) bounded sampling and descending
    Fisher-Yates (no CPython `random` dependence, no raw low-bit class);
  - `CLASSIC_WEIGHTS`: read-only `MappingProxyType`; `safe_classic_weights()`
    returns a mutable copy for experiments;
  - `baseline_factory(name, seed)` registry over `BASELINE_NAMES`.
- `src/asso/sdk/paired.py` — development paired comparison
  `asso-paired-dev-0.2.0`: `compare_paired` plays every seeded deal twice
  (team swap), records `PairedHand` (deal digest, action log, oriented
  points) and `PairedComparison` (wins/draws/losses, mean diff, canonical
  digest). One shared `AgentLifetimeGuard`; every hand re-verified. NOT the
  P10 statistical protocol.
- `src/asso/sdk/__init__.py` — new exports.
- Tests: `tests/test_sdk_baselines.py` (33: conformance, seed control,
  documented heuristic behaviour on crafted positions, RNG reference
  vectors and B1 regressions, pinned stream digests, negatives),
  `tests/test_sdk_paired.py` (13: pairing, orientation
  antisymmetry, reproducibility, pinned pairing digests, statistics
  arithmetic, guard/illegal-agent enforcement), helper
  `tests/baselines_support.py` (crafted valid mid-hand positions through
  the real protocol path).
- ADR-0006 (Proposed) records the contracts.

## Acceptance / checkpoint

- [x] CP04 — **tutte mosse legali**: `check_agent` on every baseline
      (adapter rejects illegal/raising agents); recorded logs re-walked
      through `observe` asserting every action id is legal; crafted-position
      tests assert exact documented choices.
- [x] CP04 — **riproducibilità**: same factory + seed → identical action
      streams (three pinned digests); `derive_seed` pinned to the documented
      formula; Random passes `require_deterministic`, Greedy/Classic pass
      `require_stateless`; paired comparisons reproducible (pinned digests).
- [x] CP04 — **confronto paired su seed di sviluppo**: `compare_paired`
      over dev seeds 0..63 for the three pairings; structural assertions
      only (pairing, orientation, statistics); numbers recorded in
      `reports/P04-baseline.md` as descriptive smoke, not strength.
- [x] CP04 — **nessuna forza presunta**: no test or code claims a winner;
      ADR-0006 and the report state the deferral of any strength claim to
      P10's frozen protocol.
- [x] No scope drift: only `src/asso/sdk/{baselines,paired,__init__}.py`,
      new tests/helpers, P04 docs/report/backlog; engine, protocol, rules
      and fixtures untouched.

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P04-baseline.md`: commands and outcomes, hashes, pinned digests,
  dev paired-comparison numbers, CP04 mapping and explicit limits.

## Review

- Independent review `docs/review/P04-baseline.md`: **FAIL** (blocking B1
  RNG low-bit cycle; notes N1, N2). Rework `3407334` corrects all three;
  suite `397 passed`; all digests regenerated.
- Re-check: **PASS** on the rework (SplitMix64 + Lemire sampling; 24/24
  four-card permutations; no forced alternation; read-only weights; CI
  wording refreshed), with two non-blocking notes applied in `f56b83fc`
  follow-up: the seed prefix in ADR-0006 and an explicit `randrange`
  domain limit (`1 <= stop <= 2**64`, larger bounds rejected).
- **Human sign-off 2026-11-29** ("Ok review pass e approvo ADR 0006"):
  ADR-0006 **Accepted**, P04 **APPROVED** and merged into `main`.
