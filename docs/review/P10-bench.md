# Independent review of P10 — official benchmark

**FAIL.** Reviewed branch `p10-bench` at `4793f1c1f4fab4c9ea9e79f5246ffc195a32c0b4`, based on `22823bd`, on 2026-12-01. CP10 requires a private holdout and one run per model hash under the same key. ADR-0012 also requires a registered plan for certification.

1. **Blocking — overlapping preregistered plans can both run.** In `ledger.py:202`, authorization checks the plan digest but only freeze checks previously evaluated model hashes. Using one fresh temporary key and ledger, I froze Greedy/Random and Greedy/Classic before playing either. Both calls to the public `run_holdout` completed sequentially with `certified=True`. Greedy played the same reserved distribution twice. Recheck overlapping hashes at execution and serialize authorization/consumption for callers sharing a ledger. Test both preregistered plans and two ledger instances. A later call must refuse before playing.
2. **Blocking — certification lacks evidence of registration and verification accepts contradictory claims.** In `report.py:409`, any non-null plan digest sets the registration flag. I ran two built-in baselines with a temporary key, with no ledger, then passed an arbitrary string to `build_report`. It returned certified and registered. Verification with the key replayed all eight plays and returned success. Independently, changing only `certification.certified` from false to true in a copy of the committed trusted-mode demo still returned success with its original digest. Tie certification to a matching registered plan and ledger run. Validate internal consistency and report numerical verification, replay and externally verified registration as distinct outcomes. Test both cases.
3. **Blocking for a shared Linux host — key generation inherits permissive filesystem defaults.** In `seeds.py:48`, the existence check and write are separate, and the secret file inherits the process umask. The independent Linux probe created a key with mode 0644. In a traversable shared directory other local users could read it and reconstruct the reserved deals. Create the key exclusively with owner-only permissions at creation, retain overwrite refusal and cover POSIX mode under a normal umask. The probe used a temporary directory and discarded its key.

**Additional observations.** The plan accepts any 64-character sizing reference without checking hex or pilot provenance. The reviewer probe used the test fixture's placeholder pilot digest and a one-distribution plan. Make the status of sizing evidence explicit for official use. The first commit containing the frozen protocol also contains the pilot outputs. Its digest identifies the protocol used, while this branch history alone cannot independently date the freeze before the pilot. Record a separately identifiable freeze before the first real official evaluation.

**Validation.** Reviewed the PRD CP10 and §5, proposed ADR-0012, step/report, ledger, CLI, report generation/verification, rotation, statistics, seed handling and their tests. Full local suite and artifact checks are recorded below. Ruff lint/format (136 files), mypy (131 source files) and git diff whitespace checks passed. Probes used throwaway keys exclusively. The committed pilot was checked from its recorded plays rather than regenerating 24,000 plays. Human sign-off of the statistical thresholds remains pending. Recheck the three blocking cases on the corrected branch before merging.

The CLI verifier recomputed the 24,000-play development pilot (logs omitted), replayed all 384 mixed plays, and recomputed the 256-play holdout demo (original key discarded). The three numerical digests match the submitted report. In the independent temporary-key case all eight plays replayed successfully, including for the report erroneously marked registered.

**CI gate.** [Run 46713077327](https://github.com/pietropassantini/asso-ai/actions/runs/46713077327) failed at Gitleaks. Quality on Python 3.12 and 3.14 and dependency inventory passed. Both generic-api-key findings point to the public `key_commitment` field, in `experiments/p10/holdout-demo.meta.json:27` and `experiments/p10/holdout-demo.json:79`. Inspection of the generator and the reported lines is consistent with false positives. Resolve the two specific findings and repeat CI while retaining the general secret scan. This gate is separate from the POSIX secret-file permissions finding.

Full local suite on Linux CPython 3.12.14 completed with 1033 passed and 5 skipped. Dependency consistency passed and the five committed evidence file hashes matched the implementation report.


## Independent recheck of 37df9c9 — FAIL

Reviewed fix 069109c and evidence commit 37df9c9 on 2026-12-01.

- **R1 closed.** The ledger reloads under an exclusive lock and durably consumes model hashes before play. Independent Linux processes simultaneously claimed overlapping preregistered plans under the same key. Exactly one succeeded. The submitted aborted-run and second-instance regressions passed.
- **R3 closed on POSIX.** With umask 000, a throwaway key was created as 0600. A second create was refused and preserved the original bytes. Reading a file changed to 0644 was refused.
- **R2 partially closed.** The original arbitrary-registration and contradictory-flag cases are covered and pass. External ledger confirmation, the key and replay are now distinct verification outcomes.
- **Blocking residual in R2.** ADR-0012 requires every play to have been replayed for final certification. In a one-distribution, registered clone run with two certified baseline entrants, the reviewer injected a decision timeout for every play. All eight were recorded as technical forfeits. Verification using the actual key and ledger returned `certified=true`, `replay="replayed"`, `plays_replayed=0`, `plays=8`. In `src/asso/bench/report.py:625` the loop skips forfeits, then sets the replay status unconditionally. The final gate checks that status rather than the replay count. Preserve the numerical forfeit scores and require full replay coverage for this certification contract. Add all-forfeit and partial-forfeit checks alongside a successful full replay. If forfeits are to be independently certifiable, specify the evidence and amend the contract explicitly.
- **CI gate still open, different cause.** The two previous public commitment fingerprints are narrowly scoped in the ignore file. On [run 46727518181](https://github.com/pietropassantini/asso-ai/actions/runs/46727518181), the Secret scan job stopped before scanning because the action reported a missing Gitleaks license. Configure a working scanner and require a successful scan on the corrected commit.

Local targeted tests on Linux Python 3.12 returned 116 passed, one platform skip and one strict-worker test deselected across two runs. Full local execution was interrupted when the environment cancelled its network approval. The full Python 3.12 CI suite on the reviewed commit passed (1,054 passed, 5 skipped). Ruff lint, format and mypy passed locally. Whitespace check reported one trailing blank line in BACKLOG.md. The verifier recomputed the public pilot from 24,000 recorded plays, replayed 384/384 mixed plays and recomputed the 256-play demo without its discarded key. All holdout probes used temporary keys. ADR-0012 remains Proposed.


## Independent recheck of 63ad838 — PASS

R1 and R3 were closed in the previous round. The remaining R2 certification issue and the secret scan gate are now closed. In three fresh registered one-distribution holdouts with temporary keys, the reviewer injected decision timeouts at the agent boundary. External ledger verification and replay produced:

| Forfeits | Plays replayed | Final certification |
|---:|---:|---|
| 0 | 8/8 | true |
| 1 | 7/8 | false |
| 8 | 0/8 | false |

The final gate now requires positive, complete replay coverage. Forfeit scores still participate in the numerical results. Local bench suite: 120 passed, 1 skipped. Ruff check and format, mypy and diff whitespace checks passed. The verifier recomputed the 24,000-play pilot, replayed all 384 mixed plays and recomputed the 256-play holdout demo without its discarded key.

[CI on the reviewed commit](https://github.com/pietropassantini/asso-ai/actions/runs/46731883180) passed on Python 3.12 and 3.14 and passed dependency inventory. Python 3.12 ran 1,057 passing tests with five skips. The Gitleaks CLI archive checksum matched and the scanner reported 129 commits scanned and no leaks found.

Non-blocking reporting note: with a ledger but no key, verification of the eight-forfeit case correctly denied certification and reported zero replay coverage, but returned zero for `forfeits_not_replayed`. The counter is incremented only when replay is attempted. Count forfeits from the recorded plays or mark the counter unavailable when replay is skipped.

Independent technical PASS for CP10. ADR-0012 awaits human sign-off before merge.
