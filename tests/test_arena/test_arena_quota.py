"""Tests for the QuotaManager (Increment 4: API & CP11 Closure).

Tests cover:
- Positive: quota checks pass when under limit
- Negative: quota exceeded when at limit
- Regression: correct counting
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.asso.arena.config import ArenaConfig
from src.asso.arena.errors import QuotaExceeded
from src.asso.arena.quota import QuotaManager


class TestQuotaManager:
    """Tests for QuotaManager."""

    @pytest.fixture()
    def test_config(self) -> ArenaConfig:
        return ArenaConfig(
            max_entrants_per_user=10,
            max_active_entrants_per_user=5,
            max_tournaments_per_user=5,
            max_jobs_per_user=20,
        )

    @pytest.fixture()
    def quota_manager(self, session: AsyncSession, test_config: ArenaConfig) -> QuotaManager:
        return QuotaManager(session, test_config)

    @pytest.mark.asyncio
    async def test_check_entrant_quota_passes(
        self,
        quota_manager: QuotaManager,
    ) -> None:
        """Quota check passes when under limit."""
        check = await quota_manager.check_entrant_quota("test-user")
        assert check.allowed is True
        assert check.used == 0
        assert check.remaining == 10

    @pytest.mark.asyncio
    async def test_check_entrant_quota_exceeded(
        self,
        session: AsyncSession,
        test_config: ArenaConfig,
    ) -> None:
        """Quota check fails when at limit."""
        from src.asso.arena.models import Entrant

        quota_manager = QuotaManager(session, test_config)

        # Create 10 entrants (at limit)
        for i in range(10):
            entrant = Entrant(
                id=f"entrant-{i}",
                user_id="test-user",
                package_sha256=f"hash-{i}",
                package_size_bytes=100,
                package_filename=f"test{i}.asso",
            )
            session.add(entrant)

        await session.flush()

        # Next entrant should fail
        check = await quota_manager.check_entrant_quota("test-user")
        assert check.allowed is False
        assert check.used == 10
        assert check.remaining == 0

        # Ensure raises
        with pytest.raises(QuotaExceeded):
            check.ensure("max_entrants_per_user")

    @pytest.mark.asyncio
    async def test_check_active_entrant_quota(
        self,
        session: AsyncSession,
        test_config: ArenaConfig,
    ) -> None:
        """Active entrant quota check works."""
        from src.asso.arena.models import Entrant, EntrantStatus

        quota_manager = QuotaManager(session, test_config)

        # Create active entrants
        for i in range(5):
            entrant = Entrant(
                id=f"active-entrant-{i}",
                user_id="test-user",
                package_sha256=f"hash-active-{i}",
                package_size_bytes=100,
                package_filename=f"test{i}.asso",
                status=EntrantStatus.ACTIVE,
            )
            session.add(entrant)

        await session.flush()

        check = await quota_manager.check_active_entrant_quota("test-user")
        assert check.used == 5
        assert check.remaining == 0

    @pytest.mark.asyncio
    async def test_check_tournament_quota(
        self,
        quota_manager: QuotaManager,
    ) -> None:
        """Tournament quota check works."""
        check = await quota_manager.check_tournament_quota("test-user")
        assert check.allowed is True
        assert check.used == 0
        assert check.remaining == 5

    @pytest.mark.asyncio
    async def test_check_job_quota(
        self,
        quota_manager: QuotaManager,
    ) -> None:
        """Job quota check works."""
        check = await quota_manager.check_job_quota("test-user")
        assert check.allowed is True
        assert check.used == 0
        assert check.remaining == 20
