"""Protocol freeze provenance (ADR-0012): tag/commit, idempotency, chronology."""

from __future__ import annotations

from datetime import timedelta

import pytest

from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope, utcnow
from asso.arena.errors import AdmissionRefused
from asso.arena.freeze import (
    check_freeze_chronology,
    record_freeze,
    require_official_freeze,
)
from asso.arena.models import ProtocolFreeze
from tests.test_arena.conftest import FROZEN_COMMIT, FROZEN_TAG

DIGEST = "4" * 64


@pytest.mark.asyncio
class TestRecording:
    async def test_malformed_evidence_is_refused(self, config: ArenaConfig) -> None:
        async with session_scope(config.database_url) as session:
            with pytest.raises(ValueError, match="tag"):
                await record_freeze(
                    session, tag="bad tag", commit_sha=FROZEN_COMMIT, approved_by="human"
                )
            with pytest.raises(ValueError, match="commit"):
                await record_freeze(session, tag=FROZEN_TAG, commit_sha="abc", approved_by="human")
            with pytest.raises(ValueError, match="digest"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha=FROZEN_COMMIT,
                    approved_by="human",
                    protocol_digest="xyz",
                )
            with pytest.raises(ValueError, match="approved_by"):
                await record_freeze(
                    session, tag=FROZEN_TAG, commit_sha=FROZEN_COMMIT, approved_by=""
                )

    async def test_recording_is_idempotent_and_a_conflict_is_refused(
        self, config: ArenaConfig
    ) -> None:
        async with session_scope(config.database_url) as session:
            first = await record_freeze(
                session, tag=FROZEN_TAG, commit_sha=FROZEN_COMMIT, approved_by="human"
            )
            same = await record_freeze(
                session, tag=FROZEN_TAG, commit_sha=FROZEN_COMMIT, approved_by="human"
            )
            assert same.id == first.id
            with pytest.raises(AdmissionRefused, match="already recorded"):
                await record_freeze(
                    session, tag=FROZEN_TAG, commit_sha="b" * 40, approved_by="human"
                )

    async def test_only_the_matching_tag_and_digest_is_the_official_freeze(
        self, config: ArenaConfig
    ) -> None:
        async with session_scope(config.database_url) as session:
            await record_freeze(
                session,
                tag="asso-bench-protocol-9.9.9",
                commit_sha=FROZEN_COMMIT,
                approved_by="other",
            )
            with pytest.raises(AdmissionRefused, match="freeze provenance"):
                await require_official_freeze(session)
            recorded = await record_freeze(
                session, tag=FROZEN_TAG, commit_sha=FROZEN_COMMIT, approved_by="human"
            )
            found = await require_official_freeze(session)
            assert found.id == recorded.id


class TestChronology:
    def _freeze(self, *, minutes: int = 0) -> ProtocolFreeze:
        return ProtocolFreeze(
            id="freeze-1",
            tag=FROZEN_TAG,
            commit_sha=FROZEN_COMMIT,
            protocol_digest=DIGEST,
            approved_by="human",
            frozen_at=utcnow() + timedelta(minutes=minutes),
        )

    def test_pilot_before_the_freeze_is_refused(self) -> None:
        now = utcnow()
        with pytest.raises(AdmissionRefused, match="pilot predates"):
            check_freeze_chronology(
                self._freeze(minutes=5),
                pilot_created_at=now,
                tournament_created_at=now + timedelta(minutes=10),
            )

    def test_tournament_before_the_freeze_is_refused(self) -> None:
        now = utcnow()
        with pytest.raises(AdmissionRefused, match="tournament predates"):
            check_freeze_chronology(
                self._freeze(minutes=5),
                pilot_created_at=now + timedelta(minutes=6),
                tournament_created_at=now,
            )

    def test_pilot_and_tournament_after_the_freeze_pass(self) -> None:
        now = utcnow()
        check_freeze_chronology(
            self._freeze(minutes=-5),
            pilot_created_at=now,
            tournament_created_at=now + timedelta(minutes=1),
        )
