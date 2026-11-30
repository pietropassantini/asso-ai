"""Runtime budgets and contract constants (ADR-0007, PRD §2 and §5).

The PRD §5 initial budgets (1 core per worker, 512 MiB RAM, 100 ms per
decision, model at most 20 MiB) are *proposals to be measured*; they are the
defaults here and can be tightened per tournament, never silently relaxed by a
package (a manifest may only declare limits at or below these ceilings).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

FORMAT_VERSION: Final[str] = "asso-format-0.1.0"
RUNTIME_VERSION: Final[str] = "asso-runtime-0.1.0"
PIPELINE_VERSION: Final[str] = "asso-pipeline-0.1.0"

MIB: Final[int] = 1024 * 1024

# Parity tolerance NumPy vs ONNX Runtime (CP05 proposal): |a - b| <= ATOL + RTOL * |b|.
PARITY_ATOL: Final[float] = 1e-5
PARITY_RTOL: Final[float] = 1e-4

# ONNX contract.
INPUT_NAME: Final[str] = "features"
OUTPUT_NAME: Final[str] = "scores"
MIN_OPSET: Final[int] = 13
MAX_OPSET: Final[int] = 21
MIN_IR_VERSION: Final[int] = 7
MAX_IR_VERSION: Final[int] = 10

ALLOWED_OPS: Final[frozenset[str]] = frozenset(
    {
        "Add",
        "Concat",
        "Div",
        "Flatten",
        "Gemm",
        "Identity",
        "LeakyRelu",
        "MatMul",
        "Mul",
        "Relu",
        "Reshape",
        "Sigmoid",
        "Squeeze",
        "Sub",
        "Tanh",
        "Unsqueeze",
    }
)
"""Operators of the default ONNX domain both backends implement exactly."""


@dataclass(frozen=True, slots=True)
class RuntimeLimits:
    """Budgets enforced by the loader, the backends and the isolated worker.

    ``max_flops_per_row`` and ``memory_mib`` also bound the *static* cost
    estimate of a graph at ``N = max_candidates`` (rejected before any
    execution). ``reference_time_factor`` is the extra wall-clock allowance
    of the didactic NumPy backend during validation parity (ORT always gets
    the plain decision budget).
    """

    max_archive_bytes: int = 21 * MIB
    max_model_bytes: int = 20 * MIB
    max_text_bytes: int = 256 * 1024
    max_total_uncompressed: int = 21 * MIB
    max_compression_ratio: float = 100.0
    max_entries: int = 5
    max_nodes: int = 512
    max_candidates: int = 4096
    max_flops_per_row: int = 4_000_000
    reference_time_factor: int = 10
    decision_ms: int = 100
    memory_mib: int = 512
    startup_s: float = 60.0

    def __post_init__(self) -> None:
        for name in (
            "max_archive_bytes",
            "max_model_bytes",
            "max_text_bytes",
            "max_total_uncompressed",
            "max_entries",
            "max_nodes",
            "max_candidates",
            "max_flops_per_row",
            "reference_time_factor",
            "decision_ms",
            "memory_mib",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer, got {value!r}")
        if not self.max_compression_ratio > 1.0:
            raise ValueError("max_compression_ratio must be > 1")
        if not self.startup_s > 0:
            raise ValueError("startup_s must be > 0")


DEFAULT_LIMITS: Final[RuntimeLimits] = RuntimeLimits()
