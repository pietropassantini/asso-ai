"""Protocol freeze provenance (ADR-0012): tag/commit, idempotency, chronology."""

from __future__ import annotations

import os
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope, utcnow
from asso.arena.errors import AdmissionRefused
from asso.arena.freeze import (
    check_freeze_chronology,
    record_freeze,
    require_official_freeze,
    resolve_tag_commit,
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
                    session,
                    tag="bad tag",
                    commit_sha=FROZEN_COMMIT,
                    approved_by="human",
                    trusted_commit=FROZEN_COMMIT,
                )
            with pytest.raises(ValueError, match="commit"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha="abc",
                    approved_by="human",
                    trusted_commit=FROZEN_COMMIT,
                )
            with pytest.raises(ValueError, match="digest"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha=FROZEN_COMMIT,
                    approved_by="human",
                    trusted_commit=FROZEN_COMMIT,
                    protocol_digest="xyz",
                )
            with pytest.raises(ValueError, match="approved_by"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha=FROZEN_COMMIT,
                    approved_by="",
                    trusted_commit=FROZEN_COMMIT,
                )

    async def test_a_correct_tag_with_a_wrong_commit_is_refused(self, config: ArenaConfig) -> None:
        """The annotated tag's commit is the provenance, not a typed SHA."""
        async with session_scope(config.database_url) as session:
            with pytest.raises(AdmissionRefused, match="approved release evidence"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha="b" * 40,
                    approved_by="human",
                    trusted_commit=FROZEN_COMMIT,
                )

    async def test_recording_is_idempotent_and_a_conflict_is_refused(
        self, config: ArenaConfig
    ) -> None:
        async with session_scope(config.database_url) as session:
            first = await record_freeze(
                session,
                tag=FROZEN_TAG,
                commit_sha=FROZEN_COMMIT,
                approved_by="human",
                trusted_commit=FROZEN_COMMIT,
            )
            same = await record_freeze(
                session,
                tag=FROZEN_TAG,
                commit_sha=FROZEN_COMMIT,
                approved_by="human",
                trusted_commit=FROZEN_COMMIT,
            )
            assert same.id == first.id
            with pytest.raises(AdmissionRefused, match="already recorded"):
                await record_freeze(
                    session,
                    tag=FROZEN_TAG,
                    commit_sha="b" * 40,
                    approved_by="human",
                    trusted_commit="b" * 40,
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
                trusted_commit=FROZEN_COMMIT,
            )
            with pytest.raises(AdmissionRefused, match="freeze provenance"):
                await require_official_freeze(session)
            recorded = await record_freeze(
                session,
                tag=FROZEN_TAG,
                commit_sha=FROZEN_COMMIT,
                approved_by="human",
                trusted_commit=FROZEN_COMMIT,
            )
            found = await require_official_freeze(session)
            assert found.id == recorded.id


class TestTagResolution:
    @staticmethod
    def _git(root: Path, *args: str) -> str:
        # Hermetic git: ignore the host's global/system config and give every
        # command (commit *and* annotated tag) a test identity, so the test
        # behaves the same on a bare CI runner (review recheck of `d59748e`:
        # ``git tag -a`` failed with "Committer identity unknown").
        env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        completed = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True, env=env
        )
        return completed.stdout.strip()

    def _repo_with_commit(self, root: Path) -> str:
        self._git(root, "init", "-q")
        self._git(root, "commit", "--allow-empty", "-q", "-m", "release")
        return self._git(root, "rev-parse", "HEAD")

    def test_the_annotated_tag_commit_is_the_trusted_evidence(self, tmp_path: Path) -> None:
        commit = self._repo_with_commit(tmp_path)
        self._git(tmp_path, "tag", "-a", "asso-bench-protocol-0.1.0", "-m", "sign-off")
        assert resolve_tag_commit("asso-bench-protocol-0.1.0", tmp_path) == commit

    def test_a_lightweight_or_missing_tag_is_refused(self, tmp_path: Path) -> None:
        self._repo_with_commit(tmp_path)
        self._git(tmp_path, "tag", "lightweight")
        with pytest.raises(ValueError, match="annotated tag"):
            resolve_tag_commit("lightweight", tmp_path)
        with pytest.raises(ValueError, match="annotated tag"):
            resolve_tag_commit("absent", tmp_path)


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
