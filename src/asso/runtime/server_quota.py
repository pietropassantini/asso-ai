"""Server-wide quotas for the REST layer (fail-closed, never a silent fallback)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Quotas:
    """Bounds enforced per request/session in the REST server."""

    max_sessions: int = 8
    max_decisions: int = 2000
    max_request_body_bytes: int = 1_000_000
    max_observations: int = 32
    session_ttl_s: float = 3600.0
    body_timeout_s: float = 5.0

    def __post_init__(self) -> None:
        if self.max_sessions < 1:
            raise ValueError("max_sessions must be >= 1")
        if self.max_decisions < 1:
            raise ValueError("max_decisions must be >= 1")
        if self.max_request_body_bytes < 1:
            raise ValueError("max_request_body_bytes must be >= 1")
        if self.max_observations < 1:
            raise ValueError("max_observations must be >= 1")
        if self.session_ttl_s < 0.0:
            raise ValueError("session_ttl_s must be >= 0")
        if self.body_timeout_s <= 0.0:
            raise ValueError("body_timeout_s must be > 0")

    def to_dict(self) -> dict[str, object]:
        return {
            "max_sessions": self.max_sessions,
            "max_decisions": self.max_decisions,
            "max_request_body_bytes": self.max_request_body_bytes,
            "max_observations": self.max_observations,
            "session_ttl_s": self.session_ttl_s,
            "body_timeout_s": self.body_timeout_s,
        }
