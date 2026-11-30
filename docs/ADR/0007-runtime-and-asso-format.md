# ADR-0007 — Runtime, `.asso` format, backends and isolation

Status: Accepted (independent re-check PASS on `81ee40a` / submitted HEAD
`ab55189`, human sign-off 2026-11-30: "Ok review pass e ADR-0007 approvato";
Linux-only strict isolation, measured-baseline-plus-model memory semantics,
static-cost thresholds and the NumPy reference time multiplier accepted)
Date: 2026-11-30 (reworked and accepted)

## Context

PRD §4 P05 asks for the `.asso` loader, NumPy/ONNX backends, batch scoring,
selection and validation, and the `inspect`/`validate` CLI. CP05 requires
NumPy/ONNX parity within the proposed FP32 tolerance (1e-5 absolute +
1e-4 relative) and tests for NaN, shapes, hostile archives, timeout and
isolation. PRD §2 fixes the canonical input (observation + candidate move,
batch of N moves, N finite scores, argmax with a documented tie-break), the
archive members, the hostile-input rejections and the isolated worker.
ADR-0005 left `.asso` export, the tie-break and declarative encoder
customisation to this step.

## Decision

- **Versions.** Format `asso-format-0.1.0`, runtime `asso-runtime-0.1.0`,
  pipeline `asso-pipeline-0.1.0`; encoder stays `asso-canonical@0.1.0`
  (spec SHA-256 `3f7b0fac…cf918`), rules `scopone-0.1.0`, protocol
  `asso-protocol-0.1.0`.
- **Layering.** `asso.runtime` depends on engine/protocol/SDK and exactly
  NumPy, ONNX and ONNX Runtime; engine/protocol/SDK stay stdlib-only and
  never import the runtime (`tests/test_runtime_layering.py`). Runtime deps
  live in the `runtime` extra (also in `dev`), exact-pinned with their
  transitive closure: numpy 2.5.5, onnx 1.23.2, onnxruntime 1.32.0,
  protobuf 7.36.2, ml_dtypes 0.7.0, flatbuffers 25.12.19, packaging 26.4,
  typing_extensions 4.16.0 (wheels verified for cp312/cp314, Linux and
  Windows).
- **Archive.** Flat ZIP with exactly `manifest.json`, `model.onnx`,
  `model-card.md`, `checksums.sha256` (`<sha256>  <name>` for every other
  member, sorted, LF) and optional `encoder.json`. Reader: archive ≤ 21 MiB,
  ≤ 5 entries, model ≤ 20 MiB, text members ≤ 256 KiB, total uncompressed
  ≤ 21 MiB, ratio ≤ 100 (members > 4 KiB), streamed decompression with a
  hard cap and exact size; rejects absolute/drive/backslash/`..`/`.` paths,
  NUL bytes, directories, nested paths, symlinks and special files,
  duplicates, encryption, compression other than stored/deflate,
  overlapping local entries, unknown members (so no external files),
  non-UTF-8 text, empty model card. Names are checked on the **raw**
  decoded name (`orig_filename`): NUL bytes and any name that zipfile would
  normalise are rejected, and the local-header name must equal the
  central-directory name (review B3). Nothing is extracted to disk. Writer is
  deterministic (sorted, 1980-01-01 timestamps, mode 0644, deflate 9) and
  re-loads its own output.
- **Manifest.** Exact keys at every level (schema in
  `src/asso/runtime/archive.py`): versions, name `[A-Za-z0-9._-]{1,64}`,
  encoder id + spec hash + pipeline (`null`|`encoder.json`), model file,
  SHA-256, precision `fp32`, opset, input `features float32 [<N>, dim]`,
  output `scores float32 [<N>] | [<N>, 1]`, limits `decision_ms ≤ 100`,
  `memory_mib ≤ 512` (cannot exceed the runtime budget), and `declared`
  (≤ 32 scalar entries). Declared metadata is never a certified result:
  `inspect` prints it as "DECLARED, NOT CERTIFIED" and JSON carries
  `"certified": false`. Manifest dim/opset/batch symbol/output rank must
  agree with the pipeline and the graph.
- **Graph conformance.** IR 7..10; exactly one opset import, default domain,
  13..21; operators limited to `Add Concat Div Flatten Gemm Identity
  LeakyRelu MatMul Mul Relu Reshape Sigmoid Squeeze Sub Tanh Unsqueeze`;
  no custom domains, functions, training info, sparse initializers,
  graph/tensor attributes or attribute refs; initializers embedded (no
  external data), float32 or int64, finite, not graph inputs; ≤ 512
  nodes; one input / one output with the symbolic batch dimension;
  `onnx.checker` full check and strict shape inference, including a check
  that the *computed* output rank matches the declaration.
- **Static cost bound (review B1).** Every intermediate tensor must have a
  fully inferred shape (the batch symbol is the only free dimension). At
  `N = max_candidates` (4096) the loader computes the peak of live tensors in
  node order (+ initializers) and the FLOPs (`2·M·K·N` for MatMul/Gemm, one
  per element otherwise); it rejects graphs above `memory_mib` (runtime and
  manifest) or `max_flops_per_row` (4·10⁶) × N — before any execution. The
  NumPy interpreter frees tensors after their last consumer, matching the
  estimate.
- **Backends.** `OnnxBackend` (official): in-memory session, only
  `CPUExecutionProvider`, 1 intra + 1 inter-op thread, sequential, basic
  optimisations, no arena, no custom-op libraries. `NumpyBackend`
  (didactic reference): node-by-node float32 interpreter of the allowed
  subset with ONNX semantics, unknown attributes rejected. Parity contract:
  `|np − ort| ≤ 1e-5 + 1e-4·|ort|` element-wise.
- **Pipeline (`encoder.json`).** Declarative only: `select` (unique
  in-range indices, ≥ 1) and `affine` (finite float32 scale/shift per
  column), ≤ 16 ops, bound to the encoder spec hash. No Python in packages.
- **Scoring and selection.** Rows float32 `[N, dim]` in canonical legal
  order, `1 ≤ N ≤ 4096`, finite. Scores float32 `[N]`/`[N, 1]`, finite;
  anything else is `InferenceError`. Selection: argmax; ties (exact float32
  equality, `-0.0 == 0.0`) go to the **first candidate in canonical
  legal-action order**. `ModelAgent`/`model_factory` wrap a shared scorer;
  failures propagate as `AgentError` through the adapter — never a fallback
  move.
- **Isolated worker (reworked, review B1/B2/B4/N2).** `IsolatedScorer` runs
  either backend (`onnx` official, `numpy` reference) in a `spawn` child.
  IPC is pickle-free (`<u32 len><JSON header><raw LE float32>` over
  `send_bytes`/`recv_bytes(maxlength)`). Child order: scrubbed environment,
  parent-owned empty working directory, imports (ORT telemetry disabled),
  then **containment before any model byte is read**, a `ready` handshake
  with the enforced facts, then the model. Containment
  (`asso.runtime.sandbox`): Linux — seccomp-BPF installed through the
  `seccomp(2)` syscall with `SECCOMP_FILTER_FLAG_TSYNC` (`NO_NEW_PRIVS`
  first): the filter covers the **entire worker thread group**, including
  the threads NumPy/ONNX/ORT created at import time (a per-thread install
  would leave them unprotected); a kernel that cannot synchronize the group
  fails closed. The filter makes `socket()` for every family except
  `AF_UNIX`, `io_uring_setup`, `execve`/`execveat` fail with `EACCES` and
  kills foreign/x32 syscalls. CPU affinity is pinned on every existing
  thread (`sched_setaffinity` per TID; later threads inherit the creator's
  mask) and **verified from `/proc/<pid>/task/*/status`** — `single_core`
  and `thread_group_synchronized` are only reported after every thread
  shows the same filter stack and the one-core mask, and the `probe` op
  re-inspects the group after initialization. `RLIMIT_AS` = virtual size
  after imports + `memory_mib`; `RLIMIT_FSIZE=0`; optional `RLIMIT_CPU`.
  Windows — Job object: committed memory = private usage after imports +
  `memory_mib`, one active process, one-core affinity (job-wide); no
  unprivileged native no-egress primitive.
  **`IsolationPolicy.strict` (default) fails closed** unless native
  no-network, a memory cap and a thread-group-synchronized filter are all
  in force (parent re-checks the reported facts); `strict=False` is an
  explicit diagnostic mode whose
  results are never certified. A watchdog kills the child at the
  wall-clock deadline, covering send, compute and the complete bounded
  receive; late replies are discarded (`WorkerTimeout`); a dead worker is
  never restarted silently; the parent removes the working directory on
  every path.
- **Effective budget (review B2).** `decision_ms` and `memory_mib` are the
  stricter of the runtime limits and the manifest; a `--timeout-ms`
  override may only tighten (a looser value is an error). ORT gets the
  decision budget per batch, the NumPy reference `reference_time_factor`
  (10) times it.
- **CLI.** `asso inspect <pkg> [--json]`, `asso validate <pkg> [--json]
  [--seed] [--hands] [--timeout-ms]`; exit 0 valid, 1 invalid, 2 usage.
  `validate` = load (incl. static cost) + parity on seeded development
  positions + a full hand played legally — **all model execution in
  contained workers**, none in the caller (review B1). `--diagnostic`
  allows non-strict platforms and prints `VALID (DIAGNOSTIC, NOT
  CERTIFIED)`; reports carry `certified`, the effective `budget` and the
  workers' enforced `isolation` facts. The in-process `parity()` helper is
  trusted/didactic only.

## Alternatives considered

- **ONNX Runtime in-process for tournaments**: rejected — no timeout can
  interrupt a native call; isolation needs a separate process.
- **multiprocessing pickling for IPC**: rejected — PRD forbids untrusted
  pickle; a fixed JSON + raw-bytes framing is simple and auditable.
- **NumPy backend as a separate weight format (npz)**: rejected — two
  formats would need a conversion contract; interpreting the same ONNX graph
  makes parity a property of one artefact.
- **Arbitrary Python encoders**: rejected by PRD §2; `select`/`affine` cover
  feature selection and normalisation.
- **Unpinned runtime deps / core dependency**: rejected — exact pins in an
  extra keep the engine installable without NumPy.

## Consequences

- P06 builds `play/match/bench/serve` on `ModelAgent` + `IsolatedScorer`;
  P07 exports through `builder.mlp_model` + `write_package`; P10/P11 apply
  the forfeit rule on `AgentError`/`WorkerTimeout`.
- Limits: certified (strict) validation and tournament execution are
  Linux-only (x86_64/aarch64); Windows/macOS can only run the explicit
  diagnostic mode — **a scope decision for the human gate**. The seccomp
  filter is a syscall-level no-egress boundary, not a full container
  (filesystem reads remain possible; read-only FS/namespaces stay P11/P13).
  The memory cap excludes the measured interpreter/ORT baseline. The
  PRD §5 budgets are defaults to be measured, not measurements. Opset/IR
  ranges are bounded by the pinned ORT/onnx.
- Any change to the archive members, manifest schema, op allow-list,
  tolerance, tie-break or IPC framing requires a new version, an ADR and
  human sign-off.

## Notes

- **Independent review (2026-11-30, `docs/review/P05-runtime.md`): FAIL** —
  B1 untrusted parity executed in the caller; B2 manifest/default budgets
  not enforced, IPC deadline excluded send/receive; B3 `model.onnx<NUL>junk`
  accepted; B4 Python-only socket denial, ORT telemetry not disabled;
  notes N1 (stale CI wording) and N2 (worker directory cleanup). The rework
  `970cfdf` records the decisions above.
- **Re-check (2026-11-30): FAIL on thread scope** — seccomp and affinity
  were per-thread and missed the NumPy/ORT import-time threads. The rework
  `81ee40a` installs the filter with `SECCOMP_FILTER_FLAG_TSYNC`, pins and
  verifies every thread, and adds `thread_group_synchronized` as a strict
  fact.
- **Final independent review (2026-11-30, submitted HEAD `ab55189`): PASS** —
  B1–B4 and N1/N2 resolved within the documented containment scope; full
  suite 623 passed / 2 platform skips, exact-HEAD CI green.
- **Human sign-off 2026-11-30 ("Ok review pass e ADR-0007 approvato")**:
  ADR-0007 **Accepted**, P05 **APPROVED**, merge `p05-runtime` → `main`,
  including the Linux-only strict-support and budget/memory/multiplier
  decisions above.
