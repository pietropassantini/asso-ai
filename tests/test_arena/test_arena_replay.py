"""P12 — replay and principal endpoints used by the Arena UI (CP12).

Positive: a completed development tournament exposes its plays and a
frame-by-frame replay rebuilt by the engine, consistent with the report.
Negative: no replay while the tournament is not completed, for holdout
reports, without logs, with a tampered log, out of range, across editions
or without credentials.
Regression: frames never reveal a hand before the tournament is completed
(the endpoint refuses), and the published points equal the replayed score.
"""

from __future__ import annotations

import copy
from itertools import pairwise
from typing import Any

import pytest
from httpx import AsyncClient

from asso.arena.auth import Actor
from asso.arena.config import ArenaConfig
from asso.arena.database import session_scope
from asso.arena.errors import PlayNotFound, ReplayUnavailable
from asso.arena.job_service import JobService
from asso.arena.models import ExecutionClass, JobType, Role, TournamentMode, TournamentStatus
from asso.arena.replay import build_replay, list_plays
from asso.arena.tournament_service import TournamentService
from asso.bench import BenchProtocol, build_report, custom_entrant, run_bench
from asso.protocol import Observation
from asso.sdk import Agent, SeatContext

FAST = BenchProtocol(bootstrap_resamples=50, permutation_resamples=99, rating_resamples=10)


class FirstLegal(Agent):
    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[0]


class LastLegal(Agent):
    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[-1]


def _first(_context: SeatContext) -> Agent:
    return FirstLegal()


def _last(_context: SeatContext) -> Agent:
    return LastLegal()


def _report(*, logs: bool = True) -> dict[str, Any]:
    run = run_bench(
        [
            custom_entrant("alpha", _first, identity="test:alpha"),
            custom_entrant("beta", _last, identity="test:beta"),
        ],
        mode="clone",
        namespace="development",
        distributions=1,
        protocol=FAST,
    )
    return build_report(run, logs=logs)


REPORT = _report()


def _admin() -> Actor:
    return Actor(id="admin-1", label="admin", role=Role.ADMIN, edition_id=None)


async def _tournament(
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    *,
    report: dict[str, Any] | None,
) -> str:
    """A tournament left in draft (report None) or completed with `report`."""
    async with session_scope(database_url) as session:
        service = TournamentService(session, config)
        tournament = await service.create(
            actor=_admin(),
            edition_id=edition_id,
            name="replay-test",
            mode=TournamentMode.CLONE,
            distributions=1,
            execution_class=ExecutionClass.DEVELOPMENT,
        )
        tournament_id = tournament.id
        if report is None:
            return tournament_id
        tournament.status = TournamentStatus.RUNNING
        await session.flush()
        job = await JobService(session, config).enqueue(
            actor=_admin(),
            job_type=JobType.TOURNAMENT,
            entity_id=tournament_id,
            snapshot_digest="e" * 64,
            edition_id=edition_id,
            tournament_id=tournament_id,
        )
        await service.complete(
            actor=_admin(),
            tournament=tournament,
            job=job,
            report_payload=report,
            verification={"numerical": "recomputed", "certified": False},
        )
    return tournament_id


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# -- pure replay module -------------------------------------------------------


def test_replay_rebuilds_every_move_and_the_published_points() -> None:
    replay = build_replay("t", REPORT, 0)
    frames = replay["frames"]
    assert len(frames) == 41  # initial deal + 40 moves
    assert sum(len(cards) for cards in frames[0]["hands"].values()) == 40
    assert frames[0]["table"] == []
    assert all(not cards for cards in frames[-1]["hands"].values())
    points = REPORT["plays"][0]["points"]
    assert replay["score"]["hand_points"] == {"team_a": points[0], "team_b": points[1]}
    for previous, frame in pairwise(frames):
        seat = str(frame["position"])
        assert frame["card"] in previous["hands"][seat]
        assert frame["card"] not in frame["hands"][seat]


def test_list_plays_pages_without_logs() -> None:
    items, total = list_plays("t", REPORT, limit=1, offset=1)
    assert total == len(REPORT["plays"])
    assert [item["index"] for item in items] == [1]
    assert "actions" not in items[0]


def test_holdout_report_is_not_replayable() -> None:
    report = copy.deepcopy(REPORT)
    report["namespace"] = "holdout"
    with pytest.raises(ReplayUnavailable):
        build_replay("t", report, 0)
    with pytest.raises(ReplayUnavailable):
        list_plays("t", report, limit=10, offset=0)


def test_report_without_logs_is_not_replayable() -> None:
    with pytest.raises(ReplayUnavailable):
        build_replay("t", _report(logs=False), 0)


def test_tampered_log_is_refused() -> None:
    report = copy.deepcopy(REPORT)
    actions = report["plays"][0]["actions"].split(" ")
    actions[0], actions[1] = actions[1], actions[0]
    report["plays"][0]["actions"] = " ".join(actions)
    with pytest.raises(ReplayUnavailable, match="log hash"):
        build_replay("t", report, 0)


def test_out_of_range_play_is_not_found() -> None:
    with pytest.raises(PlayNotFound):
        build_replay("t", REPORT, len(REPORT["plays"]))
    with pytest.raises(PlayNotFound):
        build_replay("t", REPORT, -1)


# -- HTTP ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_student_reads_plays_and_replay_of_completed_tournament(
    client: AsyncClient,
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    principals: dict[str, str],
) -> None:
    tournament_id = await _tournament(config, database_url, edition_id, report=REPORT)
    plays = await client.get(
        f"/api/v1/tournaments/{tournament_id}/plays", headers=_auth(principals["student"])
    )
    assert plays.status_code == 200, plays.text
    body = plays.json()
    assert body["total"] == len(REPORT["plays"])
    replay = await client.get(
        f"/api/v1/tournaments/{tournament_id}/plays/0", headers=_auth(principals["student"])
    )
    assert replay.status_code == 200, replay.text
    data = replay.json()
    assert len(data["frames"]) == 41
    assert data["play"]["seats"] == REPORT["plays"][0]["seats"]


@pytest.mark.asyncio
async def test_no_replay_before_completion(
    client: AsyncClient,
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    principals: dict[str, str],
) -> None:
    tournament_id = await _tournament(config, database_url, edition_id, report=None)
    for path in ("plays", "plays/0"):
        response = await client.get(
            f"/api/v1/tournaments/{tournament_id}/{path}", headers=_auth(principals["admin"])
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "replay_unavailable"
        assert "hands" not in response.text


@pytest.mark.asyncio
async def test_replay_hidden_from_other_editions_and_anonymous(
    client: AsyncClient,
    config: ArenaConfig,
    database_url: str,
    edition_id: str,
    principals: dict[str, str],
    other_principals: dict[str, str],
) -> None:
    tournament_id = await _tournament(config, database_url, edition_id, report=REPORT)
    other = await client.get(
        f"/api/v1/tournaments/{tournament_id}/plays/0", headers=_auth(other_principals["coach"])
    )
    assert other.status_code == 404
    anonymous = await client.get(f"/api/v1/tournaments/{tournament_id}/plays/0")
    assert anonymous.status_code == 401
    missing = await client.get(
        f"/api/v1/tournaments/{tournament_id}/plays/999", headers=_auth(principals["admin"])
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "play_not_found"


@pytest.mark.asyncio
async def test_me_returns_role_without_token(
    client: AsyncClient, edition_id: str, principals: dict[str, str]
) -> None:
    for name in ("admin", "coach", "student"):
        response = await client.get("/api/v1/me", headers=_auth(principals[name]))
        assert response.status_code == 200
        body = response.json()
        assert body["role"] == name
        assert body["id"] == principals[f"{name}_id"]
        assert principals[name] not in response.text
    assert (await client.get("/api/v1/me")).status_code == 401
    bad = await client.get("/api/v1/me", headers=_auth("asso_not-a-token"))
    assert bad.status_code == 401


def test_ui_fixture_matches_the_api_contract() -> None:
    """Regression: the UI unit tests read a replay produced by this API."""
    import json
    from pathlib import Path

    from asso.arena.schemas import ReplayResponse

    fixture = Path(__file__).resolve().parents[2] / "web/src/testing/replay-fixture.json"
    expected = ReplayResponse(**build_replay("fixture-tournament", REPORT, 0)).model_dump(
        mode="json"
    )
    assert json.loads(fixture.read_text(encoding="utf-8")) == expected


# -- review P12: result integrity of non-forfeited plays -------------------------


def _rehash(play: dict[str, Any], actions: list[str]) -> None:
    import hashlib

    play["actions"] = " ".join(actions)
    play["log_sha256"] = hashlib.sha256(play["actions"].encode("ascii")).hexdigest()


def test_truncated_non_forfeit_log_is_refused() -> None:
    """A hash-consistent but incomplete log must not be served with published points."""
    report = copy.deepcopy(REPORT)
    play = report["plays"][0]
    _rehash(play, play["actions"].split(" ")[:1])
    with pytest.raises(ReplayUnavailable, match="does not complete the hand"):
        build_replay("t", report, 0)


def test_non_forfeit_final_digest_and_points_must_match() -> None:
    report = copy.deepcopy(REPORT)
    report["plays"][0]["final_digest"] = "0" * 64
    with pytest.raises(ReplayUnavailable, match="final digest"):
        build_replay("t", report, 0)
    report = copy.deepcopy(REPORT)
    report["plays"][0]["points"] = [0, 0]
    with pytest.raises(ReplayUnavailable, match="score mismatch"):
        build_replay("t", report, 0)
    report = copy.deepcopy(REPORT)
    report["plays"][0]["points"] = None
    with pytest.raises(ReplayUnavailable, match="no recorded points"):
        build_replay("t", report, 0)


class BreaksAfterTwo(Agent):
    """Plays two legal moves, then answers an illegal action (technical forfeit)."""

    def __init__(self) -> None:
        self.calls = 0

    def act(self, observation: Observation) -> str:
        self.calls += 1
        return observation.legal_action_ids[0] if self.calls <= 2 else "not-an-action"


def test_legitimate_forfeit_is_still_replayed_without_score() -> None:
    run = run_bench(
        [
            custom_entrant("alpha", _first, identity="test:alpha"),
            custom_entrant("broken", lambda _c: BreaksAfterTwo(), identity="test:broken"),
        ],
        mode="clone",
        namespace="development",
        distributions=1,
        protocol=FAST,
    )
    report = build_report(run, logs=True)
    forfeited = [i for i, p in enumerate(report["plays"]) if p["forfeit"] is not None]
    assert forfeited, "the broken agent must forfeit at least one play"
    replay = build_replay("t", report, forfeited[0])
    assert replay["score"] is None
    assert replay["play"]["forfeit"]["entrant"] == "broken"
    assert 1 <= len(replay["frames"]) < 41
