"""P06 — REST server: auth, quotas, sessions, isolation, metrics, inference.

The server owns no game state outside its session store and runs an untrusted
model only in the P05 isolated worker. These tests exercise the real HTTP
plumbing (``http.client`` against a threaded server on an ephemeral port), so
status codes, headers and JSON error shapes are the ones a client sees.
"""

from __future__ import annotations

import http.client
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from asso.runtime.limits import RUNTIME_VERSION
from asso.runtime.server import App, build_server
from asso.runtime.validate import smoke_observations
from tests.runtime_support import LINUX, demo_package

AUTH = "fixture"  # deterministic fake token: grants nothing


@dataclass
class RunningServer:
    httpd: Any
    host: str
    port: int

    def request(
        self,
        method: str,
        path: str,
        payload: Any = None,
        *,
        token: str | None = AUTH,
        raw: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        body = (
            raw if raw is not None else (None if payload is None else json.dumps(payload).encode())
        )
        merged = {"Content-Type": "application/json"}
        if token is not None:
            merged["Authorization"] = f"Bearer {token}"
        if headers:
            merged.update(headers)
        conn = http.client.HTTPConnection(self.host, self.port, timeout=20)
        try:
            conn.request(method, path, body=body, headers=merged)
            response = conn.getresponse()
            data = response.read()
            return response.status, (json.loads(data) if data else {})
        finally:
            conn.close()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        app = getattr(self.httpd, "_app", None)
        inference = getattr(app, "inference", None)
        if inference is not None:
            inference.close()


def _start(**kwargs: Any) -> RunningServer:
    options: dict[str, Any] = {
        "port": 0,
        "token": AUTH,
        "max_sessions": 4,
        "max_decisions": 50,
        "max_body_bytes": 20000,
        "max_observations": 2,
        "session_ttl_s": 3600.0,
    }
    options.update(kwargs)
    httpd = build_server(host="127.0.0.1", **options)
    host, port = str(httpd.server_address[0]), int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return RunningServer(httpd=httpd, host=host, port=port)


@pytest.fixture
def server() -> Any:
    running = _start()
    try:
        yield running
    finally:
        running.close()


def _create(
    server: RunningServer,
    *,
    seat: int = 1,
    seed: int = 7,
    opponents: Any = "classic",
    target_score: int = 1,
) -> dict[str, Any]:
    status, body = server.request(
        "POST",
        "/v1/sessions",
        {"seat": seat, "seed": seed, "opponents": opponents, "target_score": target_score},
    )
    assert status == 201, body
    return body


def _complete_match(server: RunningServer, session_id: str, limit: int = 200) -> dict[str, Any]:
    info: dict[str, Any] = {}
    for _ in range(limit):
        status, body = server.request("GET", f"/v1/sessions/{session_id}")
        assert status == 200, body
        if body["status"] != "awaiting_decision":
            return body
        legal = body["observation"]["legal_actions"]
        status, body = server.request(
            "POST", f"/v1/sessions/{session_id}/decision", {"action_id": legal[0]}
        )
        assert status == 200, body
        info = body
        if body["status"] != "awaiting_decision":
            return body
    raise AssertionError(f"match did not finish in {limit} decisions: {info}")


# -- health, auth, errors -------------------------------------------------------


def test_health_is_public(server: RunningServer) -> None:
    status, body = server.request("GET", "/health", token=None)
    assert status == 200
    assert body == {"status": "ok", "version": RUNTIME_VERSION}
    assert server.request("DELETE", "/health", token=None)[0] == 405


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (None, 401),
        ("wrong-token", 401),
        (AUTH, 200),
    ],
)
def test_bearer_auth(server: RunningServer, token: str | None, expected: int) -> None:
    status, body = server.request("GET", "/v1/metrics", token=token)
    assert status == expected
    if expected == 401:
        assert body["error"]["code"] == "authentication_failed"
        assert AUTH not in json.dumps(body)


def test_bearer_scheme_is_case_insensitive(server: RunningServer) -> None:
    status, _ = server.request(
        "GET", "/v1/metrics", token=None, headers={"Authorization": f"bearer {AUTH}"}
    )
    assert status == 200
    status, _ = server.request(
        "GET", "/v1/metrics", token=None, headers={"Authorization": f"Basic {AUTH}"}
    )
    assert status == 401


def test_token_never_echoed(server: RunningServer) -> None:
    bodies = [
        server.request("GET", "/v1/metrics")[1],
        _create(server),
        server.request("GET", "/v1/metrics")[1],
    ]
    for body in bodies:
        assert AUTH not in json.dumps(body)


def test_unknown_endpoints_and_methods(server: RunningServer) -> None:
    for method, path in (
        ("GET", "/v1"),
        ("GET", "/v1/nope"),
        ("GET", "/v1/inference"),
        ("GET", "/v1/sessions/s_unknown"),
        ("GET", "/v1/sessions/s_unknown/unknown"),
    ):
        status, body = server.request(method, path)
        assert status == 404, (method, path, body)
        assert body["error"]["code"] == "not_found"

    for method, path in (
        ("PUT", "/v1/sessions"),
        ("PATCH", "/v1/sessions"),
        ("DELETE", "/v1/sessions"),
        ("GET", "/v1/inference/score"),
        ("OPTIONS", "/v1/metrics"),
    ):
        status, body = server.request(method, path)
        assert status == 405, (method, path, body)
        assert body["error"]["code"] == "method_not_allowed"
    # HEAD responses carry no body by HTTP contract, only the status.
    assert server.request("HEAD", "/v1/metrics")[0] == 405


def test_malformed_json_is_rejected(server: RunningServer) -> None:
    status, body = server.request("POST", "/v1/sessions", raw=b"not-json")
    assert status == 400 and body["error"]["code"] == "invalid_request"
    status, body = server.request("POST", "/v1/sessions", raw=b"[]")
    assert status == 400 and body["error"]["code"] == "invalid_request"
    session = _create(server)
    status, body = server.request(
        "POST", f"/v1/sessions/{session['session_id']}/decision", {"action_id": 12}
    )
    assert status == 400 and body["error"]["code"] == "invalid_request"
    status, body = server.request("POST", f"/v1/sessions/{session['session_id']}/decision", {})
    assert status == 400


def test_payload_too_large_is_rejected(server: RunningServer) -> None:
    big = json.dumps({"seat": 1, "opponents": "classic", "pad": "x" * 30000}).encode()
    status, body = server.request("POST", "/v1/sessions", raw=big)
    assert status == 413
    assert body["error"]["code"] == "payload_too_large"


# -- session validation and no leakage -----------------------------------------


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"seat": 0, "opponents": "classic"}, 400),
        ({"seat": 5, "opponents": "classic"}, 400),
        ({"seat": True, "opponents": "classic"}, 400),
        ({"seat": 1}, 400),
        ({"seat": 1, "opponents": "unknown-agent"}, 400),
        ({"seat": 1, "opponents": {"2": "classic", "3": "classic"}}, 400),
        ({"seat": 1, "opponents": {"1": "classic", "2": "classic", "3": "classic"}}, 400),
        ({"seat": 1, "opponents": "classic", "seed": -1}, 400),
        ({"seat": 1, "opponents": "classic", "target_score": 0}, 400),
        ({"seat": 1, "opponents": "classic", "max_hands": 0}, 400),
    ],
)
def test_session_validation(server: RunningServer, payload: dict[str, Any], expected: int) -> None:
    status, body = server.request("POST", "/v1/sessions", payload)
    assert status == expected, body
    assert body["error"]["code"] == "invalid_request"


def test_opponent_seat_mapping_is_accepted(server: RunningServer) -> None:
    status, body = server.request(
        "POST",
        "/v1/sessions",
        {"seat": 2, "opponents": {"1": "random", "3": "greedy", "4": "classic"}},
    )
    assert status == 201, body
    assert body["seat"] == 2


def test_observations_never_leak_other_hands(server: RunningServer) -> None:
    first = _create(server, seat=1, seed=41)
    second = _create(server, seat=2, seed=41)
    obs_a = first["observation"]
    obs_b = second["observation"]
    assert obs_a["seat"] == 1 and obs_b["seat"] == 2
    hand_a = set(obs_a["hand"]["my_hand"])
    hand_b = set(obs_b["hand"]["my_hand"])
    assert len(hand_a) == len(hand_b) == 10
    assert hand_a.isdisjoint(hand_b)
    serialized_b = json.dumps(obs_b, sort_keys=True)
    # No card of seat 2's private hand appears in seat 1's payload.
    for card in hand_b:
        assert card not in json.dumps(obs_a, sort_keys=True)
    assert "hands" not in serialized_b
    assert obs_a["hand"]["history"] == []


def test_sessions_are_independent(server: RunningServer) -> None:
    first = _create(server, seat=3, seed=5)
    second = _create(server, seat=3, seed=5)
    assert first["observation"] == second["observation"]
    assert first["seed"] == second["seed"] == 5
    action = first["observation"]["legal_actions"][0]
    status, body = server.request(
        "POST", f"/v1/sessions/{first['session_id']}/decision", {"action_id": action}
    )
    assert status == 200 and body["decisions"] == 1
    status, untouched = server.request("GET", f"/v1/sessions/{second['session_id']}")
    assert status == 200
    assert untouched["decisions"] == 0
    assert untouched["moves_played"] == second["moves_played"]
    assert untouched["observation"] == second["observation"]


def test_full_match_end_to_end(server: RunningServer) -> None:
    session = _create(server, seat=3, seed=11, target_score=1)
    final = _complete_match(server, session["session_id"])
    assert final["status"] == "completed"
    assert final["winner"] in ("team_a", "team_b")
    assert final["hand_count"] >= 1
    assert final["moves_played"] == 40 * final["hand_count"]
    assert final["decisions"] <= final["moves_played"]
    assert (
        final["game_points"][final["winner"]]
        > final["game_points"]["team_a" if final["winner"] == "team_b" else "team_b"]
    )


# -- decisions, reset, destroy --------------------------------------------------


def test_decision_flow_and_illegal_action(server: RunningServer) -> None:
    session = _create(server, seed=3)
    sid = session["session_id"]
    legal = session["observation"]["legal_actions"]
    assert len(legal) >= 2
    status, body = server.request("POST", f"/v1/sessions/{sid}/decision", {"action_id": "9Z:-"})
    assert status == 422 and body["error"]["code"] == "illegal_action"
    status, body = server.request("GET", f"/v1/sessions/{sid}")
    assert body["decisions"] == 0
    status, body = server.request("POST", f"/v1/sessions/{sid}/decision", {"action_id": legal[0]})
    assert status == 200
    assert body["decisions"] == 1
    assert body["moves_played"] >= 1
    assert body["observation"]["hand"]["move_number"] >= 1


def test_decide_after_match_is_a_conflict(server: RunningServer) -> None:
    session = _create(server, seed=11)
    final = _complete_match(server, session["session_id"])
    assert final["status"] == "completed"
    status, body = server.request(
        "POST", f"/v1/sessions/{session['session_id']}/decision", {"action_id": "AC:-"}
    )
    assert status == 409 and body["error"]["code"] == "conflict"


def test_reset_is_deterministic_and_counts_once(server: RunningServer) -> None:
    session = _create(server, seat=4, seed=9, target_score=3)
    sid = session["session_id"]
    legal = session["observation"]["legal_actions"][0]
    server.request("POST", f"/v1/sessions/{sid}/decision", {"action_id": legal})
    status, reset = server.request("POST", f"/v1/sessions/{sid}/reset")
    assert status == 200
    fresh = _create(server, seat=4, seed=9, target_score=3)
    assert reset["status"] == "awaiting_decision"
    assert reset["decisions"] == 0
    assert reset["moves_played"] == fresh["moves_played"]
    assert reset["hand_number"] == 1
    assert reset["observation"] == fresh["observation"]
    status, metrics = server.request("GET", "/v1/metrics")
    assert metrics["sessions"]["reset"] == 1
    assert metrics["sessions"]["created"] == 2


def test_destroy_makes_session_unreachable(server: RunningServer) -> None:
    session = _create(server)
    sid = session["session_id"]
    status, body = server.request("DELETE", f"/v1/sessions/{sid}")
    assert status == 200 and body["destroyed"] is True
    assert server.request("GET", f"/v1/sessions/{sid}")[0] == 404
    assert server.request("POST", f"/v1/sessions/{sid}/reset")[0] == 404
    assert server.request("POST", f"/v1/sessions/{sid}/decision", {"action_id": "AC:-"})[0] == 404


def test_session_listing(server: RunningServer) -> None:
    first = _create(server, seat=1, seed=1)
    second = _create(server, seat=2, seed=1)
    status, body = server.request("GET", "/v1/sessions")
    assert status == 200
    ids = {entry["session_id"] for entry in body["sessions"]}
    assert ids == {first["session_id"], second["session_id"]}
    assert body["count"] == 2


# -- quotas and TTL -------------------------------------------------------------


def test_session_quota() -> None:
    running = _start(max_sessions=1)
    try:
        _create(running)
        status, body = running.request("POST", "/v1/sessions", {"seat": 2, "opponents": "classic"})
        assert status == 429 and body["error"]["code"] == "quota_exceeded"
    finally:
        running.close()


def test_decision_quota_counts_only_client_decisions() -> None:
    running = _start(max_decisions=1)
    try:
        session = _create(running, seed=21)
        sid = session["session_id"]
        status, body = running.request(
            "POST",
            f"/v1/sessions/{sid}/decision",
            {"action_id": session["observation"]["legal_actions"][0]},
        )
        assert status == 200, body
        assert body["decisions"] == 1
        status, body = running.request("GET", f"/v1/sessions/{sid}")
        assert body["status"] == "awaiting_decision"
        status, body = running.request(
            "POST",
            f"/v1/sessions/{sid}/decision",
            {"action_id": body["observation"]["legal_actions"][0]},
        )
        assert status == 429 and body["error"]["code"] == "quota_exceeded"
    finally:
        running.close()


def test_session_ttl_expires_lazily() -> None:
    running = _start(session_ttl_s=0.0)
    try:
        session = _create(running)
        status, _body = running.request("GET", f"/v1/sessions/{session['session_id']}")
        assert status == 404
        metrics = running.request("GET", "/v1/metrics")[1]
        assert metrics["sessions"]["expired"] == 1
    finally:
        running.close()


def test_concurrent_creates_respect_quota() -> None:
    running = _start(max_sessions=4)
    results: list[int] = []
    lock = threading.Lock()

    def create(seat: int) -> None:
        status, _ = running.request(
            "POST", "/v1/sessions", {"seat": seat, "opponents": "random", "seed": 1}
        )
        with lock:
            results.append(status)

    try:
        threads = [threading.Thread(target=create, args=(seat,)) for seat in (1, 2, 3, 4, 1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(results) == [201, 201, 201, 201, 429, 429]
        metrics = running.request("GET", "/v1/metrics")[1]
        assert metrics["active_sessions"] == 4
    finally:
        running.close()


# -- metrics ---------------------------------------------------------------------


def test_metrics_shape_and_no_secrets(server: RunningServer) -> None:
    session = _create(server)
    sid = session["session_id"]
    server.request("POST", f"/v1/sessions/{sid}/decision", {"action_id": "9Z:-"})
    server.request("GET", "/v1/sessions/s_missing")
    status, metrics = server.request("GET", "/v1/metrics")
    assert status == 200
    assert set(metrics) >= {
        "requests",
        "errors_by_code",
        "active_sessions",
        "quota",
        "sessions",
        "decisions",
        "observations_scored",
        "batch_latency_ms",
    }
    assert metrics["errors_by_code"]["illegal_action"] == 1
    assert metrics["errors_by_code"]["not_found"] == 1
    assert metrics["decisions"]["count"] == 0
    assert metrics["quota"]["max_sessions"] == 4
    assert AUTH not in json.dumps(metrics)


# -- inference ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def package_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("server-model") / "demo.asso"
    path.write_bytes(demo_package(2))
    return path


def _inference_server(package: Path | None) -> RunningServer:
    return _start(model=None if package is None else str(package), diagnostic=not LINUX)


def test_inference_endpoint_scores_one_batch(package_path: Path) -> None:
    running = _inference_server(package_path)
    try:
        observation = smoke_observations(seed=2, hands=1)[0].to_dict()
        status, body = running.request(
            "POST", "/v1/inference/score", {"observations": [observation]}
        )
        assert status == 200, body
        assert body["count"] == 1
        decision = body["decisions"][0]
        assert decision["action_id"] in decision["legal_actions"]
        assert len(decision["scores"]) == len(decision["legal_actions"])
        metrics = running.request("GET", "/v1/metrics")[1]
        assert metrics["observations_scored"] == 1
        assert metrics["batch_latency_ms"]["count"] == 1
    finally:
        running.close()


def test_inference_rejects_invalid_observations(package_path: Path) -> None:
    running = _inference_server(package_path)
    try:
        status, body = running.request("POST", "/v1/inference/score", {"observations": []})
        assert status == 400 and body["error"]["code"] == "invalid_request"
        status, body = running.request("POST", "/v1/inference/score", {"observations": "nope"})
        assert status == 400
        status, body = running.request(
            "POST", "/v1/inference/score", {"observations": [{"seat": 1}]}
        )
        assert status == 400 and body["error"]["code"] == "invalid_request"
        many = [smoke_observations(seed=0, hands=1)[0].to_dict()] * 3
        status, body = running.request("POST", "/v1/inference/score", {"observations": many})
        assert status == 429 and body["error"]["code"] == "quota_exceeded"
    finally:
        running.close()


def test_inference_requires_a_model(server: RunningServer) -> None:
    observation = smoke_observations(seed=0, hands=1)[0].to_dict()
    status, body = server.request("POST", "/v1/inference/score", {"observations": [observation]})
    assert status == 503
    assert body["error"]["code"] == "inference_unavailable"


def test_app_rejects_out_of_range_quota() -> None:
    with pytest.raises(ValueError):
        _start(max_sessions=0)
    with pytest.raises(ValueError):
        _start(max_observations=0)


def test_app_type_contract() -> None:
    from asso.runtime.server_auth import ApiKeyAuth
    from asso.runtime.server_metrics import MetricsRegistry
    from asso.runtime.server_quota import Quotas
    from asso.runtime.server_store import SessionStore

    quotas = Quotas(max_sessions=1)
    store = SessionStore(quotas, metrics=MetricsRegistry())
    app = App(auth=ApiKeyAuth(AUTH), store=store, quotas=quotas)
    status, body = app.handle("GET", "/health", b"", {})
    assert status == 200 and body["status"] == "ok"
