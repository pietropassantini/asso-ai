"""Authentication and authorization (ADR-0013, fail closed).

The arena uses **provisioned opaque bearer credentials**: an operator tool
(:mod:`asso.arena.admin`) provisions principals and stores only the SHA-256
verifier of the high-entropy token. Authentication never falls back to a
development mode, never hashes arbitrary tokens into identities, and always
checks expiry and revocation. Roles: global admin, edition-scoped coach,
edition student (read-only published results).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .database import utcnow
from .errors import AuthenticationRequired, AuthorizationDenied
from .models import Principal, Role

TOKEN_PREFIX = "asso_"
"""One-time tokens handed to the principal; only verifiers are persisted."""


def new_token() -> str:
    """A fresh high-entropy opaque credential (256 bits of randomness)."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_verifier(token: str) -> str:
    """The stored verifier of a token (SHA-256, hex)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Actor:
    """An authenticated principal (or the internal runner actor)."""

    id: str
    label: str
    role: Role
    edition_id: str | None

    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def __str__(self) -> str:
        return f"{self.role.value}:{self.label}"

    @classmethod
    def system_runner(cls, worker_id: str) -> Actor:
        return cls(id="system:runner", label=worker_id, role=Role.ADMIN, edition_id=None)


def actor_from_principal(principal: Principal) -> Actor:
    return Actor(
        id=principal.id,
        label=principal.label,
        role=principal.role,
        edition_id=principal.edition_id,
    )


RUNNER_ACTOR_LABEL = "system:runner"


class AuthService:
    """Service-layer authentication and authorization (fail closed)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def authenticate(self, token: str) -> Actor:
        """Verify an opaque bearer token; raise :class:`AuthenticationRequired`.

        Fail closed on unknown, expired or revoked credentials.
        """
        if not token.startswith(TOKEN_PREFIX) or len(token) <= len(TOKEN_PREFIX):
            raise AuthenticationRequired("malformed bearer credential")
        verifier = token_verifier(token)
        result = await self._session.execute(
            select(Principal).where(Principal.token_verifier == verifier)
        )
        principal = result.scalar_one_or_none()
        if principal is None:
            raise AuthenticationRequired("unknown credential")
        if principal.revoked:
            raise AuthenticationRequired("credential revoked")
        if principal.expires_at is not None:
            expires = principal.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=utcnow().tzinfo)
            if expires <= utcnow():
                raise AuthenticationRequired("credential expired")
        return actor_from_principal(principal)

    async def provision(
        self,
        *,
        label: str,
        role: Role,
        edition_id: str | None,
        ttl_days: int | None = None,
        actor: Actor | None = None,
    ) -> tuple[Principal, str]:
        """Provision a principal; returns the record and the one-time token.

        Only admins may provision; the token is returned exactly once and
        never persisted.
        """
        caller = actor or Actor(id="bootstrap", label="bootstrap", role=Role.ADMIN, edition_id=None)
        if not caller.is_admin():
            raise AuthorizationDenied("only admins provision credentials")
        if role != Role.ADMIN and edition_id is None:
            raise AuthorizationDenied(f"{role.value} principals need an edition")
        token = new_token()
        principal = Principal(
            id=str(uuid.uuid4()),
            label=label,
            role=role,
            edition_id=edition_id,
            token_verifier=token_verifier(token),
        )
        if ttl_days is not None:
            principal.expires_at = utcnow() + timedelta(days=ttl_days)
        self._session.add(principal)
        await self._session.flush()
        return principal, token

    async def revoke(self, principal_id: str) -> Principal:
        result = await self._session.execute(select(Principal).where(Principal.id == principal_id))
        principal = result.scalar_one_or_none()
        if principal is None:
            raise AuthenticationRequired("principal not found")
        principal.revoked = True
        await self._session.flush()
        return principal

    @staticmethod
    def require_role(actor: Actor, *roles: Role) -> None:
        if actor.role not in roles:
            raise AuthorizationDenied(
                f"role {actor.role.value} may not perform this action "
                f"(requires one of {sorted(r.value for r in roles)})"
            )

    @staticmethod
    def check_edition_access(actor: Actor, edition_id: str | None) -> None:
        """Edition separation: coach/student are bound to their own edition.

        A missing edition on the resource is visible to admins only.
        """
        if actor.is_admin():
            return
        if edition_id is None or actor.edition_id != edition_id:
            raise AuthorizationDenied("resource belongs to another edition")


__all__ = [
    "RUNNER_ACTOR_LABEL",
    "TOKEN_PREFIX",
    "Actor",
    "AuthService",
    "actor_from_principal",
    "new_token",
    "token_verifier",
]
