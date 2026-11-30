"""In-memory metrics for the REST server (numbers only, never secrets)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any


class LatencyWindow:
    """Bounded ring of latency samples (ms) for p50/p95/max reporting."""

    def __init__(self, capacity: int = 256) -> None:
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        self.capacity = capacity
        self._samples: deque[float] = deque(maxlen=capacity)

    def add(self, ms: float) -> None:
        self._samples.append(max(0.0, float(ms)))

    def count(self) -> int:
        return len(self._samples)

    def stats(self) -> dict[str, Any]:
        values = list(self._samples)
        if not values:
            return {"count": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
        ordered = sorted(values)
        mean = sum(ordered) / len(ordered)

        def pct(p: float) -> float:
            index = min(len(ordered) - 1, max(0, int(p * len(ordered))))
            return float(ordered[index])

        return {
            "count": len(ordered),
            "mean": mean,
            "p50": pct(0.50),
            "p95": pct(0.95),
            "max": float(ordered[-1]),
        }


@dataclass(slots=True)
class MetricsRegistry:
    """Request/decision/resource counters — numbers only, no scores or hands."""

    requests: int = 0
    errors_by_code: dict[str, int] = field(default_factory=dict)
    sessions_created: int = 0
    sessions_destroyed: int = 0
    sessions_reset: int = 0
    sessions_expired: int = 0
    decisions: int = 0
    observations_scored: int = 0
    batch_latency: LatencyWindow = field(default_factory=LatencyWindow)
    last_reset_latency_s: float = 0.0
    latency: LatencyWindow = field(default_factory=LatencyWindow)

    def record_request(self) -> None:
        self.requests += 1

    def record_error(self, code: str) -> None:
        self.errors_by_code[code] = self.errors_by_code.get(code, 0) + 1

    def record_session_created(self) -> None:
        self.sessions_created += 1

    def record_session_destroyed(self) -> None:
        self.sessions_destroyed += 1

    def record_session_reset(self, latency_s: float) -> None:
        self.sessions_reset += 1
        self.last_reset_latency_s = latency_s

    def record_session_expired(self) -> None:
        self.sessions_expired += 1

    def record_decision(self, latency_ms: float) -> None:
        self.decisions += 1
        self.latency.add(latency_ms)

    def record_observations(self, count: int) -> None:
        self.observations_scored += count

    def record_batch_latency(self, ms: float) -> None:
        self.batch_latency.add(ms)

    def to_dict(self, *, active_sessions: int, quota: dict[str, Any]) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "errors_by_code": dict(sorted(self.errors_by_code.items())),
            "active_sessions": active_sessions,
            "quota": quota,
            "sessions": {
                "created": self.sessions_created,
                "destroyed": self.sessions_destroyed,
                "reset": self.sessions_reset,
                "expired": self.sessions_expired,
                "last_reset_latency_s": self.last_reset_latency_s,
            },
            "decisions": {
                "count": self.decisions,
                "latency_ms": self.latency.stats(),
            },
            "observations_scored": self.observations_scored,
            "batch_latency_ms": self.batch_latency.stats(),
        }
