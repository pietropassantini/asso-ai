# Report — P05 Runtime e formato

Branch: `p05-runtime` (from `main` @ `f1ffe4a`, after the P04 merge `45154c7`)
Code commits: `a555aff` (first submission) — rework after the independent
review FAIL (`docs/review/P05-runtime.md`, B1–B4, N1–N2): `970cfdf` —
`fix(p05): rework B1-B4 — contained validation, effective budgets, raw ZIP names, native no-egress`
— rework after the re-check FAIL (thread-group gap, remaining B4/B2):
`81ee40a` — `fix(p05): seccomp TSYNC + thread-wide affinity — review re-check B4/B2`
Implementer: Claude Code agent (P05)
Date: 2026-11-30
Format: `asso-format-0.1.0` · Runtime: `asso-runtime-0.1.0` · Pipeline: `asso-pipeline-0.1.0` · Encoder: `asso-canonical@0.1.0` · Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0`

**Status: APPROVED — DONE after merge.** Independent review **PASS** at
submitted HEAD `ab55189` / implementation `81ee40a` (B1–B4 and N1/N2
resolved; 623 passed / 2 platform skips on Linux, exact-HEAD CI green).
**Human sign-off 2026-11-30 ("Ok review pass e ADR-0007 approvato"):**
ADR-0007 **Accepted** — `.asso` format, tolerance, tie-break, budgets and
the isolation contract, including the Linux-only strict-support platform
scope decision captured under Limits, are approved. Merge 2026-11-30:
`p05-runtime` → `main` merge commit `262c0ba`; CI run `46387677830` on the
merge commit success (Quality Python 3.12/3.14, Secret scan, Dependency
inventory); main tree equals the reviewed branch tree
(`b5223c4888ad85153728e3e4c9a6d24d1a03be87`).

## Context

Dependency P03 is APPROVED (ADR-0005 accepted, on `main`). P04 is APPROVED
too; P05 uses only `BaselineRandom` for seeded development deals. Engine,
protocol, SDK, rules and fixtures are untouched.

## What was done

See `docs/steps/P05-runtime.md` and ADR-0007 for the contracts. Modules in
`src/asso/runtime/`:

| module | role |
|---|---|
| `archive.py` | hardened `.asso` ZIP reader/writer, manifest and checksums |
| `graph.py` | ONNX scoring-graph conformance + static cost bound |
| `pipeline.py` | `encoder.json` declarative ops over the official encoder |
| `numpy_backend.py` | didactic float32 interpreter (frees dead intermediates) |
| `onnx_backend.py` | official ONNX Runtime CPU backend, telemetry disabled |
| `scoring.py` | row/score checks, argmax tie-break, `ModelAgent`, `model_factory` |
| `sandbox.py` | `IsolationPolicy`, seccomp / rlimits (Linux), Job object (Windows), fail-closed |
| `worker.py` | `IsolatedScorer` (onnx or numpy backend), pickle-free IPC, watchdog |
| `validate.py` | `inspect_package`, `validate_package` (contained), `effective_budget` |
| `cli.py` | `asso inspect` / `asso validate [--diagnostic]` |
| `builder.py` | NumPy weights → conformant ONNX MLP (export path) |
| `limits.py`, `errors.py` | budgets, contract constants, error hierarchy |

Dependencies (extra `runtime`, also in `dev`, exact pins incl. transitive
closure, unchanged by the rework): numpy 2.5.5, onnx 1.23.2,
onnxruntime 1.32.0, protobuf 7.36.2, ml_dtypes 0.7.0, flatbuffers 25.12.19,
packaging 26.4, typing_extensions 4.16.0 (wheels verified for cp312/cp314,
`manylinux_2_28_x86_64` and `win_amd64`).

## Rework after the re-check FAIL (`81ee40a`)

Remaining finding (re-check, P1): `prctl(PR_SET_SECCOMP, …)` and
`os.sched_setaffinity(0, …)` are **per-thread** — they covered only the
worker's main thread, while the threads NumPy/ORT create at import time
kept the wider CPU mask and no network policy, although the facts claimed
`strict`, `native_network_denied` and `single_core` process-wide.

| aspect | correction | regression tests |
|---|---|---|
| Filter installation | `seccomp(2)` syscall (`__NR_seccomp` 317/277) with `SECCOMP_FILTER_FLAG_TSYNC` after `PR_SET_NO_NEW_PRIVS`: the filter is synchronized across the **whole thread group**, including pre-existing import-time threads; later threads inherit it; any sync failure (unsupported kernel, unsynchronizable thread) raises `IsolationUnavailable` → strict fails closed | `test_seccomp_filter_is_installed_with_thread_synchronization` (TSYNC constant, no per-thread install, syscall call present — all platforms); `test_containment_covers_pre_existing_and_new_threads` (disposable child: main thread, a thread that predates containment and a thread created afterwards all denied C-level `AF_INET` socket creation; the reviewer's exact waiting-thread reproduction, no connection ever made) |
| One-core fact | `sched_setaffinity` applied to **every** TID in `/proc/self/task` (new threads inherit their creator's mask), then verified: all threads must show one `Cpus_allowed_list`; `single_core` is only reported after verification | `test_every_worker_thread_shares_the_boundary` (parent inspects `/proc/<pid>/task/*/status` of a real NumPy **and** ONNX worker after full initialization: every thread has the same `Seccomp_filters` count and a single-CPU mask) |
| Facts and re-inspection | new strict fact `thread_group_synchronized` (+ `threads` count) required by `IsolatedScorer`/`certified`; the `probe` op re-inspects the group after initialization via `sandbox.thread_containment` and reports it | `test_worker_isolation_probe` (now asserts `thread_group_synchronized`), `test_every_worker_thread_shares_the_boundary` (asserts the probe report `ok`) |

Evidence of the fix on the reviewer's own standalone reproduction (WSL2
Linux, Python 3.12.3): `main native denied: True`,
`old_thread_can_create_socket: False` (was `True` — the defect), facts
`{'single_core': True, 'thread_group_synchronized': True, 'threads': 10}`
(9 OpenBLAS import-time threads + main at install time), and every
remaining thread afterwards shows `Seccomp_filters=1`,
`Cpus_allowed_list='0'`.

## Commands and outcomes (thread-group rework `81ee40a`)

Windows 11, Python 3.14.0 (`.venv`, diagnostic isolation):

| command | outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **622 passed, 3 skipped** in 200.7 s (skips: Linux-only TSYNC/thread-state tests + the non-Linux strict skip) |
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 74 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 74 source files |

Linux — WSL2 Ubuntu 24.04, x86_64, Python 3.12.3, same pinned deps (strict
isolation, seccomp TSYNC active, verified through `/proc`):

| command | outcome |
|---|---|
| `.venv/bin/python -m pytest` | **623 passed, 2 skipped** in 187.8 s (skips: the two “strict fails closed on non-Linux” tests) |
| `.venv/bin/python -m pytest tests/test_runtime_worker.py` | 19 passed, 1 skipped in 7.4 s |
| `.venv/bin/python -m mypy` | Success: no issues found in 74 source files |
| `.venv/bin/python -m ruff check .` | All checks passed |
| `.venv/bin/python -m ruff format --check .` | 74 files already formatted |

**CI run `46383187843` on `81ee40a`:** success — Quality (Python 3.12),
Quality (Python 3.14), Secret scan (gitleaks) and Dependency inventory all
succeeded (every job's steps inspected via the GitHub Actions API). The
Ubuntu runners execute the strict path, so the TSYNC, thread-state and
one-core `/proc` tests run there; the local WSL run above is the direct
evidence for that path.

**CI run `46383733206` on docs HEAD `4197ba9`:** success — Quality (Python
3.12), Quality (Python 3.14), Secret scan and Dependency inventory all
green, so the re-check evidence commit is itself verified.

## Rework after review FAIL (`970cfdf`)

| finding | correction | regression tests |
|---|---|---|
| **B1** untrusted parity in the caller | `validate_package` runs **both** parity sides and the play smoke only in `IsolatedScorer` workers (`backend="numpy"` and `"onnx"`); nothing executes the graph in the caller. New static cost bound: peak live memory + FLOPs at N=4096 from strict shape inference, rejected before execution (reviewer graph: 2.5 KB, 22 Concats → static peak 2.6·10¹³ B, rejected). Worker `MemoryError`/death → invalid report, supervisor alive. | `test_validation_never_builds_a_backend_in_the_caller` (caller backends patched to raise, validation still valid); `test_expansion_graph_is_rejected_statically`; `test_reviewer_expansion_graph_rejected_before_execution`; `test_expansion_graph_is_contained_dynamically` (static bound disabled → 64 MiB cap stops it in the worker, report invalid, parent validates the next package); `test_memory_cap_contains_expansion_graph_in_worker`; `test_slow_graph_is_killed_within_budget` (5 ms budget, `WorkerTimeout`, invalid). |
| **B2** budgets not enforced end-to-end | `effective_budget`: stricter of runtime limits and manifest for `decision_ms`/`memory_mib`; `--timeout-ms` only tightens (looser → error). Memory cap enforced by default: Linux `RLIMIT_AS` = VM after imports + `memory_mib`; Windows Job object = private commit after imports + `memory_mib`; facts (baseline, cap) reported. Watchdog timer kills the worker at the wall-clock deadline across send, compute and full receive; `recv_bytes(maxlength)` + length check bound frames. | `test_manifest_budget_is_applied_to_the_workers` (manifest 50 ms / 128 MiB reach both workers; `cap − baseline = 128 MiB`); `test_effective_budget_rules`; `test_timeout_override_cannot_relax_budget`; `test_deadline_covers_send_and_receive` (60 + 60 ms transport under a 5 ms budget → `WorkerTimeout`); `test_oversized_reply_frame_rejected`; `test_declared_memory_must_cover_static_peak`; existing slow-model timeout/no-restart. |
| **B3** NUL alias of a required member | Raw `orig_filename` checked: NUL, backslash and any zipfile normalisation rejected; local-header name must equal central name. | `test_nul_suffix_alias_of_required_member_rejected[model.onnx, manifest.json, model-card.md, checksums.sha256]`; `test_local_and_central_names_must_agree`; previous NUL test now asserts the NUL message. |
| **B4** Python-only network denial | `ort.disable_telemetry_events()` at import, before any session. Linux: seccomp-BPF installed before the model is read — `socket()` except `AF_UNIX`, `io_uring_setup`, `execve`, `execveat` → `EACCES`, x32/foreign arch → kill. `IsolationPolicy.strict` (default) **fails closed** without native no-egress + memory cap; parent re-checks the facts. Windows/macOS: strict impossible → `IsolationUnavailable`; `--diagnostic` explicit, never certified. | `test_worker_isolation_probe` (Linux: C-level `_socket.socket(AF_INET)` refused, `no_exec`, writes blocked, `certified`; Windows: `certified` false); `test_strict_isolation_fails_closed_without_native_no_egress` and `test_strict_validate_fails_closed_on_this_platform` (non-Linux); `test_seccomp_program_shape`; `test_default_policy_is_strict`; `test_diagnostic_text_label`. |
| **N1** stale CI wording | Evidence below refreshed. | — |
| **N2** worker directory cleanup | Parent creates and removes the working directory on close, timeout, crash and startup failure. | `test_worker_timeout_kills_and_never_restarts`, `test_closed_worker_refuses_requests`, `test_memory_cap_contains_expansion_graph_in_worker`, `test_invalid_model_fails_at_startup_and_cleans_up` assert removal. |

## Commands and outcomes (rework `970cfdf`)

Windows 11, Python 3.14.0 (`.venv`, diagnostic isolation):

| command | outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **621 passed, 1 skipped** in 304.5 s (skip: Linux-only rlimit/CPU test) |
| `.venv/Scripts/python -m pytest tests/test_runtime_*.py` | 223 passed, 1 skipped in 40.4 s |
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 74 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 74 source files |

Linux — WSL2 Ubuntu 24.04, x86_64, Python 3.12.3, same pinned deps (strict
isolation, seccomp active):

| command | outcome |
|---|---|
| `.venv/bin/python -m pytest` | **620 passed, 2 skipped** in 139.2 s (skips: the two "strict fails closed on non-Linux" tests) |
| `.venv/bin/python -m pytest tests/test_runtime_*.py -rs` | 222 passed, 2 skipped in 25.7 s |
| `.venv/bin/python -m mypy` | Success: no issues found in 74 source files |
| `.venv/bin/python -m ruff check .` | All checks passed |

One full-suite Linux run printed "1 warning" that did not reproduce on the
re-run with the warnings summary; it is recorded here, not hidden.

Parity sweep repeated on the rework (trusted in-process helper, same
script as the first submission): 48 models × 200 observations = **53 952
rows**, max |np−ort| **2.86e-06**, worst `|d| − (atol + rtol·|ort|)` =
**−8.94e-06**, argmax agreement 1.0 — identical to the first submission.

**CI run `46378252347` on `552f37f` (rework code `970cfdf` + evidence):
success** — Quality (Python 3.12), Quality (Python 3.14), Secret scan
(gitleaks) and Dependency inventory all green. The Ubuntu runners execute
the strict (seccomp) path; per-test logs need authentication and were not
inspected, so the strict-test execution there is inferred from the green
Tests step (it is directly evidenced by the local WSL run above).
Secret scan: `tests/test_secrets.py` passes; gitleaks runs in CI.

## CP05 evidence

| CP05 item | evidence |
|---|---|
| Parità NumPy/ONNX (1e-5 abs + 1e-4 rel) | `test_runtime_backends.py` (24 MLPs, every allowed op, batch 1/1000, real observations, pipelines); contained parity in `validate_package` (numpy worker vs onnx worker); sweep above. |
| NaN | overflow graphs rejected by NumPy, ORT, both workers and `validate`; NaN/Inf initializers rejected at load; adapter → `AgentError`, no fallback. |
| Shape | I/O rank, width, batch symbol, computed vs declared rank, `[N,2]`, score length/dtype, oversize/empty batches; every intermediate must have an inferable shape. |
| Archive malevoli | traversal, absolute, backslash, NUL (incl. required-member aliases), local/central name mismatch, symlink, FIFO, directory, nested, unknown/external files, duplicates, too many entries, bomb ratio, oversize, budget, lying header, overlap, encryption, method, truncation, checksum/manifest tampering; graph: custom op/domain, disallowed op, external data, functions, sparse, subgraph attr, opsets, IR, static cost. |
| Timeout | slow model killed at 200 ms (worker test) and at a 5 ms effective budget (validate test); transport delays count against the deadline; no restart. |
| Isolamento | separate PID, parent-owned empty cwd removed on exit, scrubbed env, telemetry off, pickle-free bounded IPC; Linux strict: seccomp no-egress **synchronized across the whole thread group (TSYNC)**, verified on every thread together with the one-core mask from `/proc`, no exec + memory cap + no writes; Windows: Job object memory/process/affinity, strict fails closed. |

## Hashes

- Encoder spec SHA-256 (unchanged):
  `3f7b0facb178729bb120edbdd0e54f7c4c5853f393522b68635e3b383cabf918`
- Pinned regression: `model.onnx` of `random_mlp(0)` SHA-256
  `8f048e2a6b4027169a1082af3e4e454ee780c151f89f1e3f57ec6df470ce9d4d`
- Git blobs at `81ee40a` (thread-group rework; only `__init__.py`, `sandbox.py`
  and `worker.py` changed since `970cfdf`, the rest are identical blobs):

| file | blob |
|---|---|
| `src/asso/runtime/__init__.py` | `3220440fec1a638de92c3cc859e7f017e467b4a2` |
| `src/asso/runtime/archive.py` | `15605159c8b2db68a7687e9b41d2f40ac964a6f2` |
| `src/asso/runtime/builder.py` | `6517615ac9eb3686bf41f20d2e9420499920f9b3` |
| `src/asso/runtime/cli.py` | `c9295eb68a61a5a892a52c84a632d5e9a3389bce` |
| `src/asso/runtime/errors.py` | `5aa1ca9843ac28ed5e638c304140aafc74389ef4` |
| `src/asso/runtime/graph.py` | `5dc37f7077f65340611d8d0167d2b786d91b570e` |
| `src/asso/runtime/limits.py` | `0fa543610ed37705b2f4b93e8f60f5a345a706b8` |
| `src/asso/runtime/numpy_backend.py` | `b8ca0ecbb345c3b10e2d617fab56d95969e8e04c` |
| `src/asso/runtime/onnx_backend.py` | `d020ad5f0f2d043204a3f8ba6316cdd1864478e7` |
| `src/asso/runtime/pipeline.py` | `dd2f6c393ebff3f7e1e692ccf11336f3621ff1a4` |
| `src/asso/runtime/sandbox.py` | `e6c2c8a8af49a22e59632f2ba51c06bb9b3a0a9d` |
| `src/asso/runtime/scoring.py` | `01372c180858903f12683178545c72f0053fa3ab` |
| `src/asso/runtime/validate.py` | `8fc1ce9cac516a80ee2c0aa94c4f55c6022eec96` |
| `src/asso/runtime/worker.py` | `8d5092f9b62ef12b220078016aef96d95ad75a5f` |

## Limits (explicit)

- **Platform scope (human decision required):** certified (strict)
  validation/execution is Linux x86_64/aarch64 only. Windows and macOS have
  no unprivileged native no-egress primitive here; strict fails closed and
  only the explicit `--diagnostic` mode runs (results `certified: false`).
  Tournament workers are expected to run on Linux (P11/P13).
- seccomp is a syscall-level boundary (no new non-UNIX sockets, no exec,
  no io_uring) applied to the whole worker thread group through
  `seccomp(2)` `SECCOMP_FILTER_FLAG_TSYNC`; kernels without TSYNC (< 3.19)
  or unsynchronizable thread groups make strict containment fail closed.
  It is not a full container: filesystem *reads* are still possible;
  read-only FS / namespaces / containers remain P11/P13.
- The one-core guarantee is thread affinity, not a CPU quota: every worker
  thread is pinned to the same core (existing threads explicitly, later
  threads by inheritance) and verified from `/proc`; total CPU *seconds*
  are only bounded when `cpu_seconds` is set. Import-time OpenBLAS threads
  remain alive on that core.
- The memory cap is *budget above the measured baseline* after importing
  the interpreter, NumPy, ONNX and ORT (baseline reported per worker);
  Linux uses virtual size (`RLIMIT_AS`), Windows committed private memory.
- The static cost estimate is an upper estimate in node order; ORT may use
  less (pruning, fusion) but never runs a graph the estimate rejected.
- Budgets (100 ms, 512 MiB, 20 MiB, 4·10⁶ FLOPs/row, one core) are PRD §5
  proposals, not measurements. The NumPy reference gets 10× the decision
  budget during validation only.
- `parity()` (in-process) is a trusted didactic helper, never used on
  untrusted packages.
- Archive SHA-256 depends on the zlib build; only model bytes and manifest
  content are pinned.

## Not done (out of scope)

`play/match/bench/serve`, sessions, REST, auth/quotas (P06); datasets and
training (P07); tournament forfeit rules (P10/P11); container sandbox (P11/
P13); recurrent models.
