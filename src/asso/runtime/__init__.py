"""ASSO runtime — ``.asso`` format, NumPy/ONNX backends, scoring and selection (P05).

- :mod:`asso.runtime.archive`: hardened ``.asso`` ZIP reader/writer and the
  strict ``manifest.json`` / ``checksums.sha256`` contract;
- :mod:`asso.runtime.pipeline`: official encoder ``asso-canonical@0.1.0``
  plus declarative ``encoder.json`` ops (``select``, ``affine``);
- :mod:`asso.runtime.graph`: ONNX scoring-graph conformance;
- :class:`NumpyBackend` (didactic reference) and :class:`OnnxBackend`
  (official, ONNX Runtime CPU) with FP32 parity ``1e-5 abs + 1e-4 rel``;
- :mod:`asso.runtime.scoring`: batch scoring, finiteness/shape checks,
  argmax with first-in-canonical-order tie-break, :class:`ModelAgent`;
- :class:`IsolatedScorer`: pickle-free contained subprocess worker (seccomp
  no-egress synchronized across the whole thread group, memory cap,
  wall-clock watchdog), :class:`IsolationPolicy`;
- ``asso inspect`` / ``asso validate`` (:mod:`asso.runtime.cli`).
- P06: ``asso play`` / ``asso match`` / ``asso bench`` / ``asso serve``
  (:mod:"asso.runtime.cli", :mod:`asso.runtime.play`,
  :mod:`asso.runtime.benchmark`) and the authenticated in-memory REST server
  (:mod:`asso.runtime.server*`) with bearer auth, quotas, sessions, metrics
  and isolated-model inference. Contracts: ADR-0008.

Contracts: ADR-0007. Depends on the engine/protocol/SDK, NumPy, ONNX and ONNX
Runtime; the engine, protocol and SDK never depend on the runtime.
"""

from __future__ import annotations

from .archive import (
    AssoPackage,
    Manifest,
    MemberInfo,
    build_manifest,
    load_package,
    pack_members,
    parse_manifest,
    write_package,
)
from .builder import mlp_model, model_bytes, random_mlp
from .errors import (
    ArchiveError,
    AssoRuntimeError,
    InferenceError,
    ManifestError,
    ModelError,
    WorkerError,
    WorkerTimeout,
)
from .graph import GraphInfo, check_graph, load_model
from .limits import (
    ALLOWED_OPS,
    DEFAULT_LIMITS,
    FORMAT_VERSION,
    MIB,
    PARITY_ATOL,
    PARITY_RTOL,
    PIPELINE_VERSION,
    RUNTIME_VERSION,
    RuntimeLimits,
)
from .numpy_backend import NumpyBackend
from .onnx_backend import OnnxBackend
from .pipeline import (
    OFFICIAL_ENCODERS,
    AffineOp,
    FeaturePipeline,
    OfficialEncoder,
    SelectOp,
    identity_pipeline,
    official_encoder,
    parse_pipeline,
    pipeline_from_ops,
)
from .sandbox import IsolationPolicy, IsolationUnavailable
from .scoring import (
    Decision,
    ModelAgent,
    Scorer,
    check_rows,
    check_scores,
    decide,
    model_factory,
    select_index,
)
from .validate import (
    Budget,
    ParityReport,
    ValidationReport,
    compare_scorers,
    effective_budget,
    inspect_package,
    parity,
    smoke_observations,
    validate_package,
)
from .worker import IsolatedScorer

__all__ = [
    "ALLOWED_OPS",
    "DEFAULT_LIMITS",
    "FORMAT_VERSION",
    "MIB",
    "OFFICIAL_ENCODERS",
    "PARITY_ATOL",
    "PARITY_RTOL",
    "PIPELINE_VERSION",
    "RUNTIME_VERSION",
    "AffineOp",
    "ArchiveError",
    "AssoPackage",
    "AssoRuntimeError",
    "Budget",
    "Decision",
    "FeaturePipeline",
    "GraphInfo",
    "InferenceError",
    "IsolatedScorer",
    "IsolationPolicy",
    "IsolationUnavailable",
    "Manifest",
    "ManifestError",
    "MemberInfo",
    "ModelAgent",
    "ModelError",
    "NumpyBackend",
    "OfficialEncoder",
    "OnnxBackend",
    "ParityReport",
    "RuntimeLimits",
    "Scorer",
    "SelectOp",
    "ValidationReport",
    "WorkerError",
    "WorkerTimeout",
    "build_manifest",
    "check_graph",
    "check_rows",
    "check_scores",
    "compare_scorers",
    "decide",
    "effective_budget",
    "identity_pipeline",
    "inspect_package",
    "load_model",
    "load_package",
    "mlp_model",
    "model_bytes",
    "model_factory",
    "official_encoder",
    "pack_members",
    "parity",
    "parse_manifest",
    "parse_pipeline",
    "pipeline_from_ops",
    "random_mlp",
    "select_index",
    "smoke_observations",
    "validate_package",
    "write_package",
]
