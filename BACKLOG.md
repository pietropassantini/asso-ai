# Backlog — ASSO AI Championship

Source of truth: `docs/PRD.md` §4. Statuses: `TODO → IN_PROGRESS →
WAITING_INDEPENDENT_REVIEW → APPROVED → DONE`; `BLOCKED` on impediment.
Each step ships `reports/<step>.md`; only APPROVED steps are merged.

| Step | Title | Checkpoint | Depends on | Status |
|------|-------|-----------|------------|--------|
| P00 | Bootstrap e sanificazione | CP00 | — | APPROVED |
| P01 | Regolamento e specifiche | CP01 | 00 | APPROVED |
| P02 | Engine | CP02 | 01 | APPROVED |
| P03 | Protocol e SDK | CP03 | 02 | APPROVED |
| P04 | Baseline | CP04 | 03 | APPROVED |
| P05 | Runtime e formato | CP05 | 03 | APPROVED |
| P06 | CLI e server | CP06 | 04, 05 | DONE |
| P07 | Dataset e training supervisato | CP07 | 04, 05 | DONE |
| P08 | Reinforcement learning | CP08 | 07 | DONE |
| P09 | Self-play e cooperazione | CP09 | 08 | DONE |
| P10 | Bench ufficiale | CP10 | 04, 05, 09 | DONE |
| P11 | Arena backend | CP11 | 10 | DONE |
| P12 | Arena UI | CP12 | 11 | DONE |
| P13 | Infrastruttura e laboratori | CP13 | 07, 11 | DONE |
| P14 | Academy: giornate 1–5 | CP14 | 07, 13 | DONE |
| P15 | Academy: giornate 6–10 | CP15 | 09, 10, 13, 14 | TODO |
| P16 | Validazione integrata | CP16 | 12, 15 | TODO |
| P17 | Pilot didattico | CP17 | 16 | TODO |
| P18 | Release Course Ready | CP18 | 17 | TODO |

Note P01 (2026-11-29): la review indipendente ha giudicato FAIL la prima
sottomissione (rilievi B1–B6); la rilavorazione ha corretto tutti i rilievi e
il re-check ha registrato **PASS** (rilievi non bloccanti R1–R5 corretti prima
del merge). **Gate esperto attraversato il 2026-11-29 (ADR-0003):** fixture
APPROVATE e `rules_version` congelata a `scopone-0.1.0`. Entrambi i gate
attraversati → **APPROVED**; merge su `main`.

Note P02 (2026-11-29): engine implemented on branch `p02-engine` (commit
`d018486`) against the frozen `scopone-0.1.0` rules and the 9 approved
fixtures. CP02 evidence in `reports/P02-engine.md`: 10.000 random deals /
400.000 moves with full invariant validation after every move, exactly 40
moves per hand, every action log replayed to an identical state/digest, 9/9
fixtures exact. Independent review PASS (no blocking findings, notes N1-N8);
rework `dba8ee9` addressed N1-N7 and re-pinned the digests (suite 217 passed,
CI #46287322750 green). **Human sign-off 2026-11-29 ("Ok P02 Approvato"):**
ADR-0004 accepted, P02 **APPROVED**; merge `p02-engine` → `main`.

Note P03 (2026-11-29): protocol `asso-protocol-0.1.0`, encoder
`asso-canonical@0.1.0` and SDK implemented on branch `p03-protocol-sdk`
(code commit `f536d5b`). CP03 evidence in `reports/P03-protocol-sdk.md`:
4.800 hidden-hand redistributions with identical observation and encoder
input, stable canonical action ids, contract/negative/regression tests;
suite 315 passed. ADR-0005 (contracts) **Proposed**: requires independent
review PASS and human sign-off. Status **WAITING_INDEPENDENT_REVIEW**; no
self-approval, no merge.
Independent review 2026-11-29: **FAIL** (B1 agent reuse on non-adjacent
hands, B2 stateful agents rejected by conformance, B3 impossible history
accepted). Rework `9818de7` corrects B1-B3 and N2; suite 340 passed. Status
stays **WAITING_INDEPENDENT_REVIEW** pending re-check.
Re-check 2026-11-29: **FAIL** (B1/B2 resolved; B3 open on suffix histories).
Second rework `f3e31b3` enforces all locally decidable suffix constraints;
suite 347 passed. Status stays **WAITING_INDEPENDENT_REVIEW**.
Second re-check 2026-11-29: **FAIL** (B3 open on suffix capture ownership:
no link between suffix captures and the advertised piles, residuals
unchecked). Third rework enforces capture-ownership and §6 residual checks
in `_check_history_suffix`; suite 351 passed. Status stays
**WAITING_INDEPENDENT_REVIEW**.
Third re-check 2026-11-29: **PASS** on `117d218` (code `fac1557`) —
B1/B2/B3/N1/N2 all resolved; suite, lint, format, mypy and exact-HEAD CI
green. **Human sign-off 2026-11-29 ("review pass e ADR-005 approvato")**:
ADR-0005 accepted, P03 **APPROVED**; merge `p03-protocol-sdk` → `main`.

Note P04 (2026-11-29): baselines implemented on branch `p04-baseline` (code
commit `f3e6cc5`; rework `3407334` after review FAIL): `asso-baselines-0.1.0` (Random seed-controlled per
seat/hand, Greedy material ranking, Classic weighted one-ply heuristic with
the frozen `CLASSIC_WEIGHTS` table) and the development paired comparison
`asso-paired-dev-0.1.0` (`compare_paired`: same deal played with team swap,
descriptive stats, pinned digests — NOT the P10 protocol). CP04 evidence in
`reports/P04-baseline.md`: conformance (all moves legal) on every baseline,
reproducibility pinned by digests, paired comparison on dev seeds 0..63,
no strength claim anywhere. Suite 389 passed, lint/format/mypy green; CI
run #39 (`46301795289`) on `b0b0718`, run `46302569571` on `2677c18`
and runs `46303069535` (`6193ee6`) / `46303272594` (`8604d7b`)
all success (Quality 3.12/3.14, secret scan, dependency
inventory). One intermediate docs-only run (`46302269596`) failed its
secret-scan job in 8 s; local gitleaks 8.28.0 over the exact range and
the whole 45-commit history found no leaks, and the re-run passed —
recorded as transient, not a finding. ADR-0006 (Proposed) freezes the
baseline contracts, so this step needs independent review PASS **and human
sign-off** before merge. Status **WAITING_INDEPENDENT_REVIEW**; the
implementer does not self-approve.
Independent review 2026-11-29: **FAIL** — blocking B1 (unmixed 64-bit LCG
low bits: `% 2` alternated on every draw for every seed, only 12/24
four-card permutations reachable, 16/4096 dealt first slots for one card)
plus notes N1 (mutable `CLASSIC_WEIGHTS`) and N2 (stale CI wording).
Rework `3407334`: versioned SplitMix64 stream (`asso-splitmix64-1.0.0`)
with unbiased multiply-shift (Lemire) bounded sampling; `BASELINES_VERSION`
→ `asso-baselines-0.2.0`, `COMPARISON_VERSION` → `asso-paired-dev-0.2.0`;
all digests regenerated; read-only weights + `safe_classic_weights()`; CI
wording refreshed; 8 new regression tests (24/24 permutations, no forced
alternation over 1000 seeds / 200 agent seeds, first-slot distribution +
pinned counts digest, RNG reference vectors). Suite `397 passed`, lint,
format and mypy green; CI run `46305345068` on the rework evidence HEAD
`f886872` success (Quality 3.12/3.14, secret scan, dependency inventory).
Status stayed **WAITING_INDEPENDENT_REVIEW** pending the re-check;
ADR-0006 was **Proposed** until the human gate.
Re-check 2026-11-29: **PASS** on the rework (`3407334` + evidence `f886872`)
— B1 resolved (SplitMix64 `asso-splitmix64-1.0.0` with Lemire multiply-shift
sampling: no forced alternation, 24/24 four-card permutations, first-slot
82..127 vs 102.4 expected), N1/N2 resolved. Two gate notes applied in
`97f0ef4`: **N3** ADR-0006 seed prefix corrected to the versioned
`<BASELINES_VERSION>` form; **N4** explicit `randrange` domain
(`1 <= stop <= 2**64`, larger bounds raise `ValueError`) documented, guarded
and tested, plus the docstring clarification that `floor(2**64 / n)` is an
accepted-input count per result (streams and digests unchanged; suite
`398 passed`, lint, format, mypy green).
**Human sign-off 2026-11-29 ("Ok review pass e approvo ADR 0006"):**
ADR-0006 **Accepted**, P04 **APPROVED**; merge `p04-baseline` → `main`.
Merge 2026-11-29: `p04-baseline` → `main` merge commit `45154c7`; CI run
`46307992978` on the merge commit success (Quality 3.12/3.14, secret scan,
dependency inventory). P04 **APPROVED**; ADR-0006 **Accepted**.

Note P05 (2026-11-30): runtime implemented on branch `p05-runtime` (code
commit `a555aff`): `.asso` format `asso-format-0.1.0` (hardened ZIP reader/
writer, strict manifest, checksums, optional declarative `encoder.json`),
ONNX graph conformance, NumPy reference backend and ONNX Runtime CPU backend,
batch scoring with finiteness/shape checks, argmax with first-canonical
tie-break, `ModelAgent`, pickle-free isolated worker with time budget, and
`asso inspect`/`asso validate`. CP05 evidence in `reports/P05-runtime.md`:
NumPy/ONNX parity within 1e-5 abs + 1e-4 rel (48 models × 200 observations,
max |np−ort| 2.86e-06), NaN, shape, hostile-archive, timeout and isolation
tests. Suite 597 passed / 1 skipped (POSIX-only), lint, format, mypy green.
New exact-pinned deps in the `runtime` extra. CI run `46371434680` on
`f4602c4` success (Quality 3.12/3.14, secret scan, dependency inventory). ADR-0007 **Proposed**: needs independent review PASS and human
sign-off. Status **WAITING_INDEPENDENT_REVIEW**; no self-approval, no merge.
Independent review 2026-11-30: **FAIL** — B1 untrusted parity executed in
the caller, B2 manifest/default budgets not enforced and IPC deadline
excluding send/receive, B3 `model.onnx<NUL>junk` accepted, B4 Python-only
network denial (ORT telemetry not disabled); notes N1 (stale CI wording),
N2 (worker directory cleanup). Rework `970cfdf`: contained parity/play in
`IsolatedScorer` workers (numpy + onnx), static cost bound, effective
budgets (stricter of runtime/manifest, override only tightens), memory cap
over measured baseline (Linux rlimit, Windows Job object), watchdog over the
whole request, raw ZIP name checks, telemetry off, Linux seccomp no-egress/
no-exec, strict isolation fail-closed by default (`--diagnostic` never
certified), parent-owned cleanup. Suite 621 passed / 1 skipped (Windows),
620 / 2 (Linux WSL Ubuntu 24.04, strict). CI run `46378252347` on `552f37f`
success (Quality 3.12/3.14, secret scan, dependency inventory). Status
stays **WAITING_INDEPENDENT_REVIEW**; ADR-0007 **Proposed**; human scope
decision needed: certified isolation is Linux-only.
Re-check 2026-11-30: B1/B3/N1/N2 closed, B2 closed except one-core; one
remaining P1 — seccomp and affinity were installed per-thread (prctl /
sched_setaffinity(0)) and never covered the threads NumPy/ORT created at
import time while the facts claimed strict process-wide isolation. Rework
`81ee40a`: filter installed via `seccomp(2)` with
`SECCOMP_FILTER_FLAG_TSYNC` (whole thread group, fail closed if it cannot
synchronize), affinity pinned on every existing thread and verified from
`/proc/<pid>/task/*/status`, new strict fact `thread_group_synchronized`,
probe re-inspection after initialization, regressions for the reviewer's
waiting-thread reproduction and a parent-side /proc audit of real NumPy
and ONNX workers. Suite 622 / 3 (Windows), 623 / 2 (Linux WSL, strict,
TSYNC verified).
Final independent review 2026-11-30 (submitted HEAD `ab55189`, code
`81ee40a`): **PASS** — B1–B4 and N1/N2 resolved within the documented
containment scope; suite 623 passed / 2 platform skips, exact-HEAD CI
`46384231094` success.
**Human sign-off 2026-11-30 ("Ok review pass e ADR-0007 approvato"):**
ADR-0007 **Accepted** (Linux-only strict support, measured-baseline-plus-
model memory semantics, static-cost thresholds and the NumPy reference
time multiplier approved), P05 **APPROVED**; merge `p05-runtime` → `main`.
Merge 2026-11-30: `p05-runtime` → `main` merge commit `262c0ba`; CI run
`46387677830` on the merge commit success (Quality 3.12/3.14, secret scan,
dependency inventory). P05 **APPROVED/DONE**; ADR-0007 **Accepted**.

Note P06 (2026-11-30): CLI and REST server implemented on branch
`p06-cli-server` (code commit `68b63c3`, tests commit `1107ce0`, docs `bf13457`; CI run `46423536522` success). `asso play/match/bench/serve` live in
`asso.runtime.cli` (+ `runtime/play.py`, `runtime/benchmark.py`); `serve` is
a stdlib `ThreadingHTTPServer` with a static bearer token
(`--token`/`ASSO_API_TOKEN`), quotas (sessions, **client-only** decisions,
body bytes with bounded drain, batch observations, lazy TTL), an in-memory
session store (one fresh engine state per session, baseline opponents spawned
per hand under `AgentLifetimeGuard`, deterministic reset/destroy), numbers
only metrics, and isolated-model inference (P05 `IsolatedScorer`, strict by
default, `--diagnostic` never certified). No new dependency; the console
script stays `asso.runtime.cli:main`. CP06 evidence in
`reports/P06-cli-server.md`: real-HTTP and subprocess end-to-end tests for
CLI/REST, reset determinism, no cross-seat leakage/independent sessions,
documented 400/401/404/405/409/413/422/429/502/503 errors; suite **695
passed / 3 platform skips**, ruff check/format and mypy (86 files) green;
suite grew by 73 tests (`tests/test_runtime_server.py` 38,
`tests/test_runtime_cli_games.py` 35). ADR-0008 **Proposed**: stdlib-only
server for P06 (FastAPI belongs to the P11 Arena), static deployment token,
in-memory non-persistent sessions, baseline-only opponents, documented
defaults/quotas — needs independent review PASS **and human sign-off**.
Status **WAITING_INDEPENDENT_REVIEW**; no self-approval, no merge.
CI note: the branch was pushed; Quality (3.12/3.14) and dependency inventory
were green, but run `46422743716` failed `gitleaks` with two false positives
on fake test literals. The test commit was rewritten (`1107ce0`) with
low-entropy fixtures, local gitleaks 8.28.0 over `6d8d1bb..HEAD` reports no
leaks, and CI run `46423536522` on `bf13457` is success (Quality 3.12/3.14,
Secret scan, dependency inventory).

Independent review 2026-11-30 (review commit `31c9dab`, reviewed HEAD
`eb51250`): **FAIL** — B1 the shared worker exchange could swap scores
between concurrent requests, B2 `GET /sessions/{id}` could mix counters and
observation from different states, B3 the HTTP body was read/drained before
auth or declared-size rejection with no read deadline, B4 REST inference hid
the diagnostic/non-certified mode; notes N1 (returned 405/503 absent from
error metrics and an unsynchronized registry) and N2 (off-by-one
nearest-rank quantiles). Rework `15d7b7c` (+ tests `7a2fdaa`): worker
exchanges and lifecycle serialized by one re-entrant lock, detached session
snapshots built under the store lock for every response, ingress preflight
(auth + declared quota) before any body read with `body_timeout_s` and
`408 request_timeout`, `isolation {mode, certified}` in `/score`, `/health`,
`/v1/metrics` and text `match`/`play`, centralized error counting in a
locked metrics registry, and one shared nearest-rank quantile helper.
Regressions (+17 tests): 12 concurrent score requests each equal to their
serialized reference (same/different candidate counts) with a one-exchange
counter, paused-snapshot atomicity plus concurrent GET/decision coherence,
raw-socket bounded 401/413/400/408 with an incomplete body, strict and
diagnostic labels, exact concurrent error counts, quantile boundaries.
Suite **711 passed / 4 platform skips**, ruff check/format and mypy (88
files) green. Status stays **WAITING_INDEPENDENT_REVIEW** pending the
re-check; ADR-0008 still **Proposed**.

CI note (rework): the rework commits (`15d7b7c` code, `7a2fdaa` tests and the
docs commit) are local only — `git push` fails in the implementer
environment (`could not read Username for 'https://github.com'`; the
credential manager requires an interactive session). Local gitleaks 8.28.0
over `6d8d1bb..HEAD` (8 commits) reports no leaks and the full suite is
green; the operator must push the branch and record the rework CI run before
the independent re-check gate.

Re-check 2026-11-30 (review commit `82def19`, submitted HEAD `5b2df4a`):
**FAIL** — B1/B2/B4/N1/N2 confirmed resolved; **B3 still open** because a
socket inactivity timeout does not bound a continuously trickling body (probe:
1.247 s elapsed with a 0.150 s setting, request executed). Second rework:
`_read_body` enforces one monotonic total deadline with partial reads
(`read1`), rejects expired bodies with `408 request_timeout` before routing
(no session/decision side effect), applies the same bound to `/health`
bodies, and `Quotas`/`serve --body-timeout` reject non-finite or non-positive
values. Regressions (+8 tests): raw-socket trickle bounded to 408 with zero
sessions and a counted error, health-body bound, four configuration cases and
two CLI configuration cases. Suite **719 passed / 4 platform skips**, ruff
check/format and mypy (88 files) green. Status stays
**WAITING_INDEPENDENT_REVIEW** pending the next re-check; ADR-0008 still
**Proposed**. CI: the first rework's exact-HEAD run `46444664616` on
`5b2df4a` is green; the second rework (`aa1d625`, tests `f8a84d0`, docs
`06a609b`) is local only (`git push` needs interactive credentials), so the
operator must push and record the new run before the re-check.

Final re-check 2026-11-30 (submitted HEAD `bdccd43`, deadline fix `aa1d625`,
write-budget hardening `755021e`): **PASS** — B1–B4 and N1/N2 resolved;
720 passed / 3 Linux skips; exact-HEAD CI `46470326194` green (Secret scan
retry after a GitHub-side rate-limit infrastructure failure, no finding).
**Human sign-off 2026-11-30 ("Ok review pass aggiungi questo e approva ADR
0008"):** ADR-0008 **Accepted** with four clarifications — (1) `serve` is
for local/didactic use; network exposure requires a TLS reverse proxy that
limits connections and header reads; (2) inference requests share one worker
and are serialized, the model budget covers execution but not lock wait;
(3) `certified` means verified strict isolation, not strategic model quality
nor tournament certification; (4) `isolation` metadata is carried by
**successful** `/score` responses only (errors use the error envelope). A
regression asserts the success/error split. P06 **APPROVED**; merge to
`main` only after the branch is published with green CI.

Merge 2026-11-30: `p06-cli-server` → `main` merge commit `5aba5e5` (parent
`81632f5`); exact-merge CI run `46474094552` on `5aba5e5` success (Quality
3.12/3.14, Secret scan, dependency inventory). P06 **APPROVED/DONE**;
ADR-0008 **Accepted**.

Push status R2: the implementation commit `3b08198` is local only — `git push` fails with `could not read Username` and `git credential fill` blocks on an interactive prompt (the `manager` helper has no cached credential here); origin is at the reviewer's commit `5f9ef55`. The operator must push and record the exact-HEAD CI run before the re-check. Merge 2026-12-01: `p07-lab-supervised` → `main` merge commit `4d6a6c4`
(parent `5f9ef55`, branch head `fcdcdeb`), then the reviewer's PASS record
`2cfa977` plus the human-gate note merged into `main` as `40fecec`
(reviewer text kept verbatim, human sign-off appended). Published:
`origin/main` is at `40fecec`. Exact-HEAD CI run `46601484389` on `40fecec`:
**success** in Quality (Python 3.12), Quality (Python 3.14), Secret scan and
Dependency inventory. The intermediate run `46600897193` on `fe57677` failed
only the `Secret scan` job and the very next run over the same content passed
with no finding: recorded as a transient infrastructure failure (same pattern
as the P06 gitleaks retry), not a finding — `tests/test_secrets.py` and the
bounded local scan are clean over the 157 tracked files. The merge tree was re-verified
after the merge: suite **798 passed / 4 platform skips**, `ruff check`,
`ruff format --check` and `mypy` green. P07 **APPROVED/DONE**; ADR-0009
**Accepted**. Publication note: the implementer environment lost
non-interactive git credentials during R2 (`git push` →
`could not read Username`, `git credential fill` blocks on the prompt), so the
R2 commits, the gate record and this merge are local until the operator pushes
`main`; the merge-commit CI run must be recorded after that push (previous
runs on the branch: `46493557507`, `46494439690`, `46495174624`,
`46511214648`, `46587692086` — all success).

Final gate (2026-12-01): independent **PASS** on the R2 implementation
`3b08198` (trace binding, contract `asso-imitation-0.3.0` /
`asso-dataset-0.3.0`, evidence hygiene) and **human sign-off**
("Review PASS ADR 0009 approvato"). **ADR-0009 Accepted**: the ADR is
re-stated with the final contract values only, the revision rounds are kept
as a compact history table, and superseded `0.x` references were removed from
the lab docstrings and the step document. P07 **APPROVED**; merge to `main`
follows in this branch's final commit. Evidence: suite 798 passed / 4
platform skips, ruff/mypy green, reviewer probes (original + re-check) hold,
reference run digest `4d1a0dfa…1fee3`, contained comparisons 63/0/1 and
27/7/30 with zero caller-side model calls.

Re-check R2 (2026-12-01) after the second independent review round: **B2**,
**N1** and **N2** were confirmed resolved and the reference pipeline
reproduced, but **B1 stayed open** — the deal id was re-derived from the
claimed metadata and never checked against the recorded samples, so a hand
could keep valid `seed`/`hand_number`/`deal_id` while carrying another
smazzata's rows (the reviewer's copied-hand probe reached a split and a
training epoch with 40 duplicated decisions across it; **N3** remained partly
open on hash bases and stale notes). Corrections: `verify_hand_trace` replays
the recorded actions from the seeded deal, rebuilds and re-encodes every
observation and requires byte-identical candidate ids/rows, and it runs in
`DatasetHand.__post_init__` so generation, public construction,
`dataclasses.replace`, container load, splits and both trainers refuse a hand
whose data belongs to another deal; dataset contract bumped to
`asso-imitation-0.3.0` / container `asso-dataset-0.3.0`; artefact hashes in
the report are computed over the committed LF blobs (basis stated) and the
stale push note replaced. Six new regressions (78 lab tests, 798 in the suite
/ 4 platform skips), ruff/mypy green; reference run regenerated (dataset
digest `4d1a0dfa…1fee3`, generation 66.9 s, NumPy weights unchanged
`d41686a8…9abfaf`, torch repeat bit-identical, both packages valid with parity
within tolerance, contained comparisons 63/0/1 and 27/7/30 with zero
caller-side model calls), and the reviewer probes — original and re-check —
are reproduced asserting rejection in `experiments/p07/reviewer_probes.py`.
Status stays **WAITING_INDEPENDENT_REVIEW**; ADR-0009 revisions R1/R2 remain
Proposed.

Rework R1 (2026-11-30) after the independent review FAIL
(`docs/review/P07-lab-supervised.md`, reviewed HEAD `7fe3c3a`): **B1** the
split compared labels instead of the physical deal — the frozen RNG
normalises seeds modulo `2**64` and a renamed clone was accepted — and
**B2** the public `.asso` comparison executed in the caller without the
worker or the budgets; notes **N1** (run log had no environment fingerprint
and over-claimed reproducibility under the time budget), **N2** (`layers()`
returned aliases) and **N3** (stale evidence hashes and per-file counts).
Corrections: dataset `asso-imitation-0.2.0` / container `asso-dataset-0.2.0`
with canonical deal identity (SHA-256 of the 40-card partition + dealer), a
documented 64-bit seed domain (`MAX_SEED = 2**64`, aliases rejected),
provenance validation on construction *and* load (duplicate deal ids, seeds
outside the config, wrong hand numbers and forged ids refused), split and
`TrainResult` hygiene on deal ids; comparison `asso-lab-compare-0.1.0`
executed in `IsolatedScorer` with the effective budget, strict by default,
`--diagnostic` opt-in, worker owned/closed on every path, fails closed on
timeout and records `ExecutionFacts` (backend, isolation mode, certification,
budgets and sources, worker pid), with the in-process helper renamed
`trusted_teaching_agent_factory`; trainers `…-0.2.0` record deal ids and an
environment fingerprint (excluded from the digest); `NumPyMlp.layers()`
returns copies. 17 new regressions (72 lab tests, 792 in the suite / 4
platform skips), ruff/mypy green; reference run regenerated: dataset digest
`db406fbd…d34b5`, split 160/40 with empty deal overlap, NumPy val loss
0.787 → 0.118 and accuracy 0.751 → 0.964 (weights unchanged
`d41686a8…9abfaf`), torch repeat run bit-identical, both exported packages
valid with parity within tolerance, and the two development comparisons now
report zero decisions in the caller PID. Status stays
Rework CI: run `46511214648` on `16f0152` (tree `b86f249`) success in Quality 3.12/3.14, Secret scan and dependency inventory, and the reviewer's own probes (adapted to assert rejection/containment) are reproduced in `experiments/p07/reviewer_probes.py`. Push note: the rework code and probe-evidence commits (`b86f249`, `16f0152`) are published and CI-green (run `46511214648`); the last docs-only commit that records that run is local only (`git push` fails: `manager` credential helper needs an interactive session). The operator must push it and record the exact-HEAD run before the re-check. **WAITING_INDEPENDENT_REVIEW** pending the independent re-check; ADR-0009
revision R1 remains Proposed.

Note P07 (2026-11-30): lab implemented on branch `p07-lab-supervised`:
`asso-imitation-0.1.0` datasets (hands played by a frozen baseline teacher
through the real SDK path, canonical encoder rows of all legal actions plus
the teacher's target, deterministic `asso-dataset-0.1.0` container with a
content digest, hand-level splits with zero overlap), the didactic NumPy MLP
with manual backprop (`asso-numpy-train-0.1.0`, mean per-decision softmax
cross-entropy, plain SGD) and the optional PyTorch mirror
(`asso-torch-train-0.1.0`, Adam, lazy import behind the new exact-pinned
`lab` extra), deterministic export to a validated `.asso` through the P05
builder, and the descriptive development paired comparison against
Random/Greedy/Classic. CP07 evidence in `reports/P07-lab-supervised.md`:
200-hand dataset (8 000 decisions / 44 003 rows, digest
`84a6731e…d0929`, regenerated identically), split 160/40 hands with zero
overlap, NumPy val loss 0.787 → 0.118 and val accuracy 0.751 → 0.964 in
20 epochs (5.44 s), torch val loss 0.567 → 0.161 in 4 epochs (12.82 s) with
a bit-identical repeat run, gradient check vs finite differences PASS,
exported packages `valid: true` with NumPy/ORT parity 1.53e-05 / 5.72e-06
within tolerance, `check_agent` PASS (240 / 160 decisions, all moves legal),
and descriptive comparisons vs Random (63-0-1, +6.703) and Classic
(27-7-30, −0.047) that carry **no strength claim** (P10 owns the protocol).
Suite 775 passed / 4 platform skips (+55 tests), ruff check/format and mypy
(103 files) green; branch pushed and CI run `46493557507` on `6924d8d`
success (Quality 3.12/3.14 with the `lab` extra, Secret scan, dependency
inventory); the docs commit `0c9d59f` also passed CI run `46494439690`. ADR-0009 (Proposed) freezes the dataset/trainer contracts,
the optional-torch policy and the environment-scoped reproducibility
boundary: it needs an independent review PASS **and human sign-off** before
merge. Status **WAITING_INDEPENDENT_REVIEW**; no self-approval, no merge.

Note P08 (2026-12-01): DQN implemented on branch `p08-rl` (from `main` @
`207f17b`): `asso-dqn-0.1.0` over candidate actions (Q-network = runtime
scorer on the canonical encoder, NumPy only), per-seat transitions
`asso-transition-0.1.0` (same seat's next decision, move `+4`, terminal
after the tenth), terminal team reward `asso-team-reward-0.1.0` shared by
both partners, seeded replay buffer, Huber TD loss, target network, frozen
baseline opponents, greedy development evaluations on seeds disjoint from
training, `.asso` export, CLI `python -m asso.lab rl`. CP08 evidence in
`reports/P08-rl.md`: repeat of seed 0 bit-identical (run digest
`e64752cf…fa9521`), 3 training seeds with development evaluation vs Classic
from −6.6/−6.0/−7.8 to −0.75/−0.48/−0.89 (mean −0.71, std 0.21), contained
comparisons vs Random/Greedy/Classic (diagnostic on Windows, never
certified), all packages valid with parity 9.5e-07 and conformance PASS,
timings 114–198 s per seed. **No improvement or strength is claimed**
(descriptive development numbers; P10 owns the protocol). 71 new tests;
suite 869 passed / 4 skipped, ruff/mypy green. One pre-existing P07 test
(`test_cli_compare_numpy_backend_and_budget_override`, 50 ms budget) failed
once under load and passes in isolation — recorded, not changed.
ADR-0010 **Proposed**: needs independent review PASS and human sign-off.
Branch pushed (code `6865c3f`, evidence `535a797`); CI run `46622055743`
on `535a797` success (Quality 3.12/3.14, Secret scan, dependency
inventory). Status **WAITING_INDEPENDENT_REVIEW**; no self-approval, no merge.

Independent review 2026-12-01 (`docs/review/P08-rl.md`, commit `0edd815`,
reviewed HEAD `62c53d9`): **PASS**, no blocking findings; full suite, CI
`46623012222`, transition/autograd probes and the complete three-seed +
repeat reference run reproduced. Non-blocking notes, all fixed in R1:
**N1** learner team always led the hand (schedule coupled to the dealer
rotation) → period-4 schedule `A, A, B, B`, `learner_leads` recorded,
trainer `asso-dqn-0.2.0`, reference evidence regenerated (learner leads
300/600 hands per seed; seed-0 repeat identical, run `e0a634ea…fa7882`;
final dev eval vs Classic +0.19/−0.98/−1.48, mean −0.76, std 0.86 — still no
improvement claim); **N2** `Transition` stores detached read-only float32
snapshots (caller-mutation regression); **N3** epsilon boundary documented
as intervals (end at episode 401) and pinned by a test. Suite **873 passed /
4 skipped**, ruff/mypy green. Status stays **WAITING_INDEPENDENT_REVIEW**
for the human gate: ADR-0010 **Proposed** — human sign-off required before
APPROVED and merge.

Final gate P08 (2026-12-01): review **PASS** and **human sign-off**
("Review PASS, ADR-0010 approvato") on the R1 implementation `2183551`
(`asso-dqn-0.2.0`). **ADR-0010 Accepted**, P08 **APPROVED**; merge
`p08-rl` → `main` follows this record.

Merge 2026-12-01: `p08-rl` → `main` merge commit `a955172` (branch head
`0a05031`); merge tree re-verified locally (suite **873 passed / 4
skipped**, ruff check/format and mypy green); exact-merge CI run
`46631655660` on `a955172` **success** (Quality 3.12/3.14, Secret scan,
Dependency inventory). P08 **APPROVED/DONE**; ADR-0010 **Accepted**.

Note P09 (2026-12-01): ASSO Zero self-play implemented on branch
`p09-selfplay` (from `main` @ `8cf4a67`): public-memory encoder
`asso-memory@0.1.0` (canonical row + cards played per relative seat, 417
features, stateless, non-interference tested); runtime official-encoder
registry (additive amendment of ADR-0005/0007, canonical packages
unchanged); self-play `asso-selfplay-0.1.0` with partner/opponent pools
(self, latest snapshot, frozen read-only checkpoints, Random/Greedy; Classic
held out); mixed evaluation `asso-mixed-dev-0.1.0` with 4 held-out partners
and 4 held-out opponents (Classic, P07 supervised, P08 DQN seeds 1/2) and a
clone reference; CLI `python -m asso.lab selfplay`. CP09 evidence in
`reports/P09-selfplay.md`: full cycle on 3 seeds × {memory, canonical}, memory
seed 0 repeat identical (`19112cad…ac0e912`), state-separation tests, all six
packages valid with parity and conformance PASS; history ablation **inconclusive** —
no consistent descriptive advantage (memory − canonical mixed +0.10 ± 0.75); per-partner
cooperation negative with Classic/P07, neutral to positive with P08 DQN
partners — descriptive only, no strength claim. P08 reference digest
reproduces unchanged. Suite **933 passed / 4 skipped**, ruff/mypy green.
ADR-0011 **Proposed** (amends ADR-0005/0007): needs independent review PASS
and human sign-off. Branch pushed (code `5a41c18`, evidence `b3c36b9`); CI run `46652677651` on
`b3c36b9` success (Quality 3.12/3.14, Secret scan, dependency inventory).
Status **WAITING_INDEPENDENT_REVIEW**; no self-approval,
no merge.

Independent review P09 2026-12-01 (`docs/review/P09-selfplay.md`, commit
`55b265f`, reviewed HEAD `b3c36b9`): **PASS**, no blocking findings; all six
trainings, the mixed evaluations and the P08 regression reproduced, strict
Linux isolation for validation and comparisons. Non-blocking notes fixed in
R1: **N1** `EncodedBatch.width` (empty memory batches report 417); **N2**
`held_out_evaluation` runs and records the held-out checks, the generic grid
says held-out status is not verified (mixed evidence re-run from the
unchanged packages: identical numbers, new digests); **N3** ablation
described as inconclusive. Status stays **WAITING_INDEPENDENT_REVIEW** for
the human gate: ADR-0011 **Proposed** (amends ADR-0005/0007 additively).

Final gate P09 (2026-12-01): review **PASS** and **human sign-off**
("Review PASS, ADR-0011 approvato") on the R1 implementation `1714cdc`.
**ADR-0011 Accepted** (amends ADR-0005/0007 additively: runtime official
encoder registry with `asso-memory@0.1.0`), P09 **APPROVED**; merge
`p09-selfplay` → `main` follows this record.

Merge 2026-12-01 (local): `p09-selfplay` → `main` merge commit `559c8ee`
(branch head `f57b410`); merge tree re-verified locally (suite **937 passed
/ 4 skipped**, ruff check/format and mypy green). Publication pending: `git
push` needs interactive credentials in the implementer environment
(`could not read Username`). The operator must push `p09-selfplay` and
`main`; the exact-merge CI run must be recorded after that push before P09
is marked DONE.

Publication 2026-12-01: the operator pushed `main`; `origin/main` at
`ffd9428` contains the merge `559c8ee` and every P09 commit (R1 `1714cdc`
included). Exact-HEAD CI run `46673548860` on `ffd9428` **success**
(Quality 3.12/3.14 on Linux — strict-isolation tests included — Secret scan,
Dependency inventory); this is also the first CI run over the R1 code. P09
**APPROVED/DONE**; ADR-0011 **Accepted**. Note: the remote branch
`p09-selfplay` was not updated and stays at the review commit `55b265f`;
`main` is the published record.

Note P10 (2026-12-01): official bench implemented on branch `p10-bench`
(from `main` @ `22823bd`): package `asso.bench` with the frozen protocol
`asso-bench-protocol-0.1.0` (digest `4d5e477b…4019157`, PRD §5 choices and
budgets), public development seeds and keyed reserved holdout seeds,
schedule `asso-bench-schedule-0.1.0` (8 plays per distribution: 4
seat/dealer rotations × team swap; clone round robin and balanced mixed
tables), entrants frozen by hash, technical forfeits with audit, block
bootstrap CIs, sign-flip permutation test, Holm, sizing, separate
clone/mixed Elo (draw 0.5), report `asso-bench-report-0.1.0` with results
digest, recomputation and replay, frozen plans and a hash-chained holdout
ledger (one run per plan, one shot per model per holdout key), CLI
`python -m asso.bench`. CP10 evidence in `reports/P10-bench.md`: pilot on
1000 development distributions (Classic/Greedy/Random, 24 000 plays, sizing
up to 1717 distributions at 0.25 points/hand), mixed dev run (384 plays,
all replayed), holdout demo with a throwaway key (re-run and re-test
refused, 256 plays replayed with the key). ADR-0012 **Proposed**: needs
independent review PASS and human sign-off (contract and the 0.25
threshold). Status **WAITING_INDEPENDENT_REVIEW**; no self-approval, no
merge.

Independent review P10 2026-12-01 (`docs/review/P10-bench.md`, commit
`e9a207d`, reviewed HEAD `4793f1c`): **FAIL**. Blocking: **B1** overlapping
preregistered plans could both run on holdout; **B2** certification without
registration evidence and contradictory claims accepted by verification;
**B3** holdout key file created non-exclusively with umask-inherited mode.
CI run `46713077327` failed at Gitleaks (two false positives on the public
key commitment). Observations: sizing reference provenance, dating the
protocol freeze.

R1 P10 (2026-12-01): **B1** `run_holdout` claims the plan in the ledger
before the first play, re-checking overlap with every plan already claimed
under the same holdout commitment, under an exclusive lock file with a
reload from disk (separate ledger instances serialized; aborted runs stay
consumed); **B2** report `asso-bench-report-0.2.0`: registration record from
the ledger claim (validated against the run), certification as a digested
claim checked for consistency, `verify_report(..., ledger=)` with distinct
numerical / replay / registration / certified outcomes; **B3** key created
with `O_EXCL` and mode 0600 (+ fchmod), permissive key files refused on
POSIX; Gitleaks: field renamed `holdout_commitment`, two exact fingerprints
of `134e3bc` in `.gitleaksignore`; plan sizing reference hex-checked and
taken by the CLI only from a verified pilot; ADR-0012 freeze-tag procedure.
Evidence regenerated (pilot statistics identical to R0). Suite **1050
passed / 9 skipped**, ruff/mypy green. Status **WAITING_INDEPENDENT_REVIEW**
(re-review of B1–B3 and human sign-off of ADR-0012 pending); no merge.

Recheck P10 2026-12-01 (`docs/review/P10-bench.md`, commit `72a7d7f`,
reviewed `37df9c9`): **FAIL**. Closed: R1 (ledger claims, verified with
concurrent Linux processes) and R3 (key mode 0600 under umask 000). Open:
R2 residual (a registered run with all plays forfeited verified as
`certified=true` with 0 plays replayed); CI secret scan stopped on a missing
gitleaks-action license (run `46727518181`).

R2 P10 (2026-12-01): certification now requires full replay coverage
(`plays_replayed == plays`). Forfeited plays keep their forfeit score but are
reported as `forfeits_not_replayed`, with replay `partially replayed`, and a
report with any forfeit is never certified (ADR-0012 "Forfeits and
certification"). Regression tests cover the all-forfeit and partial-forfeit
cases on a registered run with certified entrants, plus a fully replayed
certified run. CI secret scan now uses the open-source gitleaks CLI 8.30.1
(pinned, SHA-256 verified, full history). Trailing blank line removed from
this file. Status **WAITING_INDEPENDENT_REVIEW**; no merge.

Final gate P10 (2026-12-01): independent recheck **PASS** on R2 `63ad838`
(review record `40962b1`; forfeit certification probes 0/1/8 forfeits →
certified true/false/false; CI run `46731883180` green: Quality 3.12/3.14,
Gitleaks CLI 8.30.1 checksum OK, 129 commits, no leaks; dependency
inventory) and **human sign-off** ("Review PASS e ADR0012 approvata").
**ADR-0012 Accepted**, P10 **APPROVED**; protocol freeze tag
`asso-bench-protocol-0.1.0` on `63ad838`. Non-blocking follow-up: count
`forfeits_not_replayed` from the recorded plays when replay is skipped.
Merge `p10-bench` → `main` follows this record.

Publication 2026-12-01: `main` pushed to `1b4e0ed` (merge of `p10-bench`,
branch head `b57ccbe`), `p10-bench` pushed, freeze tag
`asso-bench-protocol-0.1.0` published (on `63ad838`). Exact-merge CI on
`1b4e0ed` reported **green** by the operator (run id not recorded here).
P10 **APPROVED/DONE**; ADR-0012 **Accepted**. Open non-blocking follow-up:
count `forfeits_not_replayed` from the recorded plays when replay is skipped.

P10 follow-up (2026-12-01, branch `p10-forfeit-count`): reviewer's
non-blocking note fixed — `verify_report` counts `forfeits_not_replayed`
from the recorded plays, so the counter is right when replay is skipped (no
key or no logs). Reporting only; certification logic, contracts and evidence
digests unchanged. Regression tests (registered run with ledger and no key;
development report without logs) fail before and pass after the fix. Bench
tests 116 passed / 5 skipped, ruff/mypy green. Independent review **PASS** on `a4055ed` (reported by the operator
2026-12-01; no separate review document); merge into `main` follows.

Publication of the P10 follow-up (2026-12-01): `main` pushed to `044d30b`
(merge of `p10-forfeit-count`, branch head `46ab855`); CI run **#111** on the
merge reported **green** by the operator. Follow-up closed; P10 stays
**DONE**.

Note P11 remediation (2026-12-02, branch `p11-arena-backend`): the
independent review of `5d215d1`/`64ee964` was **FAIL** with blocking
findings R1–R7 (simulated scores, no official holdout flow, unverified
credentials, metadata-only registry, flush-only queue, broken HTTP/PostgreSQL
entry points, failing quality gates). The remediation replaces the arena
backend end to end:

- **R1** dedicated runner (`python -m asso.arena.runner`), one job per
  tournament, P10 scheduling/reporting, `open_package_entrant(isolation=
  "strict")` + `ExitStack`, real ONNX plays, `verify_report` on every report,
  fail closed when strict isolation is unavailable; clone and mixed.
- **R2** official lifecycle `BenchPlan` → per-edition `HoldoutLedger` →
  `run_holdout` → `verify_report(key, ledger)` with a PostgreSQL ledger
  anchor; a consumed claim is never re-run.
- **R3** provisioned opaque credentials (verifier-only storage) with expiry
  and revocation, role + edition policy in the service layer, private worker
  claim/finalize, sanitized audit in the same transaction.
- **R4** original bytes in BYTEA, streaming size/hash counting, atomic
  record+job+audit, strict P05 validation as a persisted job, hash recheck
  before every race, transactional quotas.
- **R5** atomic claim with lease token, commit before execution, DB-clock
  leases, conditional heartbeat/finalize, report+state+anchor+audit in one
  transaction, idempotent start, 409 on a different snapshot.
- **R6** explicit async driver, sync driver only for Alembic, committed
  migrations (`python -m asso.arena.migrate`), transaction-scoped sessions,
  `/health`, results/leaderboard/audit endpoints, streamed uploads.
- **R7** pinned `arena`/`dev` closure, `pytest-asyncio`, consistent
  `asso.arena` imports, Ruff/format/mypy green, PostgreSQL + migration + demo
  CI jobs.

Evidence in `reports/P11-arena-backend.md`. Status stays
**WAITING_INDEPENDENT_REVIEW**; ADR-0013 remains **Proposed** (human gate).
open: certified CP11 evidence requires the Linux strict-isolation CI job
(`arena`), because the developer machine (Windows) cannot enforce strict
isolation and therefore produces diagnostic, uncertified artifacts.

Note P11 second recheck remediation (2026-12-02): the recheck of `c158c06`
confirmed real execution (eight-model clone, 224 plays, strict isolation, full
replay) and kept five blocks open. Fixed on this branch:

- **CI YAML**: an unquoted `name: …: …` broke the workflow file and disabled
  every job; renamed, and two regression tests now parse the workflow
  (`test_structure.py`). `PyYAML`/`types-PyYAML` pinned.
- **CP11 demo**: development tournaments are no longer asserted as certified
  (P10 reserves certification to the official holdout). The demo asserts the
  correct contract for clone/mixed and adds an official holdout run that is
  registration-verified and certified on Linux strict isolation.
- **Holdout anchor**: editions are born with a genesis anchor, a populated
  ledger with a missing or genesis PostgreSQL anchor is a `LedgerDivergence`,
  `edition_operation_lock` serializes official work per edition across the
  anchor read, ledger writes and finalize commit, official admission requires
  verified pilot evidence under the frozen protocol tag, and the runner
  interrupts instead of allowing a second holdout.
- **Upload/quotas**: uploads stream through `read_archive_upload`, capping the
  body and the archive part on arrival (no spooled temp file); acquisition is
  proven by asserting on the bytes the request produced. Shared quotas are
  serialized through the new `quota_locks` row (migration `0002_quota_locks`).
- **Queue**: `enqueue` uses a savepoint so a concurrent start returns the
  existing job instead of raising the unique constraint; `finalize` and
  `expire_stale` are single conditional `UPDATE … RETURNING` statements, so
  stale or concurrent callers match nothing.

The CP11 demo now drives the queued pipeline (8 validation jobs → clone and
mixed tournament jobs → persisted, re-verified reports → API) and the CI
`arena` job retains its artifacts (`upload-artifact`).

Evidence (102 arena tests + 16 gated, whole suite 1157 passed, ruff/format/
mypy green) in `reports/P11-arena-backend.md`. Status stays
**WAITING_INDEPENDENT_REVIEW**; ADR-0013 remains **Proposed**.

Note P11 fourth recheck remediation (2026-12-02, recheck of `5218536`): the
four remaining blockers are addressed on branch `p11-arena-backend`
(implementation commit `37ba9cc`).

- **PostgreSQL migration round trip**: revision `0001_arena_schema` now drops
  the eight native enum types it owns on downgrade (`DROP TYPE IF EXISTS`,
  PostgreSQL only), so the committed fixture's `downgrade base → upgrade head`
  no longer hits `DuplicateObject`. A local recording-stub test pins the
  emitted statements; the real round trip runs in CI.
- **Platform-dependent certification test**: the effective isolation mode is
  reported by the fixture and both official runner runs assert
  `certified is (mode == "strict")`, with the second anchor advancing.
- **Validation metadata**: `normalized_manifest` maps the P05 summary
  (top-level name, nested model input width/output rank/opset) to the flat
  registry columns; the CP11 demo asserts the metadata in the database and
  over HTTP after the real validation jobs.
- **Freeze provenance**: new `protocol_freezes` table + migration
  `0003_protocol_freezes`, operator command
  `python -m asso.arena.admin record-freeze`, and official admission that
  requires the signed-off tag/commit/digest and the ADR-0012 chronology
  (pilot and tournament after the recorded freeze). Negative tests cover an
  absent freeze, a mismatched tag/digest and a pilot that predates the freeze.

Evidence (113 Arena tests, whole suite 1168 passed, ruff/format/mypy
green, CRLF-only diff notices) in `reports/P11-arena-backend.md`. Status stays
**WAITING_INDEPENDENT_REVIEW**; ADR-0013 remains **Proposed**.

Note P11 CI PostgreSQL fix (2026-12-02): the first CI run that reached the
PostgreSQL tests (after the enum-drop fix) failed with `Event loop is closed`.
Reproduced on a real PostgreSQL 16.2 instance: the cached asyncpg engine was
reused across per-test event loops, the shared test database was not reset
between tests (global quota/job counts leaked into later tests), the
`diagnose` fixture yielded only on Linux and `max_concurrent_validations` was
never enforced. The fixture now disposes the engine per test and truncates the
tables before each test, `diagnose` always yields, `EntrantService.ingest`
enforces the shared validation quota, and the CP11 demo drains each validation
job before the next upload. Local PostgreSQL evidence: **14 passed**; Arena
SQLite **113 passed, 1 skipped**; whole suite **1168 passed**. Status stays
**WAITING_INDEPENDENT_REVIEW**.

Note P11 fifth recheck follow-up (2026-12-02, recheck of `bf66c42`): the
PostgreSQL loop/isolation failure was already fixed in `f87c410` (CI run
`46934655268` green). Closed the remaining two review items on this branch:

- **Claim assertions**: every PostgreSQL claim test asserts the exact claimed
  job id before expiring/finalizing; the per-test engine disposal and table
  truncation keep the shared database isolated.
- **Freeze provenance binding**: `resolve_tag_commit` reads the commit from the
  annotated tag (`git cat-file -t`/`rev-parse`); `record_freeze` refuses a
  commit that differs from that evidence, so the official tag with an
  unrelated commit is rejected. The admin tool resolves the tag before
  recording. Tests cover annotated vs lightweight/missing tags and a
  correct-name/wrong-commit record.
- **Artifacts**: the CP11 demo writes the full development clone/mixed P10
  reports (plays and action logs) for stand-alone replay; only the official
  holdout summary is retained.

Evidence: whole suite **1171 passed**, Arena SQLite **116 passed, 1 skipped**,
PostgreSQL 16.2 **14 passed**, ruff/format/mypy green, updated in
`reports/P11-arena-backend.md`. Status stays **WAITING_INDEPENDENT_REVIEW**.

Note P11 sixth recheck follow-up (2026-12-02, recheck of `d59748e`): the
PostgreSQL integration and tag-to-commit binding findings are closed by the
reviewer. The new CI blocker is fixed: the tag-resolution tests now run git
hermetically (global/system config ignored, test identity via environment for
every command, including `git tag -a`). The mixed-demo worker timeout keeps the
P10 budget and fail-closed behaviour; a clean strict CP11 demo with the full
development reports must come from exact-commit CI. Evidence in
`reports/P11-arena-backend.md`. Status stays **WAITING_INDEPENDENT_REVIEW**.

Final gate P11 (2026-12-02): independent recheck **PASS** on `39f43fd`
(review record `2293583`; CI run `46956424246` green: Quality 3.12/3.14,
PostgreSQL migrations and integration, Arena suite, strict CP11 demo, secret
scan, dependency inventory; CP11 artifact `15646827299` P10-verified: clone
224/224, mixed 1,680/1,680, zero forfeits, test holdout certified) and
**human sign-off** ("P11 pass e ADR-0013 approvato"). **ADR-0013
Accepted**, P11 **APPROVED**. Merge `p11-arena-backend` → `main` follows
this record.

Publication 2026-12-02: `main` pushed to `351896b` (merge of
`p11-arena-backend`, branch head `18af4b1`). Exact-merge CI run 131
(`46959454845`) **green**: Secret scan, Quality 3.12/3.14, Arena PostgreSQL
integration (P11), dependency inventory. P11 **APPROVED/DONE**; ADR-0013
**Accepted**.

Note P12 (2026-12-03): Arena UI implemented on branch `p12-arena-ui`
(commit `527b570`): Angular 22 app in `web/` (responsive, original SVG
cards, Italian locale) plus three read-only API endpoints (`/me`, plays,
replay) served only for completed development tournaments. Evidence in
`reports/P12-arena-ui.md`: Python 1182 passed / 10 skipped, ruff/format/mypy
green, web 29 Vitest tests, prod build OK, manual E2E learner/teacher.
ADR-0014 **Proposed**: the API contract additions need human sign-off.
Status **WAITING_INDEPENDENT_REVIEW**.

Note P12 remediation (2026-12-03): independent review `2248c31` was **FAIL**
(B1: late HTTP answers could render a previous replay under a running
tournament; hardening: truncated non-forfeit logs). Fixed in `5dd44c7`:
route-scoped, cancellable reads in replay and tournament detail, and
non-forfeit replays must complete the hand with the recorded digest and
points. Out-of-order regressions fail on the old code and pass now (web 38
tests). Evidence in `reports/P12-arena-ui.md`. Status stays
**WAITING_INDEPENDENT_REVIEW**; ADR-0014 still Proposed.

Final gate P12 (2026-12-04): independent recheck **PASS** on `9be4813` (review
record `bd01831`; CI run `47066081534` green: Quality 3.12/3.14, Arena UI,
PostgreSQL integration, secret scan, dependency inventory) and **human
sign-off** ("review pass, adr approvato"). **ADR-0014 Accepted**, P12
**APPROVED**. Merge `p12-arena-ui` → `main` follows this record.

Publication 2026-12-04: `main` pushed to `b3d36b9` (merge of
`p12-arena-ui`, branch head `a3325d8`). Exact-merge CI run 138
(`47295612631`) **green**: Secret scan, Quality 3.12/3.14, Arena UI (P12),
Arena PostgreSQL integration, dependency inventory. P12 **APPROVED/DONE**;
ADR-0014 **Accepted**.

Note P13 (2026-12-04): infrastructure implemented on branch `p13-infra` (from
`main` @ `29e3994`): three Docker images (`asso-arena`, `asso-web`, `asso-lab`),
`infra/compose.yml` (PostgreSQL 16, migrate, api, runner, nginx front; `ops`
backup and `labs` workspaces profiles), hardened containers with finite
memory/CPU/pids, internal backend network, per-learner persistent workspaces
generated from a roster, a resource budget model, backup/verify/restore/drill
tools, a monitoring probe with Prometheus textfile output, a 12-learner
concurrency scenario (SQLite and PostgreSQL), the Italian installation guide
`docs/install-cpu.md` and a CI job `infra` that builds and runs the stack.
Evidence in `reports/P13-infra.md`. CI: run 141 on `1f7f2ea` green on all seven
jobs, including `Infrastructure (P13)` (images built, stack up, backup/drill/
PostgreSQL restore); run 140 had failed Quality on a Linux-only SQLite URL bug,
fixed in `1f7f2ea`. **Not verified:** strict isolation inside the container (no
validation job is run by the CI job), CP13 clean install on 4 cores / 8 GiB and
the deployed load run are the reviewer's/human's measurements (guide §6). ADR-0015 **Proposed**:
needs independent review PASS and human sign-off. Status
**WAITING_INDEPENDENT_REVIEW**; no self-approval, no merge.

Note P13 rework (2026-12-04): independent review `docs/review/P13-infra.md`
returned **FAIL** (blockers B1-B4 plus ADR/evidence items). Rework on the same
branch: B1 the API now refuses an admin bootstrap token that is not
`asso_` + at least 32 characters, the guide and `infra/tools/onboard.py`
document and drive the first-admin sequence, and the CI job runs it; B2
concurrent identical uploads are idempotent (savepoint on the unique SHA-256)
and the load test uses 12 distinct packages and 12 students with reads in the
p95; B3 lab workspaces are owned by uid/gid 10001 (`workspaces verify`, guide
and CI chown) and the CI job proves write, recreate and persistence plus a
`labstress` run; B4 restore guards run before anything destructive, in a single
transaction, backups refuse a held lock and never leave a partial bundle, the
guide stops the runner for a quiesced backup, and the CI job proves recovery of
rows and workspace files and refusal of a populated database. ADR-0015 text
aligned (disk quota detected not enforced, no overclaimed seccomp evidence,
`src/asso/arena` amendments recorded). Evidence in `reports/P13-infra.md`.
Status stays **WAITING_INDEPENDENT_REVIEW**; the new CI run, the 4-core/8 GiB
clean install and the hardware measurements remain for the reviewer/human.

P13 CI (2026-12-04): run 145 on `83bcad1` green on all seven jobs; the reworked
`Infrastructure (P13)` job passed every step (onboarding, 12 distinct packages,
12-student load, 12 entrants active under strict isolation, lab persistence,
quiesced backup, restore of rows and workspace files, populated-DB refusal).
Hardware measurements on 4 cores / 8 GiB remain open; status unchanged.

Final gate P13 (2026-12-04): independent recheck **PASS** (reported by the human
after `83bcad1`; CI run 145 green on all seven jobs) and **human sign-off**
("Sì, sign-off e merge"). **ADR-0015 Accepted**, P13 **APPROVED**. The 4-core /
8 GiB measurements remain open and the caps provisional. Merge `p13-infra` →
`main` follows this record.

Publication P13 (2026-12-04): `main` pushed to `0a5a999` (merge of `p13-infra`,
branch head `009d591`). Exact-merge CI run 148 (`47373827559`) **green**. P13
**DONE**; ADR-0015 **Accepted**. Open: 4-core / 8 GiB measurements, caps provisional.

Nota P14 (2026-12-04): i cinque pacchetti da 8 ore, il kit discente offline,
le soluzioni docente e le due Cup sono implementati sul branch `p14-academy`.
Evidenza in `reports/P14-academy.md`: 1.000 smazzate del giorno 1, modello
PyTorch CPU esportato e giocabile, 16 replay su 16 per ciascuna Cup.
La guida prevede una postazione Linux CPU per training e inferenza strict
del giorno 5. Stato **WAITING_INDEPENDENT_REVIEW**.

Integrazione teorica P14 (2026-12-04): aggiunti la mappa di costruzione
dell'agente e il quadro degli strumenti, ampliate le cinque lezioni da
90 minuti con esempi svolti e prove di comprensione, aggiornato lo ZIP
discente. P14 resta **WAITING_INDEPENDENT_REVIEW**.

Integrazione HTML P14 (2026-12-04): aggiunti indice offline e cinque
lezioni interattive con simulatori e riscontro immediato. Il kit discente
include gli HTML e i relativi asset. Prove browser in
`reports/P14-academy.md`. P14 resta **WAITING_INDEPENDENT_REVIEW**.

Gate P14 (2026-12-04): Pietro ha comunicato il PASS e autorizzato
l'integrazione sul commit `49a99e4`. La CI #154 ha rilevato
un'incompatibilità tra FastAPI 0.165.0 e OpenTelemetry API 1.46.0.
Il branch integra il backlog aggiornato di P13 e fissa OpenTelemetry API
a 1.45.3 negli extra `arena` e `dev`. Il merge su `main` richiede la CI
verde sul commit che include il pin.

Chiusura P14 (2026-12-04): PR #1 integrata in `main` al commit
`7f6b158`, con tree identico al branch validato `e4a52f9`. CI #155
e #156 verdi. Suite locale: 1.338 test passati. P14 **DONE**.
