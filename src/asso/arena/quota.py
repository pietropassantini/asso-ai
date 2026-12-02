"""Quota management for the Arena (ADR-0013, PRD §5).

Tracks per-user quotas for entrants, tournaments, and jobs.
Quotas are enforced at creation time and can be overridden by admin.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import ArenaConfig
from .errors import QuotaExceeded
from .models import Entrant, Job, JobStatus, Tournament

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QuotaCheck:
    """Result of a quota check."""

    allowed: bool
    used: int
    limit: int
    remaining: int

    def ensure(self, quota_name: str) -> None:
        """Raise QuotaExceeded if not allowed."""
        if not self.allowed:
            raise QuotaExceeded(
                quota_name,
                self.limit,
                self.used,
            )


class QuotaManager:
    """Manages per-user quotas for arena resources."""

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config

    async def check_entrant_quota(self, user_id: str) -> QuotaCheck:
        """Check if the user can create another entrant."""
        count = await self._count_entrants(user_id)
        return QuotaCheck(
            allowed=count < self._config.max_entrants_per_user,
            used=count,
            limit=self._config.max_entrants_per_user,
            remaining=max(0, self._config.max_entrants_per_user - count),
        )

    async def check_active_entrant_quota(self, user_id: str) -> QuotaCheck:
        """Check if the user can activate another entrant."""
        count = await self._count_active_entrants(user_id)
        return QuotaCheck(
            allowed=count < self._config.max_active_entrants_per_user,
            used=count,
            limit=self._config.max_active_entrants_per_user,
            remaining=max(0, self._config.max_active_entrants_per_user - count),
        )

    async def check_tournament_quota(self, user_id: str) -> QuotaCheck:
        """Check if the user can create another tournament."""
        count = await self._count_tournaments(user_id)
        return QuotaCheck(
            allowed=count < self._config.max_tournaments_per_user,
            used=count,
            limit=self._config.max_tournaments_per_user,
            remaining=max(0, self._config.max_tournaments_per_user - count),
        )

    async def check_job_quota(self, user_id: str) -> QuotaCheck:
        """Check if the user has outstanding jobs."""
        count = await self._count_user_jobs(user_id)
        return QuotaCheck(
            allowed=count < self._config.max_jobs_per_user,
            used=count,
            limit=self._config.max_jobs_per_user,
            remaining=max(0, self._config.max_jobs_per_user - count),
        )

    async def _count_entrants(self, user_id: str) -> int:
        result = await self._session.execute(
            select(Entrant.id).where(Entrant.user_id == user_id)
        )
        return len(result.all())

    async def _count_active_entrants(self, user_id: str) -> int:
        from .models import EntrantStatus
        result = await self._session.execute(
            select(Entrant.id)
            .where(
                Entrant.user_id == user_id,
                Entrant.status == EntrantStatus.ACTIVE,
            )
        )
        return len(result.all())

    async def _count_tournaments(self, user_id: str) -> int:
        result = await self._session.execute(
            select(Tournament.id).where(Tournament.user_id == user_id)
        )
        return len(result.all())

    async def _count_user_jobs(self, user_id: str) -> int:
        """Count jobs for entrants belonging to a user."""
        result = await self._session.execute(
            select(Job.id)
            .join(Entrant, Job.entrant_id == Entrant.id)
            .where(
                Entrant.user_id == user_id,
                Job.status == JobStatus.PENDING,
            )
        )
        return len(result.all())
