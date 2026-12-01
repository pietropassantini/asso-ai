# Report P10 — Bench ufficiale

Status: **DONE** — merged into `main` as `1b4e0ed`; CI on the merge reported green by the operator.

- Independent recheck **PASS** on `63ad838` (review record `40962b1`). CI run `46731883180` passed: Quality 3.12/3.14, with 1057 passed and 5 skipped on 3.12; Gitleaks CLI checksum OK, 129 commits scanned, no leaks; dependency inventory.
- Human sign-off 2026-12-01: "Review PASS e ADR0012 approvata". ADR-0012 is **Accepted**.
- Protocol freeze tag: `asso-bench-protocol-0.1.0` on `63ad838`.
- Follow-up to the reviewer's non-blocking note, on branch `p10-forfeit-count`: `forfeits_not_replayed` is now counted from the recorded plays, so it is correct even when replay is skipped (no key or no logs); before, it showed 0 in that case. Certification is unaffected: it was already denied. Regressions: the reviewer's case (registered run, ledger without key) and a development report without logs. Both fail without the fix and pass with it.

History before approval:

- The first submission (`4793f1c`) was reviewed **FAIL**: blocking findings B1–B3 and the Gitleaks CI gate (`docs/review/P10-bench.md`, commit `e9a207d`). R1 addressed them.
- The recheck of R1 (`37df9c9`, review commit `72a7d7f`) was **FAIL**. R1 and R3 are closed. Still open: a residual of R2 (a run with forfeits could be certified without replay) and the CI secret scan, which stopped on a missing action license.
- R2 addresses both; see "R2 — response to the recheck".
- PASS is **not** declared here. It needs a recheck and human sign-off of ADR-0012 (Proposed).

## R2 — response to the recheck

| Finding | Fix | Regression tests |
|---|---|---|
| **R2 residual.** A registered all-forfeit run with certified entrants was verified as `certified=true` with `plays_replayed=0/8`. | **Full replay coverage.** `verify_report` counts forfeited plays separately (`forfeits_not_replayed`). The replay outcome is `partially replayed` when any play is forfeited. It reports `replay_coverage` (`full` or `replayed/plays`). **`certified` now requires `plays_replayed == plays`.**<br><br>Forfeit scores stay in the statistics unchanged. A report with any forfeit is never certified by this contract: forfeits go to the audit and contestation procedure. Certifying forfeits independently would need a specified evidence format and a contract amendment (ADR-0012 "Forfeits and certification"). Report format and evidence digests are unchanged; only the verification outcome changed. | `test_forfeited_plays_block_certification` on a registered plan with certified baseline identities and injected decision timeouts: **all-forfeit** (8/8) and **partial** (2/8, rotation 1). Both keep the forfeit scores, are verified against the ledger, give `partially replayed` and `certified=false`. `test_full_replay_coverage_is_certified` covers the same setup with no failure: 8/8 replayed, `full`, `certified=true`. |
| **CI secret scan stopped** (gitleaks-action reported a missing license, run `46727518181`) | The Secret scan job now runs the **open-source gitleaks CLI 8.30.1**. It downloads the official release archive and checks it against a pinned SHA-256 (`551f6fc8…2470eb`, taken from the release's checksums file). It scans the **full git history** with `--redact --exit-code 1`. `.gitleaksignore` still holds only the two exact R0 fingerprints. | CI run on the R2 commit (pending, after push). This could not be run locally: Windows host, no gitleaks binary. |
| Whitespace: trailing blank line in BACKLOG.md | Removed; `git diff --check` is clean. | — |

| Field | Value |
|---|---|
| Step | P10 — Bench ufficiale (PRD §4, CP10; protocol PRD §5) |
| Branch | `p10-bench` (from `main` @ `22823bd`); R0 `134e3bc`/`4793f1c`, review `e9a207d`, R1 `069109c`, recheck `72a7d7f`, R2 see BACKLOG |
| Dependencies | P04 APPROVED, P05 APPROVED, P09 DONE (`559c8ee`, ADR-0011 Accepted) |
| Contracts | `asso-bench-protocol-0.1.0` (digest `4d5e477b449d93f2a453ba9d3aed1b06bc48013a2104fec51003b8ebe4019157`, **unchanged in R1**), `asso-bench-schedule-0.1.0`, `asso-bench-report-0.2.0` (R1), `asso-bench-plan-0.1.0`, `asso-bench-ledger-0.1.0` (R1 events) |
| Environment | Windows 11 (AMD64), CPython 3.14.0, NumPy 2.5.5 |

## R1 — response to the review

| Finding | Fix | Regression tests |
|---|---|---|
| **B1** Overlapping preregistered plans could both run | **Claim before play.** `run_holdout` calls `HoldoutLedger.claim(plan)` before the first play. The claim writes a `holdout_claimed` event and permanently consumes the plan and its entrant hashes. Overlap with any plan already claimed under the same holdout commitment is **re-checked at claim time** (freeze still checks too).<br><br>**Serialization.** Every ledger mutation holds an exclusive lock file (`O_CREAT \| O_EXCL`) and reloads the ledger from disk first, so separate `HoldoutLedger` instances on one file are serialized. A stale lock is refused. An aborted run stays consumed. | `test_overlapping_preregistered_plans_cannot_both_run` covers one instance and two instances. Three plans are frozen before any run; the later ones are refused, and a spy agent proves **zero plays**. Also `test_claim_happens_before_play_and_survives_an_aborted_run` and `test_a_held_lock_serializes_callers`. |
| **B2** Certification without evidence; contradictory claims accepted | **Registration record.** It replaces the free `plan_digest`: the record returned by the ledger claim (ledger version, full plan, plan digest, claim hash). `build_report` refuses one that does not describe exactly the run, or whose digest is not its plan's.<br><br>**Certification is a claim.** The certification block is derived from digested content. Entrant `certified` flags and the registration are now inside `results_digest`. `verify_report` recomputes the claim and refuses a contradictory block.<br><br>**Distinct outcomes.** `verify_report(..., ledger=)` reports `numerical`, `replay`, `registration` (verified against the ledger / not verified / none) and `certified`. `certified` is true only with a ledger-verified registration **and** a full replay. Report format bumped to **0.2.0**; all evidence regenerated. | `test_build_report_refuses_arbitrary_registrations` (the reviewer's arbitrary-string case and others), `test_registration_must_describe_the_run`, `test_unledgered_self_consistent_registration_is_not_certified`, `test_contradictory_certification_claims_are_refused` (the reviewer's flipped-flag case on a trusted-mode run, plus flipped entrant flags and a fully re-digested forgery), and the `verify --ledger` flow in `test_bench_cli`. |
| **B3** Key file inherited the umask; check-then-write | `write_key` creates the file atomically with `O_CREAT \| O_EXCL` and mode `0600`, then `fchmod 0600`. It never overwrites and has no race. On POSIX, `read_key` refuses a key file readable by group or others. | `test_key_file_is_owner_only_whatever_the_umask` (umask 022/002/000, POSIX), `test_group_or_world_readable_keys_are_refused` (POSIX), `test_key_creation_is_exclusive_even_for_empty_files`. The POSIX tests are skipped on this Windows host and run in Linux CI. |
| CI Gitleaks (2 `generic-api-key` on public commitments) | The public field and function are renamed `key_commitment` → **`holdout_commitment`**, so no "key"-named high-entropy value remains in new output. `.gitleaksignore` holds the **two exact fingerprints** of commit `134e3bc` (the files at that commit stay in history). The general secret scan is unchanged. | CI re-run after push (pending). |
| Obs. sizing reference | `BenchPlan` requires lowercase SHA-256 hex. CLI `plan` takes `--pilot REPORT`: it verifies the report (official protocol, development namespace) and uses its digest. Whether the size is adequate stays a human-gate decision (ADR-0012). | `test_plan_validation` (non-hex, uppercase), CLI pilot flow and missing-pilot refusal. |
| Obs. dating the freeze | ADR-0012 "Freeze procedure": at the human sign-off, the operator tags the signed-off commit `asso-bench-protocol-0.1.0`. Only holdout plans frozen after that tag count as official. | Process (human gate). |

## Scope delivered

- **Frozen protocol and budget** (`asso.bench.protocol`). Every PRD §5 choice is a field: unit, block, design, CI, permutation, Holm, pilot size, power, minimum difference, Elo, forfeit margin, budgets (1 core / 512 MiB / 100 ms / 20 MiB) and the training-budget rule. The protocol is pinned by digest. A plan refuses any other protocol.
- **Reserved seeds.**
  - Development seeds are public, `1e9 + i`.
  - Holdout seeds are an HMAC of a private key with bit 63 set; only `holdout_commitment` is published.
  - The key file is created owner-only and exclusively.
- **Paired deals with seat, dealer and team rotation.** Each distribution gets 8 plays: 4 rotations of hands and dealer, times a team swap. Clone runs are a round robin. Mixed runs cycle through every 4-subset × 3 team splits, exactly balanced.
- **Runner.**
  - Entrants are frozen by hash.
  - Packages run in the isolated worker under the protocol budgets. Only `strict` mode is certified.
  - A broken move is a technical forfeit (±4) with an audit entry. There is no fallback move.
  - Latency is recorded as p50/p95/max.
- **Statistics on distribution blocks:**
  - bootstrap 95% CI;
  - sign-flip permutation test, exact up to 16 blocks;
  - Holm correction;
  - sizing;
  - Elo with draw = 0.5, separate clone and mixed pools, with block-bootstrap intervals.
- **Report 0.2.0.**
  - The results digest includes the registration and the entrant certification flags.
  - The certification block is a checked claim.
  - `verify_report` returns distinct outcomes: numerical recomputation, replay, ledger registration, certified.
- **No tuning on holdout.**
  - Frozen plans; a claim before play, under an exclusive ledger lock.
  - One run per plan, and one claim per model hash per holdout key.
  - The ledger is hash-chained and tamper-evident.
- **CLI:** `python -m asso.bench protocol|keygen|run|plan --pilot|holdout|verify --key --ledger`.

Out of scope (P11): arena registry, upload, scheduler, database, anchoring the ledger head, show tournaments.

## Commands and outcomes (R1)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 136 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 131 source files |
| `.venv/Scripts/python -m pytest -o addopts="" -q` | R2: **1053 passed, 9 skipped** (568 s). R1: 1050 passed, 9 skipped (588 s, run in parallel with the pilot). The skips are the Linux-only isolation tests and the 4 POSIX key-permission tests (Windows host). |
| `reference_run.py pilot` | exit 0; 24 000 plays; 2135.3 s |
| `reference_run.py mixed` | exit 0; 384 plays |
| `reference_run.py holdout-demo` | exit 0; 256 plays; 3 refusals triggered |
| `reference_run.py summary` | exit 0; all three reports verified |

## Tests (positive / negative / regression)

- `tests/test_bench_protocol.py`
  - Pinned protocol digest and PRD §5 values.
  - Altered protocols are not official. Invalid fields are rejected.
  - Seed namespaces, with pinned holdout seeds.
  - Key files: exclusive, owner-only under any umask, permissive files refused (R1).
  - Rotations, clone balance, mixed tables.
- `tests/test_bench_stats.py`
  - Exact and Monte Carlo permutation test.
  - Holm, bootstrap, sizing.
  - Elo with draws and symmetry; reproducible intervals.
- `tests/test_bench_run.py`
  - **Symmetry:** identical agents give 0 on every block. **Antisymmetry:** swapping the entrants negates every result.
  - Balance, reproducible digests, full replay.
  - Tamper cases, consistent forgeries and malformed reports are refused.
  - Holdout key handling. Forfeits.
  - Field validation. Mixed run. Package entrants (trusted, strict fail-closed off Linux).
- `tests/test_bench_ledger.py` (R1)
  - Full flow certified **only** when verified with ledger and key; distinct outcomes.
  - Overlapping preregistered plans (one and two instances), claim before play, aborted run consumed, lock serialization.
  - Arbitrary, mismatched or unledgered registrations; contradictory certification claims.
  - Refusals: re-run, one shot per model, unregistered plan, wrong key, entrant mismatch, non-official protocol.
  - Plan validation (hex). Tampered, truncated and non-JSON ledgers.
- `tests/test_bench_cli.py`
  - pilot → keygen → `plan --pilot` → holdout → verify (no key / key / key + ledger / wrong ledger); no re-run.
  - Exit codes 1 and 2. Layering.

## CP10 evidence (regenerated with R1, report 0.2.0)

### Pilot (development, PRD §5): 1000 distributions × 8 plays × 3 pairs

File: `experiments/p10/pilot-dev-1000.json.gz`. `results_digest` `2602565ae0ea9636b71a13d0aa476e9bd2a423cfd95c153734a4071484035734`. Logs are not included because of size.

`verify_report` outcomes:

- schedule: preregistered;
- numerical: **recomputed**;
- registration: none (development run);
- 0 forfeits.

**Regression:** every statistic is identical to the R0 pilot. Only the digest changes, because the report format changed.

| pair (first vs second) | hands | W/D/L (first) | mean diff/hand | 95% CI (blocks) | block sd | p (perm.) | p Holm | n required @0.25 |
|---|---|---|---|---|---|---|---|---|
| classic vs greedy | 8000 | 4136/472/3392 | +0.500 | [+0.303, +0.697] | 3.201 | 0.0001 | 0.0003 | 1717 |
| classic vs random | 8000 | 7807/103/90 | +6.401 | [+6.333, +6.473] | 1.145 | 0.0001 | 0.0003 | 220 |
| greedy vs random | 8000 | 7561/190/249 | +5.021 | [+4.947, +5.092] | 1.153 | 0.0001 | 0.0003 | 223 |

Clone Elo pool: classic 1861.9 [1797.2, 1892.5], greedy 1788.9 [1759.1, 1853.9], random 849.2 [847.7, 849.6].

- p = 0.0001 is the floor of the 9999-resample Monte Carlo estimator.
- **Sizing:** the hardest pair needs about **1717** distributions to detect 0.25 points/hand at power 0.8 with α/3.
- These are differences between frozen baselines on public seeds. They say nothing about learned models.

### Mixed development run: 4 entrants, 48 distributions, with logs

File: `experiments/p10/mixed-dev-48.json`. `results_digest` `007019ca75849fc0ff16abffa4f17e48fa5a4cd0384351e93affd3842aa3823f`.

- **All 384 plays replayed.**
- Statistics are identical to R0.
- ASSO Zero ran in trusted in-process mode, so it is not certified.

| entrant | mixed Elo [95%] | mean team diff/hand [95%] |
|---|---|---|
| classic | 1634.6 [1581.4, 1694.0] | +1.760 [+0.789, +2.615] |
| asso-zero-memory-s0 | 1552.4 [1481.2, 1611.4] | +0.604 [−0.388, +1.628] |
| greedy | 1552.4 [1491.5, 1604.8] | +0.833 [−0.180, +1.846] |
| random | 1260.6 [1232.8, 1311.8] | −3.198 [−3.669, −2.695] |

48 distributions is far below the sizing above. This run demonstrates the pipeline; it is not a conclusion about ASSO Zero.

### Holdout flow demonstration (new throwaway key, discarded)

Files: `experiments/p10/holdout-demo.json` and `holdout-demo.meta.json`. `results_digest` `609f29f00722b70d471bfa5fcd9c9b5edc9721b2d33cd35e8b40503fdf5823a0`.

- **Plans.**
  - Plan A: classic vs asso-zero-memory-s0, clone mode, 32 distributions. Digest `243060ac…955211`. Its `sizing_reference` is the R1 pilot digest.
  - Plan B: classic vs greedy, which **overlaps** plan A on classic.
  - Both were frozen **before** any run.
- **Ledger.** `plan_frozen`, `plan_frozen`, `holdout_claimed`, `holdout_run`. The chain verifies.
- **Refusals (all triggered):**
  - re-running plan A ("already run on holdout");
  - **running the overlapping plan B** from a fresh ledger instance ("one shot per model", the B1 case);
  - a new plan with A's models.
- **Verification:**
  - without key or ledger: numerical recomputed, not replayed, registration not verified, `certified: false`;
  - with key only: 256 plays replayed, `certified: false`;
  - with key and ledger: **registration verified against the holdout ledger**, 256 plays replayed.
- **Certification.** `certification_claim` is false, and therefore so is `certified`, because the ASSO Zero package ran in trusted mode.
- **Result on these 32 holdout distributions.** Classic − ASSO Zero = +1.672/hand, CI [+0.688, +2.734], p = 0.004. The verdict is "difference detected". This is a demonstration on a discarded key, with 32 distributions against about 1203 required, and an uncertified entrant. It is **not** an official result.
  - The R0 demo, on a different throwaway key, gave +0.33 (inconclusive). That spread is why the protocol sizes runs from the pilot.

### Symmetry, permutation, blocks, reserved seeds, hash and replay

These are covered by the tests (identical-agent zero, antisymmetry, balance asserted in the analysis) and by the reports. The analysis seed is frozen.

## Hashes

R1 code and evidence are at commit `069109c`. The hashes are of the committed blobs (LF), computed as `git show 069109c:<path> | sha256sum`.

| file | sha256 |
|---|---|
| experiments/p10/pilot-dev-1000.json.gz | `26b90d66b1afbe842a6824e56a9d892ab0d56b7c43280408a5290c40bbaa8cdd` |
| experiments/p10/mixed-dev-48.json | `5ce079e436da4a603d8c3d1f60f7028316e968c78adc2d2398cf6ff00eb33f45` |
| experiments/p10/holdout-demo.json | `a84d4824a7debbd8e8895dff46b94b3acc308aa61f2e12db8abd7c6b6e8da5f8` |
| experiments/p10/holdout-demo.meta.json | `21e36a04538819c7b60c534474dcdf99072d0b913379e15e0f9e52ab85a578ed` |
| experiments/p10/summary.json | `eb5840a71766625184c0f0fe926f5b4101750cad6acd813ffbce7d15a5099aa7` |

Report digests (`results_digest`): pilot `2602565a…84035734`, mixed `007019ca…aa3823f`, holdout demo `609f29f0…fdf5823a0`.

## Dependencies and secrets

- No new dependency.
- No secrets: each demo key lived in a temporary directory and was discarded; only its commitment is recorded.
- `.gitleaksignore` holds only the two fingerprints of the R0 false positives.
- The real holdout key is created by the operator with `keygen`, owner-only, and kept outside the repository.

## Limits

- **Thresholds still need the human gate.** The 0.25 points/hand minimum difference, the budgets and the freeze tag procedure are proposals for the gate.
- **Strict isolation is Linux-only** (ADR-0007). Learned-model runs here used trusted mode, which is never certified.
- **Entrant execution facts** (whether isolation was certified) are recorded by the runner and covered by the digest, but cannot be re-checked after the fact.
- **Elo** is order dependent. It can disagree in sign with mean points on small samples (R0 demo). Points and CIs are always shown next to it.
- **Peak RSS is not measured.** The memory budget is enforced by the worker.
- **The pilot report has no action logs**, so it is recomputed but not replayed. Its determinism is shown by the identical R0/R1 statistics and by the reproducibility tests.
- **Ledger.**
  - Tamper-evident, not tamper-proof. P11 must anchor the head.
  - The lock serializes processes on one local filesystem only.
  - A crash leaves a stale lock that needs manual removal.
  - An aborted run consumes the plan.
- **POSIX key-permission tests** are skipped on this Windows host; they run in Linux CI.
- **Possible flake.** In R0, one full run had 2 failures in pre-existing lab tests that do not import `asso.bench`. They did not recur in the later full runs (R0 final and R1), and the root cause is not confirmed.
- The holdout demo is not an official result, and its key is gone.
