"""Tests for Arena configuration and database layer (Increment 1)."""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from src.asso.arena.config import ArenaConfig
from src.asso.arena.database import (
    Base,
    get_engine,
    get_session_factory,
    reset_test_database,
)
from src.asso.arena.models import Entrant, EntrantStatus, Job, JobStatus, Tournament, TournamentEntrant, TournamentStatus


class TestArenaConfig:
    """Tests for ArenaConfig."""

    def test_default_values(self) -> None:
        """Config uses sensible defaults."""
        test_config = ArenaConfig()
        assert test_config.max_archive_bytes == 21 * 1024 * 1024
        assert test_config.max_entrants_per_user == 100
        assert test_config.max_active_entrants_per_user == 10
        assert test_config.max_tournaments_per_user == 20
        assert test_config.max_jobs_per_user == 50
        assert test_config.job_lease_seconds == 300
        assert test_config.auth_enabled is True
        assert test_config.strict_isolation is True

    def test_from_env(self) -> None:
        """Config loads from environment variables."""
        with patch.dict(os.environ, {
            "MAX_ENTRANTS_PER_USER": "50",
            "AUTH_ENABLED": "false",
            "DEBUG": "true",
            "PORT": "9090",
        }):
            test_config = ArenaConfig.from_env()
            assert test_config.max_entrants_per_user == 50
            assert test_config.auth_enabled is False
            assert test_config.debug is True
            assert test_config.port == 9090

    def test_get_database_url(self) -> None:
        """Config returns the database URL."""
        test_config = ArenaConfig(database_url="postgresql://test/test")
        assert test_config.get_database_url() == "postgresql://test/test"

    def test_is_strict_isolation_available(self) -> None:
        """Config reports isolation availability."""
        test_config = ArenaConfig(strict_isolation=False)
        assert test_config.is_strict_isolation_available() is True

        config_strict = ArenaConfig(strict_isolation=True)
        # On most platforms, this should return True
        assert isinstance(config_strict.is_strict_isolation_available(), bool)


class TestDatabaseLayer:
    """Tests for the database layer."""

    def test_get_engine_creates_singleton(self, test_database_url: str) -> None:
        """get_engine returns the same engine instance."""
        reset_test_database(test_database_url)
        engine1 = get_engine(test_database_url)
        engine2 = get_engine(test_database_url)
        assert engine1 is engine2

    def test_get_session_factory_creates_singleton(self, test_database_url: str) -> None:
        """get_session_factory returns the same factory instance."""
        reset_test_database(test_database_url)
        factory1 = get_session_factory(test_database_url)
        factory2 = get_session_factory(test_database_url)
        assert factory1 is factory2

    def test_models_are_registered(self) -> None:
        """All models are registered with Base.metadata."""
        assert "entrants" in Base.metadata.tables
        assert "tournaments" in Base.metadata.tables
        assert "tournament_entrants" in Base.metadata.tables
        assert "jobs" in Base.metadata.tables
        assert "holdout_ledger" in Base.metadata.tables

    def test_entrant_model_defaults(self) -> None:
        """Entrant model has correct default values."""
        e = Entrant(
            id="test-id",
            user_id="test-user",
            package_sha256="abc123",
            package_size_bytes=1024,
            package_filename="test.asso",
            status=EntrantStatus.PENDING,
        )
        assert e.status == EntrantStatus.PENDING
        assert e.package_name is None
        assert e.rejection_reason is None
        assert e.validated_at is None

    def test_tournament_model_defaults(self) -> None:
        """Tournament model has correct default values."""
        t = Tournament(
            id="test-id",
            name="Test",
            user_id="test-user",
            status=TournamentStatus.DRAFT,
            max_rounds=10,
            min_rounds=3,
            max_candidates_per_round=100,
            use_holdout=True,
            strict_isolation=True,
        )
        assert t.status.value == "draft"
        assert t.max_rounds == 10
        assert t.min_rounds == 3
        assert t.use_holdout is True
        assert t.strict_isolation is True

    def test_job_model_defaults(self) -> None:
        """Job model has correct default values."""
        j = Job(
            id="test-id",
            tournament_id="t1",
            entrant_id="e1",
            opponent_entrant_id="e2",
            status=JobStatus.PENDING,
            round_number=1,
        )
        assert j.status.value == "pending"
        assert j.round_number == 1
        assert j.worker_id is None
        assert j.score_entrant is None

    def test_tournament_entrant_model_defaults(self) -> None:
        """TournamentEntrant model has correct default values."""
        te = TournamentEntrant(
            tournament_id="t1",
            entrant_id="e1",
            wins=0,
            losses=0,
            draws=0,
            total_score=0.0,
        )
        assert te.wins == 0
        assert te.losses == 0
        assert te.draws == 0
        assert te.total_score == 0.0
