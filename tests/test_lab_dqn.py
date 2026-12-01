"""P08 — DQN over candidate actions: transitions, team reward, replay, training.

Positive, negative and regression tests for :mod:`asso.lab.replay_buffer`,
:mod:`asso.lab.dqn` and :mod:`asso.lab.rl_export` (CP08, ADR-0010).
"""

from __future__ import annotations

import dataclasses
import math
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
    DQN_TRAINER_VERSION,
    MAX_SEED,
    REWARD_VERSION,
    TRANSITION_VERSION,
    DqnConfig,
    DqnResult,
    MlpSpec,
    NumPyMlp,
    ReplayBuffer,
    TrainingError,
    Transition,
    export_dqn_package,
    greedy_q_factory,
    seat_transitions,
    seed_summary,
    train_dqn,
    trusted_teaching_agent_factory,
)
from asso.lab import dqn as dqn_module
from asso.lab.dqn import (
    GreedyQAgent,
    LearnerAgent,
    candidate_rows,
    dqn_update,
    greedy_index,
    huber,
    learner_team_for,
    td_targets,
)
from asso.protocol import PublicMove, observe
from asso.runtime import load_package, validate_package
from asso.sdk import (
    BaselineRandom,
    HandRecord,
    MultiAgentAdapter,
    check_agent,
    classic_factory,
    compare_paired,
)
from asso.sdk.encoder import FEATURE_DIM

SMALL = DqnConfig(
    seed=0,
    episodes=6,
    buffer_capacity=64,
    warmup_transitions=16,
    batch_transitions=8,
    updates_per_episode=2,
    target_sync_updates=3,
    epsilon_decay_episodes=4,
    eval_every=3,
    eval_seeds=(500, 501),
    hidden=(16,),
)


@pytest.fixture(scope="module")
def small_run() -> DqnResult:
    return train_dqn(SMALL)


def _rows(n: int, value: float = 0.0) -> np.ndarray[Any, np.dtype[np.float32]]:
    return np.full((n, FEATURE_DIM), value, dtype=np.float32)


def _trace(seat: int = 1) -> tuple[tuple[int, ...], tuple[Any, ...], tuple[int, ...]]:
    first = seat  # any 1..4 start; the seat then plays every 4 moves
    moves = tuple(first + 4 * k for k in range(10))
    rows = tuple(_rows(3, float(k)) for k in range(10))
    chosen = tuple(k % 3 for k in range(10))
    return moves, rows, chosen


# --------------------------------------------------------------------- versions


def test_contract_versions_are_frozen() -> None:
    assert DQN_TRAINER_VERSION == "asso-dqn-0.2.0"
    assert REWARD_VERSION == "asso-team-reward-0.1.0"
    assert TRANSITION_VERSION == "asso-transition-0.1.0"


# ------------------------------------------------------------------ transitions


def test_seat_transitions_chain_same_seat_and_pay_team_reward_once() -> None:
    moves, rows, chosen = _trace(seat=2)
    transitions = seat_transitions(
        episode=1, seat=2, moves=moves, candidate_rows=rows, chosen=chosen, team_reward=3
    )
    assert len(transitions) == 10
    for k, transition in enumerate(transitions):
        assert transition.seat == 2
        assert transition.move_number == moves[k]
        np.testing.assert_array_equal(transition.state_row, rows[k][chosen[k]])
        if k < 9:
            assert not transition.done
            assert transition.reward == 0.0
            assert transition.next_move_number == moves[k] + 4
            assert transition.next_rows is not None
            np.testing.assert_array_equal(transition.next_rows, rows[k + 1])
        else:
            assert transition.done
            assert transition.reward == 3.0
            assert transition.next_rows is None
            assert transition.next_move_number is None


def test_stored_experience_is_read_only() -> None:
    moves, rows, chosen = _trace()
    transitions = seat_transitions(
        episode=1, seat=1, moves=moves, candidate_rows=rows, chosen=chosen, team_reward=0
    )
    with pytest.raises(ValueError):
        transitions[0].state_row[0] = 5.0
    nxt = transitions[0].next_rows
    assert nxt is not None
    with pytest.raises(ValueError):
        nxt[0, 0] = 5.0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"moves": (*(1 + 4 * k for k in range(9)), 38)}, "does not follow"),
        ({"moves": tuple(1 + 4 * k for k in range(9))}, "aligned"),
        ({"chosen": (5,) + (0,) * 9}, "outside"),
    ],
)
def test_seat_transitions_reject_incoherent_traces(change: dict[str, Any], message: str) -> None:
    moves, rows, chosen = _trace()
    kwargs: dict[str, Any] = {"moves": moves, "candidate_rows": rows, "chosen": chosen}
    kwargs.update(change)
    with pytest.raises(TrainingError, match=message):
        seat_transitions(episode=1, seat=1, team_reward=0, **kwargs)


def test_seat_transitions_reject_wrong_decision_count() -> None:
    rows = tuple(_rows(2) for _ in range(9))
    with pytest.raises(TrainingError, match="10 decisions"):
        seat_transitions(
            episode=1,
            seat=1,
            moves=tuple(1 + 4 * k for k in range(9)),
            candidate_rows=rows,
            chosen=(0,) * 9,
            team_reward=0,
        )


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"move_number": 5, "reward": 1.0, "next_rows": _rows(2), "done": False}, "terminal"),
        ({"move_number": 5, "reward": 0.0, "next_rows": None, "done": True}, "last decision"),
        ({"move_number": 38, "reward": 0.0, "next_rows": _rows(2), "done": False}, "done=True"),
        ({"move_number": 38, "reward": 1.0, "next_rows": _rows(2), "done": True}, "no next"),
        ({"move_number": 5, "reward": 0.0, "next_rows": _rows(0), "done": False}, "next_rows"),
        (
            {
                "move_number": 5,
                "reward": 0.0,
                "next_rows": np.zeros((2, 3), np.float32),
                "done": False,
            },
            "next_rows",
        ),
        ({"move_number": 38, "reward": math.nan, "next_rows": None, "done": True}, "finite"),
        ({"move_number": 41, "reward": 0.0, "next_rows": None, "done": True}, "move_number"),
        ({"move_number": 38, "reward": 0.0, "next_rows": None, "done": 1}, "bool"),
    ],
)
def test_transition_contract_negative(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(TrainingError, match=message):
        Transition(episode=1, seat=1, state_row=_rows(1)[0], **kwargs)


def test_transition_rejects_non_finite_row_and_bad_seat() -> None:
    row = _rows(1)[0].copy()
    row[3] = np.inf
    with pytest.raises(TrainingError, match="finite"):
        Transition(1, 1, 38, row, 0.0, None, True)
    with pytest.raises(TrainingError, match="seat"):
        Transition(1, 5, 38, _rows(1)[0], 0.0, None, True)
    with pytest.raises(TrainingError, match="episode"):
        Transition(0, 1, 38, _rows(1)[0], 0.0, None, True)


# ---------------------------------------------------------------- replay buffer


def _terminal(value: float) -> Transition:
    return Transition(1, 1, 40, _rows(1, value)[0], value, None, True)


def test_replay_buffer_ring_overwrites_oldest() -> None:
    buffer = ReplayBuffer(3, FEATURE_DIM)
    for value in range(5):
        buffer.add(_terminal(float(value)))
    assert len(buffer) == 3
    assert buffer.total_added == 5
    rng = np.random.Generator(np.random.PCG64(0))
    rewards = sorted(t.reward for t in buffer.sample(rng, 3))
    assert rewards == [2.0, 3.0, 4.0]


def test_replay_buffer_sampling_is_seeded_and_without_replacement() -> None:
    buffer = ReplayBuffer(50, FEATURE_DIM)
    for value in range(50):
        buffer.add(_terminal(float(value)))
    first = [t.reward for t in buffer.sample(np.random.Generator(np.random.PCG64(7)), 20)]
    second = [t.reward for t in buffer.sample(np.random.Generator(np.random.PCG64(7)), 20)]
    assert first == second
    assert len(set(first)) == 20


def test_replay_buffer_negative() -> None:
    with pytest.raises(TrainingError, match="capacity"):
        ReplayBuffer(0, FEATURE_DIM)
    with pytest.raises(TrainingError, match="dim"):
        ReplayBuffer(4, 0)
    buffer = ReplayBuffer(4, FEATURE_DIM)
    with pytest.raises(TrainingError, match="cannot sample"):
        buffer.sample(np.random.Generator(np.random.PCG64(0)), 1)
    with pytest.raises(TrainingError, match="Transition"):
        buffer.add("not a transition")  # type: ignore[arg-type]
    small = ReplayBuffer(4, 3)
    with pytest.raises(TrainingError, match="features"):
        small.add(_terminal(0.0))
    buffer.add(_terminal(0.0))
    with pytest.raises(TrainingError, match="sample size"):
        buffer.sample(np.random.Generator(np.random.PCG64(0)), 0)


# ------------------------------------------------------------- losses / targets


def test_huber_value_and_gradient() -> None:
    residual = np.asarray([0.5, -2.0, 3.0], dtype=np.float64)
    loss, grad = huber(residual, 1.0)
    assert loss == pytest.approx((0.125 + 1.5 + 2.5) / 3)
    np.testing.assert_allclose(grad, np.asarray([0.5, -1.0, 1.0]) / 3, rtol=1e-6)


def test_td_targets_terminal_and_bootstrapped() -> None:
    spec = MlpSpec(hidden=(4,))
    net = NumPyMlp.initialize(spec, seed=3)
    gen = np.random.Generator(np.random.PCG64(1))
    next_rows = gen.standard_normal((3, FEATURE_DIM)).astype(np.float32)
    live = Transition(1, 1, 1, _rows(1)[0], 0.0, next_rows, False)
    done = Transition(1, 1, 37, _rows(1)[0], -2.0, None, True)
    targets = td_targets([live, done], net, 0.5)
    expected = 0.5 * float(net.forward(next_rows).max())
    assert targets[0] == pytest.approx(expected, rel=1e-6)
    assert targets[1] == -2.0


def test_generic_backprop_matches_finite_differences() -> None:
    spec = MlpSpec(hidden=(5,), activation="tanh")
    net = NumPyMlp.initialize(spec, seed=11)
    gen = np.random.Generator(np.random.PCG64(2))
    rows = gen.standard_normal((4, FEATURE_DIM)).astype(np.float32)
    target = np.asarray([0.3, -0.2, 1.0, 0.0])

    def mse(scores: Any) -> tuple[float, Any]:
        diff = scores.astype(np.float64) - target
        return float((diff**2).mean()), (2 * diff / diff.shape[0]).astype(np.float32)

    _, grads = net.loss_and_grad_from_scores(rows, mse)
    weight, bias = net.layers()[1]
    h = 0.05
    for index in range(weight.shape[0]):
        layers = list(net.layers())
        plus = weight.copy()
        plus[index, 0] += h
        minus = weight.copy()
        minus[index, 0] -= h
        layers[1] = (plus, bias)
        up = mse(NumPyMlp(layers, spec).forward(rows))[0]
        layers[1] = (minus, bias)
        down = mse(NumPyMlp(layers, spec).forward(rows))[0]
        assert grads[1][0][index, 0] == pytest.approx((up - down) / (2 * h), rel=5e-2, abs=2e-4)


def test_generic_backprop_rejects_bad_loss_functions() -> None:
    net = NumPyMlp.initialize(MlpSpec(hidden=(3,)), seed=0)
    rows = _rows(2, 0.1)
    with pytest.raises(TrainingError, match="non-finite loss"):
        net.loss_and_grad_from_scores(rows, lambda s: (math.inf, s))
    with pytest.raises(TrainingError, match="shape"):
        net.loss_and_grad_from_scores(rows, lambda s: (0.0, np.zeros(3, np.float32)))
    with pytest.raises(TrainingError, match="non-finite score gradient"):
        net.loss_and_grad_from_scores(rows, lambda s: (0.0, np.full(2, np.nan, np.float32)))


def test_dqn_update_moves_q_towards_targets() -> None:
    spec = MlpSpec(hidden=(8,))
    online = NumPyMlp.initialize(spec, seed=4)
    target = NumPyMlp(online.layers(), spec)
    rows = np.random.Generator(np.random.PCG64(5)).random((6, FEATURE_DIM)).astype(np.float32)
    batch = [Transition(1, 1, 37, rows[i], float(i % 3) - 1.0, None, True) for i in range(6)]
    losses = [
        dqn_update(online, target, batch, gamma=1.0, learning_rate=0.05, huber_delta=1.0)
        for _ in range(40)
    ]
    assert losses[-1] < losses[0]
    with pytest.raises(TrainingError, match="at least one"):
        dqn_update(online, target, [], gamma=1.0, learning_rate=0.05, huber_delta=1.0)


def test_direct_transition_owns_detached_read_only_arrays() -> None:
    """Review N2: a caller mutating its arrays cannot change stored experience."""
    row = np.zeros(FEATURE_DIM, dtype=np.float32)
    nxt = np.ones((2, FEATURE_DIM), dtype=np.float32)
    transition = Transition(1, 1, 1, row, 0.0, nxt, False)
    buffer = ReplayBuffer(4, FEATURE_DIM)
    buffer.add(transition)
    row[0] = 123.0
    nxt[0, 0] = 456.0
    stored = buffer.sample(np.random.Generator(np.random.PCG64(0)), 1)[0]
    assert stored.state_row[0] == 0.0
    assert stored.next_rows is not None
    assert stored.next_rows[0, 0] == 1.0
    assert not stored.state_row.flags.writeable
    assert not stored.next_rows.flags.writeable
    assert not np.shares_memory(stored.state_row, row)
    assert not np.shares_memory(stored.next_rows, nxt)


def test_transition_rejects_non_float32_arrays() -> None:
    with pytest.raises(TrainingError, match="float32"):
        Transition(1, 1, 38, np.zeros(FEATURE_DIM, dtype=np.float64), 0.0, None, True)
    with pytest.raises(TrainingError, match="float32"):
        Transition(1, 1, 5, _rows(1)[0], 0.0, np.zeros((2, FEATURE_DIM), np.float64), False)


def test_learner_team_schedule_is_balanced_against_the_lead() -> None:
    """Review N1: learner team and leading team are decoupled (period 4)."""
    combos: dict[tuple[str, bool], int] = {}
    for episode in range(1, 41):
        team = learner_team_for(episode)
        state = deal_hand(BaselineRandom(0), hand_number=episode)
        assert state.hand.turn is not None
        leads = team_of_position(state.hand.turn) == team
        combos[(team, leads)] = combos.get((team, leads), 0) + 1
    assert combos == {
        ("team_a", True): 10,
        ("team_a", False): 10,
        ("team_b", True): 10,
        ("team_b", False): 10,
    }
    with pytest.raises(TrainingError, match="episode"):
        learner_team_for(0)


def test_epsilon_end_is_first_reached_after_decay_intervals() -> None:
    """Review N3: ``epsilon_decay_episodes`` counts intervals (default end at 401)."""
    config = DqnConfig()
    assert config.epsilon_decay_episodes == 400
    assert config.epsilon(400) == pytest.approx(0.052375)
    assert config.epsilon(400) > config.epsilon_end
    assert config.epsilon(401) == config.epsilon_end


def test_greedy_index_uses_first_maximum() -> None:
    assert greedy_index(np.asarray([1.0, 3.0, 3.0, 0.0], dtype=np.float32)) == 1


# ---------------------------------------------------------------------- config


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"episodes": 0}, "episodes"),
        ({"seed": -1}, "seed"),
        ({"seed": True}, "seed"),
        ({"gamma": 0.0}, "gamma"),
        ({"gamma": 1.5}, "gamma"),
        ({"learning_rate": math.nan}, "learning_rate"),
        ({"epsilon_start": 0.1, "epsilon_end": 0.5}, "epsilon_end"),
        ({"epsilon_start": 1.2}, "epsilon_start"),
        ({"opponent": "expert"}, "opponent"),
        ({"eval_opponent": "expert"}, "eval_opponent"),
        ({"batch_transitions": 128, "buffer_capacity": 64}, "batch_transitions"),
        ({"warmup_transitions": 100, "buffer_capacity": 64}, "warmup"),
        ({"eval_seeds": ()}, "eval_seeds"),
        ({"eval_seeds": (500, 500)}, "repeat"),
        ({"eval_seeds": (10_002,)}, "overlap the training deals"),
        ({"eval_seeds": (MAX_SEED,)}, "2\\*\\*64"),
        ({"deal_seed_base": MAX_SEED - 2, "episodes": 5}, "2\\*\\*64"),
        ({"hidden": ()}, "hidden"),
        ({"hidden": (0,)}, "hidden"),
        ({"activation": "gelu"}, "activation"),
        ({"huber_delta": 0.0}, "huber"),
        ({"time_budget_s": -1.0}, "time_budget"),
        ({"target_sync_updates": 0}, "target_sync"),
    ],
)
def test_config_negative(change: dict[str, Any], message: str) -> None:
    with pytest.raises(TrainingError, match=message):
        dataclasses.replace(DqnConfig(), **change)


def test_epsilon_schedule_is_linear_and_clamped() -> None:
    config = DqnConfig(epsilon_start=1.0, epsilon_end=0.1, epsilon_decay_episodes=10)
    assert config.epsilon(1) == 1.0
    assert config.epsilon(6) == pytest.approx(0.55)
    assert config.epsilon(11) == pytest.approx(0.1)
    assert config.epsilon(500) == pytest.approx(0.1)


def test_train_dqn_rejects_non_config() -> None:
    with pytest.raises(TrainingError, match="DqnConfig"):
        train_dqn({"episodes": 1})  # type: ignore[arg-type]


# --------------------------------------------------------------------- training


def test_small_run_records_curves_and_evaluations(small_run: DqnResult) -> None:
    result = small_run
    assert result.episodes_run == 6
    assert not result.stopped_early
    assert result.trainer_version == DQN_TRAINER_VERSION
    # two learner seats x 10 decisions per hand, never an opponent decision
    assert result.transitions_added == 6 * 20
    assert [r.transitions for r in result.episodes] == [20] * 6
    assert [r.learner_team for r in result.episodes] == [
        "team_a",
        "team_a",
        "team_b",
        "team_b",
        "team_a",
        "team_a",
    ]
    assert [r.learner_leads for r in result.episodes] == [True, False, False, True, True, False]
    assert [r.deal_seed for r in result.episodes] == list(range(10_000, 10_006))
    assert [r.episode for r in result.evaluations] == [0, 3, 6]
    assert all(r.hands_played == 4 for r in result.evaluations)
    # warmup 16 transitions is reached after the first hand
    assert result.updates == 2 * 6
    assert result.target_syncs == 4
    assert result.episodes[0].epsilon == 1.0
    assert result.episodes[-1].epsilon == SMALL.epsilon_end
    assert all(r.mean_loss is not None and math.isfinite(r.mean_loss) for r in result.episodes)
    record = result.to_dict()
    assert set(record["timings"]) == {"play_s", "update_s", "eval_s"}
    assert record["environment"]["numpy"] != ""


def test_training_is_reproducible_and_seed_sensitive(small_run: DqnResult) -> None:
    again = train_dqn(SMALL)
    assert again.digest() == small_run.digest()
    assert again.weights_sha256 == small_run.weights_sha256
    other = train_dqn(dataclasses.replace(SMALL, seed=1))
    assert other.weights_sha256 != small_run.weights_sha256
    assert other.digest() != small_run.digest()


def test_digest_excludes_timings_and_environment(small_run: DqnResult) -> None:
    clone = dataclasses.replace(
        small_run, elapsed_s=123.0, timings=(("play_s", 9.0),), environment=(("x", "y"),)
    )
    assert clone.digest() == small_run.digest()


def test_result_rejects_tampered_weights(small_run: DqnResult) -> None:
    with pytest.raises(TrainingError, match="weights_sha256"):
        dataclasses.replace(small_run, weights_sha256="0" * 64)
    with pytest.raises(TrainingError, match="trainer version"):
        dataclasses.replace(small_run, trainer_version="asso-dqn-9")
    with pytest.raises(TrainingError, match="consecutive"):
        dataclasses.replace(small_run, episodes=small_run.episodes[1:])


def test_time_budget_stops_between_episodes() -> None:
    result = train_dqn(dataclasses.replace(SMALL, time_budget_s=1e-9))
    assert result.stopped_early
    assert result.episodes_run == 0
    assert [r.episode for r in result.evaluations] == [0]


Captured = tuple[list[HandRecord], list[Transition]]


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> Iterator[Captured]:
    records: list[HandRecord] = []
    transitions: list[Transition] = []
    original_play = MultiAgentAdapter.play_hand
    original_add = ReplayBuffer.add

    def play(self: MultiAgentAdapter, state: Any) -> HandRecord:
        record = original_play(self, state)
        records.append(record)
        return record

    def add(self: ReplayBuffer, transition: Transition) -> None:
        transitions.append(transition)
        original_add(self, transition)

    monkeypatch.setattr(MultiAgentAdapter, "play_hand", play)
    monkeypatch.setattr(ReplayBuffer, "add", add)
    yield records, transitions


def test_transitions_are_the_acting_seats_real_observations(
    captured: Captured,
) -> None:
    """Coherence + non-interference: every stored row is re-derived from the log."""
    records, transitions = captured
    config = dataclasses.replace(SMALL, episodes=2, eval_every=10)
    result = train_dqn(config)
    # the initial evaluation plays first: pick each training hand by its exact deal
    training_records = []
    for meta in result.episodes:
        deal = state_digest(deal_hand(BaselineRandom(meta.deal_seed), hand_number=meta.episode))
        matches = [r for r in records if state_digest(r.initial_state) == deal]
        assert len(matches) == 1
        training_records.append(matches[0])
    by_episode: dict[int, list[Transition]] = {}
    for transition in transitions:
        by_episode.setdefault(transition.episode, []).append(transition)
    for episode, record in enumerate(training_records, start=1):
        meta = result.episodes[episode - 1]
        learner_seats = {s for s in POSITIONS if team_of_position(s) == meta.learner_team}
        stored = by_episode[episode]
        assert {t.seat for t in stored} == learner_seats
        # rebuild every seat observation from the verified log
        expected: dict[tuple[int, int], Any] = {}
        state = record.initial_state
        history: list[PublicMove] = []
        for action_id in record.action_ids:
            seat = state.hand.turn
            assert seat is not None
            observation = observe(state, seat, history)
            expected[(seat, observation.move_number)] = (
                candidate_rows(observation),
                observation.legal_action_ids.index(action_id),
            )
            action = next(a for a in observation.legal_actions if a.action_id == action_id)
            step = apply_action(state, action)
            history.append(PublicMove.from_event(step.event))
            state = step.state
        points = finish_hand(record.final_state).score.hand_points
        mine = 0 if meta.learner_team == "team_a" else 1
        assert meta.team_reward == points[mine] - points[1 - mine]
        terminal_rewards = set()
        for transition in stored:
            rows, chosen = expected[(transition.seat, transition.move_number)]
            np.testing.assert_array_equal(transition.state_row, rows[chosen])
            if transition.done:
                terminal_rewards.add(transition.reward)
            else:
                next_rows, _ = expected[(transition.seat, transition.move_number + 4)]
                assert transition.next_rows is not None
                np.testing.assert_array_equal(transition.next_rows, next_rows)
        # both partners receive the same team reward on their terminal transition
        assert terminal_rewards == {float(meta.team_reward)}
        assert sum(1 for t in stored if t.done) == 2


def test_learner_agent_refuses_foreign_seat() -> None:
    state = deal_hand(BaselineRandom(3))
    seat = state.hand.turn
    assert seat is not None
    observation = observe(state, seat, [])
    net = NumPyMlp.initialize(MlpSpec(hidden=(4,)), seed=0)
    other = 1 if seat != 1 else 2
    agent = LearnerAgent(net, seat=other, epsilon=0.0, rng=np.random.Generator(np.random.PCG64(0)))
    with pytest.raises(TrainingError, match="asked to act"):
        agent.act(observation)


def test_greedy_q_factory_is_a_frozen_snapshot() -> None:
    spec = MlpSpec(hidden=(4,))
    net = NumPyMlp.initialize(spec, seed=0)
    factory = greedy_q_factory(net)
    state = deal_hand(BaselineRandom(9))
    seat = state.hand.turn
    assert seat is not None
    observation = observe(state, seat, [])
    agent = factory(None)  # type: ignore[arg-type]
    assert isinstance(agent, GreedyQAgent)
    before = agent.act(observation)
    grads = tuple((np.ones_like(w), np.ones_like(b)) for w, b in net.layers())
    net.apply_gradients(grads, 10.0)  # mutate the live network heavily
    assert factory(None).act(observation) == before  # type: ignore[arg-type]


def test_seed_summary_over_three_training_seeds() -> None:
    base = dataclasses.replace(SMALL, episodes=2, eval_every=10)
    results = [train_dqn(dataclasses.replace(base, seed=seed)) for seed in (0, 1, 2)]
    summary = seed_summary(results)
    assert summary.seeds == (0, 1, 2)
    assert len(summary.final_mean_diffs) == 3
    assert summary.mean == pytest.approx(float(np.mean(summary.final_mean_diffs)))
    assert summary.std >= 0.0
    assert "no improvement is claimed" in summary.to_dict()["note"]
    with pytest.raises(TrainingError, match="appears twice"):
        seed_summary([results[0], results[0]])
    different = train_dqn(dataclasses.replace(base, seed=3, learning_rate=0.02))
    with pytest.raises(TrainingError, match="differ only by seed"):
        seed_summary([results[0], different])
    with pytest.raises(TrainingError, match="at least one"):
        seed_summary([])


# ----------------------------------------------------------------------- export


def test_export_is_valid_deterministic_and_legal(small_run: DqnResult) -> None:
    data = export_dqn_package(small_run, name="dqn-test")
    assert export_dqn_package(small_run, name="dqn-test") == data
    package = load_package(data)
    declared = package.manifest.declared
    assert declared["trainer_version"] == DQN_TRAINER_VERSION
    assert declared["reward_version"] == REWARD_VERSION
    assert declared["run_sha256"] == small_run.digest()
    assert "elapsed_s" not in declared
    card = package.model_card
    assert "no" in card and "improvement" in card
    report = validate_package(data, strict=False)
    assert report.valid, report
    factory = trusted_teaching_agent_factory(data)
    conformance = check_agent(factory, seeds=range(2), require_deterministic=True)
    assert conformance.passed, conformance


def test_exported_policy_matches_the_in_process_greedy_policy(small_run: DqnResult) -> None:
    spec = MlpSpec(hidden=SMALL.hidden, activation=SMALL.activation)
    net = NumPyMlp(small_run.layers, spec)
    exported = trusted_teaching_agent_factory(export_dqn_package(small_run, name="dqn-test"))
    a = compare_paired(greedy_q_factory(net), classic_factory(), seeds=(700, 701))
    b = compare_paired(exported, classic_factory(), seeds=(700, 701))
    assert [h.action_ids for h in a.hands] == [h.action_ids for h in b.hands]


def test_export_rejects_empty_name(small_run: DqnResult) -> None:
    with pytest.raises(ValueError, match="name"):
        export_dqn_package(small_run, name="")


def test_module_never_claims_strength() -> None:
    text = (dqn_module.__doc__ or "").lower()
    assert "no improvement is claimed" in text
