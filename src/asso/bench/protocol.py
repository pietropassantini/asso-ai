"""Frozen official benchmark protocol ``asso-bench-protocol-0.1.0`` (PRD §5, P10).

The protocol is **preregistered**: every statistical choice and every budget
is a field of :data:`OFFICIAL_PROTOCOL`, rendered as canonical JSON and pinned
by :data:`OFFICIAL_PROTOCOL_DIGEST` (a regression test fails on any change).
Runs, plans and reports carry the digest, and the bench refuses an official
plan whose protocol digest differs. Changing a field means a new protocol
version, a new ADR and human sign-off (AGENTS.md: thresholds and contracts).

The numbers that the PRD calls *proposals* — the minimum relevant
difference, the budgets — are frozen here **as proposals to be confirmed**
by the human gate (ADR-0012); freezing them before any evaluation is the
point, not their exact values.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Final

from asso.engine import RULES_VERSION
from asso.protocol import PROTOCOL_VERSION

from .errors import BenchError

BENCH_PROTOCOL_VERSION: Final[str] = "asso-bench-protocol-0.1.0"
SCHEDULE_VERSION: Final[str] = "asso-bench-schedule-0.1.0"
REPORT_VERSION: Final[str] = "asso-bench-report-0.2.0"
PLAN_VERSION: Final[str] = "asso-bench-plan-0.1.0"
LEDGER_VERSION: Final[str] = "asso-bench-ledger-0.1.0"

DEVELOPMENT_SEED_BASE: Final[int] = 1_000_000_000
"""First public development deal seed (above every P04-P09 lab/eval seed)."""

DEVELOPMENT_SEED_SPAN: Final[int] = 1_000_000_000
"""Public development seeds live in ``[BASE, BASE + SPAN)`` (< 2**31)."""

HOLDOUT_SEED_BIT: Final[int] = 1 << 63
"""Every reserved (holdout) deal seed has bit 63 set; public seeds never do."""


def canonical_json(data: Any) -> str:
    """The one JSON rendering every bench digest is computed on."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_json(data: Any) -> str:
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class BenchProtocol:
    """All preregistered choices of the official bench (see module docstring)."""

    version: str = BENCH_PROTOCOL_VERSION
    schedule_version: str = SCHEDULE_VERSION
    rules_version: str = RULES_VERSION
    protocol_version: str = PROTOCOL_VERSION
    # Unit and design (PRD §5).
    primary_unit: str = "team_point_diff_per_hand"
    analysis_block: str = "distribution"
    rotations: int = 4
    team_swaps: int = 2
    # Inference.
    confidence_level: float = 0.95
    alpha: float = 0.05
    bootstrap_resamples: int = 2000
    permutation_resamples: int = 9999
    exact_permutation_max_blocks: int = 16
    multiple_comparisons: str = "holm"
    analysis_seed: int = 20_261_201
    # Pilot and sizing.
    pilot_distributions: int = 1000
    power: float = 0.80
    min_relevant_diff: float = 0.25
    # Ratings (separate for clone and mixed).
    elo_initial: float = 1500.0
    elo_k: float = 16.0
    elo_scale: float = 400.0
    elo_draw_score: float = 0.5
    rating_resamples: int = 200
    # Technical forfeit (timeout / invalid move): no silent fallback.
    forfeit_margin: int = 4
    # Budgets (PRD §5 initial proposals).
    cores_per_worker: int = 1
    memory_mib: int = 512
    decision_ms: int = 100
    max_model_mib: int = 20
    training_budget: str = "equal per learner; measured and published before the course"

    def __post_init__(self) -> None:
        if not 0.0 < self.confidence_level < 1.0 or not 0.0 < self.alpha < 1.0:
            raise BenchError("confidence_level and alpha must be in (0, 1)")
        if not 0.0 < self.power < 1.0:
            raise BenchError("power must be in (0, 1)")
        if self.min_relevant_diff <= 0:
            raise BenchError("min_relevant_diff must be positive")
        for name in (
            "rotations",
            "team_swaps",
            "bootstrap_resamples",
            "permutation_resamples",
            "pilot_distributions",
            "rating_resamples",
            "forfeit_margin",
            "cores_per_worker",
            "memory_mib",
            "decision_ms",
            "max_model_mib",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise BenchError(f"{name} must be a positive int, got {value!r}")
        if self.rotations != 4 or self.team_swaps != 2:
            raise BenchError("the schedule rotates 4 seats/dealers and swaps the 2 teams")
        if self.multiple_comparisons != "holm":
            raise BenchError("only the Holm correction is implemented")

    @property
    def plays_per_distribution(self) -> int:
        return self.rotations * self.team_swaps

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def digest(self) -> str:
        return sha256_json(self.to_dict())


OFFICIAL_PROTOCOL: Final[BenchProtocol] = BenchProtocol()

OFFICIAL_PROTOCOL_DIGEST: Final[str] = (
    "4d5e477b449d93f2a453ba9d3aed1b06bc48013a2104fec51003b8ebe4019157"
)
"""Pinned digest of :data:`OFFICIAL_PROTOCOL` (regression-tested)."""


def require_official(protocol: BenchProtocol) -> None:
    """Refuse any protocol that is not the frozen official one."""
    if protocol.digest() != OFFICIAL_PROTOCOL_DIGEST:
        raise BenchError(
            f"protocol digest {protocol.digest()} is not the frozen official "
            f"{BENCH_PROTOCOL_VERSION} ({OFFICIAL_PROTOCOL_DIGEST})"
        )


__all__ = [
    "BENCH_PROTOCOL_VERSION",
    "DEVELOPMENT_SEED_BASE",
    "DEVELOPMENT_SEED_SPAN",
    "HOLDOUT_SEED_BIT",
    "LEDGER_VERSION",
    "OFFICIAL_PROTOCOL",
    "OFFICIAL_PROTOCOL_DIGEST",
    "PLAN_VERSION",
    "REPORT_VERSION",
    "SCHEDULE_VERSION",
    "BenchProtocol",
    "canonical_json",
    "require_official",
    "sha256_json",
]
