# ADR-0012 — Official bench: frozen statistical protocol, paired deals, ratings

Status: **Proposed** (needs independent review PASS and human sign-off: it
freezes a contract and thresholds — PRD §3, AGENTS.md)
Date: 2026-12-01

## Context

P10 (PRD §4): "Congela protocollo statistico e budget prima della
valutazione; implementa paired deals, rotazione posti, report e rating."
CP10: symmetry, permutation test, CIs by distribution block, reserved seeds,
hash and replay; no tuning on holdout. PRD §5 gives the proposal to freeze:
primary unit = team point difference per hand; secondary W/D/L, mean
points, Elo with draw 0.5, latency p50/p95, RAM, errors; clone and mixed;
every distribution reused with team swap and seat/dealer rotation under a
preregistered scheme; block analysis; 1000-distribution pilot then sizing
from variance and minimum relevant difference; 95% intervals and multiple
comparison correction; private holdout, models frozen by hash, no selection
on test; separate clone/mixed ratings; points and uncertainty visible; show
tournament separate; budgets 1 core / 512 MiB / 100 ms / 20 MiB; technical
forfeit, audit, no silent fallback.

Until now every comparison (P04 `asso-paired-dev`, P07 compare, P09 mixed)
was explicitly *descriptive development*.

## Decision

New package `asso.bench` (imports only engine/protocol/sdk/runtime and the
standard library; nothing imports it).

### Frozen protocol `asso-bench-protocol-0.1.0`

`OFFICIAL_PROTOCOL` (dataclass) rendered as canonical JSON; its SHA-256
`4d5e477b…4019157` is pinned in code and in a regression test. Plans must
carry this digest; reports record it and say whether it is official.
Frozen fields: rules/protocol versions; unit `team_point_diff_per_hand`;
block `distribution`; 4 rotations × 2 team swaps; CI level 0.95, alpha
0.05; percentile bootstrap 2000 resamples; sign-flip permutation 9999
resamples (exact enumeration up to 16 blocks); Holm correction; analysis
seed 20261201; pilot 1000 distributions; power 0.80; **minimum relevant
difference 0.25 points/hand (proposal, human gate)**; Elo initial 1500,
K 16, scale 400, draw 0.5, 200 rating resamples; forfeit margin 4; budgets
1 core, 512 MiB, 100 ms, 20 MiB; training budget "equal per learner,
measured and published before the course". Any change = new version, new
ADR, human sign-off.

### Seeds: public development vs reserved holdout

- Development: seed `1_000_000_000 + i` (public, above every P04–P09 seed;
  tuning allowed).
- Holdout: first 8 bytes of `HMAC-SHA256(key, "asso-bench-protocol-0.1.0:holdout:i")`
  with bit 63 set (disjoint from public seeds by construction). The 32-byte
  key comes from the OS CSPRNG (`python -m asso.bench keygen`), stays out of
  the repository; plans and reports carry only
  `sha256("asso-bench-holdout-key:" + key)`.

### Schedule `asso-bench-schedule-0.1.0`

A distribution = the four hands dealt by `deal_hand(BaselineRandom(seed),
hand_number=1)`. Eight plays per distribution: rotation `r = 0..3` moves
every hand *and* the dealer `r` seats (hand number `r + 1`, so the P01
dealer rule holds) × team swap. Each side holds each hand pair four times,
twice per physical team, under four dealers. Clone: `X+X` vs `Y+Y`, every
unordered pair plays every distribution. Mixed: tables cycle through every
4-subset × 3 team splits in a seeded order; runs must use a multiple of the
table count (exact balance).

### Execution, forfeits, identity

- Entrants are frozen by hash: baseline = SHA-256 of {name, baselines
  version, seed}; package = archive SHA-256. Names and hashes unique.
- Packages run in the P05 isolated worker under the protocol budgets
  (`strict` default, fails closed; `diagnostic`/`trusted` never certified).
- Technical forfeit: an `AgentError` (illegal/invalid action, exception,
  timeout, worker failure, re-issued agent object) stops the play with no
  substitute move; the offending team's difference is `-4`, the other `+4`;
  an audit entry records seat, entrant, move and reason. A timed-out worker
  is never restarted, so it forfeits its remaining plays.
- Latency per decision (p50/p95/max) is reported in an operational section
  outside the results digest; peak RSS is not measured (limit).

### Analysis (pure function of the plays)

- Clone pair: block value = mean of the 8 plays of a distribution; mean,
  sd, se, percentile-bootstrap 95% CI over blocks; two-sided sign-flip
  permutation p on block sums; Holm across the pairs of a run; verdict
  "difference detected" only when Holm-p < alpha **and** the CI excludes 0,
  else "inconclusive"; sizing
  `n = ceil(((z(1-α/(2m)) + z(power))·sd / 0.25)²)` (Bonferroni bound for
  `m` pairs).
- Mixed: per-entrant block values (its team's mean over the 8 plays) with
  bootstrap CI; no pairwise tests.
- Elo per pool (clone and mixed never merged) on block outcomes
  (sign of the block sum; draw 0.5), sequential in schedule order, with
  block-bootstrap 95% intervals. The leaderboard always shows rating,
  rating CI and mean points difference (and its CI in mixed).
- Resampling uses the SDK SplitMix64 stream seeded by SHA-256 of the
  analysis seed and a per-analysis label: platform independent.

### Report `asso-bench-report-0.1.0`, verification and replay

`results_digest` = canonical JSON of protocol digest, plan digest, design,
entrants (name/kind/hash), deal digests, plays and results.
`verify_report` checks versions, the protocol digest, the preregistered
schedule play by play, the results digest, **recomputes** all results, and
— with action logs (and the key for holdout) — **replays** every completed
play (deal digest, final digest, points, log hash).
`certification.certified` is true only for: official protocol + holdout
namespace + registered plan + every entrant certified.

### Holdout: frozen plans and ledger (no tuning on holdout)

`BenchPlan` (`asso-bench-plan-0.1.0`): protocol digest, mode, distributions,
key commitment, entrants `(name, hash)` in schedule order, digest of the
development pilot that justified the size. `HoldoutLedger`
(`asso-bench-ledger-0.1.0`): append-only hash-chained JSON lines. A plan
must be frozen in the ledger before its holdout run; a plan runs once; an
entrant hash evaluated on holdout under a key commitment can never enter
another plan under that commitment (one shot per model; a new edition uses
a new key); loaded entrants must match the plan by name, hash and order.

### CLI

`python -m asso.bench protocol | keygen | run | plan | holdout | verify`
(exit 0 success, 1 refused/failed, 2 usage). `run` is development only.

## Alternatives considered

- **Treat the 8 plays as independent**: rejected (PRD §5, correlated).
- **t-test only**: kept the normal approximation for sizing only; the
  permutation test and bootstrap need no normality on few blocks.
- **Bradley–Terry / TrueSkill**: PRD names Elo; Elo with bootstrap
  intervals is simpler to teach; the order dependence is documented.
- **Holdout seeds in a hidden file of integers**: a keyed HMAC gives
  unlimited reserved seeds, a public commitment and replay with the key.
- **Ledger in a database**: P11 (arena) will own persistence; the file
  ledger is the contract it must preserve.

## Consequences

- P11 arena tournaments must call `run_holdout` with a frozen plan and
  store the ledger; show tournaments stay outside it.
- Bench runs are CPU-bound (≈ 0.1 s per play with Classic, verification
  included); the 1000-distribution pilot of three baselines is ~24 000
  plays.

## Accepted limits

- The minimum relevant difference (0.25) and the budgets are proposals frozen
  for the gate, not measured thresholds of course reality.
- Elo is order dependent; intervals come from a block bootstrap.
- Peak RAM is not measured; the memory budget is enforced by the worker.
- Strict isolation is Linux-only (ADR-0007): on other platforms package
  entrants are never certified.
- A holdout run aborted before completion leaves no ledger record; the
  operator must report it (no partial results are printed).
- The ledger is tamper-evident, not tamper-proof: whoever controls the file
  can rewrite the whole chain; P11 must anchor the head hash (e.g. in the
  audited arena database).
