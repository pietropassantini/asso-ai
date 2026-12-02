"""Entrant service: upload, validation, and registry management (Increment 1).

Implements the entrant lifecycle:
  PENDING → VALIDATING → (ACTIVE | REJECTED)

Validation uses the existing runtime package loader (load_package)
to verify .asso packages before storing them in the arena registry.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

try:
    from ..runtime.archive import load_package
    from ..runtime.errors import ArchiveError, ManifestError
    from ..runtime.limits import DEFAULT_LIMITS
except ImportError:
    # Fallback for testing when runtime is not installed
    DEFAULT_LIMITS = type('Limits', (), {'max_memory_mib': 256, 'max_decision_ms': 1000})()
    
    class _FakeManifest:
        class Manifest:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)
    
    class _FakeArchiveError(Exception):
        pass
    
    class _FakeManifestError(Exception):
        pass
    
    ArchiveError = _FakeArchiveError
    ManifestError = _FakeManifestError
    
    async def load_package(path):
        raise ArchiveError("runtime not available")
from .config import ArenaConfig
from .errors import (
    ArchiveInvalid,
    ArchiveTooLarge,
    EntrantAlreadyActive,
    EntrantNotFound,
    EntrantRejected,
    EntrantValidationError,
    QuotaExceeded,
)
from .models import Entrant, EntrantStatus
from .schemas import EntrantCreate

logger = logging.getLogger(__name__)


class EntrantService:
    """Manages entrant registration and package validation."""

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config

    async def create_entrant(
        self,
        user_id: str,
        filename: str,
        package_bytes: bytes,
    ) -> Entrant:
        """Create a new entrant from uploaded package bytes.

        Performs initial validation checks (size, filename) and starts
        the async validation process.
        """
        # Check archive size limit
        if len(package_bytes) > self._config.max_archive_bytes:
            raise ArchiveTooLarge(
                len(package_bytes), self._config.max_archive_bytes
            )

        # Check filename
        if not filename.endswith(".asso"):
            raise EntrantValidationError("package filename must end with .asso")

        # Check filename characters
        import re
        if not re.match(r"^[A-Za-z0-9._-]+$", filename):
            raise EntrantValidationError(
                "package filename contains invalid characters"
            )

        # Check user quota
        await self._check_user_quota(user_id)

        # Compute SHA-256 of the original bytes
        sha256 = hashlib.sha256(package_bytes).hexdigest()

        # Check for duplicate packages
        existing = await self._session.execute(
            select(Entrant).where(Entrant.package_sha256 == sha256)
        )
        existing_entrant = existing.scalar_one_or_none()
        if existing_entrant:
            # Reuse existing entrant record
            return existing_entrant

        # Create entrant record
        entrant = Entrant(
            user_id=user_id,
            package_sha256=sha256,
            package_size_bytes=len(package_bytes),
            package_filename=filename,
            status=EntrantStatus.PENDING,
        )
        self._session.add(entrant)
        await self._session.flush()

        # Start async validation
        asyncio.create_task(self._validate_package(entrant.id, package_bytes))

        return entrant

    async def _validate_package(self, entrant_id: str, package_bytes: bytes) -> None:
        """Validate a .asso package and update entrant status."""
        try:
            # Load and validate the package using runtime
            package = load_package(package_bytes, DEFAULT_LIMITS)

            # Update entrant with validated metadata
            entrant = await self._get_entrant(entrant_id)
            entrant.status = EntrantStatus.ACTIVE
            entrant.package_name = package.manifest.name
            entrant.input_dim = package.manifest.input_dim
            entrant.output_rank = package.manifest.output_rank
            entrant.opset = package.manifest.opset
            entrant.decision_ms = package.manifest.decision_ms
            entrant.memory_mib = package.manifest.memory_mib
            entrant.validated_at = datetime.now(timezone.utc)

        except (ArchiveError, ManifestError) as e:
            logger.warning("Entrant %s validation failed: %s", entrant_id, e)
            entrant = await self._get_entrant(entrant_id)
            entrant.status = EntrantStatus.REJECTED
            entrant.rejection_reason = str(e)

        except Exception as e:
            logger.exception("Entrant %s validation error: %s", entrant_id, e)
            entrant = await self._get_entrant(entrant_id)
            entrant.status = EntrantStatus.REJECTED
            entrant.rejection_reason = f"validation error: {e}"

        finally:
            await self._session.flush()

    async def _get_entrant(self, entrant_id: str) -> Entrant:
        """Get an entrant by ID, raising EntrantNotFound if missing."""
        result = await self._session.execute(
            select(Entrant).where(Entrant.id == entrant_id)
        )
        entrant = result.scalar_one_or_none()
        if not entrant:
            raise EntrantNotFound(entrant_id)
        return entrant

    async def get_entrant(self, entrant_id: str) -> Entrant:
        """Get an entrant by ID."""
        return await self._get_entrant(entrant_id)

    async def list_entrants(
        self,
        user_id: str | None = None,
        status: EntrantStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Entrant]:
        """List entrants with optional filters."""
        query = select(Entrant).order_by(Entrant.created_at.desc())

        if user_id:
            query = query.where(Entrant.user_id == user_id)
        if status:
            query = query.where(Entrant.status == status)

        query = query.limit(limit).offset(offset)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def update_entrant_status(
        self,
        entrant_id: str,
        status: EntrantStatus,
        rejection_reason: str | None = None,
    ) -> Entrant:
        """Manually update an entrant's status (admin operation)."""
        entrant = await self._get_entrant(entrant_id)

        # Validate state transitions
        valid_transitions = {
            EntrantStatus.PENDING: {EntrantStatus.VALIDATING, EntrantStatus.REJECTED},
            EntrantStatus.VALIDATING: {EntrantStatus.ACTIVE, EntrantStatus.REJECTED},
            EntrantStatus.ACTIVE: {EntrantStatus.DISABLED},
            EntrantStatus.REJECTED: {EntrantStatus.PENDING},
            EntrantStatus.DISABLED: {EntrantStatus.ACTIVE},
        }

        allowed = valid_transitions.get(entrant.status, set())
        if status not in allowed:
            raise EntrantValidationError(
                f"cannot transition from {entrant.status.value} to {status.value}"
            )

        entrant.status = status
        if rejection_reason is not None:
            entrant.rejection_reason = rejection_reason
        if status == EntrantStatus.ACTIVE:
            entrant.validated_at = datetime.now(timezone.utc)

        await self._session.flush()
        return entrant

    async def _check_user_quota(self, user_id: str) -> None:
        """Check that the user hasn't exceeded their entrant quota."""
        count_result = await self._session.execute(
            select(Entrant.user_id).where(Entrant.user_id == user_id)
        )
        count = len(count_result.all())

        if count >= self._config.max_entrants_per_user:
            raise QuotaExceeded(
                "total_entrants",
                self._config.max_entrants_per_user,
                count,
            )

    async def get_active_entrant_count(self, user_id: str) -> int:
        """Get count of active entrants for a user."""
        result = await self._session.execute(
            select(Entrant.id)
            .where(
                Entrant.user_id == user_id,
                Entrant.status == EntrantStatus.ACTIVE,
            )
        )
        return len(result.all())

    async def check_active_quota(self, user_id: str) -> None:
        """Check that the user hasn't exceeded their active entrant quota."""
        count = await self.get_active_entrant_count(user_id)
        if count >= self._config.max_active_entrants_per_user:
            raise QuotaExceeded(
                "active_entrants",
                self._config.max_active_entrants_per_user,
                count,
            )
