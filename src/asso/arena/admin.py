"""Operator tool: provision identities and manage editions (ADR-0013).

Usage::

    python -m asso.arena.admin create-edition --name "2027"
    python -m asso.arena.admin provision --label coach-a --role coach \\
        --edition <id> [--ttl-days 90]
    python -m asso.arena.admin revoke --principal <id>

Tokens are printed exactly once and never stored: only SHA-256 verifiers
are persisted. Run on the operator's machine against the arena database.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from dataclasses import replace
from pathlib import Path

from sqlalchemy import select

from .auth import Actor, AuthService, new_token, token_verifier
from .config import ArenaConfig
from .database import create_all, session_scope
from .editions import create_edition
from .models import Edition, EditionStatus, Principal, Role


async def _create_edition(config: ArenaConfig, name: str) -> int:
    async with session_scope(config.database_url) as session:
        existing = await session.execute(select(Edition).where(Edition.name == name))
        if existing.scalar_one_or_none() is not None:
            print(f"edition {name!r} already exists")
            return 1
        # The edition is born with its ledger anchor at genesis (ADR-0013), so a
        # populated ledger can never be paired with a missing anchor.
        edition = await create_edition(session, name, status=EditionStatus.ACTIVE)
        print(edition.id)
        return 0


async def _provision(
    config: ArenaConfig,
    label: str,
    role: Role,
    edition_id: str | None,
    ttl_days: int | None,
    bootstrap_token: str | None,
) -> int:
    auth = Actor(id="bootstrap", label="operator", role=Role.ADMIN, edition_id=None)
    async with session_scope(config.database_url) as session:
        actor = auth
        if bootstrap_token:
            service = AuthService(session)
            actor = await service.authenticate(bootstrap_token)
        principal, token = await AuthService(session).provision(
            label=label, role=role, edition_id=edition_id, ttl_days=ttl_days, actor=actor
        )
        print(f"principal_id: {principal.id}")
        print(f"token (shown once): {token}")
        return 0


async def _revoke(config: ArenaConfig, principal_id: str) -> int:
    async with session_scope(config.database_url) as session:
        service = AuthService(session)
        principal = await service.revoke(principal_id)
        print(f"revoked {principal.label} ({principal.id})")
        return 0


async def _ensure_admin(config: ArenaConfig) -> int:
    """Print a freshly provisioned admin principal (bootstrap operator flow)."""
    token = new_token()
    async with session_scope(config.database_url) as session:
        existing = await session.execute(
            select(Principal).where(Principal.role == Role.ADMIN).limit(1)
        )
        if existing.scalar_one_or_none() is not None:
            print("an admin principal already exists; use provision --role admin")
            return 1
        principal = Principal(
            id=str(uuid.uuid4()),
            label="operator-admin",
            role=Role.ADMIN,
            edition_id=None,
            token_verifier=token_verifier(token),
        )
        session.add(principal)
        await session.flush()
        print(f"principal_id: {principal.id}")
        print(f"token (shown once): {token}")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ASSO Arena operator tool")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--storage-dir", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    edition_cmd = sub.add_parser("create-edition", help="Create an edition")
    edition_cmd.add_argument("--name", required=True)

    provision_cmd = sub.add_parser("provision", help="Provision a principal")
    provision_cmd.add_argument("--label", required=True)
    provision_cmd.add_argument("--role", required=True, choices=[r.value for r in Role])
    provision_cmd.add_argument("--edition", default=None)
    provision_cmd.add_argument("--ttl-days", type=int, default=None)
    provision_cmd.add_argument("--admin-token", default=None, help="Existing admin token")

    revoke_cmd = sub.add_parser("revoke", help="Revoke a principal")
    revoke_cmd.add_argument("--principal", required=True)

    sub.add_parser("ensure-admin", help="Provision the first admin (verifier only)")
    sub.add_parser("init-db", help="Create tables (dev; use migrations in production)")

    args = parser.parse_args(argv)
    config = ArenaConfig.from_env()
    overrides: dict[str, object] = {}
    if args.database_url:
        overrides["database_url"] = args.database_url
    if args.storage_dir:
        overrides["storage_dir"] = Path(args.storage_dir)
    if overrides:
        config = replace(config, **overrides)  # type: ignore[arg-type]

    if args.command == "create-edition":
        return asyncio.run(_create_edition(config, args.name))
    if args.command == "provision":
        return asyncio.run(
            _provision(
                config,
                args.label,
                Role(args.role),
                args.edition,
                args.ttl_days,
                args.admin_token,
            )
        )
    if args.command == "revoke":
        return asyncio.run(_revoke(config, args.principal))
    if args.command == "ensure-admin":
        return asyncio.run(_ensure_admin(config))
    if args.command == "init-db":
        asyncio.run(create_all(config.database_url))
        print("tables created")
        return 0
    raise SystemExit(parser.format_usage())


if __name__ == "__main__":
    raise SystemExit(main())
