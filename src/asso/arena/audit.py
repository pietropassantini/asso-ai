"""Append-only audit trail (ADR-0013).

Every mutation writes a sanitized audit event **in the same transaction**
as the domain change (the service flushes the event on the caller's session
before the transaction commits). Nothing in the arena ever updates or
deletes audit rows.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import TOKEN_PREFIX, Actor
from .database import utcnow
from .models import AuditEvent

_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "token",
        "tokens",
        "password",
        "secret",
        "key",
        "private_key",
        "credentials",
        "authorization",
        "seed",
        "seeds",
        "package_bytes",
        "bytes",
    }
)

_TOKEN_RE = re.compile(re.escape(TOKEN_PREFIX) + r"[A-Za-z0-9_-]{20,}")


def sanitize(value: Any) -> Any:
    """Best-effort recursive redaction of secrets from audit detail values."""
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if str(k).lower() in _SENSITIVE_KEYS else sanitize(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return _TOKEN_RE.sub("[redacted]", value)
    return value


class AuditService:
    """Records sanitized mutation events on the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        *,
        actor: Actor,
        action: str,
        resource_type: str,
        resource_id: str,
        edition_id: str | None = None,
        outcome: str = "success",
        correlation_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            id=str(uuid.uuid4()),
            at=utcnow(),
            actor=str(actor),
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            edition_id=edition_id,
            outcome=outcome,
            correlation_id=correlation_id,
            detail=None if detail is None else sanitize(detail),
        )
        self._session.add(event)
        await self._session.flush()
        return event

    async def record_error(
        self,
        *,
        actor: Actor,
        action: str,
        resource_type: str,
        resource_id: str,
        edition_id: str | None = None,
        error: Exception,
        correlation_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> AuditEvent:
        payload = {"error": f"{type(error).__name__}: {error}"}
        if detail:
            payload.update(detail)
        return await self.record(
            actor=actor,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            edition_id=edition_id,
            outcome="failure",
            correlation_id=correlation_id,
            detail=payload,
        )

    async def list_events(
        self,
        *,
        edition_id: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditEvent], int]:
        query = select(AuditEvent).order_by(AuditEvent.at.desc(), AuditEvent.id.desc())
        count_query = select(func.count(AuditEvent.id))
        if edition_id is not None:
            query = query.where(AuditEvent.edition_id == edition_id)
            count_query = count_query.where(AuditEvent.edition_id == edition_id)
        if action is not None:
            query = query.where(AuditEvent.action == action)
            count_query = count_query.where(AuditEvent.action == action)
        if resource_type is not None:
            query = query.where(AuditEvent.resource_type == resource_type)
            count_query = count_query.where(AuditEvent.resource_type == resource_type)
        items = list(
            (await self._session.execute(query.limit(limit).offset(offset))).scalars().all()
        )
        total = int((await self._session.execute(count_query)).scalar_one())
        return items, total


__all__ = ["AuditService", "sanitize"]
