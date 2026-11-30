"""Embedded latency bench for a ``.asso`` package (P06; no HTTP).

``asso bench`` measures the cost of one decision pipeline — official encoder
(plus the package's declarative pipeline), IPC and the isolated ONNX Runtime
worker — over seeded development positions. It reports **timings only**:
there is no strength claim and no statistical comparison here (the official
paired protocol is P10). The untrusted graph runs exclusively in the P05
isolated worker under the effective budget (ADR-0007); strict isolation is the
default and ``--diagnostic`` results are never certified.
"""

from __future__ import annotations

import time
from typing import Any

from .archive import load_package
from .limits import DEFAULT_LIMITS
from .pipeline import FeaturePipeline
from .sandbox import IsolationPolicy
from .scoring import check_rows, check_scores
from .validate import effective_budget, smoke_observations
from .worker import IsolatedScorer

BENCH_VERSION = "asso-bench-0.1.0"

NOTE = (
    "latency measurement on seeded development positions only; "
    "no strength claim (the official statistical protocol is P10)"
)


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile (0 <= fraction <= 1) of a non-empty sample."""
    if not values:
        raise ValueError("percentile of an empty sample")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in 0..1")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(fraction * len(ordered))))
    return ordered[index]


def _stats(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "count": len(ordered),
        "mean": sum(ordered) / len(ordered),
        "p50": percentile(ordered, 0.50),
        "p95": percentile(ordered, 0.95),
        "max": ordered[-1],
    }


def bench_package(
    package_path: str,
    *,
    observations: int = 64,
    repeats: int = 3,
    seed: int = 0,
    diagnostic: bool = False,
) -> dict[str, Any]:
    """Time encoder + isolated scoring on `observations` seeded positions.

    Raises like the loader/worker (fail closed): an invalid package, a strict
    isolation unavailable on this platform or a worker failure is an error,
    never an empty or fabricated timing report.
    """
    if not isinstance(observations, int) or isinstance(observations, bool) or observations < 1:
        raise ValueError("observations must be an integer >= 1")
    if not isinstance(repeats, int) or isinstance(repeats, bool) or repeats < 1:
        raise ValueError("repeats must be an integer >= 1")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be an integer >= 0")

    package = load_package(package_path)
    budget = effective_budget(package, DEFAULT_LIMITS)
    hands = max(1, (observations + 39) // 40)
    positions = smoke_observations(seed=seed, hands=hands)[:observations]
    if len(positions) < observations:  # pragma: no cover - hands*40 >= observations
        raise ValueError("not enough seeded positions for the requested sample")

    policy = IsolationPolicy(strict=not diagnostic, memory_mib=budget.memory_mib)
    scorer = IsolatedScorer(
        package.model_bytes,
        package.pipeline.dim,
        backend="onnx",
        timeout_s=budget.decision_ms / 1000.0,
        policy=policy,
    )
    pipeline: FeaturePipeline = package.pipeline
    per_observation: list[float] = []
    per_row: list[float] = []
    rows_scored = 0
    try:
        for _ in range(repeats):
            for observation in positions:
                started = time.perf_counter()
                action_ids, rows = pipeline.encode(observation)
                rows = check_rows(rows, pipeline.dim, DEFAULT_LIMITS.max_candidates)
                scores = check_scores(scorer.score(rows), len(action_ids))
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                per_observation.append(elapsed_ms)
                per_row.append(elapsed_ms / rows.shape[0])
                rows_scored += int(rows.shape[0])
                if scores.shape[0] != len(action_ids):  # pragma: no cover - check_scores
                    raise AssertionError("score vector length changed")
    finally:
        scorer.close()

    return {
        "bench_version": BENCH_VERSION,
        "note": NOTE,
        "package": {
            "path": str(package_path),
            "name": package.manifest.name,
            "archive_sha256": package.archive_sha256,
            "model_sha256": package.manifest.model_sha256,
            "pipeline_dim": pipeline.dim,
        },
        "seed": seed,
        "observations": observations,
        "repeats": repeats,
        "rows_scored": rows_scored,
        "backend": "onnx-isolated",
        "budget": budget.to_dict(),
        "isolation": {
            "mode": "diagnostic" if diagnostic or not scorer.certified else "strict",
            "certified": bool(scorer.certified),
            "pid": scorer.pid,
            "facts": dict(scorer.facts),
        },
        "decision_ms": _stats(per_observation),
        "row_ms": _stats(per_row),
    }
