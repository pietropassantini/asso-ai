"""Package entry point.

Usage:
    python -m src.asso.arena
    python -m src.asso.arena.server
    python -m src.asso.arena.isolated_worker
"""

from __future__ import annotations

from .server import main

if __name__ == "__main__":
    main()
