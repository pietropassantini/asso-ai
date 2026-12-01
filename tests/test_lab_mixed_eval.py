"""P09 — mixed evaluation with held-out partners/opponents (``asso-mixed-dev-0.1.0``)."""

from __future__ import annotations

import pytest

from asso.lab import (
    MIXED_VERSION,
    LabError,
    SelfPlayConfig,
    check_held_out,
    held_out_evaluation,
    mixed_evaluation,
)
from asso.sdk import (
    Agent,
    AgentError,
    SeatContext,
    classic_factory,
    greedy_factory,
    random_factory,
)


def test_version_is_frozen() -> None:
    assert MIXED_VERSION == "asso-mixed-dev-0.1.0"


def test_check_held_out_accepts_disjoint_sets() -> None:
    trained = SelfPlayConfig().training_members
    check_held_out(trained, ["classic", "p07", "p08"], ["classic", "p07", "p08"])


@pytest.mark.parametrize(
    ("partners", "opponents", "message"),
    [
        (["classic", "greedy", "p07"], ["classic", "p07", "p08"], "available to training"),
        (["classic", "p07", "p08"], ["random", "p07", "p08"], "available to training"),
        (["classic", "p07"], ["classic", "p07", "p08"], "at least 3"),
        (["classic", "p07", "p07"], ["classic", "p07", "p08"], "repeat"),
    ],
)
def test_check_held_out_negative(partners: list[str], opponents: list[str], message: str) -> None:
    with pytest.raises(LabError, match=message):
        check_held_out(SelfPlayConfig().training_members, partners, opponents)


def test_counts_and_cooperation_delta_definition() -> None:
    result = mixed_evaluation(
        greedy_factory(),
        {"classic": classic_factory(), "random": random_factory(1)},
        {"classic": classic_factory()},
        seeds=[3, 4],
        learner_name="greedy",
    )
    assert result.partners == ("classic", "random")
    assert result.opponents == ("classic",)
    for pair in result.pairs:
        assert len(pair.learner_diffs) == 2 * 4
        assert len(pair.reference_diffs) == 2 * 2
        assert pair.cooperation_delta == pytest.approx(pair.learner_mean - pair.reference_mean)
    record = result.to_dict()
    assert record["mixed_version"] == MIXED_VERSION
    assert "no strength" in record["note"]
    again = mixed_evaluation(
        greedy_factory(),
        {"classic": classic_factory(), "random": random_factory(1)},
        {"classic": classic_factory()},
        seeds=[3, 4],
        learner_name="greedy",
    )
    assert again.digest() == result.digest()


def test_learner_identical_to_partner_has_zero_cooperation_delta() -> None:
    """Regression: L = P (deterministic) reproduces the clone reference exactly."""
    result = mixed_evaluation(
        classic_factory(),
        {"classic": classic_factory()},
        {"greedy": greedy_factory()},
        seeds=[11, 12, 13],
    )
    (pair,) = result.pairs
    assert pair.learner_mean == pytest.approx(pair.reference_mean)
    assert pair.cooperation_delta == pytest.approx(0.0)


def test_negative_inputs() -> None:
    with pytest.raises(LabError, match="at least one partner"):
        mixed_evaluation(classic_factory(), {}, {"c": classic_factory()}, seeds=[1])
    with pytest.raises(LabError, match="deal seed"):
        mixed_evaluation(
            classic_factory(), {"c": classic_factory()}, {"c": classic_factory()}, seeds=[]
        )
    with pytest.raises(LabError, match="repeat"):
        mixed_evaluation(
            classic_factory(), {"c": classic_factory()}, {"c": classic_factory()}, seeds=[1, 1]
        )
    with pytest.raises(LabError, match="overlaps"):
        mixed_evaluation(
            classic_factory(),
            {"c": classic_factory()},
            {"c": classic_factory()},
            seeds=[20_001],
            excluded_seed=SelfPlayConfig().overlaps_training,
        )


def test_reused_agent_objects_are_refused() -> None:
    shared = classic_factory()(SeatContext(seat=1, team="team_a", hand_number=1))

    def reusing(_context: SeatContext) -> Agent:
        return shared

    with pytest.raises(AgentError, match="re-used"):
        mixed_evaluation(reusing, {"c": classic_factory()}, {"g": greedy_factory()}, seeds=[1])


def test_grand_mean_references_cancel_and_per_partner_cooperation_is_reported() -> None:
    """With identical partner/opponent sets the clone references sum to zero."""
    agents = {"classic": classic_factory(), "greedy": greedy_factory()}
    result = mixed_evaluation(random_factory(4), agents, agents, seeds=[21, 22])
    references = [pair.reference_mean for pair in result.pairs]
    assert sum(references) == pytest.approx(0.0)
    assert result.mean_cooperation_delta == pytest.approx(result.mean_learner)
    by_partner = result.cooperation_by_partner()
    assert set(by_partner) == {"classic", "greedy"}
    for partner, value in by_partner.items():
        rows = [p for p in result.pairs if p.partner == partner]
        assert value == pytest.approx(sum(p.cooperation_delta for p in rows) / len(rows))


def test_generic_grid_does_not_claim_held_out_status() -> None:
    """Review N2: the generic API records no held-out checks and says so."""
    result = mixed_evaluation(
        classic_factory(), {"greedy": greedy_factory()}, {"greedy": greedy_factory()}, seeds=[1]
    )
    record = result.to_dict()
    assert result.held_out_checks is None
    assert record["held_out_checks"] is None
    assert "NOT verified" in record["note"]


def test_held_out_evaluation_runs_and_records_the_checks() -> None:
    config = SelfPlayConfig()
    agents = {"classic": classic_factory(), "a": greedy_factory(), "b": random_factory(9)}
    with pytest.raises(LabError, match="available to training"):
        held_out_evaluation(
            classic_factory(),
            {"greedy": greedy_factory(), "x": classic_factory(), "y": classic_factory()},
            agents,
            seeds=[1],
            training_members=config.training_members,
            excluded_seed=config.overlaps_training,
        )
    with pytest.raises(LabError, match="overlaps"):
        held_out_evaluation(
            classic_factory(),
            agents,
            agents,
            seeds=[20_000],
            training_members=config.training_members,
            excluded_seed=config.overlaps_training,
        )
    result = held_out_evaluation(
        classic_factory(),
        agents,
        agents,
        seeds=[1],
        training_members=config.training_members,
        excluded_seed=config.overlaps_training,
    )
    checks = result.to_dict()["held_out_checks"]
    assert checks["training_members"] == sorted(config.training_members)
    assert checks["held_out_partners"] == ["a", "b", "classic"]
    assert checks["deal_overlap_checked"] is True
    assert "names" in checks["basis"]
    assert "checked as held out" in result.to_dict()["note"]
