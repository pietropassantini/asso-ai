"""Serve the arena API: ``python -m asso.arena.server``."""

from __future__ import annotations

import argparse
import logging

import uvicorn

from .app import create_app
from .config import ArenaConfig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ASSO Arena API server")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    config = ArenaConfig.from_env()
    host = args.host or config.host
    port = args.port or config.port
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = create_app(config)
    uvicorn.run(app, host=host, port=port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
