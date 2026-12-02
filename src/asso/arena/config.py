"""Arena configuration (ADR-0013, PRD §5).

All configuration is loaded from environment variables with sensible defaults.
This follows the 12-factor app pattern and makes the arena portable across
environments (local, CI, production).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from typing import Final, get_type_hints


@dataclass(frozen=True)
class ArenaConfig:
    """Configuration for the Arena backend.

    All values are loaded from environment variables with sensible defaults.
    Override by setting environment variables or passing keyword arguments.
    """

    # --- Database ---
    database_url: str = "postgresql://localhost:5432/asso_arena"
    """PostgreSQL connection string. Use sqlite+aiosqlite:// for testing."""

    # --- Server ---
    host: str = "127.0.0.1"
    port: int = 8080
    debug: bool = False
    workers: int = 1

    # --- Archive limits (bytes) ---
    max_archive_bytes: int = 21 * 1024 * 1024  # 21 MiB (matches runtime limit)

    # --- Quotas ---
    max_entrants_per_user: int = 100
    max_active_entrants_per_user: int = 10
    max_tournaments_per_user: int = 20
    max_jobs_per_user: int = 50

    # --- Rate limiting ---
    rate_limit_per_minute: int = 60
    rate_limit_burst: int = 10

    # --- Job lease ---
    job_lease_seconds: int = 300  # 5 minutes
    job_max_retries: int = 3

    # --- Authentication ---
    auth_enabled: bool = True
    auth_token_header: str = "Authorization"
    auth_token_prefix: str = "Bearer "
    # In production, this would be a public key or JWKS endpoint
    auth_public_key: str = ""

    # --- Strict isolation ---
    strict_isolation: bool = True
    """When True, the arena requires strict process isolation for tournament
    execution. Falls back to in-process if False or unavailable."""

    # --- CORS ---
    cors_origins: list[str] = field(default_factory=lambda: ["*"])

    # --- Logging ---
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> ArenaConfig:
        """Load configuration from environment variables."""
        kwargs: dict[str, object] = {}
        # Use get_type_hints to resolve string annotations from __future__
        type_hints = get_type_hints(cls)
        for f in fields(cls):
            env_name = f.name.upper()
            value = os.environ.get(env_name)
            if value is not None:
                field_type = type_hints.get(f.name, f.type)
                # Handle string type annotations
                if isinstance(field_type, str):
                    field_type = str
                if field_type is str:
                    kwargs[f.name] = value
                elif field_type is int:
                    kwargs[f.name] = int(value)
                elif field_type is bool:
                    kwargs[f.name] = value.lower() in ("1", "true", "yes", "on")
                elif field_type is list or (isinstance(field_type, str) and field_type.startswith("list")):
                    kwargs[f.name] = [x.strip() for x in value.split(",") if x.strip()]
        return cls(**kwargs)  # type: ignore[arg-type]

    def get_database_url(self) -> str:
        """Return the effective database URL."""
        return self.database_url

    def is_strict_isolation_available(self) -> bool:
        """Check if strict isolation is available on this platform."""
        if not self.strict_isolation:
            return True
        # Check for OS-level isolation (cgroups on Linux, etc.)
        try:
            import os
            return os.path.exists("/sys/fs/cgroup") or os.name != "nt"
        except ImportError:
            return False
