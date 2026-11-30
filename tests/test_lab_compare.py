"""P07 — development comparison of an exported model vs the baselines (CP07).

Descriptive smoke only: these tests assert the *structure* of the
``asso-paired-dev`` comparison when driven by an exported model, never a
strength claim (the official statistical protocol is P10).
"""

from __future__ import annotations

import pytest

from asso.lab import (
    DatasetConfig,
    LabError,
    TrainConfig,
    development_comparison,
    export_package,
    generate_dataset,
    train_numpy,
)

DATASET = DatasetConfig(seeds=(0, 1, 2, 3, 4, 5))
CONFIG = TrainConfig(hidden=(8,), epochs=2, learning_rate=0.2, batch_decisions=64, seed=1)


@pytest.fixture(scope="module")
def exported_model() -> bytes:
    dataset = generate_dataset(DATASET)
    result = train_numpy(dataset, CONFIG)
    return export_package(result, name="compare-mlp")


def test_comparison_against_random_and_classic_runs(exported_model: bytes) -> None:
    for opponent in ("random", "classic"):
        comparison = development_comparison(
            exported_model, opponent, seeds=range(4), opponent_seed=0
        )
        assert comparison.hands_played == 8  # 4 seeds x 2 orientations
        assert comparison.wins_a + comparison.draws + comparison.wins_b == 8
        assert -100 <= comparison.mean_diff <= 100  # sane hand-point range
        payload = comparison.to_dict()
        assert payload["name_b"] == opponent
        assert len(comparison.digest()) == 64
        # the paired scheme replays each deal in both orientations
        seeds = [hand.seed for hand in comparison.hands]
        assert seeds == sorted(seeds)


def test_comparison_rejects_unknown_opponent(exported_model: bytes) -> None:
    with pytest.raises(LabError):
        development_comparison(exported_model, "unknown", seeds=range(2))
    with pytest.raises(LabError):
        development_comparison(exported_model, "classic", seeds=range(2), opponent_seed=-1)


def test_comparison_matches_the_paired_dev_contract(exported_model: bytes) -> None:
    """Same scheme as the P04 harness: two orientations per development seed."""
    from asso.lab import package_agent_factory
    from asso.sdk import COMPARISON_VERSION, baseline_factory, compare_paired

    model = package_agent_factory(exported_model)
    reference = compare_paired(
        model,
        baseline_factory("classic", seed=0),
        seeds=range(3),
        name_a="model",
        name_b="classic",
    )
    via_lab = development_comparison(exported_model, "classic", seeds=range(3))
    assert via_lab.digest() == reference.digest()
    assert via_lab.hands == reference.hands
    assert reference.to_dict()["comparison_version"] == COMPARISON_VERSION
