"""FastAPI application factory for the arena backend.

The app is wired with the injected configuration only: the session factory
comes from ``config.database_url`` (no hidden in-memory default), health is
served at ``/health`` and every error is returned as the P06 envelope.
The schema is created by migrations (:mod:`asso.arena.migrate`); table
bootstrap at startup is an explicit test/dev flag, never the default.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from .api import (
    arena_error_handler,
    router,
    unhandled_error_handler,
    validation_error_handler,
)
from .auth import TOKEN_PREFIX, token_verifier
from .config import ArenaConfig
from .database import get_session_factory
from .errors import ArenaError
from .models import Principal, Role
from .quota import RateLimiter

logger = logging.getLogger(__name__)

VERSION = "0.1.0"
MIN_TOKEN_CHARS = 32


async def bootstrap_admin(config: ArenaConfig) -> str | None:
    """Ensure the operator-provisioned admin principal exists (verifier only)."""
    if not config.admin_bootstrap_token:
        return None
    token = config.admin_bootstrap_token
    if not token.startswith(TOKEN_PREFIX) or len(token) < len(TOKEN_PREFIX) + MIN_TOKEN_CHARS:
        # A token the authenticator can never accept would create an unusable
        # admin (P13 review B1); a short one (the `.env.example` placeholder
        # included) would be a guessable admin credential.
        raise ValueError(
            f"ARENA_ADMIN_BOOTSTRAP_TOKEN must start with {TOKEN_PREFIX!r} followed by at least "
            f"{MIN_TOKEN_CHARS} characters (generate it as {TOKEN_PREFIX}<token_urlsafe(32)>)"
        )
    factory = get_session_factory(config.database_url)
    async with factory() as session, session.begin():
        verifier = token_verifier(config.admin_bootstrap_token)
        result = await session.execute(
            Principal.__table__.select().where(Principal.__table__.c.token_verifier == verifier)
        )
        if result.first() is not None:
            return None
        principal = Principal(
            id=str(uuid.uuid4()),
            label="bootstrap-admin",
            role=Role.ADMIN,
            edition_id=None,
            token_verifier=verifier,
        )
        session.add(principal)
        return principal.id


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config: ArenaConfig = app.state.config
    logger.info("arena API starting (db=%s…)", config.database_url.split("@")[-1][:40])
    await bootstrap_admin(config)
    yield
    logger.info("arena API stopped")


def create_app(config: ArenaConfig | None = None) -> FastAPI:
    """Create the arena API application from the given (or env) configuration."""
    if config is None:
        config = ArenaConfig.from_env()
    app = FastAPI(
        title="ASSO Arena Backend",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.config = config
    app.state.session_factory = get_session_factory(config.database_url)
    app.state.rate_limiter = RateLimiter(config.rate_limit_per_minute, config.rate_limit_burst)

    @app.middleware("http")
    async def correlation_id(request: Request, call_next: Any) -> Any:
        request.state.correlation_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers["x-request-id"] = request.state.correlation_id
        return response

    @app.get("/health", tags=["arena"], summary="Service health (no internals)")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": VERSION}

    app.include_router(router)
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(ArenaError, arena_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_error_handler)
    return app


__all__ = ["VERSION", "bootstrap_admin", "create_app"]
