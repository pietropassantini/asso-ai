# P05 — Runtime e formato

| Field | Value |
|-------|-------|
| ID | P05 |
| Title | Runtime e formato |
| Status | WAITING_INDEPENDENT_REVIEW |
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
  `cli`, `builder` (MLP → ONNX export), `limits`, `errors`.
- `pyproject.toml`: `runtime` extra + dev pins; `asso` console script;
  mypy override for untyped `onnxruntime`.
- Tests: `tests/test_runtime_{archive,graph,backends,pipeline,agent,worker,cli,layering}.py`
  and `tests/runtime_support.py` (199 tests + 1 POSIX-only).
- ADR-0007 (Proposed).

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
- [x] CP05 — timeout: slow conformant model killed at 200 ms, no restart.
- [x] CP05 — isolamento: separate PID, empty cwd, scrubbed env, network
      denied, pickle-free IPC; POSIX rlimits (memory test runs on Linux CI).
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

- Independent review pending (`docs/review/P05-runtime.md`). Human sign-off
  required for ADR-0007 (format, tolerance, tie-break, budgets).
