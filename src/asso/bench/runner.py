"""Entrants and the bench runner (clone and mixed), with technical forfeits.

**Entrants are frozen by hash.** A baseline is identified by the SHA-256 of
its registry spec (name, baselines version, seed); a ``.asso`` package by its
archive SHA-256 (checked again against the plan before an official run).

**Execution.** Packages are scored through the P05 isolated worker under the
protocol budgets (decision time, memory, model size): ``strict`` (default,
certified containment, fails closed where unavailable), ``diagnostic``
(worker without certified containment) or ``trusted`` (in-process NumPy, for
packages you built yourself). Only ``strict`` counts as certified.

**Technical forfeit** (PRD §5: timeout / invalid move = technical loss under
published rules, audit, no silent fallback). When an agent breaks the
protocol the play stops, no move is substituted, the offending side's team
difference is ``-forfeit_margin`` (the other side ``+forfeit_margin``) and an
audit entry records seat, entrant, move and reason. A worker that timed out
is never restarted (P05), so its later plays forfeit too.

Latency (per decision, wall clock including IPC) is collected for the
operational section of the report; it is not part of the results digest.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from asso.engine import GameState, finish_hand, state_digest
from asso.protocol import Observation
from asso.runtime import (
    MIB,
    IsolatedScorer,
    IsolationPolicy,
    NumpyBackend,
    RuntimeLimits,
    effective_budget,
    load_model,
    load_package,
    model_factory,
)
from asso.sdk import (
    BASELINE_NAMES,
    BASELINES_VERSION,
    Agent,
    AgentError,
    AgentFactory,
    AgentLifetimeGuard,
    MultiAgentAdapter,
    SeatContext,
    baseline_factory,
    verify_record,
)

from .errors import BenchError
from .protocol import OFFICIAL_PROTOCOL, BenchProtocol, sha256_json
from .schedule import (
    Seating,
    base_deal,
    clone_seatings,
    mixed_seatings,
    mixed_tables,
    rotated_deal,
    team_of_seat,
)
from .seeds import Namespace, deal_seed, holdout_commitment

Mode = Literal["clone", "mixed"]
Isolation = Literal["strict", "diagnostic", "trusted"]
ISOLATIONS: Final[tuple[Isolation, ...]] = ("strict", "diagnostic", "trusted")


@dataclass(frozen=True, slots=True)
class Entrant:
    """A named agent factory frozen by hash, plus how it executes."""

    name: str
    kind: str
    sha256: str
    factory: AgentFactory = field(repr=False, compare=False)
    execution: dict[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name or "," in self.name:
            raise BenchError(f"entrant names are non-empty strings without commas: {self.name!r}")
        if len(self.sha256) != 64 or any(ch not in "0123456789abcdef" for ch in self.sha256):
            raise BenchError(f"entrant {self.name!r} needs a lowercase SHA-256 identity")

    @property
    def certified(self) -> bool:
        return bool(self.execution.get("certified", False))

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "sha256": self.sha256,
            "execution": dict(self.execution),
        }


def baseline_identity(name: str, seed: int = 0) -> str:
    return sha256_json(
        {"kind": "baseline", "name": name, "version": BASELINES_VERSION, "seed": seed}
    )


def baseline_entrant(name: str, *, seed: int = 0, label: str | None = None) -> Entrant:
    """A P04 baseline; deterministic code shipped with the SDK (certified)."""
    if name not in BASELINE_NAMES:
        raise BenchError(f"unknown baseline {name!r}; expected one of {list(BASELINE_NAMES)}")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise BenchError("baseline seed must be an int >= 0")
    return Entrant(
        name=label or name,
        kind="baseline",
        sha256=baseline_identity(name, seed),
        factory=baseline_factory(name, seed=seed),
        execution={
            "backend": "sdk-baseline",
            "isolation": "in-process (SDK code)",
            "certified": True,
            "baseline": name,
            "seed": seed,
        },
    )


def custom_entrant(name: str, factory: AgentFactory, *, identity: str) -> Entrant:
    """Any in-process factory (tests, teaching); never certified."""
    if not identity:
        raise BenchError("a custom entrant needs a declared identity")
    return Entrant(
        name=name,
        kind="custom",
        sha256=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        factory=factory,
        execution={"backend": "in-process", "isolation": "none", "certified": False},
    )


def protocol_limits(protocol: BenchProtocol) -> RuntimeLimits:
    """Runtime limits carrying the protocol budgets (never relaxing the defaults)."""
    model_bytes = protocol.max_model_mib * MIB
    return RuntimeLimits(
        max_model_bytes=model_bytes,
        decision_ms=protocol.decision_ms,
        memory_mib=protocol.memory_mib,
    )


def open_package_entrant(
    data: bytes,
    name: str,
    stack: ExitStack,
    *,
    isolation: Isolation = "strict",
    protocol: BenchProtocol = OFFICIAL_PROTOCOL,
) -> Entrant:
    """Load a ``.asso`` package under the protocol budgets; worker closed by `stack`."""
    if isolation not in ISOLATIONS:
        raise BenchError(f"isolation must be one of {list(ISOLATIONS)}, got {isolation!r}")
    limits = protocol_limits(protocol)
    package = load_package(data, limits)
    budget = effective_budget(package, limits)
    execution: dict[str, Any] = {
        "budget": budget.to_dict(),
        "cores_per_worker": protocol.cores_per_worker,
        "model_sha256": package.manifest.model_sha256,
        "encoder": package.pipeline.encoder,
    }
    if isolation == "trusted":
        scorer_any: Any = NumpyBackend(load_model(package.model_bytes, limits))
        execution.update(backend="numpy-in-process", isolation="trusted", certified=False)
    else:
        policy = IsolationPolicy(strict=isolation == "strict", memory_mib=budget.memory_mib)
        scorer = IsolatedScorer(
            package.model_bytes,
            package.pipeline.dim,
            backend="onnx",
            timeout_s=budget.decision_ms / 1000.0,
            startup_s=limits.startup_s,
            policy=policy,
        )
        stack.callback(scorer.close)
        scorer_any = scorer
        execution.update(
            backend="onnx-isolated",
            isolation=isolation,
            certified=bool(isolation == "strict" and scorer.certified),
            worker_facts=dict(scorer.facts),
        )
    return Entrant(
        name=name,
        kind="package",
        sha256=package.archive_sha256,
        factory=model_factory(package.pipeline, scorer_any, max_candidates=limits.max_candidates),
        execution=execution,
    )


class _TimedAgent(Agent):
    def __init__(self, inner: Agent, sink: list[float]) -> None:
        self._inner = inner
        self._sink = sink

    def act(self, observation: Observation) -> str:
        started = time.perf_counter()
        try:
            return self._inner.act(observation)
        finally:
            self._sink.append((time.perf_counter() - started) * 1000.0)

    def on_hand_end(self, observation: Observation) -> None:
        self._inner.on_hand_end(observation)


def _timed(factory: AgentFactory, sink: list[float], guard: AgentLifetimeGuard) -> AgentFactory:
    def make(context: SeatContext) -> Agent:
        inner = factory(context)
        if not isinstance(inner, Agent) or not guard.admit(inner):
            raise BenchError("an entrant factory re-issued an agent object (state separation)")
        return _TimedAgent(inner, sink)

    return make


@dataclass(frozen=True, slots=True)
class Forfeit:
    seat: int
    entrant: str
    team: int
    move_number: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "seat": self.seat,
            "entrant": self.entrant,
            "team": self.team,
            "move_number": self.move_number,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class Play:
    """One played (or forfeited) hand of the schedule."""

    distribution: int
    rotation: int
    swap: int
    seats: tuple[str, str, str, str]
    points: tuple[int, int] | None
    actions: tuple[str, ...]
    final_digest: str | None
    forfeit: Forfeit | None

    def team_diff(self, team: int, margin: int) -> int:
        """Team ``team`` (0 = seats 1/3) minus the other, forfeits included."""
        if self.forfeit is not None:
            return -margin if self.forfeit.team == team else margin
        if self.points is None:  # pragma: no cover - constructor contract
            raise BenchError("a completed play needs points")
        diff = self.points[0] - self.points[1]
        return diff if team == 0 else -diff

    def to_dict(self, *, logs: bool) -> dict[str, Any]:
        data: dict[str, Any] = {
            "d": self.distribution,
            "r": self.rotation,
            "s": self.swap,
            "seats": list(self.seats),
            "points": None if self.points is None else list(self.points),
            "final_digest": self.final_digest,
            "log_sha256": hashlib.sha256(" ".join(self.actions).encode("ascii")).hexdigest(),
            "forfeit": None if self.forfeit is None else self.forfeit.to_dict(),
        }
        if logs:
            data["actions"] = " ".join(self.actions)
        return data


@dataclass(slots=True)
class BenchRun:
    """Everything a run produced; :func:`asso.bench.report.build_report` analyses it."""

    protocol: BenchProtocol
    mode: Mode
    namespace: Namespace
    holdout_commitment: str | None
    start: int
    distributions: int
    entrants: tuple[Entrant, ...]
    deal_digests: list[str]
    plays: list[Play]
    latency_ms: dict[str, list[float]]
    elapsed_s: float = 0.0


def play_seating(
    state: GameState,
    distribution: int,
    seating: Seating,
    factories: dict[str, AgentFactory],
    guard: AgentLifetimeGuard,
) -> Play:
    """Play one seating of one distribution; an agent failure is a forfeit."""
    seat_factories = {seat: factories[name] for seat, name in enumerate(seating.seats, start=1)}
    try:
        record = MultiAgentAdapter(seat_factories, guard=guard).play_hand(state)
    except AgentError as exc:
        cause = exc.__cause__
        reason = exc.reason if cause is None else f"{exc.reason} [{type(cause).__name__}]"
        return Play(
            distribution=distribution,
            rotation=seating.rotation,
            swap=seating.swap,
            seats=seating.seats,
            points=None,
            actions=(),
            final_digest=None,
            forfeit=Forfeit(
                seat=exc.seat,
                entrant=seating.seats[exc.seat - 1],
                team=team_of_seat(exc.seat),
                move_number=exc.move_number,
                reason=reason,
            ),
        )
    verify_record(record)
    points = finish_hand(record.final_state).score.hand_points
    return Play(
        distribution=distribution,
        rotation=seating.rotation,
        swap=seating.swap,
        seats=seating.seats,
        points=(points[0], points[1]),
        actions=record.action_ids,
        final_digest=record.final_digest,
        forfeit=None,
    )


def _check_entrants(entrants: Sequence[Entrant], minimum: int) -> tuple[Entrant, ...]:
    result = tuple(entrants)
    if len(result) < minimum:
        raise BenchError(f"this bench mode needs at least {minimum} entrants, got {len(result)}")
    names = [entrant.name for entrant in result]
    if len(set(names)) != len(names):
        raise BenchError(f"entrant names must be unique: {names}")
    hashes = [entrant.sha256 for entrant in result]
    if len(set(hashes)) != len(hashes):
        raise BenchError("two entrants share the same frozen hash (duplicate model)")
    return result


def run_bench(
    entrants: Sequence[Entrant],
    *,
    mode: Mode,
    namespace: Namespace,
    distributions: int,
    start: int = 0,
    key: bytes | None = None,
    protocol: BenchProtocol = OFFICIAL_PROTOCOL,
    progress: Callable[[int, int], None] | None = None,
) -> BenchRun:
    """Play the preregistered schedule on `distributions` deals of `namespace`.

    Clone: every unordered pair of entrants (in the given order) plays all
    distributions. Mixed: each distribution is played by one table of four
    distinct entrants (see :mod:`asso.bench.schedule`).
    """
    if mode not in ("clone", "mixed"):
        raise BenchError(f"mode must be clone|mixed, got {mode!r}")
    if not isinstance(distributions, int) or isinstance(distributions, bool) or distributions < 1:
        raise BenchError("distributions must be an int >= 1")
    if not isinstance(start, int) or isinstance(start, bool) or start < 0:
        raise BenchError("start must be an int >= 0")
    field_entrants = _check_entrants(entrants, 2 if mode == "clone" else 4)
    names = tuple(entrant.name for entrant in field_entrants)
    commitment = holdout_commitment(key) if key is not None else None
    # Derive every seed first: fails closed before any play on a bad namespace/key.
    seeds = [deal_seed(namespace, start + index, key) for index in range(distributions)]

    latency: dict[str, list[float]] = {name: [] for name in names}
    guard = AgentLifetimeGuard()
    inner_guard = AgentLifetimeGuard()
    factories = {
        entrant.name: _timed(entrant.factory, latency[entrant.name], inner_guard)
        for entrant in field_entrants
    }
    if mode == "clone":
        pairs = [(names[i], names[j]) for i in range(len(names)) for j in range(i + 1, len(names))]
        per_distribution = [
            [seating for first, second in pairs for seating in clone_seatings(first, second)]
        ] * distributions
    else:
        tables = mixed_tables(names, distributions, protocol.analysis_seed)
        per_distribution = [list(mixed_seatings(table)) for table in tables]

    started = time.perf_counter()
    deal_digests: list[str] = []
    plays: list[Play] = []
    for offset, seed in enumerate(seeds):
        base = base_deal(seed)
        deal_digests.append(state_digest(base))
        rotated = {rotation: rotated_deal(base, rotation) for rotation in range(4)}
        for seating in per_distribution[offset]:
            plays.append(
                play_seating(rotated[seating.rotation], start + offset, seating, factories, guard)
            )
        if progress is not None:
            progress(offset + 1, distributions)
    return BenchRun(
        protocol=protocol,
        mode=mode,
        namespace=namespace,
        holdout_commitment=commitment,
        start=start,
        distributions=distributions,
        entrants=field_entrants,
        deal_digests=deal_digests,
        plays=plays,
        latency_ms=latency,
        elapsed_s=time.perf_counter() - started,
    )


__all__ = [
    "ISOLATIONS",
    "BenchRun",
    "Entrant",
    "Forfeit",
    "Isolation",
    "Mode",
    "Play",
    "baseline_entrant",
    "baseline_identity",
    "custom_entrant",
    "open_package_entrant",
    "play_seating",
    "protocol_limits",
    "run_bench",
]
