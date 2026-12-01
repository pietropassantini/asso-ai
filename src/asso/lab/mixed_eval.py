"""Mixed (cooperation) evaluation with held-out partners and opponents (P09).

CP09 asks for a comparison with "almeno 3 compagni e avversari esclusi dal
training". Contract ``asso-mixed-dev-0.1.0`` (descriptive, development):

- for every ordered pair ``(partner P, opponent O)`` and every evaluation deal
  seed, the learner L plays the same deal in **four** arrangements — team A
  or team B (orientation swap), and L on the first or the second seat of its
  team (P on the other) — against the clone team ``O + O``;
- the **clone reference** ``P + P`` vs ``O + O`` is played on the same deals
  in both orientations, so ``cooperation_delta = mean(L+P) - mean(P+P)``
  reads as "what replacing one copy of P by the learner changes", per pair.
  Read it **per partner** (:meth:`MixedEvaluation.cooperation_by_partner`):
  when partners and opponents are the same set, the clone references of
  ``(P, O)`` and ``(O, P)`` are exact negatives on the same deals, so the
  grand mean of the references is 0 and the grand-mean delta equals the
  grand-mean learner difference by construction;
- every hand is re-verified with :func:`~asso.sdk.verify_record`; one
  :class:`~asso.sdk.AgentLifetimeGuard` spans the whole evaluation, so no
  agent object is ever reused across seats, hands or arrangements;
- **held-out status is recorded, never assumed** (review N2):
  :func:`mixed_evaluation` is the generic grid and does not know the training
  provenance, so its result carries ``held_out_checks = None`` and a neutral
  note. :func:`held_out_evaluation` is the CP09 entry point: it requires the
  training members and the training-deal predicate, runs
  :func:`check_held_out` (names the training could draw, at least three
  partners and three opponents) and the deal-overlap check, and records them
  in ``held_out_checks``. The checks are **name-based**: the caller must make
  sure each name maps to the agent/package it claims (names alone cannot
  authenticate aliased factories or packages).

Numbers are per-hand team point differences (PRD §5 unit), descriptive only:
no confidence intervals, no permutation tests, no rating, no strength claim
(the official protocol is P10).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from asso.engine import deal_hand, finish_hand, state_digest
from asso.sdk import (
    AgentFactory,
    AgentLifetimeGuard,
    BaselineRandom,
    MultiAgentAdapter,
    verify_record,
)

from .dataset import MAX_SEED
from .errors import LabError

MIXED_VERSION: Final[str] = "asso-mixed-dev-0.1.0"
"""Frozen identity of the mixed-evaluation scheme."""

MIN_HELD_OUT: Final[int] = 3
"""CP09: at least three held-out partners and three held-out opponents."""

_ARRANGEMENTS: Final[tuple[tuple[str, int], ...]] = (
    ("team_a", 0),
    ("team_a", 1),
    ("team_b", 0),
    ("team_b", 1),
)
"""(learner team, learner position within the team's seat pair)."""

_TEAM_SEATS: Final[Mapping[str, tuple[int, int]]] = {"team_a": (1, 3), "team_b": (2, 4)}


@dataclass(frozen=True, slots=True)
class PairResult:
    """Learner + P vs O + O, and the clone reference P + P vs O + O."""

    partner: str
    opponent: str
    learner_diffs: tuple[int, ...]
    reference_diffs: tuple[int, ...]

    @property
    def learner_mean(self) -> float:
        return sum(self.learner_diffs) / len(self.learner_diffs)

    @property
    def reference_mean(self) -> float:
        return sum(self.reference_diffs) / len(self.reference_diffs)

    @property
    def cooperation_delta(self) -> float:
        return self.learner_mean - self.reference_mean

    @property
    def learner_wins(self) -> int:
        return sum(1 for diff in self.learner_diffs if diff > 0)

    @property
    def learner_losses(self) -> int:
        return sum(1 for diff in self.learner_diffs if diff < 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "partner": self.partner,
            "opponent": self.opponent,
            "learner_hands": len(self.learner_diffs),
            "learner_wins": self.learner_wins,
            "learner_losses": self.learner_losses,
            "learner_mean": self.learner_mean,
            "reference_hands": len(self.reference_diffs),
            "reference_mean": self.reference_mean,
            "cooperation_delta": self.cooperation_delta,
            "learner_diffs": list(self.learner_diffs),
            "reference_diffs": list(self.reference_diffs),
        }


@dataclass(frozen=True, slots=True)
class MixedEvaluation:
    """All pairs of one mixed evaluation (descriptive)."""

    learner: str
    seeds: tuple[int, ...]
    pairs: tuple[PairResult, ...]
    version: str = MIXED_VERSION
    held_out_checks: Mapping[str, Any] | None = None
    """Checks run by :func:`held_out_evaluation`; ``None`` for the generic grid."""

    @property
    def partners(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(pair.partner for pair in self.pairs))

    @property
    def opponents(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(pair.opponent for pair in self.pairs))

    @property
    def mean_learner(self) -> float:
        return sum(pair.learner_mean for pair in self.pairs) / len(self.pairs)

    @property
    def mean_cooperation_delta(self) -> float:
        return sum(pair.cooperation_delta for pair in self.pairs) / len(self.pairs)

    def by_partner(self) -> dict[str, float]:
        """Mean learner diff per partner (averaged over opponents)."""
        return {
            partner: sum(p.learner_mean for p in self.pairs if p.partner == partner)
            / sum(1 for p in self.pairs if p.partner == partner)
            for partner in self.partners
        }

    def cooperation_by_partner(self) -> dict[str, float]:
        """Mean ``cooperation_delta`` per partner (averaged over opponents).

        This is the informative cooperation summary; the grand mean collapses
        to :attr:`mean_learner` when partners and opponents coincide.
        """
        return {
            partner: sum(p.cooperation_delta for p in self.pairs if p.partner == partner)
            / sum(1 for p in self.pairs if p.partner == partner)
            for partner in self.partners
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "mixed_version": self.version,
            "learner": self.learner,
            "seeds": list(self.seeds),
            "partners": list(self.partners),
            "opponents": list(self.opponents),
            "pairs": [pair.to_dict() for pair in self.pairs],
            "summary": {
                "mean_learner": self.mean_learner,
                "mean_cooperation_delta": self.mean_cooperation_delta,
                "by_partner": self.by_partner(),
            },
            "held_out_checks": (
                None if self.held_out_checks is None else dict(self.held_out_checks)
            ),
            "note": (
                (
                    "Descriptive development numbers with partners/opponents checked "
                    "as held out from training (name-based, see held_out_checks); "
                    if self.held_out_checks is not None
                    else "Descriptive development numbers; held-out status NOT verified "
                    "by this call (use held_out_evaluation for CP09); "
                )
                + "no strength or improvement is claimed (official protocol: P10)."
            ),
        }

    def digest(self) -> str:
        text = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_held_out(
    training_members: Iterable[str],
    partners: Iterable[str],
    opponents: Iterable[str],
    *,
    minimum: int = MIN_HELD_OUT,
) -> None:
    """Refuse evaluation agents that the training could draw (CP09)."""
    trained = set(training_members)
    partner_names = list(partners)
    opponent_names = list(opponents)
    for role, names in (("partners", partner_names), ("opponents", opponent_names)):
        if len(set(names)) != len(names):
            raise LabError(f"held-out {role} must not repeat a name")
        if len(names) < minimum:
            raise LabError(f"CP09 needs at least {minimum} held-out {role}, got {len(names)}")
        leaked = sorted(set(names) & trained)
        if leaked:
            raise LabError(f"held-out {role} were available to training: {leaked}")


def _diff_for(points: tuple[int, int], team: str) -> int:
    return points[0] - points[1] if team == "team_a" else points[1] - points[0]


def mixed_evaluation(
    learner: AgentFactory,
    partners: Mapping[str, AgentFactory],
    opponents: Mapping[str, AgentFactory],
    *,
    seeds: Sequence[int],
    learner_name: str = "learner",
    excluded_seed: Callable[[int], bool] | None = None,
) -> MixedEvaluation:
    """Play every (partner, opponent) pair on `seeds` (see module docstring)."""
    if not partners or not opponents:
        raise LabError("mixed evaluation needs at least one partner and one opponent")
    seed_tuple = tuple(seeds)
    if not seed_tuple:
        raise LabError("mixed evaluation needs at least one deal seed")
    for seed in seed_tuple:
        if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < MAX_SEED:
            raise LabError(f"seeds must be ints in [0, 2**64), got {seed!r}")
        if excluded_seed is not None and excluded_seed(seed):
            raise LabError(f"evaluation seed {seed} overlaps the training deals")
    if len(set(seed_tuple)) != len(seed_tuple):
        raise LabError("evaluation seeds must not repeat")
    guard = AgentLifetimeGuard()
    pairs: list[PairResult] = []
    for partner_name, partner in partners.items():
        for opponent_name, opponent in opponents.items():
            learner_diffs: list[int] = []
            reference_diffs: list[int] = []
            for hand_number, seed in enumerate(seed_tuple, start=1):
                state = deal_hand(BaselineRandom(seed), hand_number=hand_number)
                deal = state_digest(state)
                for team, slot in _ARRANGEMENTS:
                    seats = _TEAM_SEATS[team]
                    other = _TEAM_SEATS["team_b" if team == "team_a" else "team_a"]
                    factories: dict[int, AgentFactory] = {
                        seats[slot]: learner,
                        seats[1 - slot]: partner,
                        other[0]: opponent,
                        other[1]: opponent,
                    }
                    learner_diffs.append(_play(factories, state, deal, guard, team))
                for team in ("team_a", "team_b"):
                    seats = _TEAM_SEATS[team]
                    other = _TEAM_SEATS["team_b" if team == "team_a" else "team_a"]
                    factories = {
                        seats[0]: partner,
                        seats[1]: partner,
                        other[0]: opponent,
                        other[1]: opponent,
                    }
                    reference_diffs.append(_play(factories, state, deal, guard, team))
            pairs.append(
                PairResult(
                    partner=partner_name,
                    opponent=opponent_name,
                    learner_diffs=tuple(learner_diffs),
                    reference_diffs=tuple(reference_diffs),
                )
            )
    return MixedEvaluation(learner=learner_name, seeds=seed_tuple, pairs=tuple(pairs))


def held_out_evaluation(
    learner: AgentFactory,
    partners: Mapping[str, AgentFactory],
    opponents: Mapping[str, AgentFactory],
    *,
    seeds: Sequence[int],
    training_members: Iterable[str],
    excluded_seed: Callable[[int], bool],
    learner_name: str = "learner",
    minimum: int = MIN_HELD_OUT,
) -> MixedEvaluation:
    """CP09 mixed evaluation: held-out checks run **and recorded** (review N2).

    Refuses partners/opponents the training could draw, fewer than `minimum`
    of each, and deals for which `excluded_seed` is true; the result records
    the training members, the held-out names and the deal check.
    """
    members = sorted(set(training_members))
    check_held_out(members, partners, opponents, minimum=minimum)
    if not callable(excluded_seed):
        raise LabError("excluded_seed must be the training-deal predicate")
    result = mixed_evaluation(
        learner,
        partners,
        opponents,
        seeds=seeds,
        learner_name=learner_name,
        excluded_seed=excluded_seed,
    )
    checks = {
        "training_members": members,
        "held_out_partners": sorted(partners),
        "held_out_opponents": sorted(opponents),
        "minimum": minimum,
        "deal_overlap_checked": True,
        "basis": "names (caller maps each name to its agent/package)",
    }
    return MixedEvaluation(
        learner=result.learner,
        seeds=result.seeds,
        pairs=result.pairs,
        held_out_checks=checks,
    )


def _play(
    factories: Mapping[int, AgentFactory],
    state: Any,
    deal: str,
    guard: AgentLifetimeGuard,
    team: str,
) -> int:
    record = MultiAgentAdapter(factories, guard=guard).play_hand(state)
    verify_record(record)
    if state_digest(record.initial_state) != deal:  # pragma: no cover - adapter contract
        raise LabError("played hand does not start from the evaluated deal")
    points = finish_hand(record.final_state).score.hand_points
    return _diff_for((points[0], points[1]), team)


__all__ = [
    "MIN_HELD_OUT",
    "MIXED_VERSION",
    "MixedEvaluation",
    "PairResult",
    "check_held_out",
    "held_out_evaluation",
    "mixed_evaluation",
]
