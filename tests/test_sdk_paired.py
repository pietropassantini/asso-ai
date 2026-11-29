"""P04 — development paired comparison (CP04: "confronto paired su seed di
sviluppo").

The harness is a reproducible smoke comparison, not the P10 statistical
protocol: every assertion here is *structural* (pairing, orientation,
reproducibility, statistics arithmetic, guard enforcement) and nothing
asserts which baseline is stronger — no playing strength is presumed.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import cast

import pytest

from asso.engine import deal_hand, state_digest
from asso.protocol import Observation
from asso.sdk import (
    COMPARISON_VERSION,
    Agent,
    AgentError,
    BaselineRandom,
    Orientation,
    PairedComparison,
    PairedHand,
    SeatContext,
    baseline_factory,
    classic_factory,
    compare_paired,
    greedy_factory,
    random_factory,
)

PAIRING_SEEDS = range(6)
PAIRING_DIGESTS: dict[str, str] = {
    "greedy-classic": "b4c14193b902a5a91c5a3fd36e7f0d9916af6851dedfd376b117e3e88a89a4a5",
    "random-classic": "1d1933b37cb1f167787db77eebd219e3e7da5c2bd3a1d6ed7bd5c43752e121e8",
    "random-greedy": "c1199c0cebb896bc9550f8b474cf28c17d41a8dca4ecae90467aedc2f6d685c8",
}


def _pairing(name_a: str, name_b: str, *, seed: int = 5) -> PairedComparison:
    return compare_paired(
        baseline_factory(name_a, seed=seed),
        baseline_factory(name_b, seed=seed),
        seeds=PAIRING_SEEDS,
        name_a=name_a,
        name_b=name_b,
    )


def _hand(
    *, seed: int, hand_number: int, orientation: Orientation, points: tuple[int, int]
) -> PairedHand:
    return PairedHand(
        seed=seed,
        hand_number=hand_number,
        orientation=orientation,
        deal_digest="d" * 64,
        action_ids=(),
        points=points,
    )


# ---------------------------------------------------------------------------
# Structure: pairing and orientation
# ---------------------------------------------------------------------------


def test_every_seed_is_played_twice_on_the_same_deal() -> None:
    result = compare_paired(
        greedy_factory(), classic_factory(), seeds=(0, 1, 2), name_a="greedy", name_b="classic"
    )
    assert result.hands_played == 6
    by_seed: dict[int, list[PairedHand]] = {}
    for hand in result.hands:
        by_seed.setdefault(hand.seed, []).append(hand)
    assert sorted(by_seed) == [0, 1, 2]
    for seed, hands in by_seed.items():
        assert sorted(hand.orientation for hand in hands) == ["a_first", "b_first"]
        assert len({hand.deal_digest for hand in hands}) == 1  # the same deal: paired
        assert all(len(hand.action_ids) == 40 for hand in hands)
        assert all(hand.seed == seed for hand in hands)
    assert len({hand.deal_digest for hand in result.hands}) == 3  # deals differ per seed


def test_orientation_flips_the_point_difference_exactly() -> None:
    # The same factory on both sides: the b_first diff must mirror a_first.
    result = compare_paired(
        classic_factory(), classic_factory(), seeds=(0, 1, 2), name_a="X", name_b="X"
    )
    for seed in (0, 1, 2):
        first = next(h for h in result.hands if h.seed == seed and h.orientation == "a_first")
        second = next(h for h in result.hands if h.seed == seed and h.orientation == "b_first")
        assert second.diff == -first.diff
    assert result.wins_a == result.wins_b
    assert result.mean_diff == 0.0


# ---------------------------------------------------------------------------
# Reproducibility (CP04)
# ---------------------------------------------------------------------------


def test_same_seeds_reproduce_the_identical_comparison() -> None:
    first = compare_paired(
        random_factory(4), classic_factory(), seeds=range(8), name_a="random", name_b="classic"
    )
    second = compare_paired(
        random_factory(4), classic_factory(), seeds=range(8), name_a="random", name_b="classic"
    )
    assert first == second
    assert first.digest() == second.digest()


def test_all_baseline_pairings_are_reproducible_with_pinned_digests() -> None:
    digests = {}
    for name_a, name_b in (
        ("random", "greedy"),
        ("random", "classic"),
        ("greedy", "classic"),
    ):
        first = _pairing(name_a, name_b)
        second = _pairing(name_a, name_b)
        assert first == second
        digests[f"{name_a}-{name_b}"] = first.digest()
    assert digests == PAIRING_DIGESTS


def test_comparison_version_is_frozen() -> None:
    assert COMPARISON_VERSION == "asso-paired-dev-0.1.0"


# ---------------------------------------------------------------------------
# Statistics are descriptive arithmetic (no strength claim)
# ---------------------------------------------------------------------------


def test_paired_comparison_statistics() -> None:
    hands = (
        _hand(seed=1, hand_number=1, orientation="a_first", points=(2, 1)),
        _hand(seed=1, hand_number=1, orientation="b_first", points=(0, 2)),
        _hand(seed=2, hand_number=2, orientation="a_first", points=(1, 1)),
        _hand(seed=2, hand_number=2, orientation="b_first", points=(3, 2)),
    )
    result = PairedComparison(name_a="A", name_b="B", seeds=(1, 2), hands=hands)
    assert result.hands_played == 4
    assert result.diffs == (1, -2, 0, 1)
    assert result.wins_a == 2 and result.draws == 1 and result.wins_b == 1
    assert result.mean_diff == 0.0
    assert result.to_dict()["summary"] == {
        "hands_played": 4,
        "wins_a": 2,
        "draws": 1,
        "wins_b": 1,
        "mean_diff": 0.0,
    }


def test_paired_hand_rejects_inconsistent_values() -> None:
    with pytest.raises(ValueError):
        _hand(seed=-1, hand_number=1, orientation="a_first", points=(0, 0))
    with pytest.raises(ValueError):
        _hand(seed=1, hand_number=0, orientation="a_first", points=(0, 0))
    with pytest.raises(ValueError):
        _hand(seed=1, hand_number=1, orientation="sideways", points=(0, 0))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        _hand(seed=1, hand_number=1, orientation="a_first", points=(1, -1))


def test_paired_comparison_rejects_malformed_records() -> None:
    good = _hand(seed=1, hand_number=1, orientation="a_first", points=(1, 0))
    with pytest.raises(ValueError):
        PairedComparison(name_a="", name_b="B", seeds=(1,), hands=(good, good))
    with pytest.raises(ValueError):
        PairedComparison(name_a="A", name_b="B", seeds=(), hands=())
    with pytest.raises(ValueError):
        PairedComparison(name_a="A", name_b="B", seeds=(1,), hands=())
    with pytest.raises(ValueError):
        PairedComparison(name_a="A", name_b="B", seeds=(-1,), hands=(good, good))


# ---------------------------------------------------------------------------
# Negative: the harness enforces the SDK contracts, no fallback
# ---------------------------------------------------------------------------


def test_compare_paired_rejects_bad_seeds_and_names() -> None:
    with pytest.raises(ValueError):
        compare_paired(greedy_factory(), classic_factory(), seeds=())
    with pytest.raises(ValueError):
        compare_paired(greedy_factory(), classic_factory(), seeds=(-1,))
    with pytest.raises(ValueError):
        compare_paired(greedy_factory(), classic_factory(), seeds=(1,), name_a="")
    with pytest.raises(ValueError):
        compare_paired(
            greedy_factory(),
            classic_factory(),
            seeds=cast("Iterable[int]", ("x",)),
        )


def test_compare_paired_enforces_the_agent_lifetime_guard() -> None:
    class SharedAgent(Agent):
        def act(self, observation: Observation) -> str:
            return observation.legal_action_ids[0]

    shared = SharedAgent()

    def rogue(_context: SeatContext) -> Agent:
        return shared

    with pytest.raises(AgentError, match="separate per seat and hand"):
        compare_paired(rogue, classic_factory(), seeds=(0,))


def test_compare_paired_rejects_illegal_agents_without_fallback() -> None:
    class IllegalAgent(Agent):
        def act(self, observation: Observation) -> str:
            return "7D:4S+3C"  # non-canonical, never legal

    def factory(_context: SeatContext) -> Agent:
        return IllegalAgent()

    with pytest.raises(AgentError, match="illegal action"):
        compare_paired(factory, classic_factory(), seeds=(0,))


def test_comparison_dealing_uses_the_specified_lcg() -> None:
    # The deal of seed k is the engine deal of BaselineRandom(k): paired
    # comparisons stay reproducible independently of the CPython random module.
    result = compare_paired(greedy_factory(), classic_factory(), seeds=(9,), name_a="g", name_b="c")
    expected = state_digest(deal_hand(BaselineRandom(9), hand_number=1))
    assert all(hand.deal_digest == expected for hand in result.hands)


def test_stream_digests_of_the_pairings_change_with_the_seed() -> None:
    def digest(seed: int) -> str:
        return compare_paired(
            baseline_factory("random", seed=seed),
            classic_factory(),
            seeds=(0, 1),
            name_a="random",
            name_b="classic",
        ).digest()

    assert digest(1) != digest(2)
