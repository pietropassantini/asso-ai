"""Tests for the TournamentRunner (Increment 2: Queue & Tournament).

Tests cover:
- Positive: runner starts, processes jobs, stops
- Negative: job execution errors
- Regression: isolation detection, worker creation
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.asso.arena.config import ArenaConfig
from src.asso.arena.runner import (
    IsolatedWorker,
    MatchResult,
    RunnerConfig,
    TournamentRunner,
)


class TestTournamentRunner:
    """Tests for TournamentRunner."""

    @pytest.fixture()
    def test_config(self) -> ArenaConfig:
        return ArenaConfig()

    @pytest.fixture()
    def runner_config(self) -> RunnerConfig:
        return RunnerConfig(
            worker_id="test-worker",
            poll_interval=0.1,
            max_concurrent_jobs=1,
            strict_isolation=False,
            isolation_available=False,
        )

    @pytest.fixture()
    def runner(
        self, session: AsyncSession, test_config: ArenaConfig, runner_config: RunnerConfig
    ) -> TournamentRunner:
        return TournamentRunner(
            session_factory=lambda: session,
            config=test_config,
            runner_config=runner_config,
        )

    @pytest.mark.asyncio
    async def test_runner_initialization(
        self, runner: TournamentRunner
    ) -> None:
        """Runner initializes with correct configuration."""
        assert runner._runner_config.worker_id == "test-worker"
        assert runner._running is False
        assert runner._jobs_processed == 0
        assert runner._jobs_failed == 0

    @pytest.mark.asyncio
    async def test_runner_stop(
        self, runner: TournamentRunner
    ) -> None:
        """Runner can be stopped."""
        runner._running = True
        await runner.stop()
        assert runner._running is False

    @pytest.mark.asyncio
    async def test_execute_in_process(
        self, session: AsyncSession, test_config: ArenaConfig, runner_config: RunnerConfig
    ) -> None:
        """In-process execution returns a result."""
        runner = TournamentRunner(
            session_factory=lambda: session,
            config=test_config,
            runner_config=RunnerConfig(
                worker_id="test-worker",
                poll_interval=0.1,
                strict_isolation=False,
                isolation_available=False,
            ),
        )

        # Create mock job and claim
        mock_job = MagicMock()
        mock_job.id = "job-1"
        mock_job.tournament_id = "tournament-1"
        mock_job.entrant_id = "entrant-1"
        mock_job.opponent_entrant_id = "entrant-2"
        mock_job.round_number = 1
        mock_job.seed = 42

        mock_claim = MagicMock()
        mock_claim.finalizer_token = "token-1"

        result = await runner._execute_in_process(mock_job, mock_claim)
        assert isinstance(result, MatchResult)
        assert result.score_entrant == pytest.approx(0.5)
        assert result.score_opponent == pytest.approx(0.5)

    @pytest.mark.asyncio
    async def test_execute_isolated_raises_when_no_python(
        self, session: AsyncSession, test_config: ArenaConfig
    ) -> None:
        """Isolated execution raises IsolationUnavailable when python not found."""
        runner = TournamentRunner(
            session_factory=lambda: session,
            config=test_config,
            runner_config=RunnerConfig(
                worker_id="test-worker",
                strict_isolation=True,
                isolation_available=True,
            ),
        )

        mock_job = MagicMock()
        mock_job.id = "job-1"
        mock_job.tournament_id = "tournament-1"
        mock_job.entrant_id = "entrant-1"
        mock_job.opponent_entrant_id = "entrant-2"
        mock_job.round_number = 1
        mock_job.seed = 42

        mock_claim = MagicMock()
        mock_claim.finalizer_token = "token-1"

        # Patch asyncio.create_subprocess_exec to raise FileNotFoundError
        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_exec.side_effect = FileNotFoundError()

            with pytest.raises(Exception):  # IsolationUnavailable
                await runner._execute_isolated(mock_job, mock_claim)


class TestMatchResult:
    """Tests for MatchResult."""

    def test_match_result_creation(self) -> None:
        """MatchResult can be created with all fields."""
        result = MatchResult(
            score_entrant=0.7,
            score_opponent=0.3,
            decision_time_ms=150.0,
            memory_used_mib=128,
        )
        assert result.score_entrant == 0.7
        assert result.score_opponent == 0.3
        assert result.decision_time_ms == 150.0
        assert result.memory_used_mib == 128
        assert result.error is None

    def test_match_result_with_error(self) -> None:
        """MatchResult can include an error message."""
        result = MatchResult(
            score_entrant=0.0,
            score_opponent=0.0,
            decision_time_ms=0.0,
            memory_used_mib=None,
            error="Inference failed",
        )
        assert result.error == "Inference failed"
        assert result.score_entrant == 0.0


class TestIsolatedWorker:
    """Tests for IsolatedWorker."""

    @pytest.mark.asyncio
    async def test_isolated_worker_main_success(self) -> None:
        """Isolated worker main returns success result."""
        # The isolated worker writes to stdout
        result = await IsolatedWorker.main(
            job_id="job-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_id="entrant-2",
            round="1",
            seed="42",
            finalizer_token="token-1",
            database_url="sqlite:///:memory:",
        )
        # Should not raise
        assert result is None
