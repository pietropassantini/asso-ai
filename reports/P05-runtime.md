# Report — P05 Runtime e formato

Branch: `p05-runtime` (from `main` @ `f1ffe4a`, after the P04 merge `45154c7`)
Code commit: `a555aff` —
`feat(p05): .asso runtime — hardened loader, NumPy/ONNX backends, scoring, isolated worker, CLI`
Implementer: Claude Code agent (P05)
Date: 2026-11-30
Format: `asso-format-0.1.0` · Runtime: `asso-runtime-0.1.0` · Pipeline: `asso-pipeline-0.1.0` · Encoder: `asso-canonical@0.1.0` · Rules: `scopone-0.1.0` · Protocol: `asso-protocol-0.1.0`

**Status: WAITING_INDEPENDENT_REVIEW.** This report records evidence; PASS
belongs to the independent reviewer and approval to the human gate.
ADR-0007 is **Proposed**: it freezes the `.asso` format, the tolerance, the
tie-break and the worker contract, so it needs human sign-off.

## Context

Dependency P03 is APPROVED (ADR-0005 accepted, on `main`). P04 is APPROVED
too but P05 does not use the baselines beyond `BaselineRandom` for seeded
development deals. Engine, protocol, SDK, rules and fixtures are untouched.

## What was done

See `docs/steps/P05-runtime.md` and ADR-0007 for the contracts. Modules in
`src/asso/runtime/`:

| module | role |
|---|---|
| `archive.py` | hardened `.asso` ZIP reader/writer, manifest and checksums |
| `graph.py` | ONNX scoring-graph conformance |
| `pipeline.py` | `encoder.json` declarative ops over the official encoder |
| `numpy_backend.py` | didactic float32 interpreter of the allowed ops |
| `onnx_backend.py` | official ONNX Runtime CPU backend |
| `scoring.py` | row/score checks, argmax tie-break, `ModelAgent`, `model_factory` |
| `worker.py` | `IsolatedScorer`, pickle-free subprocess worker with timeout |
| `validate.py` | `inspect_package`, `validate_package`, `parity`, smoke positions |
| `cli.py` | `asso inspect` / `asso validate` |
| `builder.py` | NumPy weights → conformant ONNX MLP (export path) |
| `limits.py`, `errors.py` | budgets, contract constants, error hierarchy |

Dependencies added (extra `runtime`, also in `dev`, exact pins incl.
transitive closure): numpy 2.5.5, onnx 1.23.2, onnxruntime 1.32.0,
protobuf 7.36.2, ml_dtypes 0.7.0, flatbuffers 25.12.19, packaging 26.4,
typing_extensions 4.16.0. Wheels verified with
`pip download --only-binary=:all:` for cp312 and cp314 on
`manylinux_2_28_x86_64` and `win_amd64`; `pip check`: no broken requirements.

## Commands and outcomes (local, Windows 11, Python 3.14.0)

| command | outcome |
|---|---|
| `.venv/Scripts/python -m pip install -e ".[dev]"` | ok |
| `.venv/Scripts/python -m pytest` | **597 passed, 1 skipped** in 120.7 s (398 before P05; +199 runtime; skip = POSIX-only memory-limit test) |
| `.venv/Scripts/python -m pytest tests/test_runtime_*.py` | 199 passed, 1 skipped in 11.0 s |
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 72 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 72 source files |
| `asso validate demo.asso` (random MLP seed 3) | VALID — parity 449 rows, max \|np−ort\| 2.38e-07; 40 legal moves via isolated worker |

Inventory (`pip freeze --exclude-editable`): ast_serialize 0.13.1,
colorama 0.4.6, flatbuffers 25.12.19, iniconfig 2.3.1, librt 0.17.0,
ml_dtypes 0.7.0, mypy 2.4.1, mypy_extensions 1.2.0, numpy 2.5.5,
onnx 1.23.2, onnxruntime 1.32.0, packaging 26.4, pathspec 1.1.1,
pluggy 1.7.0, protobuf 7.36.2, Pygments 2.21.0, pytest 9.0.2,
ruff 0.15.15, typing_extensions 4.16.0.

Secret scan: `tests/test_secrets.py` passes locally (gitleaks not installed
on this machine).
**CI run `46371434680` on `f4602c4`: success** — Quality (Python 3.12),
Quality (Python 3.14) (install, ruff lint, ruff format, mypy, pytest),
Secret scan (gitleaks) and Dependency inventory all green. On the Linux
runners the POSIX-only `test_memory_limit_is_enforced_on_posix` is not
skipped by marker; the per-test log was not inspected (job logs need
authentication), so its execution is inferred from the green Tests step.

## CP05 evidence

| CP05 item | evidence |
|---|---|
| Parità NumPy/ONNX (1e-5 abs + 1e-4 rel) | `test_runtime_backends.py`: 24 MLPs (4 activations × 6 seeds, both output ranks), a graph using **every** allowed operator once, batch 1 and 1000, real observations, pipelines. Sweep (below): 48 models × 200 observations = 53 952 rows, max \|np−ort\| **2.86e-06**, worst `|d| − (atol + rtol·|ort|)` = **−8.9e-06** (all within), argmax agreement 100 %. |
| NaN | overflow graphs (finite 3e38 weights → Inf; Inf−Inf → NaN) rejected by NumPy, ORT, the worker (`InferenceError`) and `validate`; NaN/Inf initializers rejected at load; NaN input rows rejected; adapter raises `AgentError`, no fallback. |
| Shape | input rank/width/dtype, symbolic batch, output `[N]`/`[N,1]`, computed vs declared rank, `[N,2]` output, score length/dtype, empty or oversize batches. |
| Archive malevoli | 50+ cases in `test_runtime_archive.py` (traversal, absolute, drive, backslash, NUL, symlink, FIFO, directory, nested, unknown/external file, duplicate, missing, too many entries, bomb ratio, oversize, total budget, lying header, overlap, encryption, bzip2 method, truncated/non-ZIP, checksum and manifest tampering) and in `test_runtime_graph.py` (custom op/domain, disallowed op, external data, functions, sparse, subgraph attribute, opsets, IR). |
| Timeout | `test_worker_timeout_kills_and_never_restarts`: conformant slow graph (40 × 1024² MatMul, 1024 rows) killed at 200 ms; worker dead; later calls raise. |
| Isolamento | probe from inside the worker: different PID, empty private cwd, env scrubbed (test secret absent), sockets denied; Linux: `RLIMIT_FSIZE=0` blocks writes, `RLIMIT_AS`/`RLIMIT_CPU` enforced (POSIX-only test, runs in CI); IPC pickle-free (AST regression test). |

Sweep command (inline, not committed):

```python
from asso.runtime import load_package, parity, smoke_observations, write_package, random_mlp, model_bytes
obs = smoke_observations(seed=0, hands=5)
for seed in range(12):
    for act in ["relu", "tanh", "sigmoid", "leaky_relu"]:
        pkg = load_package(write_package(model_bytes(random_mlp(seed, hidden=(128, 64),
              activation=act, output_rank=1 + seed % 2)), name=f"s{seed}", model_card="x"))
        parity(pkg, obs)
# -> 48 models, 53952 rows, max_abs 2.86e-06, worst_excess -8.94e-06, argmax agreement 1.0
```

## Hashes

- Encoder spec SHA-256 (unchanged from P03):
  `3f7b0facb178729bb120edbdd0e54f7c4c5853f393522b68635e3b383cabf918`
- Pinned regression: `model.onnx` of `random_mlp(0)` SHA-256
  `8f048e2a6b4027169a1082af3e4e454ee780c151f89f1e3f57ec6df470ce9d4d`
- Git blobs at `a555aff`:

| file | blob |
|---|---|
| `src/asso/runtime/__init__.py` | `80e31c721b4b37964f620b8d5f6649b1894a9eb5` |
| `src/asso/runtime/archive.py` | `fec04f693267295e0a02ef064e11cb8d9c8493d2` |
| `src/asso/runtime/builder.py` | `6517615ac9eb3686bf41f20d2e9420499920f9b3` |
| `src/asso/runtime/cli.py` | `bf7de6d2de9c2ef0bba3f68d95e3471a1f121920` |
| `src/asso/runtime/errors.py` | `5aa1ca9843ac28ed5e638c304140aafc74389ef4` |
| `src/asso/runtime/graph.py` | `a4206a1bfa6b188e334a062e721903ccf63075a2` |
| `src/asso/runtime/limits.py` | `8eb024460608da8416b872c5cf6447ff6df891f9` |
| `src/asso/runtime/numpy_backend.py` | `bfcfee35aba5cd11d8b4b14e67cb213efd10c42b` |
| `src/asso/runtime/onnx_backend.py` | `d381768082c3a7ad5154e14bc875fa48eaf814a4` |
| `src/asso/runtime/pipeline.py` | `dd2f6c393ebff3f7e1e692ccf11336f3621ff1a4` |
| `src/asso/runtime/scoring.py` | `01372c180858903f12683178545c72f0053fa3ab` |
| `src/asso/runtime/validate.py` | `9dc5f00d0f4966d4a6813e31f87196a0b9ed459b` |
| `src/asso/runtime/worker.py` | `1cb7d9fd8b06d837553647d5bf874463934e56c6` |

## Limits (explicit)

- **Windows**: memory/CPU rlimits and file-write denial are **not
  enforced**; the probe reports `enforced: false`. Only the Linux CI run
  exercises `test_memory_limit_is_enforced_on_posix` (skipped locally;
CI run `46371434680` green).
- **Network denial is Python-level** (socket functions replaced in the
  worker). ORT's CPU provider has no network feature; a real OS sandbox
  (namespaces/containers, read-only FS, seccomp) belongs to P11/P13.
- The worker inherits the parent's interpreter; `spawn` itself pickles the
  parent-controlled `Process` object (our code, not model data).
- Budgets (100 ms/decision, 512 MiB, 20 MiB model, 1 thread) are PRD §5
  proposals, not measurements; the default 100 ms timeout includes IPC.
- Parity is tested on the allowed operator set only; tolerance is the CP05
  proposal and needs human sign-off.
- `validate` plays one hand (legality, isolation) — it is not a strength
  benchmark; declared metadata is never certified.
- Archive SHA-256 depends on the zlib build, so only the model bytes and
  manifest are pinned, not whole-archive digests.

## Not done (out of scope)

`play/match/bench/serve`, sessions, REST, auth/quotas (P06); datasets and
training (P07); tournament forfeit rules (P10/P11); recurrent models.
