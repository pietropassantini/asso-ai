"""REST app: routing, auth, quotas, responses (fail-closed).

Contract: this layer never executes models or games itself; it delegates
to the session store and the inference service. Every endpoint returns a
per-request JSON response with a stable ``error`` object on failure.
"""

from __future__ import annotations

import json
import logging
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from asso.engine import DEFAULT_TARGET_SCORE
from asso.runtime.limits import RUNTIME_VERSION
from asso.runtime.server_auth import ApiKeyAuth
from asso.runtime.server_errors import (
    AuthError,
    InvalidRequestError,
    NotFoundError,
    PayloadTooLargeError,
    QuotaExceededError,
    ServerError,
)
from asso.runtime.server_metrics import MetricsRegistry
from asso.runtime.server_quota import Quotas
from asso.runtime.server_store import SessionStore

log = logging.getLogger(__name__)

_MAX_DRAIN_BYTES = 8 * 1024 * 1024
"""Upper bound on discarded request bytes when answering an oversize body."""


class App:
    """Dispatches request dicts to store/service and renders JSON responses."""

    def __init__(
        self,
        *,
        auth: ApiKeyAuth,
        store: SessionStore,
        quotas: Quotas,
        inference: Any = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.auth = auth
        self.store = store
        self.quotas = quotas
        self.inference = inference
        self.metrics = metrics if metrics is not None else store.metrics

    # -- entry point ──────────────────────────────────────────────────────────

    def handle(
        self, method: str, path: str, body: bytes, headers: dict[str, str]
    ) -> tuple[int, dict[str, Any]]:
        self._record_request()
        try:
            status, payload = self._route(method.upper(), path, body, headers)
            return status, payload
        except ServerError as exc:
            self._record_error(exc.code)
            return exc.status, exc.to_dict()
        except Exception as exc:
            log.error("unexpected error in %s %s: %s: %s", method, path, type(exc).__name__, exc)
            self._record_error("internal")
            return 500, {"error": {"code": "internal", "message": "internal server error"}}

    # -- metrics ──────────────────────────────────────────────────────────────

    def _record_request(self) -> None:
        if self.metrics is not None:
            self.metrics.record_request()

    def _record_error(self, code: str) -> None:
        if self.metrics is not None:
            self.metrics.record_error(code)

    # -- routing ───────────────────────────────────────────────────────────────

    def _route(
        self, method: str, path: str, body: bytes, headers: dict[str, str]
    ) -> tuple[int, dict[str, Any]]:
        path = path.split("?", 1)[0]
        parts = [part for part in path.split("/") if part]

        # public health probe (no auth, no quota, tiny response)
        if parts == ["health"]:
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, {"status": "ok", "version": RUNTIME_VERSION}

        self._check_auth(headers)
        self._check_body_size(headers, body)

        if parts == ["v1", "metrics"]:
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, self._metrics()

        if parts == ["v1", "sessions"]:
            if method == "POST":
                return self._create_session(body)
            if method == "GET":
                return 200, self._list_sessions()
            return self._method_not_allowed("GET, POST")

        if len(parts) >= 3 and parts[0] == "v1" and parts[1] == "sessions":
            session_id = parts[2]
            if len(parts) == 3:
                if method == "GET":
                    return 200, self._get_session(session_id)
                if method == "DELETE":
                    return 200, self._destroy_session(session_id)
                return self._method_not_allowed("GET, DELETE")
            if parts[3] == "decision" and len(parts) == 4:
                if method != "POST":
                    return self._method_not_allowed("POST")
                return self._decide(session_id, body)
            if parts[3] == "reset" and len(parts) == 4:
                if method != "POST":
                    return self._method_not_allowed("POST")
                return self._reset_session(session_id)
            raise NotFoundError(f"unknown endpoint {path!r}")

        if parts == ["v1", "inference", "score"]:
            if method != "POST":
                return self._method_not_allowed("POST")
            return self._score_batch(body)

        if parts and parts[0] == "v1" and len(parts) > 1 and parts[1] == "inference":
            raise NotFoundError(f"unknown endpoint {path!r}")

        raise NotFoundError(f"unknown endpoint {path!r}")

    # -- auth and validation ─────────────────────────────────────────────────────

    def _check_auth(self, headers: dict[str, str]) -> None:
        authorization = headers.get("authorization")
        if not authorization:
            raise AuthError("missing Authorization bearer token")
        if not self.auth.verify(authorization):
            raise AuthError("invalid bearer token")

    def _check_body_size(self, headers: dict[str, str], body: bytes) -> None:
        raw = headers.get("content-length")
        try:
            declared = int(raw) if raw is not None else None
        except ValueError:
            declared = None
        cap = self.quotas.max_request_body_bytes
        if declared is not None and declared > cap:
            raise PayloadTooLargeError(f"request body too large (limit {cap} bytes)")
        if len(body) > cap:
            raise PayloadTooLargeError(f"request body too large (limit {cap} bytes)")

    def _parse_json(self, body: bytes) -> dict[str, Any]:
        try:
            payload = json.loads(body) if body else {}
        except Exception as exc:
            raise InvalidRequestError(f"request body must be a JSON object: {exc}") from exc
        if not isinstance(payload, dict):
            raise InvalidRequestError("request body must be a JSON object")
        return payload

    # -- handlers ────────────────────────────────────────────────────────────────

    def _metrics(self) -> dict[str, Any]:
        metrics = self.metrics
        store = self.store
        if metrics is None:
            return {
                "active_sessions": store.active_sessions(),
                "quota": self.quotas.to_dict(),
            }
        return metrics.to_dict(active_sessions=store.active_sessions(), quota=self.quotas.to_dict())

    def _create_session(self, body: bytes) -> tuple[int, dict[str, Any]]:
        payload = self._parse_json(body)
        seat = self._parse_int(payload.get("seat"), "seat")
        target_score = self._optional_int(payload.get("target_score"), "target_score")
        max_hands = self._optional_int(payload.get("max_hands"), "max_hands")
        session = self.store.create(
            seat=seat,
            seed=self._parse_int(payload.get("seed", 0), "seed"),
            opponents=self._parse_opponents(payload.get("opponents"), seat),
            target_score=target_score if target_score is not None else DEFAULT_TARGET_SCORE,
            max_hands=max_hands if max_hands is not None else 500,
        )
        return 201, {
            "session_id": session.session_id,
            **session.info(),
            "observation": session.observation(),
        }

    def _list_sessions(self) -> dict[str, Any]:
        sessions = self.store.list_sessions()
        return {"sessions": sessions, "count": len(sessions)}

    def _get_session(self, session_id: str) -> dict[str, Any]:
        session = self.store.get(session_id)
        return {
            "session_id": session.session_id,
            **session.info(),
            "observation": session.observation(),
        }

    def _destroy_session(self, session_id: str) -> dict[str, Any]:
        self.store.destroy(session_id)
        return {"session_id": session_id, "destroyed": True}

    def _reset_session(self, session_id: str) -> tuple[int, dict[str, Any]]:
        started = time.perf_counter()
        info = self.store.reset(session_id)
        elapsed_s = time.perf_counter() - started
        if self.metrics is not None:
            self.metrics.record_session_reset(elapsed_s)
        return 200, {"session_id": session_id, **info}

    def _decide(self, session_id: str, body: bytes) -> tuple[int, dict[str, Any]]:
        payload = self._parse_json(body)
        action_id = payload.get("action_id")
        if not isinstance(action_id, str) or not action_id.strip():
            raise InvalidRequestError("action_id is required")
        started = time.perf_counter()
        info = self.store.decide(session_id, action_id)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if self.metrics is not None:
            self.metrics.record_decision(elapsed_ms)
        return 200, {"session_id": session_id, **info}

    def _score_batch(self, body: bytes) -> tuple[int, dict[str, Any]]:
        payload = self._parse_json(body)
        raw_observations = payload.get("observations")
        if not isinstance(raw_observations, list) or not raw_observations:
            raise InvalidRequestError("observations must be a non-empty list")
        if len(raw_observations) > self.quotas.max_observations:
            raise QuotaExceededError(
                f"too many observations (limit {self.quotas.max_observations})"
            )
        if self.inference is None:
            return 503, {
                "error": {
                    "code": "inference_unavailable",
                    "message": "no model configured (start with --model PATH.asso)",
                }
            }
        from asso.runtime.errors import InvalidObservationError
        from asso.runtime.server_inference import InferenceFailedError

        started = time.perf_counter()
        try:
            results = self.inference.score_batch(raw_observations)
        except InvalidObservationError as exc:
            raise InvalidRequestError(f"invalid observation: {exc}") from exc
        except InferenceFailedError as exc:
            raise ServerError("inference_failed", 502, str(exc)) from exc
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if self.metrics is not None:
            self.metrics.record_observations(len(raw_observations))
            self.metrics.record_batch_latency(elapsed_ms)
        return 200, {"decisions": results, "count": len(results)}

    # -- field parsing ────────────────────────────────────────────────────────

    @staticmethod
    def _method_not_allowed(allow: str) -> tuple[int, dict[str, Any]]:
        return 405, {
            "error": {
                "code": "method_not_allowed",
                "message": f"allowed methods: {allow}",
            }
        }

    def _parse_int(self, value: Any, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidRequestError(f"{field} must be an integer")
        return value

    def _optional_int(self, value: Any, field: str) -> int | None:
        if value is None:
            return None
        return self._parse_int(value, field)

    def _parse_opponents(self, value: Any, seat: int) -> dict[int, str]:
        non_human = {1, 2, 3, 4} - {seat}
        if isinstance(value, str):
            if not value.strip():
                raise InvalidRequestError("opponents must be non-empty")
            return {pos: value.strip() for pos in non_human}
        if isinstance(value, dict):
            parsed: dict[int, str] = {}
            try:
                for key, name in value.items():
                    if not isinstance(name, str) or not name.strip():
                        raise InvalidRequestError(f"unknown agent {name!r}")
                    pos = int(str(key))
                    parsed[pos] = name.strip()
            except ValueError as exc:
                raise InvalidRequestError(f"invalid opponents mapping: {exc}") from exc
            seats = set(parsed)
            if seats != non_human:
                raise InvalidRequestError(
                    f"opponents must map exactly the non-human seats {sorted(non_human)}"
                )
            if seat in parsed:
                raise InvalidRequestError("the human seat must not be present in opponents")
            return parsed
        raise InvalidRequestError("opponents must be a string or an object of seat -> name")


# -- stdlib HTTP plumbing ─────────────────────────────────────────────────────


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ASSO/0.1.0"
    sys_version = ""

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args: Any) -> None:  # pragma: no cover - silenced
        pass

    # -- helpers ──────────────────────────────────────────────────────────────

    def _path(self) -> str:
        url = urlsplit(self.path)
        return url.path

    def _headers(self) -> dict[str, str]:
        return {k.lower(): v for k, v in self.headers.items()}

    def _read_body(self) -> bytes:
        """Read at most ``Content-Length`` bytes; never buffer above the body cap."""
        app: App = self.server._app  # type: ignore[attr-defined]
        raw = self.headers.get("Content-Length") or "0"
        try:
            length = int(raw)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        cap = app.quotas.max_request_body_bytes
        if length > cap:
            # Drain a bounded amount of the declared payload so the client can
            # read the 413 cleanly, then let the App reject the declared size.
            # Nothing is buffered beyond one 64 KiB chunk.
            remaining = min(length, _MAX_DRAIN_BYTES)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            return b""
        return self.rfile.read(length)

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            if self.command != "HEAD":
                self.wfile.write(body)
                self.wfile.flush()
        except Exception:
            log.debug("client disconnected during response write", exc_info=True)
        self.close_connection = True

    def _handle(self, method: str) -> None:
        app: App = self.server._app  # type: ignore[attr-defined]
        try:
            body = self._read_body()
        except Exception:
            body = b""
        status, payload = app.handle(method, self._path(), body, self._headers())
        self._send(status, payload)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_HEAD(self) -> None:
        self._handle("HEAD")

    def do_OPTIONS(self) -> None:
        self._handle("OPTIONS")


def build_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    model: str | None = None,
    diagnostic: bool = False,
    *,
    max_sessions: int = 8,
    max_decisions: int = 2000,
    max_body_bytes: int = 1_000_000,
    max_observations: int = 32,
    session_ttl_s: float = 3600.0,
) -> ThreadingHTTPServer:
    """Build the REST server (auth, quota, sessions, metrics, optional model)."""
    quotas = Quotas(
        max_sessions=max_sessions,
        max_decisions=max_decisions,
        max_request_body_bytes=max_body_bytes,
        max_observations=max_observations,
        session_ttl_s=session_ttl_s,
    )
    try:
        auth = ApiKeyAuth(token) if token else ApiKeyAuth.from_env()
    except ValueError as exc:
        raise ValueError(str(exc)) from exc

    metrics = MetricsRegistry()
    store = SessionStore(quotas, metrics=metrics)

    inference = None
    if model is not None:
        from asso.runtime.server_inference import InferenceService

        inference = InferenceService(model, diagnostic=diagnostic)

    app = App(auth=auth, store=store, quotas=quotas, inference=inference, metrics=metrics)

    httpd = ThreadingHTTPServer((host, port), _Handler)
    httpd._app = app  # type: ignore[attr-defined]
    return httpd


def serve_forever(httpd: ThreadingHTTPServer) -> None:
    try:
        httpd.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        httpd.server_close()
