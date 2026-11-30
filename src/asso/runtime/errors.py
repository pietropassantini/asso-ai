"""Runtime error hierarchy (ADR-0007).

Every rejection is an explicit exception: the runtime never substitutes a
fallback score or move (PRD §5 "Non usare fallback silenzioso").
"""

from __future__ import annotations


class AssoRuntimeError(Exception):
    """Base class of every runtime/format failure."""


class ArchiveError(AssoRuntimeError):
    """The ``.asso`` ZIP container is malformed or hostile (traversal, bomb, ...)."""


class ManifestError(AssoRuntimeError):
    """``manifest.json``, ``checksums.sha256`` or ``encoder.json`` is invalid."""


class ModelError(AssoRuntimeError):
    """The ONNX graph is not conformant (operators, domains, I/O, data, opset)."""


class InferenceError(AssoRuntimeError):
    """A backend produced an unusable result (NaN/Inf, wrong shape or dtype)."""


class WorkerError(AssoRuntimeError):
    """The isolated worker failed, crashed or broke the IPC contract."""


class WorkerTimeout(WorkerError):
    """The isolated worker exceeded its time budget and was killed."""


class ModelLoadError(AssoRuntimeError):
    """A ``.asso`` package could not be loaded or isolated (fail closed)."""


class InvalidObservationError(AssoRuntimeError):
    """A request observation could not be parsed as a protocol Observation."""
