"""Arena configuration (ADR-0013, PRD §5).

Every value is finite and documented. Loading follows the 12-factor pattern:
the ``ARENA_*`` environment variables override the defaults. The database URL
must select an explicit async driver (``postgresql+asyncpg`` in production,
``sqlite+aiosqlite`` for local tests); migrations run the equivalent sync
driver through :mod:`asso.arena.migrate`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from asso.runtime.limits import DEFAULT_LIMITS

_MIB = 1024 * 1024


def _default_storage_dir() -> Path:
    return Path("var") / "arena"


@dataclass(frozen=True)
class ArenaConfig:
    """Configuration for the Arena API process and the dedicated runner.

    All quotas are finite and enforced transactionally (see
    :mod:`asso.arena.quota`); the values below are the documented defaults.
    """

    # --- Database (explicit async driver required) ---
    database_url: str = "postgresql+asyncpg://localhost:5432/asso_arena"

    # --- Local persistent storage (ledger files, holdout keys) ---
    storage_dir: Path = field(default_factory=_default_storage_dir)

    # --- Server ---
    host: str = "127.0.0.1"
    port: int = 8080
    workers: int = 1

    # --- Ingestion limits ---
    max_archive_bytes: int = DEFAULT_LIMITS.max_archive_bytes
    """Canonical P05 archive limit (21 MiB)."""
    max_body_overhead_bytes: int = 64 * 1024
    """Multipart overhead allowed on top of the archive limit."""

    # --- Per-actor quotas (checked atomically in one transaction) ---
    max_entrants_per_actor: int = 100
    max_active_entrants_per_actor: int = 10
    max_bytes_per_actor: int = 512 * _MIB
    max_concurrent_validations: int = 2
    max_queued_jobs: int = 200
    max_tournaments_per_edition: int = 50

    # --- Tournament limits (calendar cost checked before queueing) ---
    max_distributions_per_tournament: int = 1_000
    max_plays_per_tournament: int = 100_000

    # --- Request rate limiting (per API instance) ---
    rate_limit_per_minute: int = 60
    rate_limit_burst: int = 10

    # --- Job queue ---
    job_lease_seconds: int = 600
    heartbeat_interval_seconds: float = 30.0
    max_requeue_attempts: int = 2
    """Finite cap on lease-expiry requeues for non-official jobs."""

    # --- Runner ---
    runner_concurrency: int = 1
    """Configurable worker concurrency of the dedicated runner."""
    runner_poll_interval_seconds: float = 1.0

    # --- Authentication (fail closed; ADR-0013 provisioned credentials) ---
    admin_bootstrap_token: str = ""
    """Raw one-time token provisioned via env for the initial admin principal.
    Only its SHA-256 verifier is persisted; the secret never touches the DB."""

    @property
    def max_body_bytes(self) -> int:
        """Total request body cap (archive + multipart overhead), pre-parse."""
        return self.max_archive_bytes + self.max_body_overhead_bytes

    @classmethod
    def from_env(cls) -> ArenaConfig:
        """Load the configuration, overriding defaults with ``ARENA_*`` variables."""
        kwargs: dict[str, object] = {}
        string_fields = {
            "database_url",
            "host",
            "admin_bootstrap_token",
        }
        int_fields = {
            "port",
            "workers",
            "max_archive_bytes",
            "max_body_overhead_bytes",
            "max_entrants_per_actor",
            "max_active_entrants_per_actor",
            "max_bytes_per_actor",
            "max_concurrent_validations",
            "max_queued_jobs",
            "max_tournaments_per_edition",
            "max_distributions_per_tournament",
            "max_plays_per_tournament",
            "rate_limit_per_minute",
            "rate_limit_burst",
            "job_lease_seconds",
            "max_requeue_attempts",
            "runner_concurrency",
        }
        float_fields = {"heartbeat_interval_seconds", "runner_poll_interval_seconds"}
        for name in string_fields | int_fields | float_fields:
            raw = os.environ.get(f"ARENA_{name.upper()}")
            if raw is None or raw == "":
                continue
            if name in int_fields:
                kwargs[name] = int(raw)
            elif name in float_fields:
                kwargs[name] = float(raw)
            else:
                kwargs[name] = raw
        storage_dir = os.environ.get("ARENA_STORAGE_DIR")
        if storage_dir:
            kwargs["storage_dir"] = Path(storage_dir)
        return cls(**kwargs)  # type: ignore[arg-type]


__all__ = ["ArenaConfig"]
