"""Self-play with partner/opponent pools, checkpoints and public memory (P09).

``ASSO Zero`` is the course's self-play agent: a candidate-action DQN (the
P08 machinery, ADR-0010) that learns **with** and **against** a pool of
frozen agents, optionally reading the public-memory encoder
``asso-memory@0.1.0`` (ADR-0011). Contract ``asso-selfplay-0.1.0``:

- **Pool.** Members are named: ``self`` (partner only: the learner itself,
  learning on both seats of its team), ``latest`` (a frozen snapshot of the
  online network taken at the start of the episode), ``checkpoint`` (one of
  the last ``pool_size`` frozen checkpoints, uniformly), and the frozen
  baselines ``random``/``greedy``/``classic``. ``train_partners`` and
  ``train_opponents`` list the members the training may draw; a kind whose
  pool is empty (no checkpoint yet) is excluded from that episode's draw —
  never silently replaced by something else.
- **Checkpoints.** Every ``checkpoint_every`` episodes the online weights are
  copied into a :class:`Checkpoint` (read-only arrays, weights digest); the
  pool keeps the newest ``pool_size``. Frozen members never learn: their
  networks are snapshots that no update can reach (tested).
- **Episode = one hand.** The learner team follows the balanced P08 schedule
  (:func:`asso.lab.dqn.learner_team_for`); partner and opponent kinds are
  drawn with a seeded PCG64 stream; both opponents are the same member
  (clone); with a non-``self`` partner the learner seat is drawn among its
  team's two seats. Learner seats record their own decisions; transitions,
  team reward, replay, Huber TD updates and the target network are exactly
  the P08 contracts (``asso-transition-0.1.0``,
  ``asso-team-reward-0.1.0``).
- **State separation.** Every seat gets a fresh agent per hand (one
  :class:`~asso.sdk.AgentLifetimeGuard` for the run); memory is a pure
  function of the public history inside the observation, never agent state;
  frozen members share read-only weights only.
- **Development curve.** Every ``eval_every`` episodes the greedy learner
  (self-partnered) plays the frozen ``asso-paired-dev-0.2.0`` harness against
  ``eval_opponent`` — a *training-pool* member — on seeds disjoint from the
  training deals. Held-out partners and opponents are used **only** by
  :mod:`asso.lab.mixed_eval` after training, never to select anything.

Determinism and honesty are those of P08: same config → same digest in the
same environment (timings/environment excluded); no strength or improvement
is claimed — the official protocol is P10.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

import numpy as np

from asso.engine import POSITIONS, deal_hand, finish_hand, team_of_position
from asso.runtime import OFFICIAL_ENCODERS, identity_pipeline, mlp_model, model_bytes, write_package
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import (
    Agent,
    AgentFactory,
    AgentLifetimeGuard,
    BaselineRandom,
    MultiAgentAdapter,
    SeatContext,
    baseline_factory,
    compare_paired,
    verify_record,
)
from asso.sdk.memory_encoder import MEMORY_ENCODER_ID

from .dataset import MAX_SEED
from .dqn import (
    EvalRecord,
    GreedyQAgent,
    LearnerAgent,
    dqn_update,
    greedy_q_factory,
    learner_team_for,
)
from .errors import TrainingError
from .numpy_net import ACTIVATIONS, MAX_HIDDEN, MAX_LAYERS, Activation, Layer, MlpSpec, NumPyMlp
from .replay_buffer import TRANSITION_VERSION, ReplayBuffer, seat_transitions
from .train import environment_fingerprint, weights_digest

SELFPLAY_VERSION: Final[str] = "asso-selfplay-0.1.0"
"""Frozen identity of the self-play / pool contract (ADR-0011)."""

POOL_SEED_OFFSET: Final[int] = 4_000_037
"""Added to the config seed for the partner/opponent draw PCG64 stream."""

EXPLORATION_SEED_OFFSET: Final[int] = 2_000_003
SAMPLING_SEED_OFFSET: Final[int] = 3_000_017

BASELINE_MEMBERS: Final[tuple[str, ...]] = ("random", "greedy", "classic")
PARTNER_KINDS: Final[tuple[str, ...]] = ("self", "latest", "checkpoint", *BASELINE_MEMBERS)
OPPONENT_KINDS: Final[tuple[str, ...]] = ("latest", "checkpoint", *BASELINE_MEMBERS)
LEARNER_KINDS: Final[frozenset[str]] = frozenset({"self", "latest", "checkpoint"})
"""Pool kinds that are (snapshots of) the learner itself."""

MAX_POOL: Final[int] = 64
MAX_EPISODES: Final[int] = 1_000_000

_NON_IDENTITY_KEYS: Final[frozenset[str]] = frozenset(
    {"elapsed_s", "stopped_early", "environment", "timings"}
)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True, slots=True)
class SelfPlayConfig:
    """Complete, validated configuration of one ASSO Zero self-play run."""

    seed: int = 0
    episodes: int = 600
    deal_seed_base: int = 20_000
    encoder: str = MEMORY_ENCODER_ID
    train_partners: tuple[str, ...] = ("self", "latest", "checkpoint", "random", "greedy")
    train_opponents: tuple[str, ...] = ("latest", "checkpoint", "random", "greedy")
    checkpoint_every: int = 100
    pool_size: int = 5
    baseline_seed: int = 0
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
    eval_every: int = 200
    eval_seeds: tuple[int, ...] = tuple(range(600, 632))
    eval_opponent: str = "greedy"
    time_budget_s: float = 1800.0

    def __post_init__(self) -> None:
        for name in ("seed", "baseline_seed"):
            value = getattr(self, name)
            if not _is_int(value) or value < 0:
                raise TrainingError(f"{name} must be a non-negative int, got {value!r}")
        if not _is_int(self.episodes) or not 1 <= self.episodes <= MAX_EPISODES:
            raise TrainingError(f"episodes must be 1..{MAX_EPISODES}, got {self.episodes!r}")
        if not _is_int(self.deal_seed_base) or self.deal_seed_base < 0:
            raise TrainingError(f"deal_seed_base must be >= 0, got {self.deal_seed_base!r}")
        if self.deal_seed_base + self.episodes > MAX_SEED:
            raise TrainingError("training deal seeds must stay below 2**64 (RNG alias domain)")
        if self.encoder not in OFFICIAL_ENCODERS:
            raise TrainingError(
                f"encoder must be an official encoder {sorted(OFFICIAL_ENCODERS)}, "
                f"got {self.encoder!r}"
            )
        _check_kinds("train_partners", self.train_partners, PARTNER_KINDS)
        _check_kinds("train_opponents", self.train_opponents, OPPONENT_KINDS)
        if not any(kind not in ("checkpoint",) for kind in self.train_partners):
            raise TrainingError("train_partners needs a member available before any checkpoint")
        if not any(kind not in ("checkpoint",) for kind in self.train_opponents):
            raise TrainingError("train_opponents needs a member available before any checkpoint")
        for name in (
            "checkpoint_every",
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
        if not _is_int(self.pool_size) or not 1 <= self.pool_size <= MAX_POOL:
            raise TrainingError(f"pool_size must be 1..{MAX_POOL}, got {self.pool_size!r}")
        if not _is_int(self.warmup_transitions) or self.warmup_transitions < 0:
            raise TrainingError(f"warmup_transitions must be >= 0, got {self.warmup_transitions!r}")
        if self.batch_transitions > self.buffer_capacity:
            raise TrainingError("batch_transitions cannot exceed buffer_capacity")
        if self.warmup_transitions > self.buffer_capacity:
            raise TrainingError("warmup_transitions cannot exceed buffer_capacity")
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
        if self.eval_opponent not in BASELINE_MEMBERS:
            raise TrainingError(f"eval_opponent must be a baseline, got {self.eval_opponent!r}")
        if self.eval_opponent not in self.train_opponents:
            raise TrainingError(
                "the in-training curve must use a training-pool opponent; held-out "
                "agents belong to the post-training mixed evaluation only"
            )
        if not isinstance(self.eval_seeds, tuple) or not self.eval_seeds:
            raise TrainingError("eval_seeds must be a non-empty tuple")
        for seed in self.eval_seeds:
            if not _is_int(seed) or not 0 <= seed < MAX_SEED:
                raise TrainingError(f"eval seeds must be ints in [0, 2**64), got {seed!r}")
        if len(set(self.eval_seeds)) != len(self.eval_seeds):
            raise TrainingError("eval_seeds must not repeat a deal seed")
        if any(self.overlaps_training(seed) for seed in self.eval_seeds):
            raise TrainingError("evaluation seeds overlap the training deals")

    def overlaps_training(self, seed: int) -> bool:
        return self.deal_seed_base <= seed < self.deal_seed_base + self.episodes

    @property
    def training_members(self) -> frozenset[str]:
        """Every pool name the training can draw (held-out checks use it)."""
        return frozenset(self.train_partners) | frozenset(self.train_opponents)

    @property
    def input_dim(self) -> int:
        return OFFICIAL_ENCODERS[self.encoder].dim

    def epsilon(self, episode: int) -> float:
        """Linear ε over ``epsilon_decay_episodes`` intervals (as P08 R1)."""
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
            "encoder": self.encoder,
            "train_partners": list(self.train_partners),
            "train_opponents": list(self.train_opponents),
            "checkpoint_every": self.checkpoint_every,
            "pool_size": self.pool_size,
            "baseline_seed": self.baseline_seed,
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
            "eval_opponent": self.eval_opponent,
            "time_budget_s": float(self.time_budget_s),
        }


def _check_kinds(name: str, kinds: object, allowed: tuple[str, ...]) -> None:
    if not isinstance(kinds, tuple) or not kinds:
        raise TrainingError(f"{name} must be a non-empty tuple of pool members")
    for kind in kinds:
        if kind not in allowed:
            raise TrainingError(f"{name}: unknown pool member {kind!r}; allowed {list(allowed)}")
    if len(set(kinds)) != len(kinds):
        raise TrainingError(f"{name} must not repeat a member")


@dataclass(frozen=True, slots=True, eq=False)
class Checkpoint:
    """A frozen snapshot of the learner (read-only weights)."""

    episode: int
    weights_sha256: str
    layers: tuple[Layer, ...] = field(repr=False)

    def __post_init__(self) -> None:
        frozen: list[Layer] = []
        for weight, bias in self.layers:
            w = np.array(weight, dtype=np.float32, copy=True)
            b = np.array(bias, dtype=np.float32, copy=True)
            w.setflags(write=False)
            b.setflags(write=False)
            frozen.append((w, b))
        object.__setattr__(self, "layers", tuple(frozen))
        if weights_digest(self.layers) != self.weights_sha256:
            raise TrainingError("checkpoint weights_sha256 does not match its layers")
        if not _is_int(self.episode) or self.episode < 0:
            raise TrainingError(f"checkpoint episode must be >= 0, got {self.episode!r}")

    @classmethod
    def of(cls, network: NumPyMlp, episode: int) -> Checkpoint:
        layers = network.layers()
        return cls(episode=episode, weights_sha256=weights_digest(layers), layers=layers)

    def network(self, spec: MlpSpec) -> NumPyMlp:
        """A frozen network over the read-only weights (updates would raise)."""
        return NumPyMlp(self.layers, spec)

    def to_dict(self) -> dict[str, Any]:
        return {"episode": self.episode, "weights_sha256": self.weights_sha256}


@dataclass(frozen=True, slots=True)
class SelfPlayEpisode:
    """One self-play hand: who played with/against the learner, what it earned."""

    episode: int
    deal_seed: int
    learner_team: str
    learner_leads: bool
    learner_seats: tuple[int, ...]
    partner: str
    partner_checkpoint: int | None
    opponent: str
    opponent_checkpoint: int | None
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
            "learner_seats": list(self.learner_seats),
            "partner": self.partner,
            "partner_checkpoint": self.partner_checkpoint,
            "opponent": self.opponent,
            "opponent_checkpoint": self.opponent_checkpoint,
            "epsilon": float(self.epsilon),
            "team_reward": self.team_reward,
            "transitions": self.transitions,
            "updates": self.updates,
            "mean_loss": None if self.mean_loss is None else float(self.mean_loss),
        }


@dataclass(frozen=True, slots=True, eq=False)
class SelfPlayResult:
    """A finished ASSO Zero run: curves, checkpoints, final weights, provenance."""

    config: SelfPlayConfig
    episodes: tuple[SelfPlayEpisode, ...]
    checkpoints: tuple[Checkpoint, ...]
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
    version: str = SELFPLAY_VERSION

    def __post_init__(self) -> None:
        if self.version != SELFPLAY_VERSION:
            raise TrainingError(f"unsupported self-play version {self.version!r}")
        if not isinstance(self.config, SelfPlayConfig):
            raise TrainingError("config must be a SelfPlayConfig")
        if len(self.layers) != len(self.config.hidden) + 1:
            raise TrainingError("layer count does not match the configured architecture")
        if self.layers[0][0].shape[0] != self.config.input_dim:
            raise TrainingError("input layer width does not match the configured encoder")
        if weights_digest(self.layers) != self.weights_sha256:
            raise TrainingError("weights_sha256 does not match the stored layers")
        for index, record in enumerate(self.episodes, start=1):
            if record.episode != index:
                raise TrainingError("episode records must be consecutive from 1")
        if not _is_number(self.elapsed_s) or self.elapsed_s < 0:
            raise TrainingError("elapsed_s must be a non-negative finite number")

    @property
    def episodes_run(self) -> int:
        return len(self.episodes)

    @property
    def spec(self) -> MlpSpec:
        return MlpSpec(
            hidden=self.config.hidden,
            activation=self.config.activation,
            input_dim=self.config.input_dim,
        )

    def network(self) -> NumPyMlp:
        """A fresh network over (copies of) the final weights."""
        return NumPyMlp(tuple((w.copy(), b.copy()) for w, b in self.layers), self.spec)

    def greedy_factory(self) -> AgentFactory:
        """Trusted in-process greedy agent factory of the final learner."""
        return greedy_q_factory(self.network(), self.config.encoder)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "transition_version": TRANSITION_VERSION,
            "config": self.config.to_dict(),
            "episodes_run": self.episodes_run,
            "episodes": [record.to_dict() for record in self.episodes],
            "checkpoints": [checkpoint.to_dict() for checkpoint in self.checkpoints],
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


def frozen_q_factory(network: NumPyMlp, encoder: str) -> AgentFactory:
    """Greedy agents over an **already frozen** network (no extra copy)."""

    def factory(_context: SeatContext) -> Agent:
        return GreedyQAgent(network, encoder)

    return factory


def _member_factory(
    kind: str,
    *,
    latest: NumPyMlp,
    checkpoint: Checkpoint | None,
    spec: MlpSpec,
    config: SelfPlayConfig,
) -> AgentFactory:
    if kind == "latest":
        return frozen_q_factory(latest, config.encoder)
    if kind == "checkpoint":
        assert checkpoint is not None
        return frozen_q_factory(checkpoint.network(spec), config.encoder)
    return baseline_factory(kind, seed=config.baseline_seed)


def _draw(rng: np.random.Generator, kinds: Sequence[str], pool_empty: bool) -> str:
    available = [kind for kind in kinds if not (kind == "checkpoint" and pool_empty)]
    return available[int(rng.integers(len(available)))]


def _evaluate(network: NumPyMlp, config: SelfPlayConfig, episode: int) -> EvalRecord:
    comparison = compare_paired(
        greedy_q_factory(network, config.encoder),
        baseline_factory(config.eval_opponent, seed=config.baseline_seed),
        seeds=config.eval_seeds,
        name_a="asso-zero",
        name_b=config.eval_opponent,
    )
    return EvalRecord(
        episode=episode,
        opponent=config.eval_opponent,
        hands_played=comparison.hands_played,
        wins=comparison.wins_a,
        draws=comparison.draws,
        losses=comparison.wins_b,
        mean_diff=comparison.mean_diff,
        comparison_sha256=comparison.digest(),
    )


def _frozen_snapshot(network: NumPyMlp) -> NumPyMlp:
    layers = []
    for weight, bias in network.layers():
        weight.setflags(write=False)
        bias.setflags(write=False)
        layers.append((weight, bias))
    return NumPyMlp(tuple(layers), network.spec)


def train_selfplay(config: SelfPlayConfig) -> SelfPlayResult:
    """Run the ASSO Zero self-play loop described in the module docstring."""
    if not isinstance(config, SelfPlayConfig):
        raise TrainingError("config must be a SelfPlayConfig")
    started = time.monotonic()
    timings = {"play_s": 0.0, "update_s": 0.0, "eval_s": 0.0}
    spec = MlpSpec(hidden=config.hidden, activation=config.activation, input_dim=config.input_dim)
    online = NumPyMlp.initialize(spec, seed=config.seed)
    target_network = NumPyMlp(online.layers(), spec)
    explore_rng = np.random.Generator(np.random.PCG64(config.seed + EXPLORATION_SEED_OFFSET))
    sample_rng = np.random.Generator(np.random.PCG64(config.seed + SAMPLING_SEED_OFFSET))
    pool_rng = np.random.Generator(np.random.PCG64(config.seed + POOL_SEED_OFFSET))
    buffer = ReplayBuffer(config.buffer_capacity, config.input_dim)
    guard = AgentLifetimeGuard()
    pool: list[Checkpoint] = []
    all_checkpoints: list[Checkpoint] = []

    tick = time.monotonic()
    evaluations = [_evaluate(online, config, 0)]
    timings["eval_s"] += time.monotonic() - tick

    episodes: list[SelfPlayEpisode] = []
    updates = 0
    syncs = 0
    stopped_early = False
    for episode in range(1, config.episodes + 1):
        if time.monotonic() - started > config.time_budget_s:
            stopped_early = True
            break
        tick = time.monotonic()
        epsilon = config.epsilon(episode)
        deal_seed = config.deal_seed_base + episode - 1
        learner_team = learner_team_for(episode)
        state = deal_hand(BaselineRandom(deal_seed), hand_number=episode)
        leader = state.hand.turn
        learner_leads = leader is not None and team_of_position(leader) == learner_team
        team_seats = tuple(s for s in POSITIONS if team_of_position(s) == learner_team)
        other_seats = tuple(s for s in POSITIONS if s not in team_seats)

        partner = _draw(pool_rng, config.train_partners, not pool)
        partner_ckpt = pool[int(pool_rng.integers(len(pool)))] if partner == "checkpoint" else None
        opponent = _draw(pool_rng, config.train_opponents, not pool)
        opponent_ckpt = (
            pool[int(pool_rng.integers(len(pool)))] if opponent == "checkpoint" else None
        )
        if partner == "self":
            learner_seats = team_seats
        else:
            learner_seats = (team_seats[int(pool_rng.integers(2))],)
        latest = _frozen_snapshot(online)
        learners: list[LearnerAgent] = []

        def learner_factory(
            context: SeatContext, _eps: float = epsilon, _sink: list[LearnerAgent] = learners
        ) -> Agent:
            agent = LearnerAgent(
                online,
                seat=context.seat,
                epsilon=_eps,
                rng=explore_rng,
                encoder=config.encoder,
            )
            _sink.append(agent)
            return agent

        factories: dict[int, AgentFactory] = {}
        partner_factory = (
            learner_factory
            if partner == "self"
            else _member_factory(
                partner, latest=latest, checkpoint=partner_ckpt, spec=spec, config=config
            )
        )
        for seat in team_seats:
            factories[seat] = learner_factory if seat in learner_seats else partner_factory
        opponent_factory = _member_factory(
            opponent, latest=latest, checkpoint=opponent_ckpt, spec=spec, config=config
        )
        for seat in other_seats:
            factories[seat] = opponent_factory

        record = MultiAgentAdapter(factories, guard=guard).play_hand(state)
        verify_record(record)
        points = finish_hand(record.final_state).score.hand_points
        mine = 0 if learner_team == "team_a" else 1
        team_reward = points[mine] - points[1 - mine]
        if sorted(agent.seat for agent in learners) != sorted(learner_seats):
            raise TrainingError("learner agents do not match the drawn learner seats")
        added = 0
        for agent in learners:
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
            SelfPlayEpisode(
                episode=episode,
                deal_seed=deal_seed,
                learner_team=learner_team,
                learner_leads=learner_leads,
                learner_seats=tuple(sorted(learner_seats)),
                partner=partner,
                partner_checkpoint=None if partner_ckpt is None else partner_ckpt.episode,
                opponent=opponent,
                opponent_checkpoint=None if opponent_ckpt is None else opponent_ckpt.episode,
                epsilon=epsilon,
                team_reward=team_reward,
                transitions=added,
                updates=len(losses),
                mean_loss=(sum(losses) / len(losses)) if losses else None,
            )
        )
        if episode % config.checkpoint_every == 0:
            checkpoint = Checkpoint.of(online, episode)
            all_checkpoints.append(checkpoint)
            pool.append(checkpoint)
            if len(pool) > config.pool_size:
                pool.pop(0)
        if episode % config.eval_every == 0 and episode != config.episodes:
            tick = time.monotonic()
            evaluations.append(_evaluate(online, config, episode))
            timings["eval_s"] += time.monotonic() - tick

    if evaluations[-1].episode != len(episodes):
        tick = time.monotonic()
        evaluations.append(_evaluate(online, config, len(episodes)))
        timings["eval_s"] += time.monotonic() - tick

    layers = online.layers()
    return SelfPlayResult(
        config=config,
        episodes=tuple(episodes),
        checkpoints=tuple(all_checkpoints),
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


def export_q_package(
    layers: Sequence[Layer],
    *,
    activation: Activation,
    encoder: str,
    name: str,
    model_card: str,
    declared: Mapping[str, str | int | float | bool],
    decision_ms: int = 100,
    memory_mib: int = 512,
) -> bytes:
    """Validated ``.asso`` for a Q-network over any official encoder."""
    if not isinstance(name, str) or not name:
        raise ValueError("name must match [A-Za-z0-9._-]{1,64} (the .asso manifest contract)")
    arrays = tuple(
        (
            np.ascontiguousarray(weight, dtype=np.float32),
            np.ascontiguousarray(bias, dtype=np.float32),
        )
        for weight, bias in layers
    )
    if arrays[0][0].shape[0] != OFFICIAL_ENCODERS[encoder].dim:
        raise ValueError("input layer width does not match the encoder dimension")
    return write_package(
        model_bytes(mlp_model(arrays, activation=activation)),
        name=name,
        model_card=model_card,
        pipeline=identity_pipeline(encoder),
        declared=dict(declared),
        decision_ms=decision_ms,
        memory_mib=memory_mib,
    )


def selfplay_declared_metadata(result: SelfPlayResult) -> dict[str, str | int | float | bool]:
    config = result.config
    entries: dict[str, str | int | float | bool] = {
        "trainer": "selfplay-dqn",
        "selfplay_version": result.version,
        "encoder": config.encoder,
        "weights_sha256": result.weights_sha256,
        "run_sha256": result.digest(),
        "train_seed": config.seed,
        "episodes": config.episodes,
        "episodes_run": result.episodes_run,
        "updates": result.updates,
        "checkpoints": len(result.checkpoints),
        "pool_size": config.pool_size,
        "train_partners": ",".join(config.train_partners),
        "train_opponents": ",".join(config.train_opponents),
        "hidden": ",".join(str(width) for width in config.hidden),
        "activation": config.activation,
        "learning_rate": float(config.learning_rate),
        "gamma": float(config.gamma),
    }
    final = result.evaluations[-1] if result.evaluations else None
    if final is not None:
        entries["dev_eval_opponent"] = final.opponent
        entries["dev_eval_mean_diff"] = float(final.mean_diff)
    return entries


def selfplay_model_card(result: SelfPlayResult, *, name: str) -> str:
    config = result.config
    memory = "with" if config.encoder != ENCODER_ID else "without"
    lines = [
        f"# {name}",
        "",
        f"ASSO Zero self-play model (P09), {memory} public memory.",
        "",
        "## Provenance",
        "",
        f"- Contract: `{result.version}`; encoder `{config.encoder}` ({config.input_dim} features)",
        f"- Training seed {config.seed}; deals {config.deal_seed_base}.."
        f"{config.deal_seed_base + config.episodes - 1}; episodes "
        f"{result.episodes_run}/{config.episodes}; updates {result.updates}",
        f"- Partners drawn from {list(config.train_partners)}; opponents from "
        f"{list(config.train_opponents)}; checkpoint every {config.checkpoint_every} "
        f"episodes, pool of {config.pool_size}",
        f"- Architecture {config.activation} MLP {config.hidden!r}; SGD lr "
        f"{config.learning_rate}, gamma {config.gamma}, Huber {config.huber_delta}",
        f"- Weights SHA-256 `{result.weights_sha256}`",
        "",
        f"## Development curve (vs training-pool member `{config.eval_opponent}`)",
        "",
        "| after episode | hands | W/D/L | mean diff |",
        "|---|---|---|---|",
    ]
    for record in result.evaluations:
        lines.append(
            f"| {record.episode} | {record.hands_played} | "
            f"{record.wins}/{record.draws}/{record.losses} | {record.mean_diff:.4f} |"
        )
    lines += [
        "",
        "## Limits and disclaimers",
        "",
        "- Development measurements only; no playing strength or improvement is",
        "  claimed (the official statistical protocol is P10).",
        "- Declared metadata is provenance, not a certified result (ADR-0007).",
    ]
    return "\n".join(lines) + "\n"


def export_selfplay_package(result: SelfPlayResult, *, name: str) -> bytes:
    """Deterministic, validated ``.asso`` of the final ASSO Zero learner."""
    return export_q_package(
        result.layers,
        activation=result.config.activation,
        encoder=result.config.encoder,
        name=name,
        model_card=selfplay_model_card(result, name=name),
        declared=selfplay_declared_metadata(result),
    )


def frozen_weights_digest(checkpoints: Sequence[Checkpoint]) -> str:
    """Combined digest of checkpoint weights (state-separation audits)."""
    digest = hashlib.sha256()
    for checkpoint in checkpoints:
        digest.update(weights_digest(checkpoint.layers).encode("ascii"))
    return digest.hexdigest()


__all__ = [
    "BASELINE_MEMBERS",
    "LEARNER_KINDS",
    "OPPONENT_KINDS",
    "PARTNER_KINDS",
    "POOL_SEED_OFFSET",
    "SELFPLAY_VERSION",
    "Checkpoint",
    "SelfPlayConfig",
    "SelfPlayEpisode",
    "SelfPlayResult",
    "export_q_package",
    "export_selfplay_package",
    "frozen_q_factory",
    "frozen_weights_digest",
    "selfplay_declared_metadata",
    "selfplay_model_card",
    "train_selfplay",
]
