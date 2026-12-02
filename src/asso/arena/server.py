"""Entry point for running the Arena server.

Usage:
    python -m src.asso.arena.server
"""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from src.asso.arena.app import create_app
from src.asso.arena.config import ArenaConfig

logger = logging.getLogger(__name__)


def main() -> None:
    """Start the Arena server."""
    parser = argparse.ArgumentParser(description="ASSO Arena Backend Server")
    parser.add_argument("--host", default=None, help="Host to bind to")
    parser.add_argument("--port", type=int, default=None, help="Port to bind to")
    parser.add_argument("--workers", type=int, default=1, help="Number of workers")
    parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    parser.add_argument("--log-level", default="info", help="Logging level")

    args = parser.parse_args()

    # Load config from env (or CLI args override)
    config = ArenaConfig.from_env()

    if args.debug:
        config.debug = True
    if args.host:
        config.host = args.host
    if args.port:
        config.port = args.port

    # Setup logging
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Create the app
    app = create_app(config)

    # Start the server
    uvicorn.run(
        app,
        host=config.host or "0.0.0.0",
        port=config.port or 8000,
        workers=args.workers,
        log_level=args.log_level,
    )


if __name__ == "__main__":
    main()
