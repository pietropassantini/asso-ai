"""Official backend: ONNX Runtime, CPU execution provider only (ADR-0007).

The session is built from in-memory bytes (no path, no external data), with
one intra-op and one inter-op thread (1 core per worker, PRD §5), sequential
execution, basic graph optimisations and no memory arena. Only
``CPUExecutionProvider`` is requested, so remote/Azure providers shipped
with the wheel are never used. No custom-op library is ever registered.
"""

from __future__ import annotations

from typing import Any, Final

import numpy as np
import numpy.typing as npt
import onnxruntime as ort

from .errors import InferenceError, ModelError
from .limits import INPUT_NAME, OUTPUT_NAME
from .scoring import Scores, check_scores

PROVIDERS: Final[tuple[str, ...]] = ("CPUExecutionProvider",)


def ort_version() -> str:
    return str(ort.__version__)


def session_options() -> Any:
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    options.enable_cpu_mem_arena = False
    options.log_severity_level = 3
    return options


class OnnxBackend:
    """Scores a conformant graph with ONNX Runtime CPU."""

    name = "onnxruntime"

    def __init__(self, model_bytes: bytes) -> None:
        try:
            self._session: Any = ort.InferenceSession(
                model_bytes, sess_options=session_options(), providers=list(PROVIDERS)
            )
        except Exception as exc:
            raise ModelError(f"ONNX Runtime rejected the model: {exc}") from exc
        if list(self._session.get_providers()) != list(PROVIDERS):
            raise ModelError(f"unexpected execution providers {self._session.get_providers()}")

    def score(self, rows: npt.NDArray[np.float32]) -> Scores:
        try:
            (raw,) = self._session.run([OUTPUT_NAME], {INPUT_NAME: rows})
        except Exception as exc:
            raise InferenceError(f"ONNX Runtime inference failed: {exc}") from exc
        return check_scores(raw, rows.shape[0])
