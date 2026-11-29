"""Shared helpers for the P02 engine tests.

Contains the approved P01 fixture loader and a small 64-bit LCG so that the
CP02 soak evidence (10.000 random deals) is reproducible on any platform,
independently of the CPython ``random`` implementation.
"""

from __future__ import annotations

import json
from collections.abc import MutableSequence
from pathlib import Path
from typing import Any, cast

from asso.engine import Action, Card, GameState

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = REPO_ROOT / "docs" / "rules" / "fixtures" / "fixtures.json"


def load_fixtures() -> list[dict[str, Any]]:
    data = cast(dict[str, Any], json.loads(FIXTURES_PATH.read_text(encoding="utf-8")))
    return cast(list[dict[str, Any]], data["fixtures"])


def fixture(fixture_id: str) -> dict[str, Any]:
    for candidate in load_fixtures():
        if candidate["id"] == fixture_id:
            return candidate
    raise AssertionError(f"fixture {fixture_id} not found")


def fixture_state(fixture_data: dict[str, Any]) -> GameState:
    return GameState.from_snapshot(cast(dict[str, Any], fixture_data["initial"]))


def fixture_actions(fixture_data: dict[str, Any]) -> tuple[Action, ...]:
    moves = cast(list[dict[str, Any]], fixture_data["moves"])
    return tuple(Action.from_dict(move) for move in moves)


def action_key(action: Action) -> tuple[str, frozenset[str]]:
    """Order-insensitive action identity: (card id, captured card ids)."""
    return (action.card.id, frozenset(card.id for card in action.capture))


def action_keys(actions: list[Action] | tuple[Action, ...]) -> set[tuple[str, frozenset[str]]]:
    return {action_key(action) for action in actions}


class LcgRandom:
    """Deterministic 64-bit LCG implementing the engine's RandomSource.

    Constants are the Numerical Recipes 64-bit LCG; the algorithm is fully
    specified here, so the CP02 soak digest does not depend on the platform or
    on the CPython ``random`` module version.
    """

    MULTIPLIER = 6364136223846793005
    INCREMENT = 1442695040888963407
    MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.state = seed & self.MASK

    def next_u64(self) -> int:
        self.state = (self.state * self.MULTIPLIER + self.INCREMENT) & self.MASK
        return self.state

    def randrange(self, stop: int) -> int:
        if stop <= 0:
            raise ValueError("stop must be positive")
        return self.next_u64() % stop

    def shuffle(self, cards: MutableSequence[Card]) -> None:
        for index in range(len(cards) - 1, 0, -1):
            other = self.randrange(index + 1)
            cards[index], cards[other] = cards[other], cards[index]
