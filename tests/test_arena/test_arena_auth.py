"""Authentication: fail closed, roles, edition separation, sanitized audit."""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from asso.arena.auth import Actor, AuthService, new_token
from asso.arena.database import session_scope, utcnow
from asso.arena.errors import (
    AuthenticationRequired,
    AuthorizationDenied,
    RateLimitExceeded,
)
from asso.arena.models import AuditEvent, Principal, Role
from asso.arena.quota import RateLimiter

pytestmark = pytest.mark.asyncio


class TestFailClosed:
    async def test_no_header_is_401(self, client: AsyncClient) -> None:
        response = await client.get("/api/v1/jobs")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "authentication_required"

    async def test_malformed_token_is_401(self, client: AsyncClient) -> None:
        response = await client.get("/api/v1/jobs", headers={"Authorization": "Bearer not-a-token"})
        assert response.status_code == 401

    async def test_unknown_token_is_401(self, client: AsyncClient) -> None:
        response = await client.get(
            "/api/v1/jobs", headers={"Authorization": f"Bearer {new_token()}"}
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "authentication_required"

    async def test_no_fallback_identity(self, database_url: str) -> None:
        """A token that matches nothing must never map to an identity."""
        async with session_scope(database_url) as session:
            service = AuthService(session)
            with pytest.raises(AuthenticationRequired):
                await service.authenticate("asso_totally-unknown-credential")
            with pytest.raises(AuthenticationRequired):
                await service.authenticate("")

    async def test_expired_token_is_401(
        self, database_url: str, principals: dict[str, str]
    ) -> None:
        async with session_scope(database_url) as session:
            result = await session.execute(
                select(Principal).where(Principal.id == principals["coach_id"])
            )
            principal = result.scalar_one()
            principal.expires_at = utcnow() - timedelta(days=1)
        async with session_scope(database_url) as session:
            service = AuthService(session)
            with pytest.raises(AuthenticationRequired):
                await service.authenticate(principals["coach"])

    async def test_revoked_token_is_401(
        self, database_url: str, principals: dict[str, str]
    ) -> None:
        async with session_scope(database_url) as session:
            service = AuthService(session)
            await service.revoke(principals["student_id"])
        async with session_scope(database_url) as session:
            service = AuthService(session)
            with pytest.raises(AuthenticationRequired):
                await service.authenticate(principals["student"])


class TestRoles:
    async def _create_tournament(self, client: AsyncClient, token: str, edition_id: str) -> str:
        response = await client.post(
            "/api/v1/tournaments",
            json={"name": "t", "mode": "clone", "distributions": 2, "edition_id": edition_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 201
        new_id: str = response.json()["id"]
        return new_id

    async def test_student_cannot_create_tournaments(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        response = await client.post(
            "/api/v1/tournaments",
            json={"name": "s", "mode": "clone", "distributions": 2, "edition_id": edition_id},
            headers={"Authorization": f"Bearer {principals['student']}"},
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "authorization_denied"

    async def test_coach_cannot_start(
        self, client: AsyncClient, principals: dict[str, str], edition_id: str
    ) -> None:
        tournament_id = await self._create_tournament(client, principals["admin"], edition_id)
        response = await client.post(
            f"/api/v1/tournaments/{tournament_id}/start",
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code == 403

    async def test_coach_cannot_read_jobs(
        self, client: AsyncClient, principals: dict[str, str]
    ) -> None:
        response = await client.get(
            "/api/v1/jobs", headers={"Authorization": f"Bearer {principals['coach']}"}
        )
        assert response.status_code == 403

    async def test_coach_cannot_read_audit(
        self, client: AsyncClient, principals: dict[str, str]
    ) -> None:
        response = await client.get(
            "/api/v1/audit", headers={"Authorization": f"Bearer {principals['coach']}"}
        )
        assert response.status_code == 403

    async def test_student_lists_own_edition_tournaments(
        self, client: AsyncClient, principals: dict[str, str]
    ) -> None:
        response = await client.get(
            "/api/v1/tournaments",
            headers={"Authorization": f"Bearer {principals['student']}"},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 0


class TestEditionSeparation:
    async def _create_in(self, client: AsyncClient, admin_token: str, edition_id: str) -> str:
        response = await client.post(
            "/api/v1/tournaments",
            json={"name": "e", "mode": "clone", "distributions": 2, "edition_id": edition_id},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        new_id: str = response.json()["id"]
        return new_id

    async def test_other_edition_resource_is_404(
        self,
        client: AsyncClient,
        principals: dict[str, str],
        other_principals: dict[str, str],
        edition_id: str,
        other_edition_id: str,
    ) -> None:
        tournament_id = await self._create_in(client, principals["admin"], other_edition_id)
        response = await client.get(
            f"/api/v1/tournaments/{tournament_id}",
            headers={"Authorization": f"Bearer {principals['coach']}"},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "tournament_not_found"

    async def test_coach_of_other_edition_cannot_enroll(
        self,
        client: AsyncClient,
        principals: dict[str, str],
        other_principals: dict[str, str],
        edition_id: str,
    ) -> None:
        tournament_id = await self._create_in(client, principals["admin"], edition_id)
        # A coach of another edition cannot even see the tournament.
        response = await client.post(
            f"/api/v1/tournaments/{tournament_id}/entrants",
            json={"entrant_id": "does-not-matter"},
            headers={"Authorization": f"Bearer {other_principals['coach']}"},
        )
        assert response.status_code == 404


class TestProvisioning:
    async def test_only_verifiers_are_stored(
        self, database_url: str, principals: dict[str, str]
    ) -> None:
        async with session_scope(database_url) as session:
            result = await session.execute(select(Principal))
            rows = result.scalars().all()
        assert rows
        for row in rows:
            assert len(row.token_verifier) == 64
            int(row.token_verifier, 16)  # hex verifier, not a raw token

    async def test_raw_tokens_never_reach_the_audit(
        self, database_url: str, principals: dict[str, str], edition_id: str
    ) -> None:
        async with session_scope(database_url) as session:
            service = AuthService(session)
            _principal, token = await service.provision(
                label="extra",
                role=Role.STUDENT,
                edition_id=edition_id,
                actor=Actor(id="t", label="t", role=Role.ADMIN, edition_id=None),
            )
        assert token.startswith("asso_")
        async with session_scope(database_url) as session:
            result = await session.execute(select(AuditEvent))
            events = result.scalars().all()
        for event in events:
            assert token not in str(event.detail)
            for key in (principals["admin"], principals["coach"], principals["student"]):
                assert key not in str(event.detail)

    async def test_coach_needs_edition(self, database_url: str) -> None:
        async with session_scope(database_url) as session:
            service = AuthService(session)
            with pytest.raises(AuthorizationDenied):
                await service.provision(label="x", role=Role.COACH, edition_id=None)


class TestRateLimit:
    async def test_per_instance_limiter(self) -> None:
        limiter = RateLimiter(1, 1)
        await limiter.check("k")
        with pytest.raises(RateLimitExceeded):
            await limiter.check("k")
        # A different principal is not affected.
        await limiter.check("k2")
