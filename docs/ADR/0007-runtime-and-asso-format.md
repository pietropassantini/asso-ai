# ADR-0007 — Runtime, `.asso` format, backends and isolation

Status: Proposed (P05; requires independent review PASS and human sign-off)
Date: 2026-11-30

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
  non-UTF-8 text, empty model card. Nothing is extracted to disk. Writer is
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
- **Isolated worker.** `IsolatedScorer` runs ORT in a `spawn` child.
  IPC is pickle-free (`<u32 len><JSON header><raw LE float32>` over
  `send_bytes`/`recv_bytes`). Child: fresh empty temp working directory,
  environment reduced to OS-loader keys, Python-level socket denial, 1
  thread; POSIX: `RLIMIT_AS` (optional), `RLIMIT_CPU` (optional),
  `RLIMIT_FSIZE=0` with `SIGXFSZ` ignored. Per-call timeout (default
  `decision_ms` = 100 ms): on expiry the child is killed and
  `WorkerTimeout` raised; a dead worker is never restarted silently.
- **CLI.** `asso inspect <pkg> [--json]`, `asso validate <pkg> [--json]
  [--seed] [--hands] [--timeout-ms]`; exit 0 valid, 1 invalid, 2 usage.
  `validate` = load + parity on seeded development positions + a full hand
  played legally through the adapter with the isolated worker.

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
- Limits: memory/CPU rlimits and file-write denial are not enforced on
  Windows (the probe reports it); network denial is Python-level only and
  the OS sandbox (namespaces/containers without network, read-only FS)
  belongs to P11/P13. The PRD §5 budgets are defaults to be measured, not
  measurements. Opset/IR ranges are bounded by the pinned ORT/onnx.
- Any change to the archive members, manifest schema, op allow-list,
  tolerance, tie-break or IPC framing requires a new version, an ADR and
  human sign-off.
