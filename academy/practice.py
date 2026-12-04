# SPDX-License-Identifier: MIT
"""Run the Scopone checkpoints for days 1 and 2 on public development deals."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from asso.engine import MOVES_PER_HAND, deal_hand
from asso.engine.state import validate_state
from asso.sdk import MultiAgentAdapter, verify_record
from asso.sdk.baselines import BaselineRandom, random_factory
from asso.sdk.paired import compare_paired

from .day01.starter import RandomPolicy
from .day02.starter import Heuristic
from .rookie import read_weights


def soak(hands: int, seed: int) -> dict[str, Any]:
    adapter = MultiAgentAdapter.clone(lambda context: RandomPolicy(seed, context))
    digest = hashlib.sha256()
    for hand, deal_seed in enumerate(range(seed, seed + hands), start=1):
        initial = deal_hand(BaselineRandom(deal_seed), hand_number=hand)
        record = adapter.play_hand(initial)
        if len(record.action_ids) != MOVES_PER_HAND:
            raise RuntimeError(f"hand {hand}: expected {MOVES_PER_HAND} moves")
        validate_state(record.final_state)
        verify_record(record)
        digest.update(record.final_digest.encode("ascii"))
    return {
        "hands": hands,
        "moves": hands * MOVES_PER_HAND,
        "seed": seed,
        "digest": digest.hexdigest(),
    }


def paired(weights: Path, hands: int, seed: int) -> dict[str, Any]:
    values = read_weights(weights)
    result = compare_paired(
        lambda _: Heuristic(values),
        random_factory(seed),
        seeds=range(seed, seed + hands),
        name_a="heuristic",
        name_b="random",
    )
    return result.to_dict() | {"digest": result.digest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", choices=("01", "02"))
    parser.add_argument("--hands", type=int)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--weights", type=Path)
    args = parser.parse_args()
    hands = args.hands if args.hands is not None else (1000 if args.day == "01" else 32)
    if hands < 1 or args.seed < 0:
        parser.error("hands must be positive and seed non-negative")
    if args.day == "02":
        if args.weights is None:
            parser.error("day 02 needs --weights")
        result = paired(args.weights, hands, args.seed)
    else:
        if args.weights is not None:
            parser.error("--weights is only used on day 02")
        result = soak(hands, args.seed)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
