# P10 — Bench ufficiale

| Field | Value |
|-------|-------|
| ID | P10 |
| Title | Bench ufficiale |
| Status | **DONE** (merged into `main` as `1b4e0ed`, CI green on the merge; recheck PASS on `63ad838`, review `40962b1`; human sign-off 2026-12-01; ADR-0012 Accepted; freeze tag `asso-bench-protocol-0.1.0`) |
| Depends on | P04 (APPROVED), P05 (APPROVED), P09 (DONE, merged `559c8ee`, ADR-0011 Accepted) |
| PRD section | docs/PRD.md §4 P10, §5 |
| Branch | `p10-bench` (from `main` @ `22823bd`) |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Congela protocollo statistico e budget prima della valutazione; implementa
paired deals, rotazione posti, report e rating.
```

## What was implemented

- `src/asso/bench/protocol.py` — frozen `asso-bench-protocol-0.1.0`
  (`OFFICIAL_PROTOCOL`, pinned `OFFICIAL_PROTOCOL_DIGEST`, `require_official`).
- `src/asso/bench/seeds.py` — public development seeds, reserved holdout
  seeds (HMAC of a private key, bit 63), key generation/commitment.
- `src/asso/bench/schedule.py` — `asso-bench-schedule-0.1.0`: paired
  distributions, 4 seat/dealer rotations × team swap, clone and balanced
  mixed tables.
- `src/asso/bench/runner.py` — entrants frozen by hash (baseline, package,
  custom), isolated package execution under the protocol budgets, technical
  forfeits with audit, latency.
- `src/asso/bench/stats.py` — block bootstrap CI, sign-flip permutation
  test, Holm, sizing, Elo and rating intervals.
- `src/asso/bench/report.py` — `asso-bench-report-0.2.0` (R1): analysis,
  results digest, certification flags, `verify_report` (schedule,
  recomputation, replay).
- `src/asso/bench/ledger.py`, `official.py` — `BenchPlan`, hash-chained
  `HoldoutLedger` (R1: exclusive lock, claim before play, registration
  verification), `run_pilot`, `run_holdout`.
- `.gitleaksignore` — two exact fingerprints of R0 false positives (R1).
- `src/asso/bench/__main__.py` — `python -m asso.bench protocol|keygen|run|plan|holdout|verify`.
- `experiments/p10/reference_run.py` — pilot, mixed dev run, holdout demo,
  summary.
- Tests: `tests/test_bench_protocol.py`, `tests/test_bench_stats.py`,
  `tests/test_bench_run.py`, `tests/test_bench_ledger.py`,
  `tests/test_bench_cli.py` (incl. layering).
- ADR-0012 (Proposed), README section, this doc, report.

## Acceptance / checkpoint (CP10)

- [x] Protocol and budgets frozen before evaluation (pinned digest; plans
      refuse any other protocol).
- [x] Paired deals, seat/dealer rotation and team swap (8 plays per
      distribution), clone and mixed.
- [x] Simmetria: identical agents give exactly 0 on every block; swapping
      the entrants negates every result; balance checked in the analysis.
- [x] Test di permutazione (sign flip, exact/Monte Carlo) + Holm.
- [x] CI per blocchi di distribuzione (percentile bootstrap).
- [x] Seed riservati (keyed holdout namespace, disjoint from public seeds).
- [x] Hash (protocol, plan, entrants, deals, logs, results) e replay
      (`verify_report`).
- [x] Nessun tuning su holdout: frozen plans, one run per plan, one shot
      per model hash per holdout key, tamper-evident ledger.
- [x] Report and Elo ratings (separate pools) with points and uncertainty.
- [x] No scope drift into P11 (no arena registry, upload, scheduler, DB).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
.venv/Scripts/python experiments/p10/reference_run.py pilot
.venv/Scripts/python experiments/p10/reference_run.py mixed
.venv/Scripts/python experiments/p10/reference_run.py holdout-demo
.venv/Scripts/python experiments/p10/reference_run.py summary
```

## Review

- Independent review 2026-12-01 (`docs/review/P10-bench.md`, commit
  `e9a207d`, reviewed HEAD `4793f1c`): **FAIL** — B1 overlapping plans,
  B2 certification evidence, B3 key file permissions; CI Gitleaks false
  positives. All addressed in R1 (see `reports/P10-bench.md`, "R1 —
  response to the review").
- Recheck 2026-12-01 (commit `72a7d7f`, reviewed `37df9c9`): **FAIL** —
  R1/R3 closed; R2 residual (certified with forfeited, unreplayed plays)
  and CI secret scan (gitleaks-action license). Addressed in R2: full
  replay coverage required for certification; pinned gitleaks CLI.
- **Final gate 2026-12-01: recheck PASS** on `63ad838` (review record
  `40962b1`, CI `46731883180` green incl. Gitleaks CLI) **and human
  sign-off** ("Review PASS e ADR0012 approvata"): ADR-0012 **Accepted**,
  P10 **APPROVED**; freeze tag `asso-bench-protocol-0.1.0` on `63ad838`.
  Follow-up (non-blocking): count `forfeits_not_replayed` from the recorded
  plays even when replay is skipped.
- Superseded: recheck of R2 and human sign-off of ADR-0012 (contract, the
  0.25 minimum relevant difference, freeze tag `asso-bench-protocol-0.1.0`).
