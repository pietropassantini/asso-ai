# P05 — Runtime e formato

| Field | Value |
|-------|-------|
| ID | P05 |
| Title | Runtime e formato |
| Status | APPROVED (independent review PASS at `ab55189` / code `81ee40a`; human sign-off 2026-11-30; merged into `main`) |
| Depends on | P03 (APPROVED; merged into `main`, ADR-0005 accepted) |
| PRD section | docs/PRD.md §4 P05 |
| Branch | `p05-runtime` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implementa loader .asso, backend NumPy/ONNX, scoring batch, selezione e
validazione, CLI inspect/validate.
```

## What was implemented

- `src/asso/runtime/` — `archive` (hardened `.asso` reader/writer, manifest,
  checksums), `graph` (ONNX conformance), `pipeline` (`encoder.json`
  select/affine over `asso-canonical@0.1.0`), `numpy_backend` (reference
  interpreter), `onnx_backend` (ORT CPU), `scoring` (checks, argmax
  tie-break, `ModelAgent`), `worker` (`IsolatedScorer`), `validate`,
  `cli`, `builder` (MLP → ONNX export), `limits`, `errors`, `sandbox`
  (rework: seccomp/rlimits on Linux, Job object on Windows, fail-closed
  `IsolationPolicy`).
- `pyproject.toml`: `runtime` extra + dev pins; `asso` console script;
  mypy override for untyped `onnxruntime`.
- Tests: `tests/test_runtime_{archive,graph,backends,pipeline,agent,worker,cli,layering}.py`
  and `tests/runtime_support.py` (199 tests + 1 POSIX-only).
- ADR-0007 (Accepted 2026-11-30).

## Acceptance / checkpoint

- [x] CP05 — parità NumPy/ONNX entro 1e-5 abs + 1e-4 rel: every allowed
      operator, 24 random MLPs, real observations, pipelines; sweep of 48
      models × 200 observations in the report.
- [x] CP05 — test NaN: overflow/NaN graphs rejected by both backends, by the
      worker and by `validate`; NaN/Inf initializers rejected at load.
- [x] CP05 — test shape: input/output rank, width, batch symbol, computed
      vs declared rank, score vector length/dtype.
- [x] CP05 — archive malevoli: traversal, absolute, backslash, NUL,
      symlink, special file, directory, nested, unknown/external files,
      duplicates, bomb ratio, oversize, lying header, overlap, encryption,
      compression method, checksum/manifest tampering, custom ops, external
      data.
- [x] CP05 — timeout: slow model killed at 200 ms and at a 5 ms effective
      budget via `validate`; deadline covers send/compute/receive; no restart.
- [x] CP05 — isolamento: all untrusted execution in contained workers
      (B1); effective manifest/runtime budgets (B2); Linux strict: seccomp
      native no-egress (TSYNC across the whole thread group), no exec,
      memory cap, no writes, one core on every thread, verified (B4);
      strict fails closed elsewhere; `--diagnostic` never certified.
- [x] No scope drift: only `src/asso/runtime/`, new tests, pyproject, P05
      docs/report/backlog. play/match/bench/serve are P06.

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Review

- Independent review `docs/review/P05-runtime.md`: **FAIL** (B1 caller-side
  parity, B2 budgets/IPC deadline, B3 NUL alias, B4 native no-egress; notes
  N1, N2). Rework `970cfdf` addresses all six with regressions; suite
  621 passed / 1 skipped (Windows), 620 / 2 (Linux WSL). Re-check pending.
- Re-check (2026-11-30): B1/B3 and N1/N2 closed; B2 closed except the
  one-core fact. Remaining finding: seccomp and affinity were installed on
  the calling thread only — pre-existing NumPy/ORT threads kept the wider
  policy (B4/B2, P1). Second rework installs the filter with
  `seccomp(2)` `SECCOMP_FILTER_FLAG_TSYNC` for the whole thread group, pins
  **every** existing thread, verifies both from `/proc/<pid>/task/*/status`,
  reports `thread_group_synchronized` as a strict fact and re-inspects at
  probe time. Regressions: waiting-thread/new-thread native socket denial
  (the reviewer's own reproduction), parent-side `/proc` audit of real NumPy
  and ONNX workers, TSYNC source check. Suite 622 passed / 3 skipped
  (Windows), 623 / 2 (Linux WSL). Re-check pending.
- Human sign-off required for ADR-0007 (format, tolerance, tie-break,
  budgets, isolation) **and** for the platform scope: certified isolation is
  Linux-only; Windows/macOS run diagnostic mode only.
- Final independent review (2026-11-30, submitted HEAD `ab55189`, code
  `81ee40a`): **PASS** — B1–B4 and N1/N2 resolved; suite 623 passed / 2
  platform skips, exact-HEAD CI green; no implementation change made by the
  reviewer.
- **Human sign-off 2026-11-30 ("Ok review pass e ADR-0007 approvato"):**
  ADR-0007 **Accepted**, P05 **APPROVED**, merge `p05-runtime` → `main`
  (merge commit recorded in the backlog/report with its CI run).
