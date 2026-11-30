# Independent review — P05 (Runtime e formato)

| Field | Value |
|---|---|
| Reviewer | Codex, independent session; authored none of the implementation |
| Step | P05 / CP05 |
| Branch | `p05-runtime` |
| Reviewed HEAD | `f4602c427f725720562feb899997417b43d602fd` |
| Implementation | `a555aff` |
| Base main | `f1ffe4a` |
| Date | 2026-11-30 |

## Verdict

- [ ] PASS
- [x] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The full submitted suite and CI pass and the numerical parity report was
independently reproduced. Four blocking findings remain: untrusted parity
execution in the caller, ineffective/default-disabled resource budgets,
a NUL ZIP-name bypass and the unmet native no-network boundary. Passing
the current tests does not establish CP05's hostile-model isolation.

No implementation, ADR, approval or merge change was made during review.
Keep P05 WAITING_INDEPENDENT_REVIEW and ADR-0007 Proposed pending rework.

## Evidence repeated independently

- [x] Read AGENTS.md, PRD §2/§4 P05/§5, current dependency approvals,
  ADR-0007, P05 step/report, runtime implementation and tests. P03 and P04
  are approved and merged into the base; their implementation is unchanged.
- [x] Installed the exact `.[dev]` pins successfully in the clone's Python
  3.12.14 Linux venv, including NumPy 2.5.5, ONNX 1.23.2 and ORT 1.32.0.

  | Check | Result |
  |---|---|
  | `.venv/bin/python -m pytest` | **598 passed in 45.94s**, no skips on Linux |
  | `.venv/bin/python -m ruff check .` | All checks passed! |
  | `.venv/bin/python -m ruff format --check .` | 72 files already formatted |
  | `.venv/bin/python -m mypy` | Success: no issues found in 72 source files |
  | `.venv/bin/python -m pip check` | No broken requirements found |
  | `git diff --check origin/main...HEAD` | Clean |
  | Separate archive/graph/pipeline/layering subset | **134 passed in 1.09s** |

- [x] The first full-suite execution was stopped by automatic execution
  review, which reported an unexpected external Microsoft telemetry
  connection. The reviewer did not bypass that denial. The user explicitly
  authorized tests with possible Microsoft telemetry connections, and the
  full suite was then re-run to completion. This authorization is for the
  tests; it does not change PRD's product no-network requirement (B4).
- [x] Exact-HEAD CI verified through GitHub Actions API:
  [run 46371434680](https://github.com/pietropassantini/asso-ai/actions/runs/46371434680),
  SHA `f4602c427f725720562feb899997417b43d602fd`, success. Quality Python
  3.12, Quality Python 3.14, Secret scan and Dependency inventory all
  succeeded; every step inspected, none failed/skipped.
- [x] Scope: 27 changed paths, confined to runtime, new runtime tests,
  pyproject and P05 ADR/step/report/backlog. Engine, protocol, SDK, rules
  and fixtures untouched. Added dependencies are exact-pinned in the
  optional runtime/dev extras; no runtime dependency added to core.
- [x] All **13/13 Git blob IDs** listed in the report verified with
  `git rev-parse a555aff:<path>`. The report labels these as Git blobs,
  not SHA-256 file digests. Post-code changes are documentation only.
- [x] Independent scan of all 114 tracked files for private-key headers,
  GitHub tokens and AWS access IDs found no matches. CI gitleaks succeeded;
  new-source review found no credential addition.
- [x] Repeated the report's 48-model parity sweep: 12 seeds × four
  activations, hidden sizes (128,64), alternating output ranks, 200 real
  observations/model. **53,952 rows**, all within tolerance;
  max absolute difference **2.86102294921875e-06**, worst tolerance excess
  **-8.935959488153458e-06**, mean argmax agreement **1.0**. Exact agreement
  with report's rounded metrics; this is numerical evidence on this sweep,
  not a safety guarantee or playing-strength claim.
- [x] Independent synthetic-model / archive / budget probes reproduced
  B1–B3; the memory probe ran in a separate reviewer child capped to its
  current virtual size +64 MiB, never allocating GiBs in the host.

## CP05 assessment

| Requirement | Assessment |
|---|---|
| NumPy/ONNX FP32 parity | Reproduced on allowed-op suite and 48-model sweep |
| NaN / shape checks / deterministic argmax | Current positive/negative tests pass; finite-score and canonical-order checks inspected |
| Hostile ZIP rejection | Many cases pass, but valid-required-name NUL suffix is accepted (B3) |
| Timeout and resource isolation | Slow-inference test passes, but validation executes before containment and effective budgets are not enforced end-to-end (B1/B2) |
| No network | Python socket probe alone does not establish the required native execution boundary; telemetry observed in test execution (B4) |
| CLI inspect/validate | Existing CLI tests pass; unsafe validation/resource-failure paths are not covered |

## Blocking findings

### B1 — Untrusted parity executes in the caller before isolation [P1]

Locations: `src/asso/runtime/validate.py:93–103,201–209` and
`src/asso/runtime/numpy_backend.py`, the node-by-node execution loop.

`validate_package` loads a package and calls `parity` in the calling
process. That constructs and executes both NumPy and ORT there. Only
afterwards does it launch `IsolatedScorer` for legal-play smoke. A valid
archive/allowed-op list does not bound intermediate allocations or compute.
Consequently a hostile conformant graph can exhaust or stall the CLI or
future upload-validation process before the worker timeouts apply.

Independent example: a **2,558-byte ONNX model**, accepted by both
`write_package` and `load_package`, has 22 `Concat(x,x,axis=1)` nodes plus
an ordinary output MatMul. For just one input row its final Concat output
requires **4,311,744,512 bytes**. These unused intermediate nodes are still
executed by the didactic NumPy interpreter, even if ORT can prune them.
Archive size, initializer size, allowed ops, output shape and node-count
checks all pass.

A reviewer subprocess with a +64 MiB allocation ceiling produces a real
NumPy `MemoryError` on this graph. A separate constructor marker confirms
that `validate_package` enters the parity backend in the caller PID before
any worker. Non-runtime exceptions such as MemoryError are not caught by
the parity-stage `except AssoRuntimeError`, despite the function's 'never
raises for an invalid package' claim. Catching the error alone would not
protect a caller from native OOM or a hanging inference.

Required correction:

- Put untrusted backend construction and execution for **both** parity
  sides behind a resource-bounded, killable process boundary before any
  model is executed. Trusted in-process didactic APIs may remain, but the
  package-validation/CLI path must use containment.
- Bound startup/session construction, parity work and inference, not only
  the final 40-move smoke. Convert worker resource failures into a stable
  invalid report/exit 1 without killing or wedging the supervisor.
- Add a regression using a small allowed-op expansion graph and a slow
  graph through `validate_package`/CLI; demonstrate a live responsive
  parent, bounded elapsed time/resources and worker cleanup. Keep tests
  allocation-capped; do not run unbounded multi-GiB probes on a shared host.
- Retain benign parity, NaN/shape and legal-play positives. Merely limiting
  ZIP bytes or pruning this one example does not establish the boundary.

### B2 — Manifest/default resource budgets are not enforced end-to-end [P1]

Locations: `validate.py:212–219`, `worker.py:212–235,248–260`.

The manifest accepts tighter `decision_ms` and `memory_mib`, but validation
ignores them when constructing the scorer. It uses `limits.decision_ms`
(or an unrestricted CLI override) and does not pass memory/CPU limits at
all. `IsolatedScorer` defaults both optional limits to None.

Independent constructor-argument probe on a valid package declaring
**1 ms / 32 MiB** captures **timeout_s=0.1**, startup_s=60 and **no memory
argument**. An actual default Linux worker reports
`enforced={memory:false,cpu:false,no_file_writes:true}`. The explicit
8-GiB memory-test instance proves an optional hook works; it does not prove
the advertised default/manifest budget is enforced.

The IPC deadline also excludes blocking operations: `_request` calls
`send_bytes` **before** starting its deadline and calls blocking
`recv_bytes` after `poll`. A controlled pipe double with 60 ms send +
60 ms receive returns successfully under a nominal **5 ms** budget
(observed ~120 ms). `poll` indicates readability, not necessarily receipt
of an entire arbitrary frame. This contradicts the claimed wall-clock
budget including IPC.

Required correction:

- Define effective budgets explicitly (runtime/tournament ceilings and
  package declarations); apply the stricter time/memory limits in the real
  validation/scoring path. A diagnostic override must not silently certify
  a package against a weaker contract.
- Enforce meaningful memory/CPU containment for the supported untrusted
  execution platform. Account for interpreter/ORT virtual-memory overhead
  rather than silently disabling enforcement; unsupported guarantees must
  fail closed or be a clearly separate, human-approved trusted mode.
- Apply wall-clock deadlines across send, compute and complete bounded
  receive. Add delayed/partial-transport regressions and oversized-frame
  checks, alongside the existing slow-model timeout/no-restart test.
- Tests must verify the real default path and tighter manifest budgets,
  plus a positive benign model under the enforced policy. Reflect actual
  enforced facts in validation reports, not just input declarations.

### B3 — Required ZIP member with a NUL suffix is accepted [P2]

Location: `src/asso/runtime/archive.py:200–208`.

The NUL test uses `info.filename`, which Python zipfile has already
truncated at NUL. `info.orig_filename` retains the raw decoded name, but
the code checks it only for backslashes.

Independent example: start with a valid package, name the model entry
`model.onnxXjunk`, then replace X by NUL in both local and central names.
The loader accepts it and reports member `model.onnx`. Checksums over the
model content remain valid. This bypasses the explicitly documented NUL
and exact-member-name contract. The existing NUL test uses an already
unknown `evil` prefix, so it fails for the wrong reason and misses this
required-member alias. No extraction or file execution was demonstrated;
the finding is the concrete archive-validation bypass.

Required correction: validate raw/original names before zipfile's
normalization (including NUL and local/central agreement), and reject any
ambiguous required-member spelling. Add the exact `model.onnx<NUL>junk`
negative, ideally across required names, retaining ordinary ZIP positives.

### B4 — Python socket replacement does not meet native no-network contract [P2]

Locations: `worker.py:_deny_network`,
`onnx_backend.py:OnnxBackend.__init__`, ADR-0007 isolation boundary.

The runtime requests CPUExecutionProvider but does not disable ORT
telemetry or apply an OS no-egress boundary. Python socket monkey-patching
does not cover native networking. The first suite execution was stopped
by automatic execution review for an external Microsoft telemetry
connection; after explicit user authorization, the suite completed. No
telemetry payload contents were inspected, and this evidence does not
attribute that particular attempt specifically to a worker rather than an
in-process session.

Nevertheless the claimed CPU-only/no-network implication is unsupported:
CPU inference sessions can have native network side effects, and the
worker uses the same backend without a lower-level network restriction.
The probe only tries the deliberately replaced Python socket function.
The report honestly calls this a Python-only restriction and defers OS
sandboxing, but that deferral is a Proposed contract change, not evidence
that PRD §2's 'worker isolato senza rete' has been satisfied. Permission
for reviewer test telemetry does not approve this production deviation.

Required correction: explicitly disable ORT telemetry before native
sessions are created, and enforce/test a native no-egress boundary for the
official untrusted worker path. Make platform/mode limitations explicit
and fail closed for an isolation-required validation that cannot enforce
them, or obtain a separate explicit human scope decision before claiming
CP05 isolation. Keep ordinary backend/scoring positives and verify no
external request occurs during validation; a Python-only socket mock is
not that test.

## Non-blocking notes

- **N1 — Report CI evidence stale.** Report still says branch not pushed /
  CI not run, while exact-HEAD CI is green. Refresh evidence on rework with
  the new code SHA and actual run/job results.
- **N2 — Worker cleanup.** Startup/inference-timeout paths use os._exit or
  kill and leave their `asso-worker-*` directories behind. Normal close
  cleans its directory, but parent-owned cleanup is preferable for repeated
  failed uploads. This is separate from keeping the supervisor alive.

## Re-check / merge gate

- [ ] B1–B4 addressed with the concrete regressions above.
- [ ] Full suite, lint, format, mypy, independent bounded probes and CI
  repeated on reworked code; hashes and actual enforced limits recorded.
- [ ] Independent review PASS.
- [ ] Human sign-off on ADR-0007 format/tolerance/tie-break/budgets/isolation.
- [ ] P05 APPROVED, then PR/merge only after those gates.

## Reproducible independent probes

Save the following Python block as `reviewer_p05_probes.py` outside the
repository and run from its root with
`PYTHONPATH=src:. .venv/bin/python /absolute/path/reviewer_p05_probes.py`.
On reviewed HEAD it prints the accepted NUL alias/expansion graph, a
bounded NumPy allocation failure, the caller-side parity marker, the
ignored manifest-budget arguments and default worker enforcement facts.
The child caps itself before executing the expansion; the host does not
execute the expansion. Includes ORT worker creation; reviewer test network
authorization was obtained explicitly as recorded above.

```python
"""Independent P05 probes. No model performs large allocations in the host."""
import json
import os
import sys
import subprocess
from unittest.mock import patch

import numpy as np
from onnx import TensorProto, helper, numpy_helper

from asso.runtime import (
    IsolatedScorer, load_package, model_bytes, write_package,
)
from tests.runtime_support import demo_model, raw_zip, valid_entries


def expansion_package():
    nodes = []
    previous = 'features'
    for i in range(22):
        out = f'expansion_{i}'
        nodes.append(helper.make_node('Concat', [previous, previous], [out], axis=1))
        previous = out
    nodes.append(helper.make_node('MatMul', ['features', 'W'], ['scores']))
    graph = helper.make_graph(
        nodes, 'small-file-large-work',
        [helper.make_tensor_value_info('features', TensorProto.FLOAT, ['N', 257])],
        [helper.make_tensor_value_info('scores', TensorProto.FLOAT, ['N', 1])],
        [numpy_helper.from_array(np.zeros((257, 1), np.float32), 'W')],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 17)], ir_version=10)
    return write_package(model_bytes(model), name='expansion', model_card='Reviewer synthetic graph')


def numpy_bounded_child():
    """Run only NumPy with a +64 MiB VM ceiling, never allocate GiBs."""
    import resource
    from asso.runtime import NumpyBackend, load_model
    package = load_package(expansion_package())
    backend = NumpyBackend(load_model(package.model_bytes))
    current_vm = int(open('/proc/self/statm').read().split()[0]) * os.sysconf('SC_PAGE_SIZE')
    cap = current_vm + 64 * 1024**2
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    try:
        backend.score(np.ones((1, 257), np.float32))
    except MemoryError as exc:
        print('BOUNDED_NUMPY_MEMORY_ERROR', type(exc).__name__, flush=True)
        return
    raise AssertionError('expected the graph to exceed bounded allocation')


def main():
    import asso.runtime.validate as validate
    from asso.runtime import ParityReport

    entries = [('model.onnxXjunk' if n == 'model.onnx' else n, b) for n, b in valid_entries()]
    nul = raw_zip(entries).replace(b'model.onnxXjunk', b'model.onnx\x00junk')
    pkg = load_package(nul)
    print('NUL_NAME_ACCEPTED', [m.name for m in pkg.members])

    blob = expansion_package()
    package = load_package(blob)
    print('EXPANSION_GRAPH_ACCEPTED', len(package.model_bytes), 'bytes', package.graph.nodes,
          'nodes', 'one-row-last-intermediate-bytes', 257 * 2**22 * 4)
    result = subprocess.run([sys.executable, __file__, 'numpy-bounded'],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert 'BOUNDED_NUMPY_MEMORY_ERROR' in result.stdout
    print(result.stdout.strip())

    class Marker(RuntimeError):
        pass

    def parent_marker(*args, **kwargs):
        print('PARITY_BACKEND_STARTED_IN_CALLER', os.getpid(), flush=True)
        raise Marker('untrusted NumPy graph is constructed in caller before worker')

    try:
        with patch.object(validate, 'NumpyBackend', side_effect=parent_marker):
            validate.validate_package(blob)
    except Marker:
        print('PARENT_BACKEND_MARKER_ESCAPES_VALIDATION')
    else:
        raise AssertionError('no caller parity backend')

    benign = write_package(demo_model(0), name='tight-budget', model_card='Reviewer synthetic',
                           decision_ms=1, memory_mib=32)
    captured = {}

    class WorkerMarker:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)
            raise Marker('captured worker arguments only')

    with patch.object(validate, 'parity', return_value=ParityReport(1, 1, 0., 0., True, 1.)), \
         patch.object(validate, 'smoke_observations', return_value=[]), \
         patch.object(validate, 'IsolatedScorer', WorkerMarker):
        validate.validate_package(benign)
    print('WORKER_BUDGET_ARGUMENTS_FOR_MANIFEST_1MS_32MIB', json.dumps(captured))
    assert captured['timeout_s'] == 0.1 and 'memory_bytes' not in captured

    with IsolatedScorer(demo_model(0), 257, timeout_s=2.) as worker:
        facts = worker.probe()
        print('DEFAULT_WORKER_ENFORCEMENT', json.dumps(facts['enforced']))
        assert not facts['enforced']['memory'] and not facts['enforced']['cpu']


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'numpy-bounded':
        numpy_bounded_child()
    else:
        main()

```
