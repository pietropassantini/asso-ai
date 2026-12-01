# ADR-0012 — Official bench: frozen statistical protocol, paired deals, ratings

Status: **Accepted** (independent recheck PASS on `63ad838`, review record
`40962b1`; human sign-off 2026-12-01: "Review PASS e ADR0012 approvata" —
contract, the 0.25 points/hand minimum relevant difference, budgets and the
freeze tag procedure). Protocol freeze tag: `asso-bench-protocol-0.1.0` on
`63ad838`.
Date: 2026-12-01 (proposed and accepted)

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
  the repository; plans and reports carry only the commitment
  `holdout_commitment = sha256("asso-bench-holdout-key:" + key)`.
- Key file (R1, review B3): created atomically with `O_CREAT | O_EXCL`
  (never overwritten, no check-then-write race) and mode `0600` given to
  `open` plus `fchmod`, so the umask can never widen it; on POSIX
  `read_key` refuses a key file readable by group or others. On Windows
  mode bits are not access control: keep the key in an owner-only folder.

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

### Report `asso-bench-report-0.2.0`, verification and replay

(0.2.0 since R1; 0.1.0 reports are not accepted.) `results_digest` =
canonical JSON of protocol digest, **registration record**, design,
entrants (name/kind/hash/**certified flag**), deal digests, plays and
results. The `registration` is the record returned by the ledger claim
(ledger version, full plan, plan digest, claim entry hash); `build_report`
refuses one that does not describe exactly the run (protocol, holdout
namespace, commitment, distributions, entrants by name/hash/order) or whose
plan digest is not the plan's.

The `certification` block is a **claim** derived from digested content
(official protocol, holdout namespace, registration present, all entrants
certified). `verify_report(report, key=, ledger=)` reports distinct
outcomes (R1, review B2):

- `numerical`: schedule play by play, results digest, every result
  recomputed — and the certification block must equal the claim
  recomputed from the content (a flipped flag is refused);
- `replay`: every completed play replayed (logs, and the key for holdout);
- `registration`: `verified against the holdout ledger` (plan frozen,
  claim hash and recorded results digest all match), `not verified` (no
  ledger supplied) or `none`;
- `certified`: true **only** if the claim holds, the registration was
  verified against the ledger and **every** play was replayed
  (`plays_replayed == plays`, `replay_coverage = full`).

**Forfeits and certification (R2).** A forfeited play keeps its published
forfeit score in every statistic, but it has no complete action log, so it
cannot be replay-verified. `verify_report` reports it in
`forfeits_not_replayed`, and the replay outcome becomes `partially
replayed`. A report with any forfeit is therefore **never certified** by
this contract, even when the plan is registered and the entrants are
certified. Forfeits go to the audit trail (seat, entrant, move, reason) and
to the contestation procedure under the published rules. Making forfeits
independently certifiable would need a specified evidence format, such as
the replayable action prefix up to the failing decision plus signed worker
timing facts. That would be a contract amendment with its own ADR and human
sign-off; it is not part of this protocol.

### Holdout: frozen plans and ledger (no tuning on holdout)

`BenchPlan` (`asso-bench-plan-0.1.0`): protocol digest, mode, distributions,
key commitment, entrants `(name, hash)` in schedule order, digest of the
development pilot that justified the size. `HoldoutLedger`
(`asso-bench-ledger-0.1.0`): append-only hash-chained JSON lines with events
`plan_frozen`, `holdout_claimed` and `holdout_run`. A plan must be frozen
before evaluation. `run_holdout` **claims** the plan before the first play;
the claim consumes the plan and its entrant hashes permanently (an aborted
run stays visible as a claim without a run). Under one holdout commitment
an entrant hash can be claimed once: checked at freeze **and again at
claim time**, so of overlapping preregistered plans only the first to start
runs (R1, review B1). Every ledger mutation holds an exclusive lock file
(`<ledger>.lock`, `O_EXCL`) and reloads the file first, so callers using
different ledger objects on the same file are serialized; a stale lock is
refused, never broken. A new edition uses a new key. Loaded entrants must
match the plan by name, hash and order. The plan's `sizing_reference` must
be a SHA-256 hex digest; the CLI takes it only from a pilot report it
verifies (official protocol, development namespace). Whether the planned
size is adequate stays a human-gate decision.

**Freeze procedure.** The protocol digest is in code since the first P10
commit, which also holds the development pilot, so branch history alone
cannot date the freeze before the pilot (review observation). Before the
first real holdout evaluation, at the human sign-off, the operator creates
an annotated tag `asso-bench-protocol-0.1.0` on the signed-off commit and
records it; only holdout plans frozen after that tag count as official.

### CLI

`python -m asso.bench protocol | keygen | run | plan | holdout | verify`
(exit 0 success, 1 refused/failed, 2 usage). `run` is development only;
`plan` takes `--pilot REPORT`; `verify` takes `--key` and `--ledger`.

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
- A holdout run aborted after its claim consumes the plan and its models;
  the operator must explain the claim without a run. A stale lock file after
  a crash needs manual removal.
- The ledger is tamper-evident, not tamper-proof: whoever controls the file
  can rewrite the whole chain; P11 must anchor the head hash (e.g. in the
  audited arena database). The lock file serializes processes sharing a
  local filesystem, not a network share without `O_EXCL` semantics.
- Entrant execution facts (certified isolation) are recorded by the runner
  and covered by the digest, but cannot be re-checked after the fact.

## Revision history

| Round | Reviewed HEAD | Outcome | Change |
|---|---|---|---|
| Review 2026-12-01 | `4793f1c` | FAIL, B1–B3 + CI Gitleaks | R1: B1 claim before play with overlap re-check under an exclusive ledger lock; B2 registration record from the ledger, certification as a digested claim, distinct verify outcomes, ledger verification; B3 exclusive owner-only key creation, permissive key files refused; Gitleaks: field renamed `holdout_commitment`, two fingerprints of `134e3bc` ignored; plan `sizing_reference` hex-checked and taken from a verified pilot; freeze tag procedure |
| Final gate 2026-12-01 | `63ad838` (R2) | Recheck PASS + human sign-off | ADR accepted; freeze tag `asso-bench-protocol-0.1.0` on `63ad838`; non-blocking note (forfeits_not_replayed is 0 when replay is skipped) left as follow-up |
| Recheck 2026-12-01 | `37df9c9` | FAIL: R1, R3 closed; R2 residual (all-forfeit registered run verified as certified with 0 plays replayed); CI secret scan stopped (gitleaks-action license) | R2: certification requires full replay coverage, forfeits counted as not replay-verified and never certified; CI uses the open-source gitleaks CLI 8.30.1, pinned and SHA-256 verified, full-history scan |
