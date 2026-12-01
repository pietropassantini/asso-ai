# Report P10 — Bench ufficiale

Status: **WAITING_INDEPENDENT_REVIEW** — PASS is **not** declared here. It
needs an independent review and human sign-off of ADR-0012 (Proposed):
the protocol contract and the thresholds it freezes, the 0.25
points/hand minimum relevant difference in particular.

| Field | Value |
|---|---|
| Step | P10 — Bench ufficiale (PRD §4, CP10; protocol PRD §5) |
| Branch | `p10-bench` (from `main` @ `22823bd`) |
| Dependencies | P04 APPROVED, P05 APPROVED, P09 DONE (`559c8ee`, ADR-0011 Accepted) |
| Contracts | `asso-bench-protocol-0.1.0` (digest `4d5e477b449d93f2a453ba9d3aed1b06bc48013a2104fec51003b8ebe4019157`), `asso-bench-schedule-0.1.0`, `asso-bench-report-0.1.0`, `asso-bench-plan-0.1.0`, `asso-bench-ledger-0.1.0` |
| Environment | Windows 11 (AMD64), CPython 3.14.0, NumPy 2.5.5 |

## Scope delivered

- **Frozen protocol and budget** (`asso.bench.protocol`). Every PRD §5 choice is a field: unit, block, design, CI, permutation, Holm, pilot size, power, minimum difference, Elo, forfeit margin, budgets (1 core / 512 MiB / 100 ms / 20 MiB) and the training-budget rule. The protocol is pinned by digest. A plan refuses any other protocol.
- **Reserved seeds.** Development seeds are public, `1e9 + i`. Holdout seeds are an HMAC of a private key with bit 63 set; only the key commitment is published.
- **Paired deals with seat, dealer and team rotation.** Each distribution gets 8 plays: 4 rotations of hands and dealer, times a team swap. Clone runs are a round robin. Mixed runs cycle through every 4-subset × 3 team splits, exactly balanced.
- **Runner.**
  - Entrants are frozen by hash.
  - Packages run in the isolated worker under the protocol budgets. Only `strict` mode is certified.
  - A broken move is a technical forfeit (±4) with an audit entry. There is no fallback move.
  - Latency is recorded as p50/p95/max.
- **Statistics, all computed on distribution blocks:**
  - percentile bootstrap 95% CI;
  - sign-flip permutation test, exact up to 16 blocks;
  - Holm correction;
  - sizing;
  - Elo with draw = 0.5, kept separate for clone and mixed, with block-bootstrap intervals.
- **Report.**
  - The results digest covers the deterministic content.
  - Operational data (latency) sits outside the digest.
  - Certification flags.
  - `verify_report` checks the preregistered schedule, recomputes every result and replays every play from its action log (holdout replay needs the key).
- **No tuning on holdout.**
  - `BenchPlan` is frozen in a hash-chained `HoldoutLedger` before evaluation.
  - Each plan runs once.
  - Each model hash gets one evaluation per holdout key.
  - Loaded entrants must match the plan by name, hash and order.
- **CLI:** `python -m asso.bench protocol|keygen|run|plan|holdout|verify`.

Out of scope (P11): arena registry, upload, scheduler, database, anchoring the ledger head, show tournaments.

## Commands and outcomes

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | all files formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found |
| `.venv/Scripts/python -m pytest` (full) | **1033 passed, 5 skipped** (418 s) |
| `reference_run.py pilot` | exit 0; 24 000 plays; elapsed 2453.8 s (ran in parallel with other jobs) |
| `reference_run.py mixed` | exit 0; 384 plays |
| `reference_run.py holdout-demo` | exit 0; 256 plays; both refusals triggered |
| `reference_run.py summary` | exit 0; all three reports verified |

New tests (positive / negative / regression):

- `tests/test_bench_protocol.py`
  - Pinned protocol digest and PRD §5 values.
  - Altered protocols are not official. Invalid fields are rejected.
  - Seed namespaces: public range, holdout reserved and keyed, pinned holdout seeds (regression).
  - Key files: never overwritten, invalid keys rejected.
  - Rotations: hands and dealer move together, 4 dealers.
  - Clone balance per hand pair and team.
  - Mixed tables: complete, seeded, multiple-of rule.
- `tests/test_bench_stats.py`
  - Permutation test: exact cases, a Monte Carlo p-value is never 0.
  - Holm, bootstrap, sizing formula.
  - Elo with draws and symmetry, reproducible intervals.
- `tests/test_bench_run.py`
  - **Symmetry:** identical agents give 0 on every block, p = 1 and equal ratings.
  - **Antisymmetry:** swapping the entrants negates every result.
  - Balance per distribution.
  - Reproducible digests and full replay.
  - 8 tamper cases are refused, plus consistent forgeries caught by recomputation, replay and log hash.
  - Malformed reports fail closed.
  - Reports without logs are recomputed but not replayed.
  - Holdout needs the key for replay. A wrong key is refused. A missing key is refused before any play.
  - Forfeits: illegal action, crash, re-issued agent object.
  - Field validation.
  - Mixed run end to end.
  - Package entrants: trusted mode hashed by archive. Strict mode fails closed off Linux (and is certified on Linux CI).
- `tests/test_bench_ledger.py`
  - The full holdout flow is certified.
  - Refusals: re-run, one shot per model, unregistered plan, wrong key, entrant mismatch, non-official protocol.
  - A new key allows a new edition.
  - Plan validation and round trip.
  - Tampered, truncated and non-JSON ledgers are refused.
- `tests/test_bench_cli.py`
  - End to end: run → verify, keygen → plan → holdout → verify with and without the key, no re-run.
  - Exit codes 1 and 2.
  - **Layering:** bench imports only engine/protocol/sdk/runtime and the stdlib. Nothing imports bench.

## CP10 evidence

### Pilot (development, PRD §5): 1000 distributions × 8 plays × 3 pairs

File: `experiments/p10/pilot-dev-1000.json.gz`. `results_digest` `ee356536ea3c6222c8f4858acb51a60cc38ae69b1c338355be0e48afa865e3f9`. Logs are not included because of size. `verify_report`: schedule preregistered, results **recomputed**, 0 forfeits.

| pair (first vs second) | hands | W/D/L (first) | mean diff/hand | 95% CI (blocks) | block sd | p (perm.) | p Holm | n required @0.25 |
|---|---|---|---|---|---|---|---|---|
| classic vs greedy | 8000 | 4136/472/3392 | +0.500 | [+0.303, +0.697] | 3.201 | 0.0001 | 0.0003 | 1717 |
| classic vs random | 8000 | 7807/103/90 | +6.401 | [+6.333, +6.473] | 1.145 | 0.0001 | 0.0003 | 220 |
| greedy vs random | 8000 | 7561/190/249 | +5.021 | [+4.948, +5.092] | 1.153 | 0.0001 | 0.0003 | 223 |

Clone Elo pool: classic 1861.9 [1797.2, 1892.5], greedy 1788.9 [1759.1, 1853.9], random 849.2 [847.7, 849.6].

p = 0.0001 is the floor of the 9999-resample Monte Carlo estimator. **Sizing:** the hardest pair (classic vs greedy, sd 3.20) needs about **1717** distributions to detect 0.25 points/hand at power 0.8 with α/3. A holdout plan for these three entrants should use at least that many. These are differences between frozen baselines on public seeds. They do not claim anything about learned models.

### Mixed development run: 4 entrants, 48 distributions (16 × 3 tables), with logs

File: `experiments/p10/mixed-dev-48.json`. `results_digest` `9969271c30aeae07501aca902ae2f625a3bbbb7a2ca59c31655701799bf35e0b`. **All 384 plays replayed.** ASSO Zero (P09, memory, seed 0) ran in trusted in-process mode, so it is not certified.

| entrant | mixed Elo [95%] | mean team diff/hand [95%] |
|---|---|---|
| classic | 1634.6 [1581.4, 1694.0] | +1.760 [+0.789, +2.615] |
| asso-zero-memory-s0 | 1552.4 [1481.2, 1611.4] | +0.604 [−0.388, +1.628] |
| greedy | 1552.4 [1491.5, 1604.8] | +0.833 [−0.180, +1.846] |
| random | 1260.6 [1232.8, 1311.8] | −3.198 [−3.669, −2.695] |

48 distributions is far below the sizing above. This run demonstrates the mixed pipeline; it is not a conclusion about ASSO Zero.

### Holdout flow demonstration (throwaway key, discarded)

Files: `experiments/p10/holdout-demo.json` and `holdout-demo.meta.json`.

- **Plan.** Classic vs asso-zero-memory-s0, clone mode, 32 distributions. The plan digest is `7e46b771…2472e7269`. Its `sizing_reference` is the pilot digest.
- **Ledger.** Two entries: `plan_frozen` and `holdout_run`. The chain verifies.
- **Refusals (both triggered):**
  - re-running the same plan ("already run on holdout");
  - a new plan with the same models ("one shot per model").
- **Verification:**
  - without the key: results recomputed, not replayed;
  - with the key: **all 256 plays replayed**.
- **Certification.** Official protocol, holdout namespace and registered plan are all present. `certified: false` because the ASSO Zero package ran in trusted mode.
- **Result.** Classic − ASSO Zero = +0.328/hand, CI [−0.94, +1.61], p = 0.64: **inconclusive**. The required size for this pair is 1766 distributions; the demo used 32.
- **Elo vs mean points.** Elo ranks ASSO Zero first, 1506.0 [1432.7, 1536.5] against 1494.0 [1463.5, 1567.3], even though its mean points are negative. Elo scores block wins, is order dependent, and the two intervals overlap almost entirely. This is why the leaderboard always shows points and their CI next to the rating (see limits).

### Symmetry, permutation, blocks, reserved seeds, hash and replay

These are covered by the tests above and by the reports:

- the identical-agent zero;
- antisymmetry;
- per-distribution balance, asserted in the analysis itself;
- the analysis seed is frozen, so the permutation and bootstrap results are reproducible.

## Hashes

Code and evidence at commit `134e3bc`; branch base `22823bd`. The hashes below are of the **committed blobs** (LF line endings), i.e. `git show 134e3bc:<path> | sha256sum`. The report digests do not depend on line endings.

| file | sha256 |
|---|---|
| experiments/p10/pilot-dev-1000.json.gz | `419085921717ec1be1828c630194e07ab53fe891694c38deabb9dc34bffd026d` |
| experiments/p10/mixed-dev-48.json | `dc07863bb52d9f2f007c30e664d7c54b36304ea0354b81e89e8e718a6e58735e` |
| experiments/p10/holdout-demo.json | `b36028752460495de3472ac4f347b302da8fc388e3d8e0b527f54f2e0d114417` |
| experiments/p10/holdout-demo.meta.json | `efbad8014528a24b6ceb5e4fb6bfe42758f6e44e2d3724d86e22269c65ba9597` |
| experiments/p10/summary.json | `0eaefe3e7c59b0b6495004e5a275ae6f5a2e6741f311b495a959f5cdd7ec3a29` |

Report digests (`results_digest`): pilot `ee356536…a865e3f9`, mixed `9969271c…99bf35e0b`, holdout demo `39bd7f1d…c18ef5a5d`.

## Dependencies and secrets

- No new dependency: stdlib only on top of the existing runtime.
- No secrets. The demo holdout key lived in a temporary directory and was discarded; only its commitment is recorded.
- The real holdout key must be created by the operator with `keygen` and kept outside the repository.

## Limits

- **Thresholds still need the human gate.** The 0.25 points/hand minimum difference and the budgets are proposals frozen before evaluation, not values measured against course reality.
- **Strict isolation is Linux-only** (ADR-0007). On Windows, package entrants are never certified, and every learned-model run here used trusted in-process mode.
- **Elo** is order dependent. It is computed on block outcomes, so it can disagree in sign with mean points when the difference is small (holdout demo). Points and CIs are always reported next to it.
- **Peak RSS is not measured.** The memory budget is enforced by the worker.
- **The pilot report has no action logs** (size). Its results are recomputed from the plays, but not replayed. Full replay is shown on the mixed and holdout reports, which were produced by the same code path.
- The pilot's determinism was not re-run end to end (40 min). Determinism is covered by the reproducibility tests.
- **Ledger.** It is tamper-evident, not tamper-proof: whoever controls the file can rewrite the whole chain. A holdout run aborted mid-way leaves no record. P11 must anchor the ledger head and handle this.
- The holdout demo is a demonstration, not an official result. Its key is gone, so it cannot be replayed again.
- Wall-clock: about 0.1 s per play including verification, so 1717 distributions × 3 pairs ≈ 1.2 h on one core.

## Final suite

- Final run: `pytest -o addopts="" -q --tb=line` → **1033 passed, 5 skipped** in 418.21 s. The skips are the Linux-only isolation tests, including the new strict bench entrant test.
- Ruff check/format and mypy are green: 131 source files, 136 formatted.
- **One earlier full run had 2 failures** in pre-existing tests that do not import `asso.bench`:
  - `test_lab_compare.py::test_diagnostic_mode_is_explicit_and_never_certified`
  - `test_lab_selfplay.py::test_export_memory_package_is_valid_and_matches_in_process_policy`

  Both passed when re-run alone, inside their whole files (38/38), and in the final full run. They look timing-sensitive (worker budget under load). No traceback was captured, so the root cause is **not** confirmed. This is recorded here as a possible flake for the reviewer.
