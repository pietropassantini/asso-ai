"""Tests for Pydantic schemas (Increment 1: Registry & Validation).

Tests cover:
- Positive: valid schema creation
- Negative: invalid schema data
- Regression: schema validation, serialization
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.asso.arena.schemas import (
    EntrantCreate,
    EntrantResponse,
    JobClaimResponse,
    JobFinalizeRequest,
    JobResponse,
    TournamentCreate,
    TournamentDetailResponse,
    TournamentEntrantAdd,
    TournamentEntrantResponse,
    TournamentResponse,
)


class TestEntrantCreateSchema:
    """Tests for EntrantCreate schema."""

    def test_valid_create(self) -> None:
        """Valid entrant create data is accepted."""
        data = EntrantCreate(
            package_filename="test.asso",
        )
        assert data.package_filename == "test.asso"

    def test_missing_package_filename(self) -> None:
        """package_filename is required."""
        with pytest.raises(ValidationError):
            EntrantCreate()

    def test_invalid_filename_no_extension(self) -> None:
        """package filename must end with .asso."""
        with pytest.raises(ValidationError):
            EntrantCreate(
                package_filename="test.zip",
            )

    def test_invalid_filename_chars(self) -> None:
        """package filename contains invalid characters."""
        with pytest.raises(ValidationError):
            EntrantCreate(
                package_filename="test file.asso",  # space not allowed
            )

    def test_filename_max_length(self) -> None:
        """package_filename max length is 255."""
        with pytest.raises(ValidationError):
            EntrantCreate(
                package_filename="x" * 256 + ".asso",
            )


class TestTournamentCreateSchema:
    """Tests for TournamentCreate schema."""

    def test_valid_create(self) -> None:
        """Valid tournament create data is accepted."""
        data = TournamentCreate(
            name="Test Tournament",
        )
        assert data.name == "Test Tournament"
        assert data.max_rounds == 10
        assert data.min_rounds == 3
        assert data.max_candidates_per_round == 100
        assert data.use_holdout is True
        assert data.strict_isolation is True

    def test_missing_name(self) -> None:
        """name is required."""
        with pytest.raises(ValidationError):
            TournamentCreate(
                name="",
            )

    def test_max_rounds_less_than_min(self) -> None:
        """max_rounds must be >= min_rounds."""
        with pytest.raises(ValidationError):
            TournamentCreate(
                name="Test",
                max_rounds=2,
                min_rounds=5,
            )

    def test_max_rounds_out_of_range(self) -> None:
        """max_rounds must be between 1 and 100."""
        with pytest.raises(ValidationError):
            TournamentCreate(
                name="Test",
                max_rounds=0,
            )


class TestJobFinalizeRequestSchema:
    """Tests for JobFinalizeRequest schema."""

    def test_valid_finalize(self) -> None:
        """Valid finalize request is accepted."""
        data = JobFinalizeRequest(
            score_entrant=0.7,
            score_opponent=0.3,
        )
        assert data.score_entrant == 0.7
        assert data.score_opponent == 0.3

    def test_with_optional_fields(self) -> None:
        """Optional fields are accepted."""
        data = JobFinalizeRequest(
            score_entrant=0.5,
            score_opponent=0.5,
            decision_time_ms=150.0,
            memory_used_mib=128,
            error_message=None,
        )
        assert data.decision_time_ms == 150.0
        assert data.memory_used_mib == 128

    def test_with_error_message(self) -> None:
        """Error message is optional."""
        data = JobFinalizeRequest(
            score_entrant=0.0,
            score_opponent=0.0,
            error_message="Inference failed",
        )
        assert data.error_message == "Inference failed"

    def test_missing_required_fields(self) -> None:
        """score_entrant and score_opponent are required."""
        with pytest.raises(ValidationError):
            JobFinalizeRequest()


class TestJobClaimResponseSchema:
    """Tests for JobClaimResponse schema."""

    def test_valid_claim(self) -> None:
        """Valid claim response is accepted."""
        now = datetime.now(timezone.utc)
        data = JobClaimResponse(
            id="job-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_entrant_id="entrant-2",
            round_number=1,
            seed=42,
            worker_id="worker-1",
            finalizer_token="token-1",
            claimed_at=now,
        )
        assert data.id == "job-1"
        assert data.round_number == 1

    def test_optional_opponent(self) -> None:
        """opponent_entrant_id can be None."""
        data = JobClaimResponse(
            id="job-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_entrant_id=None,
            round_number=1,
            seed=42,
            worker_id="worker-1",
            finalizer_token="token-1",
            claimed_at=datetime.now(timezone.utc),
        )
        assert data.opponent_entrant_id is None


class TestTournamentEntrantAddSchema:
    """Tests for TournamentEntrantAdd schema."""

    def test_valid_add(self) -> None:
        """Valid add request is accepted."""
        data = TournamentEntrantAdd(
            entrant_id="entrant-1",
        )
        assert data.entrant_id == "entrant-1"

    def test_missing_entrant_id(self) -> None:
        """entrant_id is required."""
        with pytest.raises(ValidationError):
            TournamentEntrantAdd()


class TestSchemaSerialization:
    """Tests for schema serialization."""

    def test_entrant_response_serialization(self) -> None:
        """EntrantResponse can be serialized to dict."""
        now = datetime.now(timezone.utc)
        data = EntrantResponse(
            id="entrant-1",
            user_id="user-1",
            package_sha256="abc",
            package_size_bytes=1024,
            package_filename="test.asso",
            status="active",
            created_at=now,
            updated_at=now,
        )
        result = data.model_dump()
        assert result["id"] == "entrant-1"
        assert result["status"] == "active"
        assert "validated_at" in result

    def test_tournament_response_serialization(self) -> None:
        """TournamentResponse can be serialized to dict."""
        now = datetime.now(timezone.utc)
        data = TournamentResponse(
            id="tournament-1",
            name="Test",
            user_id="user-1",
            status="draft",
            max_rounds=10,
            min_rounds=3,
            max_candidates_per_round=100,
            use_holdout=True,
            strict_isolation=True,
            total_rounds_played=0,
            total_jobs=0,
            created_at=now,
            updated_at=now,
        )
        result = data.model_dump()
        assert result["id"] == "tournament-1"
        assert result["status"] == "draft"

    def test_job_response_serialization(self) -> None:
        """JobResponse can be serialized to dict."""
        now = datetime.now(timezone.utc)
        data = JobResponse(
            id="job-1",
            tournament_id="tournament-1",
            entrant_id="entrant-1",
            opponent_entrant_id="entrant-2",
            status="pending",
            round_number=1,
            finalizer_token="token-1",
            created_at=now,
        )
        result = data.model_dump()
        assert result["id"] == "job-1"
        assert result["status"] == "pending"

    def test_tournament_detail_response_serialization(self) -> None:
        """TournamentDetailResponse can be serialized to dict."""
        now = datetime.now(timezone.utc)
        data = TournamentDetailResponse(
            id="tournament-1",
            name="Test",
            user_id="user-1",
            status="draft",
            max_rounds=10,
            min_rounds=3,
            max_candidates_per_round=100,
            use_holdout=True,
            strict_isolation=True,
            total_rounds_played=0,
            total_jobs=0,
            created_at=now,
            updated_at=now,
            entrants=[
                TournamentEntrantResponse(
                    entrant_id="entrant-1",
                    wins=1,
                    losses=0,
                    draws=0,
                    total_score=1.0,
                    rank=1,
                )
            ],
        )
        result = data.model_dump()
        assert result["id"] == "tournament-1"
        assert len(result["entrants"]) == 1
        assert result["entrants"][0]["wins"] == 1
