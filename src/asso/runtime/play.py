"""Interactive one-hand play and development team matches (P06 CLI).

``play`` runs **one hand** with one *client seat* driven by the local user
(stdin), a named baseline or a ``.asso`` package; the other three seats are
baselines. ``match`` plays a complete match between two team specs (A on
seats 1/3, B on seats 2/4) through the SDK :class:`MultiAgentAdapter`.

Both commands are development tools, not certified benchmarks: the official
paired statistical protocol belongs to P10 (PRD §5), so every report is
labelled as such. Agents are created fresh per ``(seat, hand)`` by the
factories (ADR-0005 state separation); a package's model runs only inside the
P05 isolated worker (ADR-0007), and no command ever substitutes a fallback
move: an agent/protocol error aborts the run.
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from asso.engine import (
    DEFAULT_TARGET_SCORE,
    POSITIONS,
    deal_hand,
    finish_hand,
    state_digest,
)
from asso.protocol import PROTOCOL_VERSION, Observation
from asso.sdk import (
    BASELINE_NAMES,
    BaselineRandom,
    MultiAgentAdapter,
    baseline_factory,
    verify_record,
)
from asso.sdk.agent import Agent, AgentFactory

from .archive import AssoPackage, load_package
from .limits import DEFAULT_LIMITS
from .sandbox import IsolationPolicy
from .scoring import model_factory
from .validate import effective_budget
from .worker import IsolatedScorer

PLAY_VERSION = "asso-play-0.1.0"
MATCH_VERSION = "asso-match-dev-0.1.0"

_DEFAULT_OPPONENTS = ("classic", "classic", "classic")


class AgentSpecError(ValueError):
    """An agent spec is neither a baseline name nor an existing ``.asso`` file."""


class InteractiveAgent(Agent):
    """Client-seat agent that asks the local user for one legal action id.

    Prompts go to `out` (stderr in the CLI) so ``--json`` output on stdout
    stays machine-readable. End of input is an error: the command reports it
    and exits non-zero instead of inventing a move.
    """

    def __init__(self, stream: TextIO, out: TextIO) -> None:
        self._stream = stream
        self._out = out

    def act(self, observation: Observation) -> str:
        print(_format_observation(observation), file=self._out)
        self._out.write("action> ")
        self._out.flush()
        line = self._stream.readline()
        if not line:
            raise RuntimeError("no action: end of input")
        choice = line.strip()
        if choice not in observation.legal_action_ids:
            raise RuntimeError(
                f"illegal action {choice!r}; legal ids: {list(observation.legal_action_ids)}"
            )
        return choice


class ScriptedAgent(Agent):
    """Client-seat agent replaying a fixed list of action ids (deterministic tests)."""

    def __init__(self, action_ids: Sequence[str]) -> None:
        self._action_ids = tuple(action_ids)
        self._index = 0

    def act(self, observation: Observation) -> str:
        if self._index >= len(self._action_ids):
            raise RuntimeError(f"script exhausted after {self._index} actions")
        choice = self._action_ids[self._index]
        self._index += 1
        if choice not in observation.legal_action_ids:
            raise RuntimeError(
                f"scripted action {choice!r} is illegal at move {observation.move_number}; "
                f"legal ids: {list(observation.legal_action_ids)}"
            )
        return choice


class AgentSource:
    """Resolves agent specs to factories; owns any isolated model worker.

    Shared, read-only resources (a loaded package and its worker) are cached;
    the factories still create a fresh :class:`ModelAgent` per seat and hand.
    Use it as a context manager (or call :meth:`close`) so the worker exits.
    """

    def __init__(self, *, seed: int = 0, diagnostic: bool = False) -> None:
        self.seed = seed
        self.diagnostic = diagnostic
        self._packages: dict[str, tuple[AssoPackage, IsolatedScorer]] = {}
        self._closed = False

    # -- lifecycle -------------------------------------------------------------

    def __enter__(self) -> AgentSource:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        for _, scorer in self._packages.values():
            with contextlib.suppress(Exception):  # pragma: no cover - best-effort cleanup
                scorer.close()
        self._packages.clear()
        self._closed = True

    # -- resolution ------------------------------------------------------------

    def factory(self, spec: str) -> AgentFactory:
        """Resolve ``classic``/``greedy``/``random`` or a ``.asso`` package path."""
        if not isinstance(spec, str) or not spec.strip():
            raise AgentSpecError("agent spec must be a non-empty string")
        spec = spec.strip()
        if spec in BASELINE_NAMES:
            return baseline_factory(spec, seed=self.seed)
        path = Path(spec)
        if path.is_file():
            return self._package_factory(path)
        raise AgentSpecError(
            f"unknown agent {spec!r}: expected one of {list(BASELINE_NAMES)} or a .asso file"
        )

    def isolation(self) -> dict[str, Any]:
        """Declared isolation facts of every loaded package (empty: no model)."""
        return {
            str(path): {
                "certified": bool(scorer.certified),
                "backend": scorer.name,
                "pid": scorer.pid,
                "facts": dict(scorer.facts),
            }
            for path, (_, scorer) in self._packages.items()
        }

    def _package_factory(self, path: Path) -> AgentFactory:
        if self._closed:
            raise AgentSpecError("agent source is closed")
        key = str(path.resolve())
        cached = self._packages.get(key)
        if cached is None:
            package = load_package(path)
            budget = effective_budget(package, DEFAULT_LIMITS)
            policy = IsolationPolicy(strict=not self.diagnostic, memory_mib=budget.memory_mib)
            scorer = IsolatedScorer(
                package.model_bytes,
                package.pipeline.dim,
                backend="onnx",
                timeout_s=budget.decision_ms / 1000.0,
                policy=policy,
            )
            self._packages[key] = (package, scorer)
            cached = (package, scorer)
        package, scorer = cached
        return model_factory(package.pipeline, scorer)


# -- play one hand -------------------------------------------------------------


def play_hand(
    *,
    seat: int,
    opponents: tuple[str, ...] = _DEFAULT_OPPONENTS,
    seat_agent: str | None = None,
    actions: Sequence[str] | None = None,
    seed: int = 0,
    source: AgentSource | None = None,
    input_stream: TextIO | None = None,
    output_stream: TextIO | None = None,
) -> dict[str, Any]:
    """Play one hand with `seat` as the client; return a JSON-able report.

    The client seat is driven by `seat_agent` (baseline/package), by the
    scripted `actions` list, or interactively from `input_stream` (a fresh
    agent is created per hand, as required by ADR-0005).
    """
    if not isinstance(seat, int) or isinstance(seat, bool) or not 1 <= seat <= 4:
        raise ValueError(f"seat must be in 1..4, got {seat!r}")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be an integer >= 0")
    if len(opponents) != 3:
        raise ValueError("opponents must name the three non-human seats")
    if seat_agent is not None and actions is not None:
        raise ValueError("seat_agent and actions are mutually exclusive")
    non_human = tuple(pos for pos in POSITIONS if pos != seat)
    opponent_names = dict(zip(non_human, opponents, strict=True))

    owns_source = source is None
    resolved = source if source is not None else AgentSource(seed=seed)
    try:
        factories: dict[int, AgentFactory] = {
            pos: resolved.factory(name) for pos, name in opponent_names.items()
        }
        if seat_agent is not None:
            factories[seat] = resolved.factory(seat_agent)
        elif actions is not None:
            scripted = tuple(actions)
            factories[seat] = lambda _context: ScriptedAgent(scripted)
        else:
            if input_stream is None or output_stream is None:
                import sys

                input_stream = sys.stdin if input_stream is None else input_stream
                output_stream = sys.stderr if output_stream is None else output_stream
            stream, out = input_stream, output_stream
            factories[seat] = lambda _context: InteractiveAgent(stream, out)

        state = deal_hand(BaselineRandom(seed))
        adapter = MultiAgentAdapter(factories)
        record = adapter.play_hand(state)
        verify_record(record)
        outcome = finish_hand(record.final_state)
        my_actions = [
            action_id
            for move, action_id in zip(record.history, record.action_ids, strict=True)
            if move.position == seat
        ]
        return {
            "play_version": PLAY_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "seat": seat,
            "seed": seed,
            "opponents": {str(pos): name for pos, name in sorted(opponent_names.items())},
            "seat_agent": seat_agent,
            "scripted": actions is not None,
            "actions": list(record.action_ids),
            "my_actions": my_actions,
            "moves_played": len(record.action_ids),
            "hand": outcome.score.to_dict(),
            "final_digest": record.final_digest,
            "final_state_digest": state_digest(record.final_state),
            "match": {
                "hand_number": outcome.match.hand_number,
                "target_score": outcome.match.target_score,
                "game_points": {
                    "team_a": outcome.match.game_points[0],
                    "team_b": outcome.match.game_points[1],
                },
                "match_over": outcome.match.match_over,
                "winner": outcome.match.winner,
            },
            "isolation": resolved.isolation(),
        }
    finally:
        if owns_source:
            resolved.close()


# -- match between two team specs ---------------------------------------------


def play_match(
    *,
    team_a: str,
    team_b: str,
    seed: int = 0,
    target_score: int = DEFAULT_TARGET_SCORE,
    max_hands: int = 500,
    source: AgentSource | None = None,
) -> dict[str, Any]:
    """Play a complete development match (clone A+A vs B+B); return the report."""
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be an integer >= 0")
    if not isinstance(target_score, int) or isinstance(target_score, bool) or target_score < 1:
        raise ValueError("target_score must be an integer >= 1")
    if not isinstance(max_hands, int) or isinstance(max_hands, bool) or max_hands < 1:
        raise ValueError("max_hands must be an integer >= 1")

    owns_source = source is None
    resolved = source if source is not None else AgentSource(seed=seed)
    try:
        factories = {
            "team_a": resolved.factory(team_a),
            "team_b": resolved.factory(team_b),
        }
        adapter = MultiAgentAdapter.teams(factories["team_a"], factories["team_b"])
        match = adapter.play_match(
            BaselineRandom(seed), target_score=target_score, max_hands=max_hands
        )
        hands = []
        for record, score in zip(match.hands, match.scores, strict=True):
            verify_record(record)
            hands.append(
                {
                    "hand_number": record.final_state.match.hand_number,
                    "moves": len(record.action_ids),
                    "final_digest": record.final_digest,
                    "hand": score.to_dict(),
                }
            )
        return {
            "match_version": MATCH_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "seed": seed,
            "team_a": team_a,
            "team_b": team_b,
            "target_score": target_score,
            "max_hands": max_hands,
            "hand_count": len(hands),
            "hands": hands,
            "game_points": {
                "team_a": match.match.game_points[0],
                "team_b": match.match.game_points[1],
            },
            "winner": match.match.winner,
            "isolation": resolved.isolation(),
            "note": "development match; not the certified P10 statistical protocol",
        }
    finally:
        if owns_source:
            resolved.close()


# -- formatting ----------------------------------------------------------------


def _format_observation(observation: Observation) -> str:
    hand = " ".join(card.id for card in observation.my_hand)
    table = " ".join(card.id for card in observation.table) or "-"
    captured = (
        f"team_a {len(observation.captured[0])} cards, team_b {len(observation.captured[1])} cards"
    )
    points = f"team_a {observation.game_points[0]} - team_b {observation.game_points[1]}"
    lines = [
        f"hand {observation.hand_number}, move {observation.move_number}, "
        f"your turn at pos{observation.seat} ({observation.team})",
        f"  points     {points}",
        f"  your hand  {hand}",
        f"  table      {table}",
        f"  captured   {captured}",
        "legal actions:",
    ]
    for action in observation.legal_actions:
        lines.append(f"  {action.action_id}")
    return "\n".join(lines)
