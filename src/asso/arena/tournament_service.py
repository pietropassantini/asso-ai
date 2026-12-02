"""Tournament service: CRUD, entrant management, and execution lifecycle (Increment 2).

Manages the tournament lifecycle:
  DRAFT → OPEN → RUNNING → COMPLETED
  (any state → CANCELLED)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import ArenaConfig
from .errors import (
    EntrantNotFound,
    TournamentAlreadyStarted,
    TournamentConflict,
    TournamentNotFound,
)
from .models import (
    Entrant,
    EntrantStatus,
    Job,
    JobStatus,
    Tournament,
    TournamentEntrant,
    TournamentStatus,
)
from .schemas import TournamentCreate

logger = logging.getLogger(__name__)


class TournamentService:
    """Manages tournament creation, entrant assignment, and execution."""

    def __init__(self, session: AsyncSession, config: ArenaConfig) -> None:
        self._session = session
        self._config = config

    async def create_tournament(
        self,
        name: str,
        user_id: str,
        description: str | None = None,
        max_rounds: int = 10,
        min_rounds: int = 3,
        max_candidates_per_round: int = 100,
        use_holdout: bool = True,
        strict_isolation: bool = True,
    ) -> Tournament:
        """Create a new tournament in DRAFT status."""
        # Validate name
        if not name or not name.strip():
            raise ValueError("name is required")

        # Check user quota
        count_result = await self._session.execute(
            select(Tournament).where(Tournament.user_id == user_id)
        )
        count = len(count_result.scalars().all())
        if count >= self._config.max_tournaments_per_user:
            raise TournamentConflict(
                f"quota exceeded: {count} >= {self._config.max_tournaments_per_user}"
            )

        tournament = Tournament(
            name=name,
            description=description,
            user_id=user_id,
            max_rounds=max_rounds,
            min_rounds=min_rounds,
            max_candidates_per_round=max_candidates_per_round,
            use_holdout=use_holdout,
            strict_isolation=strict_isolation,
        )
        self._session.add(tournament)
        await self._session.flush()
        return tournament

    async def get_tournament(self, tournament_id: str) -> Tournament:
        """Get a tournament by ID."""
        result = await self._session.execute(
            select(Tournament).where(Tournament.id == tournament_id)
        )
        tournament = result.scalar_one_or_none()
        if not tournament:
            raise TournamentNotFound(tournament_id)
        return tournament

    async def list_tournaments(
        self,
        user_id: str | None = None,
        status: TournamentStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Tournament]:
        """List tournaments with optional filters."""
        query = select(Tournament).order_by(Tournament.created_at.desc())

        if user_id:
            query = query.where(Tournament.user_id == user_id)
        if status:
            query = query.where(Tournament.status == status)

        query = query.limit(limit).offset(offset)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def add_entrant(
        self, tournament_id: str, entrant_id: str
    ) -> TournamentEntrant:
        """Add an entrant to a tournament.

        The entrant must be ACTIVE. The tournament must be in DRAFT or OPEN status.
        """
        tournament = await self.get_tournament(tournament_id)

        if tournament.status in (TournamentStatus.RUNNING, TournamentStatus.COMPLETED):
            raise TournamentAlreadyStarted(tournament_id)

        # Get and validate entrant
        entrant_result = await self._session.execute(
            select(Entrant).where(Entrant.id == entrant_id)
        )
        entrant = entrant_result.scalar_one_or_none()
        if not entrant:
            raise EntrantNotFound(entrant_id)
        if entrant.status != EntrantStatus.ACTIVE:
            raise TournamentConflict(
                f"entrant {entrant_id} is not active (status={entrant.status.value})"
            )

        # Check for duplicate entrant in tournament
        existing = await self._session.execute(
            select(TournamentEntrant).where(
                TournamentEntrant.tournament_id == tournament_id,
                TournamentEntrant.entrant_id == entrant_id,
            )
        )
        if existing.scalar_one_or_none():
            raise TournamentConflict(
                f"entrant {entrant_id} already added to tournament {tournament_id}"
            )

        # Check that entrant is not already in another running tournament
        running_result = await self._session.execute(
            select(TournamentEntrant)
            .join(Tournament)
            .where(
                TournamentEntrant.entrant_id == entrant_id,
                Tournament.status == TournamentStatus.RUNNING,
            )
        )
        if running_result.scalar_one_or_none():
            raise TournamentConflict(
                f"entrant {entrant_id} is already in a running tournament"
            )

        te = TournamentEntrant(
            tournament_id=tournament_id,
            entrant_id=entrant_id,
        )
        self._session.add(te)
        await self._session.flush()
        return te

    async def start_tournament(self, tournament_id: str) -> Tournament:
        """Start a tournament: set status to RUNNING and generate jobs."""
        tournament = await self.get_tournament(tournament_id)

        if tournament.status != TournamentStatus.DRAFT:
            raise TournamentAlreadyStarted(tournament_id)

        tournament.status = TournamentStatus.RUNNING
        tournament.started_at = datetime.now(timezone.utc)
        await self._session.flush()

        # Generate initial jobs (matches between pairs of entrants)
        await self._generate_jobs(tournament_id)

        return tournament

    async def cancel_tournament(self, tournament_id: str) -> Tournament:
        """Cancel a tournament (only if not yet started)."""
        tournament = await self.get_tournament(tournament_id)

        if tournament.status == TournamentStatus.RUNNING:
            # Mark running jobs as cancelled
            await self._session.execute(
                Job.update()
                .where(
                    Job.tournament_id == tournament_id,
                    Job.status.in_([JobStatus.PENDING, JobStatus.CLAIMED]),
                )
                .values(status=JobStatus.CANCELLED)
            )

        tournament.status = TournamentStatus.CANCELLED
        tournament.completed_at = datetime.now(timezone.utc)
        await self._session.flush()
        return tournament

    async def complete_tournament(self, tournament_id: str) -> Tournament:
        """Mark a tournament as completed and determine the winner."""
        tournament = await self.get_tournament(tournament_id)

        # Calculate winner (highest total score)
        result = await self._session.execute(
            select(TournamentEntrant)
            .where(TournamentEntrant.tournament_id == tournament_id)
            .order_by(TournamentEntrant.total_score.desc())
        )
        entrants = result.scalars().all()

        if entrants:
            tournament.winner_entrant_id = entrants[0].entrant_id
            # Assign ranks
            for i, te in enumerate(entrants):
                te.rank = i + 1

        tournament.status = TournamentStatus.COMPLETED
        tournament.completed_at = datetime.now(timezone.utc)
        await self._session.flush()
        return tournament

    async def _generate_jobs(self, tournament_id: str) -> None:
        """Generate match jobs between pairs of entrants."""
        result = await self._session.execute(
            select(TournamentEntrant)
            .where(TournamentEntrant.tournament_id == tournament_id)
        )
        entrants = result.scalars().all()

        if len(entrants) < 2:
            return

        # Generate round-robin matches (first min_rounds rounds)
        min_rounds = 0
        tournament = await self.get_tournament(tournament_id)
        min_rounds = tournament.min_rounds

        match_count = 0
        for round_num in range(1, min_rounds + 1):
            for i, te1 in enumerate(entrants):
                for j, te2 in enumerate(entrants):
                    if i >= j:
                        continue

                    # Create two jobs (A vs B and B vs A)
                    for entrant, opponent in [
                        (te1.entrant_id, te2.entrant_id),
                        (te2.entrant_id, te1.entrant_id),
                    ]:
                        job = Job(
                            tournament_id=tournament_id,
                            entrant_id=entrant,
                            opponent_entrant_id=opponent,
                            round_number=round_num,
                            seed=match_count,
                            status=JobStatus.PENDING,
                        )
                        self._session.add(job)
                        match_count += 1

        await self._session.flush()
        tournament.total_jobs = match_count
        await self._session.flush()

    async def get_tournament_entrants(self, tournament_id: str) -> list[TournamentEntrant]:
        """Get all entrants in a tournament."""
        result = await self._session.execute(
            select(TournamentEntrant)
            .where(TournamentEntrant.tournament_id == tournament_id)
            .order_by(TournamentEntrant.rank)
        )
        return list(result.scalars().all())

    async def get_tournament_stats(self, tournament_id: str) -> dict[str, Any]:
        """Get tournament statistics."""
        tournament = await self.get_tournament(tournament_id)

        result = await self._session.execute(
            select(func.count(Job.id))
            .where(Job.tournament_id == tournament_id)
        )
        total_jobs = result.scalar() or 0

        result = await self._session.execute(
            select(func.count(Job.id))
            .where(
                Job.tournament_id == tournament_id,
                Job.status == JobStatus.COMPLETED,
            )
        )
        completed_jobs = result.scalar() or 0

        return {
            "tournament_id": tournament_id,
            "status": tournament.status.value,
            "total_jobs": total_jobs,
            "completed_jobs": completed_jobs,
            "total_rounds_played": tournament.total_rounds_played,
        }
