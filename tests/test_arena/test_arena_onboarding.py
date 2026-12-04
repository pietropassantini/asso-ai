"""P13 review B1 - the first-admin bootstrap and the guide's onboarding sequence.

The sequence of `docs/install-cpu.md` §2: the API creates the admin principal
from ``ARENA_ADMIN_BOOTSTRAP_TOKEN`` at startup, then the operator CLI
authenticates with that token to create the edition and provision a coach and
a student, and the provisioned tokens work against the API.
"""

from __future__ import annotations

import asyncio
import re
import secrets
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from asso.arena import admin
from asso.arena.app import bootstrap_admin, create_app
from asso.arena.config import ArenaConfig
from asso.arena.database import create_all, dispose, session_scope
from asso.arena.errors import AuthenticationRequired
from asso.arena.models import Principal


def _config(tmp_path: Path, token: str) -> ArenaConfig:
    url = f"sqlite+aiosqlite:///{(tmp_path / 'arena.db').as_posix()}"
    return ArenaConfig(
        database_url=url, storage_dir=tmp_path / "storage", admin_bootstrap_token=token
    )


def _cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    config: ArenaConfig,
    *args: str,
) -> tuple[int, str]:
    monkeypatch.setenv("ARENA_DATABASE_URL", config.database_url)
    code = admin.main(list(args))
    return code, capsys.readouterr().out


def test_guide_onboarding_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    token = "asso_" + secrets.token_urlsafe(32)  # exactly how the guide generates it
    config = _config(tmp_path, token)
    asyncio.run(create_all(config.database_url))
    assert asyncio.run(bootstrap_admin(config)) is not None  # what the API does at startup

    code, out = _cli(monkeypatch, capsys, config, "create-edition", "--name", "Pilot 2027")
    assert code == 0
    edition = out.strip()
    issued: dict[str, str] = {}
    for label, role in (("teacher", "coach"), ("ada", "student")):
        code, out = _cli(
            monkeypatch,
            capsys,
            config,
            "provision",
            "--label",
            label,
            "--role",
            role,
            "--edition",
            edition,
            "--admin-token",
            token,
        )
        assert code == 0
        match = re.search(r"token \(shown once\): (asso_\S+)", out)
        assert match, out
        issued[label] = match.group(1)

    async def whoami() -> dict[str, str]:
        app = create_app(config)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://arena"
        ) as client:
            roles = {}
            for label, value in issued.items():
                response = await client.get(
                    "/api/v1/me", headers={"Authorization": f"Bearer {value}"}
                )
                assert response.status_code == 200
                roles[label] = response.json()["role"]
            admin_me = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
            roles["bootstrap"] = admin_me.json()["role"]
        await dispose(config.database_url)
        return roles

    assert asyncio.run(whoami()) == {"teacher": "coach", "ada": "student", "bootstrap": "admin"}


def test_a_token_without_the_prefix_is_refused_at_startup(tmp_path: Path) -> None:
    """Regression (review B1): a raw hex secret created an admin nobody could use."""
    config = _config(tmp_path, secrets.token_hex(16))
    asyncio.run(create_all(config.database_url))
    with pytest.raises(ValueError, match="asso_"):
        asyncio.run(bootstrap_admin(config))

    async def count() -> int:
        async with session_scope(config.database_url) as session:
            return (await session.execute(select(func.count()).select_from(Principal))).scalar_one()

    assert asyncio.run(count()) == 0


@pytest.mark.parametrize("weak", ["asso_", "asso_change-me", "asso_" + "a" * 31])
def test_short_or_placeholder_tokens_are_refused_at_startup(tmp_path: Path, weak: str) -> None:
    """The `.env.example` placeholder must never become a working admin credential."""
    config = _config(tmp_path, weak)
    asyncio.run(create_all(config.database_url))
    with pytest.raises(ValueError, match="at least 32"):
        asyncio.run(bootstrap_admin(config))


def test_cli_rejects_an_unprefixed_admin_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The exact failure of the review: AuthenticationRequired: malformed bearer credential."""
    config = _config(tmp_path, "asso_" + secrets.token_urlsafe(32))
    asyncio.run(create_all(config.database_url))
    monkeypatch.setenv("ARENA_DATABASE_URL", config.database_url)
    with pytest.raises(AuthenticationRequired, match="malformed"):
        admin.main(
            ["provision", "--label", "x", "--role", "coach", "--admin-token", secrets.token_hex(8)]
        )
    capsys.readouterr()
