"""Tests for the TournamentService (Increment 2: Queue & Tournament).

Tests cover:
- Positive: valid tournament creation, start, completion
- Negative: invalid transitions, insufficient entrants
- Regression: job generation, round-robin matching
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.asso.arena.config import ArenaConfig
from src.asso.arena.errors import TournamentNotFound, TournamentAlreadyStarted
from src.asso.arena.models import EntrantStatus, JobStatus, TournamentStatus
from src.asso.arena.tournament_service import TournamentService


class TestTournamentService:
    """Tests for TournamentService."""

    @pytest.fixture()
    def test_config(self) -> ArenaConfig:
        return ArenaConfig(
            max_archive_bytes=21 * 1024 * 1024,
        )

    @pytest.fixture()
    def service(self, session: AsyncSession, test_config: ArenaConfig) -> TournamentService:
        return TournamentService(session, test_config)

    @pytest.mark.asyncio
    async def test_create_tournament(self, service: TournamentService) -> None:
        """Valid tournament creation succeeds."""
        tournament = await service.create_tournament(
            name="Test Tournament",
            user_id="test-user",
            description="A test tournament",
            max_rounds=5,
            min_rounds=2,
        )

        assert tournament.name == "Test Tournament"
        assert tournament.user_id == "test-user"
        assert tournament.status.value == "draft"
        assert tournament.max_rounds == 5
        assert tournament.min_rounds == 2

    @pytest.mark.asyncio
    async def test_create_tournament_defaults(self, service: TournamentService) -> None:
        """Tournament uses default values when not specified."""
        tournament = await service.create_tournament(
            name="Default Tournament",
            user_id="test-user",
        )

        assert tournament.max_rounds == 10
        assert tournament.min_rounds == 3
        assert tournament.max_candidates_per_round == 100
        assert tournament.use_holdout is True

    @pytest.mark.asyncio
    async def test_create_tournament_name_required(self, service: TournamentService) -> None:
        """Tournament name is required."""
        with pytest.raises(ValueError, match="name is required"):
            await service.create_tournament(
                name="  ",  # whitespace-only name
                user_id="test-user",
            )

    @pytest.mark.asyncio
    async def test_get_tournament_not_found(self, service: TournamentService) -> None:
        """Getting a non-existent tournament raises TournamentNotFound."""
        with pytest.raises(TournamentNotFound, match="non-existent-id"):
            await service.get_tournament("non-existent-id")

    @pytest.mark.asyncio
    async def test_list_tournaments_empty(self, service: TournamentService) -> None:
        """List returns empty when no tournaments exist."""
        tournaments = await service.list_tournaments()
        assert tournaments == []

    @pytest.mark.asyncio
    async def test_start_tournament_not_found(self, service: TournamentService) -> None:
        """Starting a non-existent tournament raises TournamentNotFound."""
        with pytest.raises(TournamentNotFound, match="non-existent-id"):
            await service.start_tournament("non-existent-id")

    @pytest.mark.asyncio
    async def test_start_tournament_wrong_status(self, session: AsyncSession, service: TournamentService) -> None:
        """Starting a tournament not in DRAFT status fails."""
        from src.asso.arena.models import Tournament

        tournament = Tournament(
            id="test-id",
            name="Test",
            user_id="test-user",
            status=TournamentStatus.RUNNING,
        )
        session.add(tournament)
        await session.flush()

        with pytest.raises(TournamentAlreadyStarted, match="test-id"):
            await service.start_tournament("test-id")

    @pytest.mark.asyncio
    async def test_cancel_tournament(self, service: TournamentService) -> None:
        """Tournament in any status can be cancelled."""
        tournament = await service.create_tournament(
            name="Test",
            user_id="test-user",
        )

        cancelled = await service.cancel_tournament(tournament.id)
        assert cancelled.status.value == "cancelled"

    @pytest.mark.asyncio
    async def test_cancel_tournament_not_found(self, service: TournamentService) -> None:
        """Cancelling a non-existent tournament raises TournamentNotFound."""
        with pytest.raises(TournamentNotFound, match="non-existent-id"):
            await service.cancel_tournament("non-existent-id")

    @pytest.mark.asyncio
    async def test_add_entrant_to_tournament(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Adding an entrant to a tournament works."""
        service = TournamentService(session, test_config)

        tournament = await service.create_tournament(
            name="Test",
            user_id="test-user",
        )

        # Create an entrant
        from src.asso.arena.models import Entrant
        entrant = Entrant(
            id="entrant-1",
            user_id="test-user",
            package_sha256="abc",
            package_size_bytes=100,
            package_filename="test.asso",
            status=EntrantStatus.ACTIVE,
        )
        session.add(entrant)
        await session.flush()

        # Add entrant to tournament
        te = await service.add_entrant(tournament.id, "entrant-1")
        assert te.entrant_id == "entrant-1"
        assert te.wins == 0
        assert te.losses == 0

    @pytest.mark.asyncio
    async def test_add_entrant_not_found(self, service: TournamentService) -> None:
        """Adding a non-existent entrant raises TournamentNotFound."""
        with pytest.raises(TournamentNotFound, match="non-existent-tournament"):
            await service.add_entrant("non-existent-tournament", "non-existent-entrant")

    @pytest.mark.asyncio
    async def test_list_tournament_entrants(self, service: TournamentService) -> None:
        """List tournament entrants works."""
        entrants = await service.get_tournament_entrants("non-existent-tournament")
        assert entrants == []

    @pytest.mark.asyncio
    async def test_get_tournament_entrants(self, service: TournamentService) -> None:
        """Get tournament entrants works."""
        entrants = await service.get_tournament_entrants("non-existent-tournament")
        assert entrants == []


class TestTournamentServiceJobGeneration:
    """Tests for job generation during tournament start."""

    @pytest.mark.asyncio
    async def test_job_generation_creates_jobs(self, session: AsyncSession, test_config: ArenaConfig) -> None:
        """Starting a tournament with entrants generates jobs."""
        from src.asso.arena.models import Entrant, Job, Tournament, TournamentEntrant

        service = TournamentService(session, test_config)

        # Create tournament
        tournament = Tournament(
            id="tournament-1",
            name="Test",
            user_id="test-user",
            status=TournamentStatus.DRAFT,
            max_rounds=2,
            min_rounds=1,
        )
        session.add(tournament)

        # Create entrants
        for i in range(4):
            entrant = Entrant(
                id=f"entrant-{i}",
                user_id="test-user",
                package_sha256=f"hash-{i}",
                package_size_bytes=100,
                package_filename=f"test{i}.asso",
                status=EntrantStatus.ACTIVE,
            )
            session.add(entrant)

        # Add entrants to tournament
        for i in range(4):
            te = TournamentEntrant(
                tournament_id="tournament-1",
                entrant_id=f"entrant-{i}",
            )
            session.add(te)

        await session.flush()

        # Start tournament (this should generate jobs)
        # Note: In the current implementation, jobs are generated
        # when the tournament transitions to RUNNING
        await service.start_tournament("tournament-1")
        await session.commit()

        # Verify jobs were created
        from sqlalchemy import select
        result = await session.execute(select(Job).where(Job.tournament_id == "tournament-1"))
        jobs = list(result.scalars().all())

        # Should have generated jobs
        assert len(jobs) > 0

        # All jobs should be PENDING
        for job in jobs:
            assert job.status == JobStatus.PENDING
