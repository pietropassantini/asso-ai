"""``inspect`` and ``validate`` of ``.asso`` packages (CP05).

- :func:`inspect_package`: structural load (archive, checksums, manifest,
  pipeline, graph conformance and static cost bound) and a JSON-able
  summary; **no model execution**.
- :func:`validate_package`: everything in ``inspect`` plus, on seeded
  development positions, (1) NumPy-reference vs ONNX Runtime parity within
  ``|np - ort| <= 1e-5 + 1e-4 * |ort|``, (2) finite, correctly shaped
  scores and (3) a full hand played legally through the SDK adapter.
  Every execution of the untrusted graph — both parity sides and the play —
  happens in contained :class:`~asso.runtime.worker.IsolatedScorer`
  processes (review B1) under the **effective budget** (review B2): the
  stricter of the runtime limits and the manifest declaration
  (``decision_ms``, ``memory_mib``); an explicit ``timeout_ms`` may only
  tighten it. The NumPy reference gets ``reference_time_factor`` times the
  decision budget; ONNX Runtime gets exactly the decision budget.

Strict isolation is the default; ``strict=False`` is an explicit diagnostic
mode (e.g. on Windows, which has no unprivileged native no-egress boundary)
and its reports are marked ``"certified": false``. Declared metadata is
echoed with ``"certified": false`` too: a declaration is never a certified
result (PRD §2).

:func:`parity` is the trusted, in-process variant for learners' own models
(didactic use); it must not be used on untrusted packages.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from asso.engine import apply_action, deal_hand, legal_actions
from asso.protocol import Observation, PublicMove, observe
from asso.sdk import AgentError, BaselineRandom, MultiAgentAdapter, verify_record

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
from .sandbox import IsolationPolicy
from .scoring import Scorer, check_rows, model_factory, select_index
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


def compare_scorers(
    package: AssoPackage,
    observations: Sequence[Observation],
    reference: Scorer,
    official: Scorer,
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> ParityReport:
    """Parity of two scorers (NumPy reference vs ORT) on every candidate batch."""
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


def parity(
    package: AssoPackage,
    observations: Sequence[Observation],
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> ParityReport:
    """**Trusted, in-process** parity (didactic). Never call it on untrusted packages."""
    reference = NumpyBackend(load_model(package.model_bytes, limits))
    official = OnnxBackend(package.model_bytes)
    return compare_scorers(package, observations, reference, official, limits)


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
            "static_cost": {
                "rows": package.graph.cost_rows,
                "peak_bytes": package.graph.peak_bytes,
                "flops": package.graph.flops,
            },
        },
        "limits": dict(manifest.raw["limits"]),
        "declared": {"certified": False, "values": dict(manifest.declared)},
    }


def inspect_package(
    source: str | Path | bytes, limits: RuntimeLimits = DEFAULT_LIMITS
) -> dict[str, Any]:
    """Load structurally and summarise (raises :class:`AssoRuntimeError` if invalid)."""
    return summary(load_package(source, limits))


@dataclass(frozen=True, slots=True)
class Budget:
    """Effective budget: the stricter of runtime limits, manifest and override."""

    decision_ms: int
    memory_mib: int
    sources: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_ms": self.decision_ms,
            "memory_mib": self.memory_mib,
            "sources": dict(self.sources),
        }


def effective_budget(
    package: AssoPackage, limits: RuntimeLimits, timeout_ms: int | None = None
) -> Budget:
    """Apply the stricter time/memory limits; an override can only tighten (else ValueError)."""
    manifest = package.manifest
    decision = min(limits.decision_ms, manifest.decision_ms)
    decision_src = "runtime" if limits.decision_ms <= manifest.decision_ms else "manifest"
    if timeout_ms is not None:
        if timeout_ms < 1:
            raise ValueError("timeout_ms must be >= 1")
        if timeout_ms > decision:
            raise ValueError(
                f"timeout_ms {timeout_ms} would relax the effective budget {decision} ms"
            )
        if timeout_ms < decision:
            decision, decision_src = timeout_ms, "override"
    memory = min(limits.memory_mib, manifest.memory_mib)
    memory_src = "runtime" if limits.memory_mib <= manifest.memory_mib else "manifest"
    return Budget(decision, memory, {"decision_ms": decision_src, "memory_mib": memory_src})


@dataclass(slots=True)
class ValidationReport:
    valid: bool
    certified: bool = False
    errors: list[str] = field(default_factory=list)
    package: dict[str, Any] | None = None
    budget: dict[str, Any] | None = None
    isolation: dict[str, Any] | None = None
    parity: dict[str, Any] | None = None
    play: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "runtime_version": RUNTIME_VERSION,
            "onnxruntime": ort_version(),
            "valid": self.valid,
            "certified": self.certified,
            "errors": list(self.errors),
            "package": self.package,
            "budget": self.budget,
            "isolation": self.isolation,
            "parity": self.parity,
            "play": self.play,
        }


def validate_package(
    source: str | Path | bytes,
    *,
    seed: int = 0,
    smoke_hands: int = 2,
    timeout_ms: int | None = None,
    strict: bool = True,
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> ValidationReport:
    """Full validation; never raises for an invalid or hostile package (errors are reported)."""
    report = ValidationReport(valid=False)
    try:
        package = load_package(source, limits)
        report.package = summary(package)
        budget = effective_budget(package, limits, timeout_ms)
    except (AssoRuntimeError, ValueError) as exc:
        report.errors.append(f"{type(exc).__name__}: {exc}")
        return report
    report.budget = budget.to_dict()
    policy = IsolationPolicy(strict=strict, memory_mib=budget.memory_mib)
    observations = smoke_observations(seed, smoke_hands)
    decision_s = budget.decision_ms / 1000.0
    workers: list[IsolatedScorer] = []
    try:
        reference = IsolatedScorer(
            package.model_bytes,
            package.pipeline.dim,
            backend="numpy",
            timeout_s=decision_s * limits.reference_time_factor,
            startup_s=limits.startup_s,
            policy=policy,
        )
        workers.append(reference)
        official = IsolatedScorer(
            package.model_bytes,
            package.pipeline.dim,
            backend="onnx",
            timeout_s=decision_s,
            startup_s=limits.startup_s,
            policy=policy,
        )
        workers.append(official)
        report.isolation = {
            "mode": "strict" if strict else "diagnostic",
            "reference": dict(reference.facts),
            "official": dict(official.facts),
        }
        result = compare_scorers(package, observations, reference, official, limits)
        report.parity = result.to_dict()
        if not result.within_tolerance:
            report.errors.append(
                f"parity: NumPy/ONNX differ beyond tolerance (max abs {result.max_abs_diff:.3g})"
            )
        factory = model_factory(package.pipeline, official, max_candidates=limits.max_candidates)
        record = MultiAgentAdapter.clone(factory).play_hand(
            deal_hand(BaselineRandom(seed), hand_number=1)
        )
        report.play = {
            "moves": len(record.action_ids),
            "final_digest": verify_record(record),
            "decision_ms": budget.decision_ms,
            "isolated_pid": official.pid,
        }
        report.certified = reference.certified and official.certified
    except (AssoRuntimeError, AgentError) as exc:
        report.errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        for worker in workers:
            worker.close()
    report.valid = not report.errors
    if not report.valid:
        report.certified = False
    return report
