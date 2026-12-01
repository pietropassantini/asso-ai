"""DQN over candidate actions with team reward (PRD §4 P08, ADR-0010).

The Q-network **is** the runtime scorer: ``Q(s, a) = MLP(encode(obs, a))``
on the official ``asso-canonical@0.1.0`` row (observation + candidate move),
in the exact builder layout of :mod:`asso.lab.numpy_net`. Acting greedily
with it is therefore the runtime decision rule (first maximum in canonical
order), and the trained weights export to a validated ``.asso`` package with
no conversion step.

One training **episode** is one hand (``asso-dqn-0.2.0``):

1. deal ``deal_seed_base + episode - 1`` with the frozen SplitMix64 stream at
   ``hand_number = episode`` (the dealer rotates, so the lead varies);
2. the learner team follows the period-4 schedule ``A, A, B, B`` (seats 1/3
   or 2/4), so it leads half of the hands (:func:`learner_team_for`), and
   faces one **frozen** baseline on the other team; the hand is
   played through the real SDK path (:class:`~asso.sdk.MultiAgentAdapter`,
   fresh agents per seat and hand, one :class:`~asso.sdk.AgentLifetimeGuard`
   for the whole run) and re-verified with :func:`~asso.sdk.verify_record`;
3. each learner seat acts ε-greedily on the online network (seeded PCG64
   exploration stream) and records its own decisions; after the hand the
   decisions are chained into **per-seat** transitions (seat decision →
   same seat's next decision; terminal after its tenth), with the **team
   reward** ``points_mine - points_theirs`` paid on the terminal transition
   of both partners (:mod:`asso.lab.replay_buffer`);
4. once the buffer holds ``warmup_transitions``, run ``updates_per_episode``
   mini-batch updates: target ``y = r + gamma·(1-done)·max_a' Q_target(s', a')``
   over the legal actions of the seat's next decision, Huber loss on
   ``Q_online(s, a) - y``, manual backprop and plain SGD; the target network
   is a frozen copy re-synchronised every ``target_sync_updates`` updates;
5. every ``eval_every`` episodes (and before training / at the end) the greedy
   network is evaluated in-process with the frozen development paired harness
   (``asso-paired-dev-0.2.0``) on **evaluation seeds disjoint from the
   training deals**. These are *development* curves, not results: the
   official protocol is P10 and no improvement is claimed without evidence.

Determinism: same config → same deals, same exploration, same mini-batches,
same arithmetic → identical weights and :meth:`DqnResult.digest` in the same
NumPy/BLAS environment (ADR-0009 boundary). Wall-clock timings and the
environment fingerprint are recorded but excluded from the digest; a soft
``time_budget_s`` stops between episodes, so identical weights are promised
only for the same completed episode count (recorded in the digest).
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from asso.engine import deal_hand, finish_hand, team_of_position
from asso.protocol import Observation
from asso.runtime import OFFICIAL_ENCODERS
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import (
    BASELINE_NAMES,
    Agent,
    AgentFactory,
    AgentLifetimeGuard,
    BaselineRandom,
    MultiAgentAdapter,
    PairedComparison,
    SeatContext,
    baseline_factory,
    compare_paired,
    encode_batch,
    verify_record,
)
from asso.sdk.encoder import FEATURE_DIM

from .dataset import MAX_SEED
from .errors import TrainingError
from .numpy_net import ACTIVATIONS, MAX_HIDDEN, MAX_LAYERS, Activation, Layer, MlpSpec, NumPyMlp
from .replay_buffer import TRANSITION_VERSION, ReplayBuffer, Transition, seat_transitions
from .train import environment_fingerprint, weights_digest

DQN_TRAINER_VERSION: Final[str] = "asso-dqn-0.2.0"
"""Frozen identity of the DQN trainer contract (ADR-0010)."""

REWARD_VERSION: Final[str] = "asso-team-reward-0.1.0"
"""Terminal team reward = hand points of my team minus the other team's."""

EXPLORATION_SEED_OFFSET: Final[int] = 2_000_003
"""Added to the config seed for the ε-greedy PCG64 stream."""

SAMPLING_SEED_OFFSET: Final[int] = 3_000_017
"""Added to the config seed for the replay-sampling PCG64 stream."""

MAX_EPISODES: Final[int] = 1_000_000
MAX_EVAL_SEEDS: Final[int] = 4096

_NON_IDENTITY_KEYS: Final[frozenset[str]] = frozenset(
    {"elapsed_s", "stopped_early", "environment", "timings"}
)

Rows = npt.NDArray[np.float32]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True, slots=True)
class DqnConfig:
    """Complete, validated configuration of one DQN run."""

    seed: int = 0
    episodes: int = 600
    deal_seed_base: int = 10_000
    opponent: str = "classic"
    opponent_seed: int = 0
    hidden: tuple[int, ...] = (64, 32)
    activation: Activation = "relu"
    learning_rate: float = 0.01
    gamma: float = 1.0
    batch_transitions: int = 64
    buffer_capacity: int = 8192
    warmup_transitions: int = 256
    updates_per_episode: int = 8
    target_sync_updates: int = 50
    epsilon_start: float = 1.0
    epsilon_end: float = 0.05
    epsilon_decay_episodes: int = 400
    huber_delta: float = 1.0
    eval_every: int = 100
    eval_seeds: tuple[int, ...] = tuple(range(500, 532))
    eval_opponent: str | None = None
    time_budget_s: float = 900.0

    def __post_init__(self) -> None:
        for name in ("seed", "opponent_seed"):
            value = getattr(self, name)
            if not _is_int(value) or value < 0:
                raise TrainingError(f"{name} must be a non-negative int, got {value!r}")
        if not _is_int(self.episodes) or not 1 <= self.episodes <= MAX_EPISODES:
            raise TrainingError(f"episodes must be 1..{MAX_EPISODES}, got {self.episodes!r}")
        if not _is_int(self.deal_seed_base) or self.deal_seed_base < 0:
            raise TrainingError(f"deal_seed_base must be >= 0, got {self.deal_seed_base!r}")
        if self.deal_seed_base + self.episodes > MAX_SEED:
            raise TrainingError("training deal seeds must stay below 2**64 (RNG alias domain)")
        for name in ("opponent", "eval_opponent"):
            value = getattr(self, name)
            if name == "eval_opponent" and value is None:
                continue
            if value not in BASELINE_NAMES:
                raise TrainingError(f"{name} must be one of {BASELINE_NAMES}, got {value!r}")
        if not isinstance(self.hidden, tuple) or not 1 <= len(self.hidden) <= MAX_LAYERS:
            raise TrainingError(f"hidden must hold 1..{MAX_LAYERS} widths, got {self.hidden!r}")
        for width in self.hidden:
            if not _is_int(width) or not 1 <= width <= MAX_HIDDEN:
                raise TrainingError(f"hidden widths must be 1..{MAX_HIDDEN} ints, got {width!r}")
        if self.activation not in ACTIVATIONS:
            raise TrainingError(f"activation must be one of {ACTIVATIONS}, got {self.activation!r}")
        if not _is_number(self.learning_rate) or self.learning_rate <= 0:
            raise TrainingError(f"learning_rate must be positive, got {self.learning_rate!r}")
        if not _is_number(self.gamma) or not 0.0 < float(self.gamma) <= 1.0:
            raise TrainingError(f"gamma must be in (0, 1], got {self.gamma!r}")
        for name in (
            "batch_transitions",
            "buffer_capacity",
            "updates_per_episode",
            "target_sync_updates",
            "epsilon_decay_episodes",
            "eval_every",
        ):
            value = getattr(self, name)
            if not _is_int(value) or value < 1:
                raise TrainingError(f"{name} must be a positive int, got {value!r}")
        if not _is_int(self.warmup_transitions) or self.warmup_transitions < 0:
            raise TrainingError(f"warmup_transitions must be >= 0, got {self.warmup_transitions!r}")
        if self.batch_transitions > self.buffer_capacity:
            raise TrainingError("batch_transitions cannot exceed buffer_capacity")
        if self.warmup_transitions > self.buffer_capacity:
            raise TrainingError("warmup_transitions cannot exceed buffer_capacity")
        for name in ("epsilon_start", "epsilon_end"):
            value = getattr(self, name)
            if not _is_number(value) or not 0.0 <= float(value) <= 1.0:
                raise TrainingError(f"{name} must be in [0, 1], got {value!r}")
        if self.epsilon_end > self.epsilon_start:
            raise TrainingError("epsilon_end cannot exceed epsilon_start")
        if not _is_number(self.huber_delta) or self.huber_delta <= 0:
            raise TrainingError(f"huber_delta must be positive, got {self.huber_delta!r}")
        if not _is_number(self.time_budget_s) or self.time_budget_s <= 0:
            raise TrainingError(f"time_budget_s must be positive, got {self.time_budget_s!r}")
        if (
            not isinstance(self.eval_seeds, tuple)
            or not 1 <= len(self.eval_seeds) <= MAX_EVAL_SEEDS
        ):
            raise TrainingError(f"eval_seeds must hold 1..{MAX_EVAL_SEEDS} seeds")
        for seed in self.eval_seeds:
            if not _is_int(seed) or not 0 <= seed < MAX_SEED:
                raise TrainingError(f"eval seeds must be ints in [0, 2**64), got {seed!r}")
        if len(set(self.eval_seeds)) != len(self.eval_seeds):
            raise TrainingError("eval_seeds must not repeat a deal seed")
        train_seeds = range(self.deal_seed_base, self.deal_seed_base + self.episodes)
        leaked = [seed for seed in self.eval_seeds if seed in train_seeds]
        if leaked:
            raise TrainingError(
                f"evaluation seeds overlap the training deals ({len(leaked)} shared, "
                f"first {leaked[0]}): keep the development evaluation out of training"
            )

    @property
    def effective_eval_opponent(self) -> str:
        return self.opponent if self.eval_opponent is None else self.eval_opponent

    def epsilon(self, episode: int) -> float:
        """Linear ε schedule over ``epsilon_decay_episodes`` *intervals*.

        ``epsilon(1) == epsilon_start``; each later episode moves one
        interval, so ``epsilon_end`` is first reached at episode
        ``epsilon_decay_episodes + 1`` (default 401) and held afterwards
        (review N3: the boundary is pinned by a test).
        """
        if episode <= 1:
            return float(self.epsilon_start)
        progress = (episode - 1) / self.epsilon_decay_episodes
        if progress >= 1.0:
            return float(self.epsilon_end)
        return float(self.epsilon_start + (self.epsilon_end - self.epsilon_start) * progress)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "episodes": self.episodes,
            "deal_seed_base": self.deal_seed_base,
            "opponent": self.opponent,
            "opponent_seed": self.opponent_seed,
            "hidden": list(self.hidden),
            "activation": self.activation,
            "learning_rate": float(self.learning_rate),
            "gamma": float(self.gamma),
            "batch_transitions": self.batch_transitions,
            "buffer_capacity": self.buffer_capacity,
            "warmup_transitions": self.warmup_transitions,
            "updates_per_episode": self.updates_per_episode,
            "target_sync_updates": self.target_sync_updates,
            "epsilon_start": float(self.epsilon_start),
            "epsilon_end": float(self.epsilon_end),
            "epsilon_decay_episodes": self.epsilon_decay_episodes,
            "huber_delta": float(self.huber_delta),
            "eval_every": self.eval_every,
            "eval_seeds": list(self.eval_seeds),
            "eval_opponent": self.effective_eval_opponent,
            "time_budget_s": float(self.time_budget_s),
        }


@dataclass(frozen=True, slots=True)
class EpisodeRecord:
    """One training hand: who learned, how much it explored, what it earned."""

    episode: int
    deal_seed: int
    learner_team: str
    learner_leads: bool
    epsilon: float
    team_reward: int
    transitions: int
    updates: int
    mean_loss: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode": self.episode,
            "deal_seed": self.deal_seed,
            "learner_team": self.learner_team,
            "learner_leads": self.learner_leads,
            "epsilon": float(self.epsilon),
            "team_reward": self.team_reward,
            "transitions": self.transitions,
            "updates": self.updates,
            "mean_loss": None if self.mean_loss is None else float(self.mean_loss),
        }


@dataclass(frozen=True, slots=True)
class EvalRecord:
    """Greedy development evaluation after ``episode`` training hands."""

    episode: int
    opponent: str
    hands_played: int
    wins: int
    draws: int
    losses: int
    mean_diff: float
    comparison_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode": self.episode,
            "opponent": self.opponent,
            "hands_played": self.hands_played,
            "wins": self.wins,
            "draws": self.draws,
            "losses": self.losses,
            "mean_diff": float(self.mean_diff),
            "comparison_sha256": self.comparison_sha256,
        }


@dataclass(frozen=True, slots=True, eq=False)
class DqnResult:
    """A finished DQN run: curves, evaluations, final weights and provenance."""

    config: DqnConfig
    episodes: tuple[EpisodeRecord, ...]
    evaluations: tuple[EvalRecord, ...]
    updates: int
    target_syncs: int
    transitions_added: int
    stopped_early: bool
    elapsed_s: float
    layers: tuple[Layer, ...] = field(repr=False)
    weights_sha256: str
    timings: tuple[tuple[str, float], ...] = ()
    environment: tuple[tuple[str, str], ...] = ()
    trainer_version: str = DQN_TRAINER_VERSION

    def __post_init__(self) -> None:
        if self.trainer_version != DQN_TRAINER_VERSION:
            raise TrainingError(f"unsupported trainer version {self.trainer_version!r}")
        if not isinstance(self.config, DqnConfig):
            raise TrainingError("config must be a DqnConfig")
        if len(self.layers) != len(self.config.hidden) + 1:
            raise TrainingError("layer count does not match the configured architecture")
        if weights_digest(self.layers) != self.weights_sha256:
            raise TrainingError("weights_sha256 does not match the stored layers")
        for index, record in enumerate(self.episodes, start=1):
            if record.episode != index:
                raise TrainingError("episode records must be consecutive from 1")
        if not _is_number(self.elapsed_s) or self.elapsed_s < 0:
            raise TrainingError("elapsed_s must be a non-negative finite number")

    @property
    def trainer(self) -> str:
        return "dqn"

    @property
    def episodes_run(self) -> int:
        return len(self.episodes)

    @property
    def final_evaluation(self) -> EvalRecord | None:
        return self.evaluations[-1] if self.evaluations else None

    @property
    def initial_evaluation(self) -> EvalRecord | None:
        return self.evaluations[0] if self.evaluations else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "trainer": self.trainer,
            "trainer_version": self.trainer_version,
            "transition_version": TRANSITION_VERSION,
            "reward_version": REWARD_VERSION,
            "config": self.config.to_dict(),
            "episodes_run": self.episodes_run,
            "episodes": [record.to_dict() for record in self.episodes],
            "evaluations": [record.to_dict() for record in self.evaluations],
            "updates": self.updates,
            "target_syncs": self.target_syncs,
            "transitions_added": self.transitions_added,
            "weights_sha256": self.weights_sha256,
            "stopped_early": self.stopped_early,
            "elapsed_s": float(self.elapsed_s),
            "timings": {key: float(value) for key, value in self.timings},
            "environment": dict(self.environment),
        }

    def digest(self) -> str:
        """SHA-256 of the reproducible content (timings/environment excluded)."""
        payload = {k: v for k, v in self.to_dict().items() if k not in _NON_IDENTITY_KEYS}
        text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def learner_team_for(episode: int) -> str:
    """Learner team of an episode: period-4 schedule ``A, A, B, B`` (review N1).

    The dealer rotates with ``hand_number = episode``, so the leading team
    alternates ``A, B, A, B``. Pairing two episodes per team decouples the
    learner team from the lead: in every block of four episodes each team is
    the learner twice, once leading and once not. (The ``0.1.0`` schedule
    ``A, B, A, B`` made the learner lead every hand.)
    """
    if not _is_int(episode) or episode < 1:
        raise TrainingError(f"episode must be >= 1, got {episode!r}")
    return "team_a" if ((episode - 1) // 2) % 2 == 0 else "team_b"


def candidate_rows(observation: Observation, encoder: str = ENCODER_ID) -> Rows:
    """Official encoder rows of every legal action (canonical order), float32.

    `encoder` is an official encoder id (default ``asso-canonical@0.1.0``;
    P09 adds ``asso-memory@0.1.0``) — the same registry the runtime uses, so
    a trained network sees exactly the rows its exported package will see.
    """
    if encoder == ENCODER_ID:
        batch = encode_batch(observation)
    else:
        batch = OFFICIAL_ENCODERS[encoder].encode(observation)
    return np.ascontiguousarray(np.asarray(batch.rows, dtype=np.float32))


def greedy_index(q_values: Rows) -> int:
    """First maximal candidate — the runtime tie-break (``select_index``)."""
    values = np.asarray(q_values).reshape(-1)
    return int(np.flatnonzero(values == values.max())[0])


class LearnerAgent(Agent):
    """ε-greedy SDK agent over the online Q-network; records its own decisions.

    One instance per ``(seat, hand)`` (state separation, ADR-0005); the
    network and the exploration stream are shared, read-only/caller-owned
    resources. Only the acting seat's observation is ever encoded.
    """

    def __init__(
        self,
        network: NumPyMlp,
        *,
        seat: int,
        epsilon: float,
        rng: np.random.Generator,
        encoder: str = ENCODER_ID,
    ) -> None:
        self._network = network
        self._encoder = encoder
        self._epsilon = float(epsilon)
        self._rng = rng
        self.seat = seat
        self.moves: list[int] = []
        self.rows: list[Rows] = []
        self.chosen: list[int] = []
        self.explored = 0

    def act(self, observation: Observation) -> str:
        if observation.seat != self.seat:
            raise TrainingError(f"agent of seat {self.seat} asked to act for {observation.seat}")
        rows = candidate_rows(observation, self._encoder)
        q_values = self._network.forward(rows)
        if self._epsilon > 0.0 and float(self._rng.random()) < self._epsilon:
            index = int(self._rng.integers(rows.shape[0]))
            self.explored += 1
        else:
            index = greedy_index(q_values)
        self.moves.append(observation.move_number)
        self.rows.append(rows)
        self.chosen.append(index)
        return observation.legal_actions[index].action_id


class GreedyQAgent(Agent):
    """Deterministic greedy agent over a (trusted, in-process) Q-network."""

    def __init__(self, network: NumPyMlp, encoder: str = ENCODER_ID) -> None:
        self._network = network
        self._encoder = encoder

    def act(self, observation: Observation) -> str:
        rows = candidate_rows(observation, self._encoder)
        return observation.legal_actions[greedy_index(self._network.forward(rows))].action_id


def greedy_q_factory(network: NumPyMlp, encoder: str = ENCODER_ID) -> AgentFactory:
    """Fresh :class:`GreedyQAgent` per seat and hand over a **frozen snapshot**."""
    snapshot = NumPyMlp(network.layers(), network.spec)

    def factory(_context: SeatContext) -> Agent:
        return GreedyQAgent(snapshot, encoder)

    return factory


def huber(residual: npt.NDArray[Any], delta: float) -> tuple[float, Rows]:
    """Mean Huber loss of ``residual`` and its gradient w.r.t. the residual."""
    r = np.asarray(residual, dtype=np.float64)
    absolute = np.abs(r)
    quadratic = absolute <= delta
    losses = np.where(quadratic, 0.5 * r * r, delta * (absolute - 0.5 * delta))
    grads = np.where(quadratic, r, delta * np.sign(r)) / r.shape[0]
    return float(losses.mean()), grads.astype(np.float32)


def td_targets(
    batch: Sequence[Transition], target_network: NumPyMlp, gamma: float
) -> npt.NDArray[np.float64]:
    """``y = r + gamma·max_a' Q_target(s', a')`` (terminal: ``y = r``)."""
    targets = np.asarray([transition.reward for transition in batch], dtype=np.float64)
    live = [index for index, transition in enumerate(batch) if not transition.done]
    if live:
        blocks = [batch[index].next_rows for index in live]
        stacked = np.concatenate([block for block in blocks if block is not None])
        values = target_network.forward(stacked).astype(np.float64)
        start = 0
        for index, block in zip(live, blocks, strict=True):
            assert block is not None  # done=False guarantees next rows
            end = start + block.shape[0]
            targets[index] += gamma * float(values[start:end].max())
            start = end
    return targets


def dqn_update(
    online: NumPyMlp,
    target_network: NumPyMlp,
    batch: Sequence[Transition],
    *,
    gamma: float,
    learning_rate: float,
    huber_delta: float,
) -> float:
    """One DQN gradient step on `batch`; returns the mean Huber TD loss."""
    if not batch:
        raise TrainingError("a DQN update needs at least one transition")
    targets = td_targets(batch, target_network, gamma)
    states = np.stack([transition.state_row for transition in batch]).astype(np.float32)

    def score_loss(q_values: Rows) -> tuple[float, Rows]:
        return huber(q_values.astype(np.float64) - targets, huber_delta)

    loss, grads = online.loss_and_grad_from_scores(states, score_loss)
    online.apply_gradients(grads, learning_rate)
    return loss


def _evaluate(network: NumPyMlp, config: DqnConfig, episode: int) -> EvalRecord:
    opponent = config.effective_eval_opponent
    comparison: PairedComparison = compare_paired(
        greedy_q_factory(network),
        baseline_factory(opponent, seed=config.opponent_seed),
        seeds=config.eval_seeds,
        name_a="dqn",
        name_b=opponent,
    )
    return EvalRecord(
        episode=episode,
        opponent=opponent,
        hands_played=comparison.hands_played,
        wins=comparison.wins_a,
        draws=comparison.draws,
        losses=comparison.wins_b,
        mean_diff=comparison.mean_diff,
        comparison_sha256=comparison.digest(),
    )


def train_dqn(config: DqnConfig) -> DqnResult:
    """Run the DQN loop described in the module docstring."""
    if not isinstance(config, DqnConfig):
        raise TrainingError("config must be a DqnConfig")
    started = time.monotonic()
    timings = {"play_s": 0.0, "update_s": 0.0, "eval_s": 0.0}
    spec = MlpSpec(hidden=config.hidden, activation=config.activation, input_dim=FEATURE_DIM)
    online = NumPyMlp.initialize(spec, seed=config.seed)
    target_network = NumPyMlp(online.layers(), spec)
    explore_rng = np.random.Generator(np.random.PCG64(config.seed + EXPLORATION_SEED_OFFSET))
    sample_rng = np.random.Generator(np.random.PCG64(config.seed + SAMPLING_SEED_OFFSET))
    buffer = ReplayBuffer(config.buffer_capacity, FEATURE_DIM)
    opponent_factory = baseline_factory(config.opponent, seed=config.opponent_seed)
    guard = AgentLifetimeGuard()

    evaluations: list[EvalRecord] = []
    tick = time.monotonic()
    evaluations.append(_evaluate(online, config, 0))
    timings["eval_s"] += time.monotonic() - tick

    episodes: list[EpisodeRecord] = []
    updates = 0
    syncs = 0
    stopped_early = False
    for episode in range(1, config.episodes + 1):
        if time.monotonic() - started > config.time_budget_s:
            stopped_early = True
            break
        epsilon = config.epsilon(episode)
        deal_seed = config.deal_seed_base + episode - 1
        learner_team = learner_team_for(episode)
        learners: list[LearnerAgent] = []

        def learner_factory(
            context: SeatContext, _eps: float = epsilon, _sink: list[LearnerAgent] = learners
        ) -> Agent:
            agent = LearnerAgent(online, seat=context.seat, epsilon=_eps, rng=explore_rng)
            _sink.append(agent)
            return agent

        tick = time.monotonic()
        state = deal_hand(BaselineRandom(deal_seed), hand_number=episode)
        leader = state.hand.turn
        learner_leads = leader is not None and team_of_position(leader) == learner_team
        if learner_team == "team_a":
            adapter = MultiAgentAdapter.teams(learner_factory, opponent_factory, guard=guard)
        else:
            adapter = MultiAgentAdapter.teams(opponent_factory, learner_factory, guard=guard)
        record = adapter.play_hand(state)
        verify_record(record)
        points = finish_hand(record.final_state).score.hand_points
        mine = 0 if learner_team == "team_a" else 1
        team_reward = points[mine] - points[1 - mine]
        added = 0
        for agent in learners:
            if team_of_position(agent.seat) != learner_team:
                raise TrainingError("a learner agent was spawned on the opponent team")
            for transition in seat_transitions(
                episode=episode,
                seat=agent.seat,
                moves=tuple(agent.moves),
                candidate_rows=tuple(agent.rows),
                chosen=tuple(agent.chosen),
                team_reward=team_reward,
            ):
                buffer.add(transition)
                added += 1
        timings["play_s"] += time.monotonic() - tick

        tick = time.monotonic()
        losses: list[float] = []
        if len(buffer) >= max(config.warmup_transitions, config.batch_transitions):
            for _ in range(config.updates_per_episode):
                batch = buffer.sample(sample_rng, config.batch_transitions)
                losses.append(
                    dqn_update(
                        online,
                        target_network,
                        batch,
                        gamma=config.gamma,
                        learning_rate=config.learning_rate,
                        huber_delta=config.huber_delta,
                    )
                )
                updates += 1
                if updates % config.target_sync_updates == 0:
                    target_network = NumPyMlp(online.layers(), spec)
                    syncs += 1
        timings["update_s"] += time.monotonic() - tick

        episodes.append(
            EpisodeRecord(
                episode=episode,
                deal_seed=deal_seed,
                learner_team=learner_team,
                learner_leads=learner_leads,
                epsilon=epsilon,
                team_reward=team_reward,
                transitions=added,
                updates=len(losses),
                mean_loss=(sum(losses) / len(losses)) if losses else None,
            )
        )
        if episode % config.eval_every == 0 and episode != config.episodes:
            tick = time.monotonic()
            evaluations.append(_evaluate(online, config, episode))
            timings["eval_s"] += time.monotonic() - tick

    if not evaluations or evaluations[-1].episode != len(episodes):
        tick = time.monotonic()
        evaluations.append(_evaluate(online, config, len(episodes)))
        timings["eval_s"] += time.monotonic() - tick

    layers = online.layers()
    return DqnResult(
        config=config,
        episodes=tuple(episodes),
        evaluations=tuple(evaluations),
        updates=updates,
        target_syncs=syncs,
        transitions_added=buffer.total_added,
        stopped_early=stopped_early,
        elapsed_s=time.monotonic() - started,
        layers=layers,
        weights_sha256=weights_digest(layers),
        timings=tuple(sorted(timings.items())),
        environment=environment_fingerprint(),
    )


@dataclass(frozen=True, slots=True)
class SeedSummary:
    """Spread of the final development evaluation across training seeds."""

    seeds: tuple[int, ...]
    final_mean_diffs: tuple[float, ...]
    initial_mean_diffs: tuple[float, ...]

    @property
    def mean(self) -> float:
        return float(np.mean(self.final_mean_diffs))

    @property
    def std(self) -> float:
        """Sample standard deviation (``ddof=1``; 0.0 for one seed)."""
        if len(self.final_mean_diffs) < 2:
            return 0.0
        return float(np.std(self.final_mean_diffs, ddof=1))

    def to_dict(self) -> dict[str, Any]:
        return {
            "seeds": list(self.seeds),
            "initial_mean_diffs": [float(v) for v in self.initial_mean_diffs],
            "final_mean_diffs": [float(v) for v in self.final_mean_diffs],
            "final_mean": self.mean,
            "final_std": self.std,
            "final_min": float(min(self.final_mean_diffs)),
            "final_max": float(max(self.final_mean_diffs)),
            "note": (
                "Development evaluation spread across training seeds; descriptive "
                "only, no improvement is claimed (official protocol: P10)."
            ),
        }


def seed_summary(results: Sequence[DqnResult]) -> SeedSummary:
    """Summarise runs that differ **only** by their training seed (CP08: >= 3)."""
    if not results:
        raise TrainingError("seed_summary needs at least one result")
    reference = results[0].config.to_dict()
    reference.pop("seed")
    seeds: list[int] = []
    finals: list[float] = []
    initials: list[float] = []
    for result in results:
        other = result.config.to_dict()
        seed = other.pop("seed")
        if other != reference:
            raise TrainingError("seed_summary compares runs that differ only by seed")
        if seed in seeds:
            raise TrainingError(f"training seed {seed} appears twice")
        final, initial = result.final_evaluation, result.initial_evaluation
        if final is None or initial is None:
            raise TrainingError("every run must carry its initial and final evaluation")
        seeds.append(seed)
        finals.append(final.mean_diff)
        initials.append(initial.mean_diff)
    return SeedSummary(
        seeds=tuple(seeds),
        final_mean_diffs=tuple(finals),
        initial_mean_diffs=tuple(initials),
    )


__all__ = [
    "DQN_TRAINER_VERSION",
    "EXPLORATION_SEED_OFFSET",
    "REWARD_VERSION",
    "SAMPLING_SEED_OFFSET",
    "DqnConfig",
    "DqnResult",
    "EpisodeRecord",
    "EvalRecord",
    "GreedyQAgent",
    "LearnerAgent",
    "SeedSummary",
    "candidate_rows",
    "dqn_update",
    "greedy_index",
    "greedy_q_factory",
    "huber",
    "learner_team_for",
    "seed_summary",
    "td_targets",
    "train_dqn",
]
