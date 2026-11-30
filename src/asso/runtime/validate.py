"""``inspect`` and ``validate`` of ``.asso`` packages (CP05).

- :func:`inspect_package`: structural load (archive, checksums, manifest,
  pipeline, graph conformance) and a JSON-able summary; no inference.
- :func:`validate_package`: everything in ``inspect`` plus, on seeded
  development positions, (1) the NumPy reference backend and ONNX Runtime
  agree within the FP32 tolerance ``|np - ort| <= 1e-5 + 1e-4 * |ort|``,
  (2) every score is finite and correctly shaped, and (3) the model plays a
  full hand legally through the SDK adapter, scored by the **isolated
  worker** under the decision time budget.

Declared metadata is echoed under ``declared`` with ``"certified": false``:
a declaration is never a certified result (PRD §2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from asso.engine import apply_action, deal_hand, legal_actions
from asso.protocol import Observation, PublicMove, observe
from asso.sdk import BaselineRandom, MultiAgentAdapter, verify_record

from .archive import AssoPackage, load_package
from .errors import AssoRuntimeError
from .graph import load_model
from .limits import (
    DEFAULT_LIMITS,
    FORMAT_VERSION,
    PARITY_ATOL,
    PARITY_RTOL,
    RUNTIME_VERSION,
    RuntimeLimits,
)
from .numpy_backend import NumpyBackend
from .onnx_backend import OnnxBackend, ort_version
from .scoring import check_rows, model_factory, select_index
from .worker import IsolatedScorer


def smoke_observations(seed: int = 0, hands: int = 2) -> list[Observation]:
    """Observation of the seat in turn at every move of `hands` seeded random hands."""
    rng = BaselineRandom(seed)
    observations: list[Observation] = []
    for hand_number in range(1, hands + 1):
        state = deal_hand(rng, hand_number=hand_number)
        history: list[PublicMove] = []
        while not state.hand.hand_over:
            seat = state.hand.turn
            assert seat is not None
            observations.append(observe(state, seat, history))
            legal = legal_actions(state)
            result = apply_action(state, legal[rng.randrange(len(legal))])
            history.append(PublicMove.from_event(result.event))
            state = result.state
    return observations


@dataclass(frozen=True, slots=True)
class ParityReport:
    observations: int
    rows: int
    max_abs_diff: float
    worst_excess: float
    within_tolerance: bool
    argmax_agreement: float
    atol: float = PARITY_ATOL
    rtol: float = PARITY_RTOL

    def to_dict(self) -> dict[str, Any]:
        return {
            "observations": self.observations,
            "rows": self.rows,
            "max_abs_diff": self.max_abs_diff,
            "worst_excess": self.worst_excess,
            "within_tolerance": self.within_tolerance,
            "argmax_agreement": self.argmax_agreement,
            "atol": self.atol,
            "rtol": self.rtol,
        }


def parity(
    package: AssoPackage,
    observations: list[Observation],
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> ParityReport:
    """Compare NumPy and ONNX Runtime scores on every observation's candidate batch."""
    reference = NumpyBackend(load_model(package.model_bytes, limits))
    official = OnnxBackend(package.model_bytes)
    rows = 0
    max_abs = 0.0
    worst = -np.inf
    agree = 0
    for observation in observations:
        _, features = package.pipeline.encode(observation)
        features = check_rows(features, package.pipeline.dim, limits.max_candidates)
        a = reference.score(features).astype(np.float64)
        b = official.score(features).astype(np.float64)
        diff = np.abs(a - b)
        max_abs = max(max_abs, float(diff.max()))
        worst = max(worst, float((diff - (PARITY_ATOL + PARITY_RTOL * np.abs(b))).max()))
        rows += features.shape[0]
        agree += int(select_index(a.astype(np.float32)) == select_index(b.astype(np.float32)))
    count = len(observations)
    return ParityReport(
        observations=count,
        rows=rows,
        max_abs_diff=max_abs,
        worst_excess=float(worst),
        within_tolerance=bool(worst <= 0.0),
        argmax_agreement=agree / count if count else 1.0,
    )


def summary(package: AssoPackage) -> dict[str, Any]:
    """JSON-able description of a loaded package."""
    manifest = package.manifest
    return {
        "format_version": FORMAT_VERSION,
        "name": manifest.name,
        "archive_sha256": package.archive_sha256,
        "archive_size": package.archive_size,
        "members": [
            {
                "name": m.name,
                "size": m.size,
                "compressed_size": m.compressed_size,
                "sha256": m.sha256,
            }
            for m in package.members
        ],
        "rules_version": manifest.raw["rules_version"],
        "protocol_version": manifest.raw["protocol_version"],
        "encoder": dict(manifest.raw["encoder"]),
        "pipeline_ops": [op["op"] for op in package.pipeline.to_dict()["ops"]],
        "model": {
            "sha256": manifest.model_sha256,
            "precision": "fp32",
            "ir_version": package.graph.ir_version,
            "opset": package.graph.opset,
            "input": manifest.raw["model"]["input"],
            "output": manifest.raw["model"]["output"],
            "nodes": package.graph.nodes,
            "parameters": package.graph.parameters,
            "operators": dict(package.graph.op_counts),
        },
        "limits": dict(manifest.raw["limits"]),
        "declared": {"certified": False, "values": dict(manifest.declared)},
    }


def inspect_package(
    source: str | Path | bytes, limits: RuntimeLimits = DEFAULT_LIMITS
) -> dict[str, Any]:
    """Load structurally and summarise (raises :class:`AssoRuntimeError` if invalid)."""
    return summary(load_package(source, limits))


@dataclass(slots=True)
class ValidationReport:
    valid: bool
    errors: list[str] = field(default_factory=list)
    package: dict[str, Any] | None = None
    parity: dict[str, Any] | None = None
    play: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "runtime_version": RUNTIME_VERSION,
            "onnxruntime": ort_version(),
            "valid": self.valid,
            "errors": list(self.errors),
            "package": self.package,
            "parity": self.parity,
            "play": self.play,
        }


def validate_package(
    source: str | Path | bytes,
    *,
    seed: int = 0,
    smoke_hands: int = 2,
    timeout_ms: int | None = None,
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> ValidationReport:
    """Full validation; never raises for an invalid package (errors are reported)."""
    report = ValidationReport(valid=False)
    try:
        package = load_package(source, limits)
    except AssoRuntimeError as exc:
        report.errors.append(f"{type(exc).__name__}: {exc}")
        return report
    report.package = summary(package)

    try:
        result = parity(package, smoke_observations(seed, smoke_hands), limits)
        report.parity = result.to_dict()
        if not result.within_tolerance:
            report.errors.append(
                f"parity: NumPy/ONNX differ beyond tolerance (max abs {result.max_abs_diff:.3g})"
            )
    except AssoRuntimeError as exc:
        report.errors.append(f"{type(exc).__name__}: {exc}")
        return report

    budget_ms = limits.decision_ms if timeout_ms is None else timeout_ms
    try:
        with IsolatedScorer(
            package.model_bytes,
            package.pipeline.dim,
            timeout_s=budget_ms / 1000.0,
            startup_s=limits.startup_s,
        ) as scorer:
            factory = model_factory(package.pipeline, scorer, max_candidates=limits.max_candidates)
            record = MultiAgentAdapter.clone(factory).play_hand(
                deal_hand(BaselineRandom(seed), hand_number=1)
            )
            report.play = {
                "moves": len(record.action_ids),
                "final_digest": verify_record(record),
                "timeout_ms": budget_ms,
                "isolated_pid": scorer.pid,
            }
    except Exception as exc:  # AgentError wraps runtime failures of the model agent
        report.errors.append(f"play: {type(exc).__name__}: {exc}")
        return report

    report.valid = not report.errors
    return report
