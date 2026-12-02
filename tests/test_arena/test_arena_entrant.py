"""Entrant registry: streaming ingestion, quotas, states, hash recheck."""

from __future__ import annotations

import io
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from asso.arena.app import create_app
from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.entrant_service import EntrantService, stream_to_hash
from asso.arena.errors import (
    ArchiveTooLarge,
    EntrantNotRegistrable,
    HashMismatch,
    QuotaExceeded,
)
from asso.arena.models import Entrant, EntrantStatus, Job, JobType, Role
from asso.arena.runner import ArenaRunner
from tests.runtime_support import demo_package
from tests.test_arena.conftest import LINUX

pytestmark = pytest.mark.asyncio


def _admin(edition_id: str) -> Actor:
    return Actor(id="test-admin", label="admin", role=Role.ADMIN, edition_id=None)


def _coach(principals: dict[str, str], edition_id: str) -> Actor:
    return Actor(id=principals["coach_id"], label="coach", role=Role.COACH, edition_id=edition_id)


async def _aiter(data: bytes) -> AsyncIterator[bytes]:
    view = memoryview(data)
    for start in range(0, len(data), 16 * 1024):
        yield bytes(view[start : start + 16 * 1024])


class TestIngestion:
    async def test_upload_202_pending_with_validation_job(
        self,
        config: ArenaConfig,
        database_url: str,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, created = await service.ingest(
                actor=_coach(principals, edition_id),
                edition_id=edition_id,
                label="demo-0",
                stream=_aiter(demo_package(0)),
            )
            assert created
            assert entrant.status == EntrantStatus.PENDING_VALIDATION
            assert len(entrant.package_bytes) == entrant.package_size_bytes
            assert len(entrant.package_sha256) == 64
            result = await session.execute(select(Job))
            jobs = result.scalars().all()
        assert len(jobs) == 1
        assert jobs[0].job_type == JobType.VALIDATION
        assert jobs[0].entity_id == entrant.id

    async def test_duplicate_hash_is_idempotent(
        self, config: ArenaConfig, database_url: str, edition_id: str, principals: dict[str, str]
    ) -> None:
        data = demo_package(1)
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            first, created1 = await service.ingest(
                actor=_admin(edition_id), edition_id=edition_id, label="a", stream=_aiter(data)
            )
            second, created2 = await service.ingest(
                actor=_admin(edition_id), edition_id=edition_id, label="b", stream=_aiter(data)
            )
        assert created1 and not created2
        assert first.id == second.id

    async def test_oversize_stream_raises_413(
        self, config: ArenaConfig, database_url: str, edition_id: str
    ) -> None:
        from dataclasses import replace

        small = replace(config, max_archive_bytes=1024)
        async with session_scope(database_url) as session:
            service = EntrantService(session, small)
            with pytest.raises(ArchiveTooLarge):
                await service.ingest(
                    actor=_admin(edition_id),
                    edition_id=edition_id,
                    label="big",
                    stream=_aiter(b"x" * 4096),
                )

    async def test_stream_to_hash_counts_without_content_length(self) -> None:
        data = demo_package(2)
        blob, digest = await stream_to_hash(_aiter(data), max_bytes=10**7)
        import hashlib

        assert blob == data
        assert digest == hashlib.sha256(data).hexdigest()


class TestStates:
    async def test_archive_blocks_registration(
        self, config: ArenaConfig, database_url: str, edition_id: str, principals: dict[str, str]
    ) -> None:
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, _ = await service.ingest(
                actor=_coach(principals, edition_id),
                edition_id=edition_id,
                label="arch",
                stream=_aiter(demo_package(3)),
            )
            await service.apply_validation_result(
                actor=_admin(edition_id), entrant_id=entrant.id, valid=True
            )
            await service.archive(actor=_admin(edition_id), entrant_id=entrant.id)
            with pytest.raises(EntrantNotRegistrable):
                await service.ensure_registrable(await service.get_entrant(entrant.id))

    async def test_hash_recheck_detects_tampering(
        self, config: ArenaConfig, database_url: str, edition_id: str, principals: dict[str, str]
    ) -> None:
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, _ = await service.ingest(
                actor=_admin(edition_id),
                edition_id=edition_id,
                label="tamper",
                stream=_aiter(demo_package(4)),
            )
            await service.apply_validation_result(
                actor=_admin(edition_id), entrant_id=entrant.id, valid=True
            )
            # Corrupt the stored bytes: the hash recheck must fail closed.
            entrant.package_bytes = b"tampered"
            with pytest.raises(HashMismatch):
                await service.load_package(entrant.id)


class TestQuotas:
    async def test_entrants_per_actor(
        self, database_url: str, storage_dir: Path, edition_id: str
    ) -> None:
        from dataclasses import replace

        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_entrants_per_actor=1,
        )
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            await service.ingest(
                actor=_admin(edition_id),
                edition_id=edition_id,
                label="one",
                stream=_aiter(demo_package(5)),
            )
            with pytest.raises(QuotaExceeded):
                await service.ingest(
                    actor=_admin(edition_id),
                    edition_id=edition_id,
                    label="two",
                    stream=_aiter(demo_package(6)),
                )

    async def test_bytes_per_actor(
        self, database_url: str, storage_dir: Path, edition_id: str
    ) -> None:
        from dataclasses import replace

        package = demo_package(7)
        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_bytes_per_actor=len(package) - 1,
        )
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            with pytest.raises(QuotaExceeded):
                await service.ingest(
                    actor=_admin(edition_id),
                    edition_id=edition_id,
                    label="b",
                    stream=_aiter(package),
                )


class TestValidationExecution:
    async def test_invalid_archive_is_rejected_by_runner(
        self, config: ArenaConfig, database_url: str, edition_id: str, principals: dict[str, str]
    ) -> None:
        """A broken ZIP is rejected without needing isolation (load fails first)."""
        broken = zipfile.ZipFile(io.BytesIO(), "w")
        broken.close()
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, _ = await service.ingest(
                actor=_coach(principals, edition_id),
                edition_id=edition_id,
                label="broken",
                stream=_aiter(b"not a zip at all"),
            )
        runner = ArenaRunner(config)
        await runner.process_next()
        async with session_scope(database_url) as session:
            result = await session.execute(select(Entrant).where(Entrant.id == entrant.id))
            updated = result.scalar_one()
            assert updated.status == EntrantStatus.REJECTED
            assert updated.rejection_reason

    async def test_strict_isolation_unavailable_fails_closed(
        self, config: ArenaConfig, database_url: str, edition_id: str, principals: dict[str, str]
    ) -> None:
        """A valid package on a platform without strict isolation: job failed,
        entrant NOT rejected (infrastructure, not the model)."""
        if LINUX:
            pytest.skip("strict isolation is available on Linux")
        async with session_scope(database_url) as session:
            service = EntrantService(session, config)
            entrant, _ = await service.ingest(
                actor=_coach(principals, edition_id),
                edition_id=edition_id,
                label="demo",
                stream=_aiter(demo_package(8)),
            )
        runner = ArenaRunner(config)
        await runner.process_next()
        async with session_scope(database_url) as session:
            updated = await session.get(Entrant, entrant.id)
            job = (
                await session.execute(select(Job).where(Job.entity_id == entrant.id))
            ).scalar_one()
        assert updated is not None
        assert updated.status == EntrantStatus.PENDING_VALIDATION
        assert job.status.value == "failed"
        assert "solation" in (job.last_error or "")


class TestApiUpload:
    async def test_upload_requires_multipart_file(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        response = await client.post(
            "/api/v1/entrants",
            data={"edition_id": edition_id, "label": "x"},
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code in (400, 422)
        body = response.json()
        assert body["error"]["code"]

    async def test_upload_with_content_length_over_limit_is_413_before_parsing(
        self,
        database_url: str,
        storage_dir: Path,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        from dataclasses import replace

        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_archive_bytes=100,
            max_body_overhead_bytes=0,
        )
        app = create_app(config)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://arena"
        ) as http:
            response = await http.post(
                "/api/v1/entrants",
                content=b"x" * 300,
                headers={
                    "Authorization": f"Bearer {principals['coach']}",
                    "Content-Type": "application/octet-stream",
                    "Content-Length": "300",
                },
            )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "body_too_large"

    async def test_upload_without_content_length_streams_to_413(
        self,
        database_url: str,
        storage_dir: Path,
        edition_id: str,
        principals: dict[str, str],
    ) -> None:
        """Chunked multipart upload (no Content-Length) is capped while parsing."""
        from dataclasses import replace

        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_archive_bytes=100,
            max_body_overhead_bytes=0,
        )
        app = create_app(config)
        boundary = "----assoboundary"

        def field(name: str, value: str) -> bytes:
            return (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            ).encode()

        head = (
            field("edition_id", edition_id)
            + field("label", "chunked")
            + (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; '
                'filename="demo.asso"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
        )
        tail = f"\r\n--{boundary}--\r\n".encode()
        payload = head + b"y" * 500 + tail

        async def chunks() -> AsyncIterator[bytes]:
            for start in range(0, len(payload), 64):
                yield payload[start : start + 64]

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://arena"
        ) as http:
            response = await http.post(
                "/api/v1/entrants",
                content=chunks(),
                headers={
                    "Authorization": f"Bearer {principals['coach']}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
            )
        assert response.status_code == 413
        assert response.json()["error"]["code"] in ("archive_too_large", "body_too_large")

    async def test_upload_happy_path_202(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        response = await client.post(
            "/api/v1/entrants",
            files={"file": ("demo.asso", demo_package(9), "application/octet-stream")},
            data={"edition_id": edition_id, "label": "via-api"},
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "pending_validation"
        assert body["label"] == "via-api"
        assert len(body["package_sha256"]) == 64


class TestAcquisitionIsCapped:
    """The cap must bite while the body is read, not after the parser has it."""

    @staticmethod
    def _multipart(boundary: str, edition_id: str, payload: bytes) -> bytes:
        def field(name: str, value: str) -> bytes:
            return (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            ).encode()

        head = (
            field("edition_id", edition_id)
            + field("label", "chunked")
            + (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="a.asso"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
        )
        return head + payload + f"\r\n--{boundary}--\r\n".encode()

    async def test_streaming_reader_stops_at_the_archive_cap(
        self, database_url: str, storage_dir: Path, edition_id: str, principals: dict[str, str]
    ) -> None:
        """The request generator is not drained past the cap (+ one chunk)."""
        from dataclasses import replace

        from asso.arena.app import create_app

        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_archive_bytes=1024,
            max_body_overhead_bytes=0,
        )
        app = create_app(config)
        boundary = "----capboundary"
        payload = b"z" * (8 * 1024 * 1024)  # 8 MiB, far beyond the 1 KiB cap
        body = self._multipart(boundary, edition_id, payload)
        chunk = 64 * 1024
        pulled = {"bytes": 0}

        async def stream() -> AsyncIterator[bytes]:
            for start in range(0, len(body), chunk):
                pulled["bytes"] += len(body[start : start + chunk])
                yield body[start : start + chunk]

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://arena"
        ) as http:
            response = await http.post(
                "/api/v1/entrants",
                content=stream(),
                headers={
                    "Authorization": f"Bearer {principals['coach']}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
            )

        assert response.status_code == 413
        assert response.json()["error"]["code"] in ("archive_too_large", "body_too_large")
        # The cap is enforced on the offending chunk: the body is never fully read.
        assert pulled["bytes"] <= config.max_body_bytes + chunk, pulled

    async def test_streaming_reader_rejects_an_extra_archive(
        self, database_url: str, storage_dir: Path, edition_id: str, principals: dict[str, str]
    ) -> None:
        from dataclasses import replace

        from asso.arena.app import create_app

        config = replace(ArenaConfig(database_url=database_url, storage_dir=storage_dir))
        app = create_app(config)
        boundary = "----twoboundary"
        part = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="a.asso"\r\n\r\n'
        ).encode()
        fields = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="edition_id"\r\n\r\n'
            f"{edition_id}\r\n"
        ).encode()
        body = (
            fields
            + part
            + b"one"
            + f"\r\n{part.decode()}".encode()
            + b"two"
            + (f"\r\n--{boundary}--\r\n".encode())
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://arena"
        ) as http:
            response = await http.post(
                "/api/v1/entrants",
                content=body,
                headers={
                    "Authorization": f"Bearer {principals['coach']}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
            )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "validation_error"


class TestQuotaConcurrency:
    async def test_two_concurrent_uploads_cannot_exceed_the_actor_quota(
        self, database_url: str, storage_dir: Path, edition_id: str, principals: dict[str, str]
    ) -> None:
        """Both requests pass the pre-check; the lock makes exactly one win."""
        import asyncio
        from dataclasses import replace

        config = replace(
            ArenaConfig(database_url=database_url, storage_dir=storage_dir),
            max_entrants_per_actor=1,
        )
        names = ["concurrent-a", "concurrent-b"]
        outcomes: list[str] = []

        async def upload(name: str, seed: int) -> None:
            async with session_scope(database_url) as session:
                service = EntrantService(session, config)
                try:
                    await service.ingest(
                        actor=_coach(principals, edition_id),
                        edition_id=edition_id,
                        label=name,
                        stream=_aiter(demo_package(900 + seed)),
                    )
                    outcomes.append("ok")
                except QuotaExceeded:
                    outcomes.append("quota")

        await asyncio.gather(upload(names[0], 0), upload(names[1], 1))
        async with session_scope(database_url) as session:
            stored = (
                (await session.execute(select(Entrant).where(Entrant.edition_id == edition_id)))
                .scalars()
                .all()
            )
        assert len(stored) == 1
        assert sorted(outcomes) == ["ok", "quota"]
