"""Entry point for the isolated worker subprocess.

Usage:
    python -m src.asso.arena.isolated_worker --job-id ...

This module is designed to be run as a standalone process for
strict isolation of match execution.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from src.asso.arena.runner import IsolatedWorker


def main() -> None:
    """Parse arguments and run the isolated worker."""
    parser = argparse.ArgumentParser(
        description="Isolated worker for ASSO Arena"
    )
    parser.add_argument("--job-id", required=True, help="Job ID")
    parser.add_argument("--tournament-id", required=True, help="Tournament ID")
    parser.add_argument("--entrant-id", required=True, help="Entrant ID")
    parser.add_argument("--opponent-id", default="", help="Opponent Entrant ID")
    parser.add_argument("--round", type=int, default=1, help="Round number")
    parser.add_argument("--seed", type=int, default=0, help="Random seed")
    parser.add_argument("--finalizer-token", required=True, help="Finalizer token")
    parser.add_argument("--database-url", required=True, help="Database URL")

    args = parser.parse_args()

    asyncio.run(IsolatedWorker.main(
        job_id=args.job_id,
        tournament_id=args.tournament_id,
        entrant_id=args.entrant_id,
        opponent_id=args.opponent_id,
        round=args.round,
        seed=args.seed,
        finalizer_token=args.finalizer_token,
        database_url=args.database_url,
    ))


if __name__ == "__main__":
    main()
