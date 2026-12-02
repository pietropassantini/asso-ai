"""FastAPI application factory for the Arena backend.

Creates the FastAPI app with all routes, middleware, and lifecycle hooks.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import ArenaConfig
from .database import create_tables
from .api import router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> None:
    """Application lifespan handler.

    Creates database tables on startup.
    """
    logger.info("Arena backend starting...")
    await create_tables()
    logger.info("Arena backend ready.")
    yield
    logger.info("Arena backend shutting down.")


def create_app(config: ArenaConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application.

    Args:
        config: Optional ArenaConfig. If not provided, loads from env.

    Returns:
        Configured FastAPI application.
    """
    if config is None:
        config = ArenaConfig.from_env()

    app = FastAPI(
        title="ASSO Arena Backend",
        description=(
            "Arena backend for the ASSO AI Championship. "
            "Manages entrant registration, tournament execution, "
            "and job orchestration."
        ),
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if config.debug else None,
        redoc_url="/redoc" if config.debug else None,
    )

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include API router
    app.include_router(router)

    # Store config on app state
    app.state.config = config

    return app
