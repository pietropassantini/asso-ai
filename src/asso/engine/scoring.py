"""Hand scoring and match accumulation (rules §7-§8).

Categories (each worth at most one point, no point on a tie):

- **carte**: most captured cards out of 40 (one point above 20);
- **denari**: most Denari captured out of 10 (one point above 5);
- **settebello**: the team that captured ``7D``;
- **primiera**: highest per-suit primiera sum, missing suit = 0;
- **scope**: one point per scopa, already tracked by the engine.

The match is played to 21 points; a hand closes the match only when a team
reaches the target with a strict lead, otherwise the match continues
(``oltranza`` on a tie at the target, P01 §11.10).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .cards import PRIMIERA_VALUES, SUITS, Card
from .errors import HandNotOverError, InvalidStateError
from .state import TEAMS, GameState, ScorePair, ScoreReason, Team, team_index

SETTEBELLO_CARD_ID = "7D"


@dataclass(frozen=True, slots=True)
class CategoryScore:
    """A majority category: the two counts and the awarded point."""

    team_a: int
    team_b: int
    point_to: Team | None

    def to_dict(self) -> dict[str, Any]:
        return {"team_a": self.team_a, "team_b": self.team_b, "point_to": self.point_to}


@dataclass(frozen=True, slots=True)
class HandScore:
    """Score of one completed hand plus the resulting match decision."""

    carte: CategoryScore
    denari: CategoryScore
    settebello: Team
    primiera: CategoryScore
    scope_points: ScorePair
    hand_points: ScorePair
    game_points_after: ScorePair
    match_over: bool
    reason: ScoreReason

    def to_dict(self) -> dict[str, Any]:
        """Layout of ``expected.hand_score`` in the approved P01 fixtures."""
        return {
            "carte": self.carte.to_dict(),
            "denari": self.denari.to_dict(),
            "settebello": self.settebello,
            "primiera": self.primiera.to_dict(),
            "scope_points": {
                "team_a": self.scope_points[0],
                "team_b": self.scope_points[1],
            },
            "hand_points": {
                "team_a": self.hand_points[0],
                "team_b": self.hand_points[1],
            },
            "game_points_after": {
                "team_a": self.game_points_after[0],
                "team_b": self.game_points_after[1],
            },
            "match_over": self.match_over,
            "reason": self.reason,
        }

    def points_of(self, team: Team) -> int:
        return self.hand_points[team_index(team)]


def primiera_value(pile: Sequence[Card]) -> int:
    """Primiera sum: best card per suit, missing suit counts 0 (§11.5)."""
    total = 0
    for suit in SUITS:
        best = 0
        for card in pile:
            if card.suit == suit:
                best = max(best, PRIMIERA_VALUES[card.rank])
        total += best
    return total


def score_hand(state: GameState) -> HandScore:
    """Score a completed hand and decide the match outcome (rules §7-§8)."""
    hand = state.hand
    if not hand.hand_over:
        raise HandNotOverError(f"cannot score an unfinished hand (move_number {hand.move_number})")
    if hand.table:
        raise InvalidStateError("cannot score a hand with cards still on the table")

    pile_a = hand.pile_of("team_a")
    pile_b = hand.pile_of("team_b")
    primiera_a = primiera_value(pile_a)
    primiera_b = primiera_value(pile_b)
    denari_a = sum(1 for card in pile_a if card.suit == "D")
    denari_b = sum(1 for card in pile_b if card.suit == "D")

    carte = _majority(len(pile_a), len(pile_b))
    denari = _majority(denari_a, denari_b)
    primiera = _majority(primiera_a, primiera_b)
    settebello = _settebello(pile_a, pile_b)

    hand_points = [0, 0]
    for winner in (carte.point_to, denari.point_to, settebello, primiera.point_to):
        if winner is not None:
            hand_points[team_index(winner)] += 1
    hand_points[0] += hand.scope_points("team_a")
    hand_points[1] += hand.scope_points("team_b")

    game_points = (
        state.match.points_of("team_a") + hand_points[0],
        state.match.points_of("team_b") + hand_points[1],
    )
    reached = max(game_points) >= state.match.target_score
    strict_lead = game_points[0] != game_points[1]
    if reached and strict_lead:
        reason: ScoreReason = "target_reached"
    elif reached:
        reason = "tie_at_target"
    else:
        reason = "below_target"

    return HandScore(
        carte=carte,
        denari=denari,
        settebello=settebello,
        primiera=primiera,
        scope_points=hand.scope,
        hand_points=(hand_points[0], hand_points[1]),
        game_points_after=game_points,
        match_over=reached and strict_lead,
        reason=reason,
    )


def _majority(team_a: int, team_b: int) -> CategoryScore:
    point_to: Team | None
    if team_a > team_b:
        point_to = "team_a"
    elif team_b > team_a:
        point_to = "team_b"
    else:
        point_to = None
    return CategoryScore(team_a=team_a, team_b=team_b, point_to=point_to)


def _settebello(pile_a: Sequence[Card], pile_b: Sequence[Card]) -> Team:
    seven_of_denari = Card.from_id(SETTEBELLO_CARD_ID)
    if seven_of_denari in pile_a:
        return "team_a"
    if seven_of_denari in pile_b:
        return "team_b"
    raise InvalidStateError("7D is not in any captured pile: invalid completed hand")


def hand_points_of(score: HandScore) -> dict[Team, int]:
    """Convenience mapping (used by reports and later by the protocol layer)."""
    return {team: score.points_of(team) for team in TEAMS}
