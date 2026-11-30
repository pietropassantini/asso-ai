"""In-memory session store with lazy TTL expiry (no background thread)."""

from __future__ import annotations

import time
from threading import Lock
from typing import Any

from asso.engine import DEFAULT_TARGET_SCORE
from asso.runtime.server_errors import (
    ConflictError,
    IllegalActionError,
    InvalidRequestError,
    NotFoundError,
    QuotaExceededError,
    StateError,
)
from asso.runtime.server_metrics import MetricsRegistry
from asso.runtime.server_quota import Quotas
from asso.runtime.server_sessions import GameSession, SessionError


def _map_session_error(exc: SessionError) -> Exception:
    if exc.code == "invalid_request":
        return InvalidRequestError(exc.message)
    if exc.code == "conflict":
        return ConflictError(exc.message)
    if exc.code in ("illegal_action", "hand_failed", "agent_failed"):
        return IllegalActionError(exc.message)
    if exc.code == "session_corrupt":
        return StateError("session_corrupt", 422, exc.message)
    if exc.code == "hand_incomplete":
        return InvalidRequestError(exc.message)
    # default: keep the session error as-is (it carries a stable code)
    return StateError(exc.code, exc.status, exc.message)


class SessionStore:
    """Holds games by id; enforces the session quota and TTL (lazy, locked)."""

    def __init__(self, quotas: Quotas, metrics: MetricsRegistry | None = None) -> None:
        if not isinstance(quotas, Quotas):
            raise ValueError("quotas must be a Quotas instance")
        self.quotas = quotas
        self.metrics = metrics
        self._sessions: dict[str, GameSession] = {}
        self._lock = Lock()

    # -- internal helpers ──────────────────────────────────────────────────────

    def _reap(self) -> None:
        """Lazy expire and drop every session whose TTL has elapsed."""
        now = time.time()
        ttl = self.quotas.session_ttl_s
        for sid, session in list(self._sessions.items()):
            if now - session.updated_at >= ttl:
                del self._sessions[sid]
                if self.metrics is not None:
                    self.metrics.record_session_expired()

    def _get_locked(self, session_id: str) -> GameSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError(f"session {session_id!r} not found")
        if time.time() - session.updated_at >= self.quotas.session_ttl_s:
            del self._sessions[session_id]
            if self.metrics is not None:
                self.metrics.record_session_expired()
            raise NotFoundError(f"session {session_id!r} has expired")
        return session

    # -- public API ────────────────────────────────────────────────────────────

    def create(
        self,
        seat: int,
        seed: int,
        opponents: dict[int, str],
        *,
        target_score: int = DEFAULT_TARGET_SCORE,
        max_hands: int = 500,
    ) -> GameSession:
        with self._lock:
            self._reap()
            if len(self._sessions) >= self.quotas.max_sessions:
                raise QuotaExceededError(
                    "session quota exceeded: "
                    f"{len(self._sessions)} active >= {self.quotas.max_sessions}"
                )
            try:
                session = GameSession.create(
                    seat=seat,
                    seed=seed,
                    opponents=opponents,
                    target_score=target_score,
                    max_hands=max_hands,
                )
            except SessionError as exc:
                raise _map_session_error(exc) from exc
            self._sessions[session.session_id] = session
            if self.metrics is not None:
                self.metrics.record_session_created()
            return session

    def get(self, session_id: str) -> GameSession:
        with self._lock:
            self._reap()
            return self._get_locked(session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            self._reap()
            return [session.info() for session in self._sessions.values()]

    def destroy(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            self._reap()
            self._get_locked(session_id)
            del self._sessions[session_id]
            if self.metrics is not None:
                self.metrics.record_session_destroyed()
            return {"session_id": session_id, "destroyed": True}

    def reset(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            self._reap()
            session = self._get_locked(session_id)
            try:
                session.reset()
            except SessionError as exc:
                raise _map_session_error(exc) from exc
            info = session.info()
            info["observation"] = session.observation()
            return info

    def active_sessions(self) -> int:
        with self._lock:
            self._reap()
            return len(self._sessions)

    def session_decisions(self, session_id: str) -> int:
        with self._lock:
            self._reap()
            return self._get_locked(session_id).decisions

    def decision_quota_check(self, session: GameSession) -> None:
        """Raise 429 if the session is over its per-session decision quota."""
        if session.decisions >= self.quotas.max_decisions:
            raise QuotaExceededError(
                f"decision quota exceeded: {session.decisions} >= {self.quotas.max_decisions}"
            )

    def decide(self, session_id: str, action_id: str) -> dict[str, Any]:
        """Take one decision on a session; returns info + the new observation."""
        with self._lock:
            self._reap()
            session = self._get_locked(session_id)
            self.decision_quota_check(session)
            try:
                session.take_decision(action_id)
            except SessionError as exc:
                raise _map_session_error(exc) from exc
            info = session.info()
            info["observation"] = session.observation()
            return info
