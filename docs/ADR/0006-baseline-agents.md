# ADR-0006 — Baseline agents and development paired comparison

Status: Accepted (independent re-check PASS on the rework and human
sign-off 2026-11-29: "Ok review pass e approvo ADR 0006"; two non-blocking
notes applied: seed prefix in §3 corrected and an explicit `randrange`
domain limit added)
Date: 2026-11-29 (reworked and accepted)

## Context

P04 (PRD §4) must deliver the reference agents Random, Greedy and Classic
"con euristiche documentate e seed controllati" over the P03 SDK (ADR-0005),
and CP04 requires: all moves legal, reproducibility, a paired comparison on
development seeds and no presumed playing strength. The baselines are not
throwaway: P07 generates datasets from them, P06/P07 compare candidates
against them, P10 freezes them as benchmark opponents and the Academy uses
them as day-1/day-2 material. Their exact behaviour therefore becomes a
contract that later steps pin by digest.

## Decision

- **Baseline set `asso-baselines-0.2.0`** (`BASELINES_VERSION`): the three
  agents, their heuristics, their tie-breaks, the seed derivation and the
  RNG are frozen together. Any change (weights included) requires a new
  version tag and a new ADR + human sign-off. Registry:
  `baseline_factory(name, seed=0)` for `classic`, `greedy`, `random`.
- **Agents** (all built only on `Observation`; no engine state, no global
  state, no hidden information):
  - **Random** — uniform choice among the current legal actions, driven by
    a stream derived per `(base_seed, seat, hand)` (documented formula:
    first 8 bytes, big endian, of
    `sha256("<BASELINES_VERSION>:random:<seed>:<seat>:<hand>")` - i.e.
    `"asso-baselines-0.2.0:random:..."` at this version). Passes the
    conformance kit's `require_deterministic`; it is *not* stateless and
    the kit's `require_stateless` must not be claimed for it.
  - **Greedy** — deterministic, stateless. Lexicographic material ranking:
    cards entering the own pile, then Denari, then primiera gain (engine
    table), ties on the smallest canonical action id. Ignores scope, the
    move-40 residual sweep and deposit safety (documented limits).
  - **Classic** — deterministic, stateless. Integer half-point scoring:
    scopa +200 (never on move 40, rules §5), settebello +80, +6 per card
    gained, +8 per Denaro gained, +1 per primiera point gained, +4 per
    residual card swept at move 40, deposits −10 flat, −2 per capture-value
    point of the deposited card, doubled for Denari; ties on the smallest
    canonical action id. Weights are plausible and documented, not tuned;
    no strength is claimed.
- **RNG `BaselineRandom`** - versioned `asso-splitmix64-1.0.0`
  (`RNG_VERSION`): a SplitMix64 stream (state += `0x9E3779B97F4A7C15`, then
  the SplitMix64 finaliser with `0xBF58476D1CE4E5B9` and
  `0x94D049BB133111EB`) whose every output is bit-mixed, plus **unbiased
  multiply-shift bounded sampling** (Lemire 2019: draw `x`, return the high
  64 bits of `x * n`, retry when the low 64 bits fall below
  `(2**64 - n) % n`) and an in-place descending Fisher-Yates shuffle on
  top. The sampler's documented domain is `1 <= n <= 2**64`: a larger bound
  raises `ValueError` instead of silently truncating or looping, because a
  64-bit stream cannot sample more outcomes uniformly (every baseline call
  site is at most 40, so this is a guard, not a practical restriction). One
  generator and one bounded sampler serve both the Random agent
  and the paired harness dealing; nothing touches CPython's `random`, so
  pinned action-stream and comparison digests are platform- and
  CPython-version independent.
- **Correction of the first submission (review B1).**
  `asso-baselines-0.1.0` exposed the raw state of a 64-bit LCG through
  `% n`. Because multiplier and increment are odd, the recurrence modulo 2
  is `next_bit = previous_bit + 1`: a binary draw alternated on *every*
  call for *every* seed, only 12 of the 24 four-card permutations were
  reachable, and one card opened the dealt doubles in 16/4096 seeds
  (expected 102.4). Rejection sampling around the raw output cannot repair
  that (power-of-two bounds reject nothing), so the output is now mixed
  and bounded sampling reads the top bits. The baseline version was bumped
  to `0.2.0` and every pinned digest regenerated; the heuristics
  themselves are unchanged.
- **Paired development comparison `asso-paired-dev-0.2.0`**
  (`compare_paired`): for each development seed, the *same* dealt hand is
  played twice through the engine — factory A on seats 1/3, then the teams
  swapped — recording the per-hand point difference of A's team minus B's
  (PRD §5 primary unit), with the deal digest, the full action log and
  descriptive counts (wins/draws/losses, mean difference). One shared
  `AgentLifetimeGuard` spans the whole comparison; every hand is
  re-verified by `verify_record`. This is explicitly **not** the P10
  statistical protocol: no confidence intervals, no permutation tests, no
  rating, no budget, and no strength claim.
- **Baseline agents raise** (never silently substitute) when asked to act
  with no legal action; the adapter converts that into `AgentError`.

## Alternatives considered

- **CPython `random.Random` for the agents.** Rejected: only `random()` is
  guaranteed stable across Python versions; `randrange`/`shuffle` are not,
  and P07/P10 digests must not depend on the interpreter version. The cost
  is a 30-line fully specified SplitMix64 + Lemire sampler owned by the
  baseline version.
- **Keeping the raw LCG with rejection sampling (first rework attempt).**
  Rejected after measuring it: rejection removes the `% n` modulo bias but
  not the low-bit class correlation, and seed 0 still produced twelve
  alternating binary draws. Multiply-shift sampling reads the top bits
  instead, and the observed binary/permutation/first-slot distributions are
  balanced (see `reports/P04-baseline.md`).
- **Seed derivation via a home-grown mixer.** Rejected in favour of SHA-256
  over a versioned ASCII string: shorter to specify, trivially auditable,
  and namespaced by the baseline version itself.
- **Smarter Classic (partner modelling, table-reading, holding cards).**
  Rejected for the baseline: one documented, frozen, one-ply heuristic per
  agent; richer play is learner work (Academy day 2+) or RL (P08+).
- **Putting the paired comparison in `asso.bench`.** Rejected: `bench` is
  the P10 official protocol package; a dev harness there would invite
  confusion between development smoke and the frozen statistical protocol.

## Consequences

- P06/P07 can compare any candidate against the frozen baselines with a
  reproducible, digest-pinned harness; P10 remains free to freeze the real
  statistical protocol (paired deals, rotation, CI, permutation tests,
  ratings, reserved seeds) on top of the same baselines.
- Changing any heuristic weight, tie-break, seed formula or RNG constant
  breaks the pinned digests in `tests/test_sdk_baselines.py` and requires a
  new `asso-baselines-<version>` tag and a new ADR. `CLASSIC_WEIGHTS` is a
  read-only mapping for the same reason: experiments must call
  `safe_classic_weights()` for a mutable copy instead of editing the frozen
  reference.
- The descriptive numbers on development seeds (see `reports/P04-baseline.md`)
  are smoke evidence of a working harness, not measurements of strength:
  the PRD forbids presumed strength and defers any claim to P10.
