# ADR-0006 — Baseline agents and development paired comparison

Status: Proposed (P04 implementation; requires independent review PASS and
human sign-off before the contracts below are frozen)
Date: 2026-11-29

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

- **Baseline set `asso-baselines-0.1.0`** (`BASELINES_VERSION`): the three
  agents, their heuristics, their tie-breaks, the seed derivation and the
  RNG are frozen together. Any change (weights included) requires a new
  version tag and a new ADR + human sign-off. Registry:
  `baseline_factory(name, seed=0)` for `classic`, `greedy`, `random`.
- **Agents** (all built only on `Observation`; no engine state, no global
  state, no hidden information):
  - **Random** — uniform choice among the current legal actions, driven by
    a stream derived per `(base_seed, seat, hand)` (documented formula:
    first 8 bytes, big endian, of
    `sha256("asso-baselines-0.1.0:random:<seed>:<seat>:<hand>")`). Passes the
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
- **RNG `BaselineRandom`.** Fully specified 64-bit LCG (Numerical Recipes
  constants, in-place descending Fisher–Yates shuffle). Baselines and the
  paired harness never touch CPython's `random`, so pinned action-stream
  and comparison digests are platform- and CPython-version independent.
- **Paired development comparison `asso-paired-dev-0.1.0`**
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
  is a 15-line fully specified LCG owned by the baseline version.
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
- Changing any heuristic weight, tie-break, seed formula or LCG constant
  breaks the pinned digests in `tests/test_sdk_baselines.py` and requires
  a new `asso-baselines-0.1.0`-suffixed version and a new ADR.
- The descriptive numbers on development seeds (see `reports/P04-baseline.md`)
  are smoke evidence of a working harness, not measurements of strength:
  the PRD forbids presumed strength and defers any claim to P10.
