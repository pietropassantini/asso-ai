"""Entrant registry: streaming ingestion, atomic persistence, validation.

The upload path streams the archive bytes (counting and hashing without
relying on Content-Length), stores the original bytes in a BYTEA column with
their SHA-256, schedules the strict P05 validation as a **persisted job**
(runner-owned, never a fire-and-forget task on the API session) and writes
the audit event — all in one transaction. Rejection keeps bytes and reason;
activation requires the strict smoke test through the runner.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .audit import AuditService
from .auth import Actor
from .config import ArenaConfig
from .errors import (
    ArchiveTooLarge,
    EntrantNotFound,
    EntrantNotRegistrable,
    HashMismatch,
)
from .job_service import JobService
from .models import Entrant, EntrantStatus, JobType
from .quota import QuotaService

_CHUNK = 64 * 1024
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$")


def validate_label(label: str) -> str:
    """The client label is an identity for the frozen roster (no commas: P10)."""
    if not _LABEL_RE.match(label) or "," in label:
        raise ValueError(
            "label must be 1-128 chars of letters, digits, dots, dashes, spaces "
            "and start alphanumeric; no commas"
        )
    return label


async def stream_to_hash(stream: AsyncIterator[bytes], *, max_bytes: int) -> tuple[bytes, str]:
    """Consume a stream in chunks; return ``(bytes, sha256)`` or ArchiveTooLarge."""
    hasher = hashlib.sha256()
    total = 0
    chunks: list[bytes] = []
    async for chunk in stream:
        total += len(chunk)
        if total > max_bytes:
            raise ArchiveTooLarge(total, max_bytes)
        hasher.update(chunk)
        chunks.append(chunk)
    return b"".join(chunks), hasher.hexdigest()


class EntrantService:
    """Registry operations for uploaded ``.asso`` packages."""

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config
        self._audit = AuditService(session)
        self._quotas = QuotaService(session, config)
        self._jobs = JobService(session, config)

    async def ingest(
        self,
        *,
        actor: Actor,
        edition_id: str,
        label: str,
        stream: AsyncIterator[bytes],
        correlation_id: str | None = None,
    ) -> tuple[Entrant, bool]:
        """Ingest one archive: bytes, record, validation job and audit atomically.

        Returns ``(entrant, created)``; an already-known hash is idempotent
        (``created=False``) and reuses the existing record.
        """
        label = validate_label(label)
        package_bytes, sha256 = await stream_to_hash(
            stream, max_bytes=self._config.max_archive_bytes
        )
        existing = await self._find_by_hash(sha256)
        if existing is not None:
            return await self._duplicate(existing, actor, edition_id, correlation_id)

        await self._quotas.check_entrant_ingestion(actor, len(package_bytes))
        # Validation capacity is a shared quota too: pending/claimed validation
        # jobs count, so the third upload waits for the runner (review CI fix).
        await self._quotas.check_concurrent_validations()

        entrant = Entrant(
            edition_id=edition_id,
            owner_principal_id=actor.id,
            label=label,
            package_bytes=package_bytes,
            package_sha256=sha256,
            package_size_bytes=len(package_bytes),
            status=EntrantStatus.PENDING_VALIDATION,
        )
        try:
            # Savepoint: two concurrent uploads of the same package both pass the
            # lookup above; the loser hits the unique hash constraint and must be
            # idempotent like any other duplicate, never a 500 (P13 review B2).
            async with self._session.begin_nested():
                self._session.add(entrant)
                await self._session.flush()
        except IntegrityError:
            winner = await self._find_by_hash(sha256)
            if winner is None:
                raise
            return await self._duplicate(winner, actor, edition_id, correlation_id)

        job = await self._jobs.enqueue(
            actor=actor,
            job_type=JobType.VALIDATION,
            entity_id=entrant.id,
            snapshot_digest=sha256,
            edition_id=edition_id,
        )
        await self._audit.record(
            actor=actor,
            action="entrant.ingest",
            resource_type="entrant",
            resource_id=entrant.id,
            edition_id=edition_id,
            correlation_id=correlation_id,
            detail={
                "package_sha256": sha256,
                "size": len(package_bytes),
                "label": label,
                "validation_job_id": job.id,
            },
        )
        return entrant, True

    async def _duplicate(
        self, existing: Entrant, actor: Actor, edition_id: str, correlation_id: str | None
    ) -> tuple[Entrant, bool]:
        await self._audit.record(
            actor=actor,
            action="entrant.ingest.duplicate",
            resource_type="entrant",
            resource_id=existing.id,
            edition_id=edition_id,
            correlation_id=correlation_id,
            detail={
                "package_sha256": existing.package_sha256,
                "size": existing.package_size_bytes,
            },
        )
        return existing, False

    async def apply_validation_result(
        self,
        *,
        actor: Actor,
        entrant_id: str,
        valid: bool,
        manifest: dict[str, Any] | None = None,
        reason: str | None = None,
        job_id: str | None = None,
    ) -> Entrant:
        """Apply the runner's strict validation outcome (same transaction as finalize)."""
        entrant = await self.get_entrant(entrant_id)
        if valid:
            entrant.status = EntrantStatus.ACTIVE
            if manifest is not None:
                entrant.manifest_name = str(manifest.get("name", ""))
                entrant.input_dim = manifest.get("input_dim")
                entrant.output_rank = manifest.get("output_rank")
                entrant.opset = manifest.get("opset")
            entrant.rejection_reason = None
            from .database import utcnow  # local import avoids cycle at module load

            entrant.validated_at = utcnow()
        else:
            entrant.status = EntrantStatus.REJECTED
            entrant.rejection_reason = reason or "strict validation failed"
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="entrant.validation_result",
            resource_type="entrant",
            resource_id=entrant.id,
            edition_id=entrant.edition_id,
            outcome="success" if valid else "rejected",
            detail={"valid": valid, "reason": reason, "job_id": job_id},
        )
        return entrant

    async def load_package(self, entrant_id: str) -> tuple[bytes, Entrant]:
        """Load stored bytes for a race, re-verifying the SHA-256 first."""
        entrant = await self.get_entrant(entrant_id)
        data = bytes(entrant.package_bytes)
        digest = hashlib.sha256(data).hexdigest()
        if digest != entrant.package_sha256:
            raise HashMismatch(entrant_id)
        return data, entrant

    async def archive(self, *, actor: Actor, entrant_id: str) -> Entrant:
        """Logical archive (admin); the record and bytes stay for audit."""
        entrant = await self.get_entrant(entrant_id)
        entrant.status = EntrantStatus.ARCHIVED
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="entrant.archive",
            resource_type="entrant",
            resource_id=entrant.id,
            edition_id=entrant.edition_id,
        )
        return entrant

    async def suspend(self, *, actor: Actor, entrant_id: str, reason: str) -> Entrant:
        entrant = await self.get_entrant(entrant_id)
        entrant.status = EntrantStatus.SUSPENDED
        entrant.rejection_reason = reason
        await self._session.flush()
        await self._audit.record(
            actor=actor,
            action="entrant.suspend",
            resource_type="entrant",
            resource_id=entrant.id,
            edition_id=entrant.edition_id,
            detail={"reason": reason},
        )
        return entrant

    async def get_entrant(self, entrant_id: str) -> Entrant:
        result = await self._session.execute(select(Entrant).where(Entrant.id == entrant_id))
        entrant = result.scalar_one_or_none()
        if entrant is None:
            raise EntrantNotFound(entrant_id)
        return entrant

    async def list_entrants(
        self,
        *,
        edition_id: str,
        status: EntrantStatus | None = None,
        owner_principal_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Entrant]:
        query = select(Entrant).where(Entrant.edition_id == edition_id)
        if status is not None:
            query = query.where(Entrant.status == status)
        if owner_principal_id is not None:
            query = query.where(Entrant.owner_principal_id == owner_principal_id)
        query = query.order_by(Entrant.created_at, Entrant.id).limit(limit).offset(offset)
        return list((await self._session.execute(query)).scalars().all())

    async def ensure_registrable(self, entrant: Entrant) -> None:
        """Entrants must be active (not rejected/suspended/archived) to enroll."""
        if entrant.status != EntrantStatus.ACTIVE:
            raise EntrantNotRegistrable(entrant.id, f"status is {entrant.status.value}")

    async def _find_by_hash(self, sha256: str) -> Entrant | None:
        result = await self._session.execute(
            select(Entrant).where(Entrant.package_sha256 == sha256)
        )
        return result.scalar_one_or_none()


__all__ = ["EntrantService", "stream_to_hash", "validate_label"]
