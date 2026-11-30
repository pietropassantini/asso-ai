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
        "body_timeout_s": 5.0,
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
    assert body == {
        "status": "ok",
        "version": RUNTIME_VERSION,
        "isolation": {"mode": "none", "certified": False},
    }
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
    # A declared oversize is rejected before the body is read, so the probe
    # sends only the headers (the raw helpers are defined below).
    head = _raw_head("/v1/sessions", length=20001, authorization=f"Bearer {AUTH}")
    _elapsed, status, body = _raw_exchange(server, head, b"")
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


def test_error_responses_use_only_the_error_envelope(server: RunningServer) -> None:
    """`isolation` is success metadata; errors keep the uniform error envelope."""
    observation = smoke_observations(seed=0, hands=1)[0].to_dict()
    status, body = server.request("POST", "/v1/inference/score", {"observations": [observation]})
    assert status == 503 and set(body) == {"error"}
    session = _create(server)
    status, body = server.request(
        "POST",
        f"/v1/sessions/{session['session_id']}/decision",
        {"action_id": "9Z:-"},
    )
    assert status == 422 and set(body) == {"error"}
    status, health = server.request("GET", "/health", token=None)
    assert status == 200 and "isolation" in health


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


# -- P06 rework: review B1-B4 / N1-N2 ---------------------------------------------


def _inference_payloads() -> list[dict[str, Any]]:
    """Three valid observations: two distinct candidate counts, one repeated."""
    first = smoke_observations(seed=2, hands=1)[0]
    different = next(
        observation
        for observation in smoke_observations(seed=3, hands=1)
        if len(observation.legal_actions) != len(first.legal_actions)
    )
    same_count = next(
        observation
        for observation in smoke_observations(seed=4, hands=1)
        if len(observation.legal_actions) == len(first.legal_actions)
    )
    assert len({len(first.legal_actions), len(different.legal_actions)}) == 2
    return [
        {"observations": [observation.to_dict()]} for observation in (first, different, same_count)
    ]


def _score(running: RunningServer, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    return running.request("POST", "/v1/inference/score", payload)


def test_concurrent_inference_never_mixes_request_scores(package_path: Path) -> None:
    """Review B1: every concurrent response equals its serialized reference."""
    running = _inference_server(package_path)
    try:
        payloads = _inference_payloads()
        references = [_score(running, payload)[1]["decisions"][0] for payload in payloads]
        assert len({len(reference["scores"]) for reference in references}) == 2
        jobs = [index % len(payloads) for index in range(12)]
        barrier = threading.Barrier(len(jobs))
        results: list[tuple[int, dict[str, Any]] | None] = [None] * len(jobs)

        def call(slot: int) -> None:
            barrier.wait(timeout=20)
            results[slot] = _score(running, payloads[jobs[slot]])

        threads = [threading.Thread(target=call, args=(slot,)) for slot in range(len(jobs))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        for slot, result in enumerate(results):
            assert result is not None
            status, body = result
            assert status == 200, body
            assert body["decisions"][0] == references[jobs[slot]]
        follow_up = _score(running, payloads[0])
        assert follow_up[0] == 200
        assert follow_up[1]["decisions"][0] == references[0]
    finally:
        running.close()


def test_worker_exchanges_never_overlap(
    package_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deterministic serialization regression: one in-flight exchange at most."""
    import time as time_module

    import asso.runtime.worker as worker_module

    running = _inference_server(package_path)
    try:
        payloads = _inference_payloads()
        references = [_score(running, payload) for payload in payloads]
        original = worker_module.IsolatedScorer._request_locked
        state = {"active": 0, "max_active": 0}
        counter_lock = threading.Lock()

        def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
            with counter_lock:
                state["active"] += 1
                state["max_active"] = max(state["max_active"], state["active"])
            try:
                time_module.sleep(0.005)
                return original(self, *args, **kwargs)
            finally:
                with counter_lock:
                    state["active"] -= 1

        monkeypatch.setattr(worker_module.IsolatedScorer, "_request_locked", wrapped)
        barrier = threading.Barrier(6)
        results: list[tuple[int, dict[str, Any]] | None] = [None] * 6

        def call(slot: int) -> None:
            barrier.wait(timeout=20)
            results[slot] = _score(running, payloads[slot % len(payloads)])

        threads = [threading.Thread(target=call, args=(slot,)) for slot in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert state["max_active"] == 1
        for slot, result in enumerate(results):
            assert result is not None
            status, body = result
            assert status == 200, body
            assert body["decisions"][0] == references[slot % len(payloads)][1]["decisions"][0]
    finally:
        running.close()


def _assert_coherent_snapshot(body: dict[str, Any]) -> None:
    observation = body["observation"]
    history = observation["hand"]["history"]
    assert body["moves_played"] == len(history)
    assert observation["hand"]["move_number"] == len(history) + 1
    assert sorted(body["legal_action_ids"]) == sorted(observation["legal_actions"])
    assert body["decisions"] <= body["moves_played"]


def test_session_get_is_atomic_under_concurrent_decision(
    server: RunningServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review B2: a GET never mixes counters and observation from two states."""
    from asso.runtime.server_sessions import GameSession

    session = _create(server, seat=2, seed=3)
    sid = session["session_id"]
    before = session["observation"]["hand"]["move_number"]
    entered = threading.Event()
    release = threading.Event()
    original = GameSession.info
    paused: list[bool] = []

    def paused_info(self: GameSession) -> dict[str, Any]:
        info = original(self)
        # The GET is served by a ThreadingHTTPServer thread, so pause the first
        # snapshot after the patch rather than matching a thread name.
        if not paused:
            paused.append(True)
            entered.set()
            assert release.wait(timeout=10)
        return info

    monkeypatch.setattr(GameSession, "info", paused_info)
    holder: dict[str, tuple[int, dict[str, Any]]] = {}

    def read() -> None:
        holder["get"] = server.request("GET", f"/v1/sessions/{sid}")

    def decide() -> None:
        holder["decision"] = server.request(
            "POST",
            f"/v1/sessions/{sid}/decision",
            {"action_id": session["observation"]["legal_actions"][0]},
        )

    reader = threading.Thread(target=read, name="snapshot-reader")
    reader.start()
    assert entered.wait(timeout=10)
    decider = threading.Thread(target=decide, name="snapshot-writer")
    decider.start()
    decider.join(timeout=0.3)
    assert decider.is_alive(), "a decision must block while a snapshot is being built"
    release.set()
    reader.join(timeout=10)
    decider.join(timeout=10)
    status, snapshot = holder["get"]
    assert status == 200
    _assert_coherent_snapshot(snapshot)
    assert snapshot["decisions"] == 0
    assert snapshot["observation"]["hand"]["move_number"] == before
    status, decision = holder["decision"]
    assert status == 200
    assert decision["decisions"] == 1
    _assert_coherent_snapshot(decision)


def test_snapshots_stay_coherent_under_concurrency(server: RunningServer) -> None:
    session = _create(server, seat=1, seed=6, target_score=21)
    sid = session["session_id"]
    failures: list[str] = []
    barrier = threading.Barrier(4)
    decisions_done = [0]

    def reader() -> None:
        barrier.wait(timeout=20)
        for _ in range(10):
            status, body = server.request("GET", f"/v1/sessions/{sid}")
            assert status == 200
            try:
                _assert_coherent_snapshot(body)
            except AssertionError as exc:
                failures.append(str(exc))

    def decider() -> None:
        barrier.wait(timeout=20)
        for _ in range(5):
            status, body = server.request("GET", f"/v1/sessions/{sid}")
            assert status == 200
            if body["status"] != "awaiting_decision":
                return
            action = body["observation"]["legal_actions"][0]
            status, body = server.request(
                "POST", f"/v1/sessions/{sid}/decision", {"action_id": action}
            )
            assert status == 200, body
            decisions_done[0] += 1

    threads = [threading.Thread(target=reader) for _ in range(3)]
    threads.append(threading.Thread(target=decider))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert failures == []
    status, final = server.request("GET", f"/v1/sessions/{sid}")
    assert status == 200
    _assert_coherent_snapshot(final)
    assert final["decisions"] == decisions_done[0]


def _raw_exchange(
    server: RunningServer, request_head: bytes, body: bytes, *, timeout: float = 3.0
) -> tuple[float, int, dict[str, Any]]:
    """Send raw bytes and read the first complete JSON response (Connection: close)."""
    import socket
    import time as time_module

    started = time_module.perf_counter()
    sock = socket.create_connection((server.host, server.port), timeout=timeout)
    try:
        sock.settimeout(timeout)
        sock.sendall(request_head + body)
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            head, separator, payload = data.partition(b"\r\n\r\n")
            if separator:
                try:
                    return (
                        time_module.perf_counter() - started,
                        int(head.split(b" ")[1]),
                        json.loads(payload),
                    )
                except (ValueError, IndexError):
                    continue
        raise AssertionError(f"no complete response: {data[:200]!r}")
    finally:
        sock.close()


def _raw_head(path: str, *, length: int | str, authorization: str | None = None) -> bytes:
    head = f"POST {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {length}\r\n"
    if authorization is not None:
        head += f"Authorization: {authorization}\r\n"
    return (head + "\r\n").encode()


def test_preflight_rejects_before_body_without_waiting() -> None:
    """Review B3: 401/413/400 arrive promptly even if the body never does."""
    running = _start(max_body_bytes=64, body_timeout_s=2.0)
    try:
        elapsed, status, body = _raw_exchange(running, _raw_head("/v1/sessions", length=32), b"")
        assert status == 401 and body["error"]["code"] == "authentication_failed"
        assert elapsed < 2.0

        elapsed, status, body = _raw_exchange(
            running, _raw_head("/v1/sessions", length=65, authorization=f"Bearer {AUTH}"), b""
        )
        assert status == 413 and body["error"]["code"] == "payload_too_large"
        assert elapsed < 2.0

        elapsed, status, body = _raw_exchange(
            running, _raw_head("/v1/sessions", length="abc", authorization=f"Bearer {AUTH}"), b""
        )
        assert status == 400 and body["error"]["code"] == "invalid_request"
        assert elapsed < 2.0

        status, _ = running.request("GET", "/v1/metrics")
        assert status == 200
    finally:
        running.close()


def test_incomplete_body_hits_a_finite_deadline() -> None:
    """Review B3: an accepted body read never blocks a thread indefinitely."""
    running = _start(body_timeout_s=0.3)
    try:
        elapsed, status, body = _raw_exchange(
            running,
            _raw_head("/v1/sessions", length=32, authorization=f"Bearer {AUTH}"),
            b"{}",
            timeout=5.0,
        )
        assert status == 408
        assert body["error"]["code"] == "request_timeout"
        assert 0.2 <= elapsed < 4.0
    finally:
        running.close()


def _diagnostic_server(package: Path) -> RunningServer:
    return _start(model=str(package), diagnostic=True)


def test_diagnostic_isolation_is_visible_to_clients(package_path: Path) -> None:
    """Review B4: clients can never mistake diagnostic results for certified ones."""
    running = _diagnostic_server(package_path)
    try:
        observation = smoke_observations(seed=0, hands=1)[0].to_dict()
        status, body = running.request(
            "POST", "/v1/inference/score", {"observations": [observation]}
        )
        assert status == 200
        assert body["isolation"] == {"mode": "diagnostic", "certified": False}
        public = running.request("GET", "/health", token=None)[1]
        assert public["isolation"] == {"mode": "diagnostic", "certified": False}
        metrics = running.request("GET", "/v1/metrics")[1]
        assert metrics["isolation"] == {"mode": "diagnostic", "certified": False}
    finally:
        running.close()


@pytest.mark.skipif(not LINUX, reason="strict certified isolation is Linux-only")
def test_strict_isolation_is_visible_to_clients(package_path: Path) -> None:
    running = _start(model=str(package_path), diagnostic=False)
    try:
        observation = smoke_observations(seed=0, hands=1)[0].to_dict()
        status, body = running.request(
            "POST", "/v1/inference/score", {"observations": [observation]}
        )
        assert status == 200
        assert body["isolation"] == {"mode": "strict", "certified": True}
        assert running.request("GET", "/health", token=None)[1]["isolation"] == {
            "mode": "strict",
            "certified": True,
        }
    finally:
        running.close()


def test_returned_errors_are_counted(server: RunningServer) -> None:
    """Review N1: 405 and 503 are error responses and must be counted once."""
    assert server.request("PUT", "/v1/metrics")[0] == 405
    observation = smoke_observations(seed=0, hands=1)[0].to_dict()
    assert server.request("POST", "/v1/inference/score", {"observations": [observation]})[0] == 503
    metrics = server.request("GET", "/v1/metrics")[1]
    assert metrics["errors_by_code"]["method_not_allowed"] == 1
    assert metrics["errors_by_code"]["inference_unavailable"] == 1


def test_concurrent_errors_are_counted_exactly_once(server: RunningServer) -> None:
    barrier = threading.Barrier(10)

    def attempt() -> None:
        barrier.wait(timeout=20)
        assert server.request("GET", "/v1/metrics", token=None)[0] == 401

    threads = [threading.Thread(target=attempt) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    metrics = server.request("GET", "/v1/metrics")[1]
    assert metrics["errors_by_code"]["authentication_failed"] == 10
    assert metrics["requests"] >= 10


def test_metrics_registry_is_thread_safe() -> None:
    from asso.runtime.server_metrics import MetricsRegistry

    registry = MetricsRegistry()

    def churn() -> None:
        for _ in range(100):
            registry.record_request()
            registry.record_error("x")
            registry.record_decision(1.0)

    threads = [threading.Thread(target=churn) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    snapshot = registry.to_dict(active_sessions=0, quota={})
    assert snapshot["requests"] == 800
    assert snapshot["errors_by_code"] == {"x": 800}
    assert snapshot["decisions"]["count"] == 800


def test_latency_window_uses_nearest_rank() -> None:
    """Review N2: p50 of [1, 2] is 1, not the next order statistic."""
    from asso.runtime.server_metrics import LatencyWindow

    window = LatencyWindow()
    window.add(1.0)
    window.add(2.0)
    stats = window.stats()
    assert stats["p50"] == 1.0
    assert stats["p95"] == 2.0
    assert stats["max"] == 2.0


# -- P06 re-check: total body deadline (review B3) -----------------------------


def _trickle_exchange(
    server: RunningServer,
    request_head: bytes,
    body: bytes,
    *,
    delay: float = 0.04,
    timeout: float = 4.0,
) -> tuple[float, int, dict[str, Any]]:
    """Send `body` one byte at a time while a reader captures the early reply.

    Sending and reading concurrently is required on platforms that reset a
    socket closed with unread request bytes; the server flushes the reply when
    its total deadline expires.
    """
    import socket
    import time as time_module

    sock = socket.create_connection((server.host, server.port), timeout=timeout)
    started = time_module.perf_counter()
    state: dict[str, Any] = {"data": b"", "error": None}
    stop = threading.Event()
    marker = b"\r\n\r\n"

    def reader() -> None:
        try:
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                state["data"] += chunk
                head, separator, payload = state["data"].partition(marker)
                if not separator:
                    continue
                try:
                    state["status"] = int(head.split(b" ")[1])
                    json.loads(payload)
                    return
                except (ValueError, IndexError):
                    continue
        except OSError as exc:  # reset after the reply was already read
            state["error"] = exc
        finally:
            stop.set()

    receive = threading.Thread(target=reader, daemon=True)
    receive.start()
    try:
        sock.sendall(request_head)
        for byte in body:
            if stop.is_set():
                break
            try:
                sock.sendall(bytes([byte]))
            except OSError:
                break
            time_module.sleep(delay)
        receive.join(timeout=timeout)
        data = state["data"]
        head, separator, payload = data.partition(marker)
        assert separator, data[:200] or state["error"]
        return (
            time_module.perf_counter() - started,
            int(head.split(b" ")[1]),
            json.loads(payload),
        )
    finally:
        sock.close()


def test_total_body_deadline_stops_a_trickling_body() -> None:
    """Review B3: continuous progress must not extend the advertised deadline."""
    running = _start(max_body_bytes=4096, body_timeout_s=0.15)
    try:
        session_body = json.dumps({"seat": 1, "opponents": "classic"}).encode()
        head = (
            b"POST /v1/sessions HTTP/1.1\r\nHost: localhost\r\n"
            b"Authorization: Bearer " + AUTH.encode() + b"\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(session_body)).encode() + b"\r\n\r\n"
        )
        elapsed, status, body = _trickle_exchange(running, head, session_body)
        assert status == 408, body
        assert body["error"]["code"] == "request_timeout"
        assert elapsed < 1.5, elapsed
        # No side effect: the expired request never created a session.
        assert running.request("GET", "/v1/sessions")[1]["count"] == 0
        metrics = running.request("GET", "/v1/metrics")[1]
        assert metrics["errors_by_code"]["request_timeout"] == 1
    finally:
        running.close()


def test_health_body_is_also_deadline_bounded() -> None:
    """Review B3: the public health path cannot retain threads with a slow body."""
    running = _start(body_timeout_s=0.15)
    try:
        head = b"GET /health HTTP/1.1\r\nHost: localhost\r\nContent-Length: 12\r\n\r\n"
        elapsed, status, body = _trickle_exchange(running, head, b"slowslowslow")
        assert status == 408, body
        assert body["error"]["code"] == "request_timeout"
        assert elapsed < 1.5, elapsed
        status, health = running.request("GET", "/health", token=None)
        assert status == 200 and health["status"] == "ok"
    finally:
        running.close()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, -1.0])
def test_body_timeout_configuration_must_be_meaningful(value: float) -> None:
    from asso.runtime.server_quota import Quotas

    with pytest.raises(ValueError):
        Quotas(body_timeout_s=value)
    with pytest.raises(ValueError):
        _start(body_timeout_s=value)
