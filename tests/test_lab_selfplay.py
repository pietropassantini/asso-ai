"""P09 — ASSO Zero self-play: pools, checkpoints, state separation, memory, export."""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest

from asso.engine import (
    POSITIONS,
    apply_action,
    deal_hand,
    finish_hand,
    state_digest,
    team_of_position,
)
from asso.lab import (
    SELFPLAY_VERSION,
    Checkpoint,
    MlpSpec,
    NumPyMlp,
    ReplayBuffer,
    SelfPlayConfig,
    SelfPlayResult,
    TrainingError,
    Transition,
    export_selfplay_package,
    train_selfplay,
    trusted_teaching_agent_factory,
)
from asso.lab.dqn import LearnerAgent, candidate_rows
from asso.protocol import PublicMove, observe
from asso.runtime import load_package, validate_package
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import (
    MEMORY_ENCODER_ID,
    MEMORY_FEATURE_DIM,
    BaselineRandom,
    HandRecord,
    MultiAgentAdapter,
    check_agent,
    classic_factory,
    compare_paired,
)
from asso.sdk.encoder import FEATURE_DIM

SMALL = SelfPlayConfig(
    episodes=12,
    checkpoint_every=4,
    pool_size=2,
    buffer_capacity=128,
    warmup_transitions=16,
    batch_transitions=8,
    updates_per_episode=2,
    target_sync_updates=3,
    epsilon_decay_episodes=8,
    eval_every=6,
    eval_seeds=(600, 601),
    hidden=(16,),
)


@pytest.fixture(scope="module")
def small_run() -> SelfPlayResult:
    return train_selfplay(SMALL)


def test_versions_and_defaults() -> None:
    assert SELFPLAY_VERSION == "asso-selfplay-0.1.0"
    config = SelfPlayConfig()
    assert config.encoder == MEMORY_ENCODER_ID
    assert config.input_dim == MEMORY_FEATURE_DIM
    assert "classic" not in config.training_members  # held out by default


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"encoder": "asso-gru@0.1.0"}, "official encoder"),
        ({"train_partners": ()}, "train_partners"),
        ({"train_partners": ("self", "self")}, "repeat"),
        ({"train_partners": ("expert",)}, "unknown pool member"),
        ({"train_opponents": ("self",)}, "unknown pool member"),
        ({"train_partners": ("checkpoint",)}, "before any checkpoint"),
        ({"train_opponents": ("checkpoint",)}, "before any checkpoint"),
        ({"pool_size": 0}, "pool_size"),
        ({"checkpoint_every": 0}, "checkpoint_every"),
        ({"eval_opponent": "classic"}, "training-pool opponent"),
        ({"eval_opponent": "latest"}, "baseline"),
        ({"eval_seeds": (20_005,)}, "overlap"),
        ({"eval_seeds": (600, 600)}, "repeat"),
        ({"episodes": 0}, "episodes"),
        ({"gamma": 0.0}, "gamma"),
        ({"epsilon_end": 1.0, "epsilon_start": 0.5}, "epsilon_end"),
    ],
)
def test_config_negative(change: dict[str, Any], message: str) -> None:
    with pytest.raises(TrainingError, match=message):
        dataclasses.replace(SelfPlayConfig(), **change)


def test_train_selfplay_rejects_non_config() -> None:
    with pytest.raises(TrainingError, match="SelfPlayConfig"):
        train_selfplay({})  # type: ignore[arg-type]


def test_small_run_cycle_pools_and_checkpoints(small_run: SelfPlayResult) -> None:
    result = small_run
    assert result.episodes_run == 12 and not result.stopped_early
    assert [c.episode for c in result.checkpoints] == [4, 8, 12]
    assert [e.episode for e in result.evaluations] == [0, 6, 12]
    for record in result.episodes:
        expected = 20 if record.partner == "self" else 10
        assert record.transitions == expected
        assert len(record.learner_seats) == (2 if record.partner == "self" else 1)
        assert all(team_of_position(s) == record.learner_team for s in record.learner_seats)
        # a checkpoint can only be drawn once one exists (episode > 4)
        if record.episode <= 4:
            assert record.partner != "checkpoint" and record.opponent != "checkpoint"
        if record.partner == "checkpoint":
            assert record.partner_checkpoint is not None
            assert record.partner_checkpoint < record.episode
        if record.opponent == "checkpoint":
            assert record.opponent_checkpoint is not None
            assert record.opponent_checkpoint < record.episode
    assert sum(r.learner_leads for r in result.episodes) == 6
    assert result.transitions_added == sum(r.transitions for r in result.episodes)
    assert result.weights_sha256 != result.checkpoints[0].weights_sha256


def test_draws_cover_every_pool_kind_over_a_longer_schedule() -> None:
    config = dataclasses.replace(SMALL, episodes=40, eval_every=100, updates_per_episode=1)
    result = train_selfplay(config)
    partners = Counter(r.partner for r in result.episodes)
    opponents = Counter(r.opponent for r in result.episodes)
    assert set(partners) == set(config.train_partners)
    assert set(opponents) == set(config.train_opponents)
    assert "classic" not in partners and "classic" not in opponents


def test_training_is_reproducible_and_seed_sensitive(small_run: SelfPlayResult) -> None:
    again = train_selfplay(SMALL)
    assert again.digest() == small_run.digest()
    assert [c.weights_sha256 for c in again.checkpoints] == [
        c.weights_sha256 for c in small_run.checkpoints
    ]
    other = train_selfplay(dataclasses.replace(SMALL, seed=1))
    assert other.digest() != small_run.digest()


def test_result_validation(small_run: SelfPlayResult) -> None:
    with pytest.raises(TrainingError, match="weights_sha256"):
        dataclasses.replace(small_run, weights_sha256="0" * 64)
    with pytest.raises(TrainingError, match="consecutive"):
        dataclasses.replace(small_run, episodes=small_run.episodes[1:])
    with pytest.raises(TrainingError, match="version"):
        dataclasses.replace(small_run, version="asso-selfplay-9")
    clone = dataclasses.replace(small_run, elapsed_s=99.0, timings=(), environment=())
    assert clone.digest() == small_run.digest()


# ------------------------------------------------------------ state separation


def test_checkpoints_are_frozen_read_only_snapshots(small_run: SelfPlayResult) -> None:
    checkpoint = small_run.checkpoints[0]
    weight, _ = checkpoint.layers[0]
    assert not weight.flags.writeable
    net = checkpoint.network(small_run.spec)
    grads = tuple((np.ones_like(w), np.ones_like(b)) for w, b in net.layers())
    with pytest.raises(ValueError):
        net.apply_gradients(grads, 0.1)
    with pytest.raises(TrainingError, match="weights_sha256"):
        Checkpoint(episode=1, weights_sha256="0" * 64, layers=checkpoint.layers)


def test_checkpoint_copies_its_source_weights() -> None:
    spec = MlpSpec(hidden=(4,))
    net = NumPyMlp.initialize(spec, seed=0)
    checkpoint = Checkpoint.of(net, 3)
    before = checkpoint.weights_sha256
    grads = tuple((np.ones_like(w), np.ones_like(b)) for w, b in net.layers())
    net.apply_gradients(grads, 1.0)
    assert Checkpoint(3, before, checkpoint.layers).weights_sha256 == before


Captured = tuple[list[HandRecord], list[Transition], list[LearnerAgent]]


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> Iterator[Captured]:
    records: list[HandRecord] = []
    transitions: list[Transition] = []
    learners: list[LearnerAgent] = []
    original_play = MultiAgentAdapter.play_hand
    original_add = ReplayBuffer.add
    original_init = LearnerAgent.__init__

    def play(self: MultiAgentAdapter, state: Any) -> HandRecord:
        record = original_play(self, state)
        records.append(record)
        return record

    def add(self: ReplayBuffer, transition: Transition) -> None:
        transitions.append(transition)
        original_add(self, transition)

    def init(self: LearnerAgent, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        learners.append(self)

    monkeypatch.setattr(MultiAgentAdapter, "play_hand", play)
    monkeypatch.setattr(ReplayBuffer, "add", add)
    monkeypatch.setattr(LearnerAgent, "__init__", init)
    yield records, transitions, learners


def test_only_learner_seats_learn_and_rows_are_the_public_memory_rows(
    captured: Captured,
) -> None:
    """State separation: per-seat transitions rebuilt from the log with the memory encoder."""
    records, transitions, learners = captured
    config = dataclasses.replace(SMALL, episodes=8, eval_every=100)
    result = train_selfplay(config)
    assert len({id(agent) for agent in learners}) == len(learners)  # never reused
    for meta in result.episodes:
        deal = state_digest(deal_hand(BaselineRandom(meta.deal_seed), hand_number=meta.episode))
        (record,) = [r for r in records if state_digest(r.initial_state) == deal]
        stored = [t for t in transitions if t.episode == meta.episode]
        assert {t.seat for t in stored} == set(meta.learner_seats)
        expected: dict[tuple[int, int], Any] = {}
        state = record.initial_state
        history: list[PublicMove] = []
        for action_id in record.action_ids:
            seat = state.hand.turn
            assert seat is not None
            observation = observe(state, seat, history)
            rows = candidate_rows(observation, MEMORY_ENCODER_ID)
            assert rows.shape[1] == MEMORY_FEATURE_DIM
            expected[(seat, observation.move_number)] = (
                rows,
                observation.legal_action_ids.index(action_id),
            )
            action = next(a for a in observation.legal_actions if a.action_id == action_id)
            step = apply_action(state, action)
            history.append(PublicMove.from_event(step.event))
            state = step.state
        points = finish_hand(record.final_state).score.hand_points
        mine = 0 if meta.learner_team == "team_a" else 1
        assert meta.team_reward == points[mine] - points[1 - mine]
        for transition in stored:
            rows, chosen = expected[(transition.seat, transition.move_number)]
            np.testing.assert_array_equal(transition.state_row, rows[chosen])
            if transition.done:
                assert transition.reward == meta.team_reward
            else:
                nxt, _ = expected[(transition.seat, transition.move_number + 4)]
                assert transition.next_rows is not None
                np.testing.assert_array_equal(transition.next_rows, nxt)
        partner_seats = {s for s in POSITIONS if team_of_position(s) == meta.learner_team} - set(
            meta.learner_seats
        )
        assert not any(t.seat in partner_seats for t in stored)


# ---------------------------------------------------------------- export/ablation


def test_export_memory_package_is_valid_and_matches_in_process_policy(
    small_run: SelfPlayResult,
) -> None:
    data = export_selfplay_package(small_run, name="asso-zero-test")
    assert export_selfplay_package(small_run, name="asso-zero-test") == data
    package = load_package(data)
    assert package.pipeline.encoder == MEMORY_ENCODER_ID
    assert package.manifest.declared["encoder"] == MEMORY_ENCODER_ID
    assert package.manifest.declared["run_sha256"] == small_run.digest()
    assert validate_package(data, strict=False).valid
    exported = trusted_teaching_agent_factory(data)
    assert check_agent(exported, seeds=range(2), require_deterministic=True).passed
    a = compare_paired(small_run.greedy_factory(), classic_factory(), seeds=(900, 901))
    b = compare_paired(exported, classic_factory(), seeds=(900, 901))
    assert [h.action_ids for h in a.hands] == [h.action_ids for h in b.hands]


def test_history_ablation_trains_the_canonical_twin() -> None:
    config = dataclasses.replace(SMALL, episodes=4, eval_every=100, encoder=ENCODER_ID)
    result = train_selfplay(config)
    assert result.layers[0][0].shape[0] == FEATURE_DIM
    package = load_package(export_selfplay_package(result, name="asso-zero-nomem"))
    assert package.pipeline.encoder == ENCODER_ID
    assert package.manifest.raw["encoder"]["id"] == ENCODER_ID


def test_time_budget_stops_between_episodes() -> None:
    result = train_selfplay(dataclasses.replace(SMALL, time_budget_s=1e-9))
    assert result.stopped_early and result.episodes_run == 0
    assert [e.episode for e in result.evaluations] == [0]
