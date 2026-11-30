"""Isolated inference worker (ADR-0007, PRD §2 "Worker isolato").

:class:`IsolatedScorer` runs one backend — ONNX Runtime (``"onnx"``, the
official one) or the NumPy reference interpreter (``"numpy"``, validation
parity) — in a separate ``spawn`` process. Untrusted model execution never
happens in the caller (review B1).

IPC is **pickle-free**: every message is ``<u32 header length><UTF-8 JSON
header><raw payload>`` over ``send_bytes``/``recv_bytes`` with a bounded
``maxlength``; scores and features travel as little-endian float32 bytes.

Worker start-up, in order: scrubbed environment (OS-loader keys only),
parent-owned empty working directory, imports (NumPy, ONNX, ONNX Runtime with
telemetry disabled), then :func:`~asso.runtime.sandbox.apply_containment`
(seccomp no-egress/no-exec synchronized across the **whole thread group**
with ``SECCOMP_FILTER_FLAG_TSYNC``, memory cap, no file writes, one core on
every thread on Linux; Job object on Windows) **before the model bytes are
read**, then a Python-level socket denial as a second layer. Under the default
strict :class:`~asso.runtime.sandbox.IsolationPolicy` the worker fails closed
when the platform cannot enforce native no-network and memory limits (plus a
thread-group-synchronized filter); the parent re-checks the reported facts.

Deadlines are wall-clock and cover the whole request — send, compute and the
complete bounded receive (review B2): a watchdog timer kills the worker at
the deadline, and a reply that arrives after the deadline is discarded. Any
timeout, crash or protocol violation kills the worker; it is never restarted
silently. The parent removes the working directory on every exit path.

The single pipe is **serialized** by one re-entrant lock (P06 review B1):
``score``/``probe``/``close`` hold it for the complete send+receive exchange,
so concurrent callers (e.g. a threaded HTTP server) can never consume another
request's reply or interleave frames. Lifecycle operations take the same
lock, so ``close`` waits for an in-flight exchange instead of pulling the
pipe from under it.
"""

from __future__ import annotations

import contextlib
import json
import multiprocessing
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
from multiprocessing.connection import Connection
from typing import Any, Final, Literal

import numpy as np
import numpy.typing as npt

from .errors import InferenceError, WorkerError, WorkerTimeout
from .limits import MIB
from .sandbox import IsolationPolicy, IsolationUnavailable, apply_containment
from .scoring import Scores, check_scores

BackendKind = Literal["onnx", "numpy"]

_LEN: Final[struct.Struct] = struct.Struct("<I")
_MAX_HEADER: Final[int] = 64 * 1024
_MAX_LOAD: Final[int] = 21 * MIB + _MAX_HEADER
_MAX_CONTROL_REPLY: Final[int] = 1 * MIB
_ENV_KEEP: Final[frozenset[str]] = frozenset(
    {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
)
_REQUIRED_STRICT: Final[tuple[str, ...]] = (
    "native_network_denied",
    "memory_limit",
    "thread_group_synchronized",
)


def _encode(header: dict[str, Any], payload: bytes = b"") -> bytes:
    raw = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _LEN.pack(len(raw)) + raw + payload


def _decode(message: bytes) -> tuple[dict[str, Any], bytes]:
    if len(message) < _LEN.size:
        raise WorkerError("truncated worker message")
    (length,) = _LEN.unpack_from(message)
    if length > _MAX_HEADER or _LEN.size + length > len(message):
        raise WorkerError("malformed worker message header")
    try:
        header = json.loads(message[_LEN.size : _LEN.size + length].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerError(f"undecodable worker header: {exc}") from exc
    if not isinstance(header, dict):
        raise WorkerError("worker header is not an object")
    return header, message[_LEN.size + length :]


# ---------------------------------------------------------------------------
# Child side
# ---------------------------------------------------------------------------


def _deny_python_network() -> None:
    import socket

    def denied(*_args: object, **_kwargs: object) -> Any:
        raise PermissionError("network access is disabled in the ASSO worker")

    for name in ("socket", "create_connection", "getaddrinfo", "socketpair", "fromfd"):
        setattr(socket, name, denied)


def _probe(workdir: str, facts: dict[str, Any]) -> dict[str, Any]:
    import socket

    from .sandbox import native_socket_denied, thread_containment

    try:
        socket.socket()
        python_blocked = False
    except PermissionError:
        python_blocked = True
    try:
        with open("probe.txt", "w", encoding="utf-8") as handle:
            handle.write("x" * 16)
            handle.flush()
        file_write_blocked = False
    except OSError:
        file_write_blocked = True
    finally:
        with contextlib.suppress(OSError):
            os.remove("probe.txt")
    # Re-inspect the whole thread group *after* initialization: the seccomp
    # filter (TSYNC) and the single-core mask must still cover every thread.
    report: dict[str, Any] | None = (
        thread_containment() if sys.platform.startswith("linux") else None
    )
    return {
        "pid": os.getpid(),
        "cwd": os.getcwd(),
        "workdir": workdir,
        "cwd_entries": sorted(os.listdir(".")),
        "env_keys": sorted(os.environ),
        "python_network_blocked": python_blocked,
        "native_network_blocked": native_socket_denied(),
        "file_write_blocked": file_write_blocked,
        "thread_containment": report,
        "facts": facts,
    }


def _fail(conn: Connection, exc: BaseException, code: int) -> None:
    try:
        kind = "isolation" if isinstance(exc, IsolationUnavailable) else "load"
        conn.send_bytes(
            _encode({"ok": False, "kind": kind, "error": f"{type(exc).__name__}: {exc}"})
        )
    finally:
        os._exit(code)


def _worker_main(
    conn: Connection, workdir: str, backend_kind: str, policy_data: dict[str, Any]
) -> None:
    """Entry point of the spawned worker (module-level so ``spawn`` can import it)."""
    for key in list(os.environ):
        if key.upper() not in _ENV_KEEP:
            del os.environ[key]
    os.chdir(workdir)
    try:
        from .graph import load_model
        from .numpy_backend import NumpyBackend
        from .onnx_backend import TELEMETRY_DISABLED, OnnxBackend

        facts = apply_containment(IsolationPolicy.from_dict(policy_data))
        facts["telemetry_disabled"] = TELEMETRY_DISABLED
        facts["backend"] = backend_kind
        _deny_python_network()
        # Handshake: containment is in force before the parent sends model bytes.
        conn.send_bytes(_encode({"ok": True, "op": "ready", "facts": facts}))
        header, payload = _decode(conn.recv_bytes(_MAX_LOAD))
        if header.get("op") != "load":
            raise WorkerError("first message must be 'load'")
        dim = int(header["dim"])
        backend: Any
        if backend_kind == "numpy":
            backend = NumpyBackend(load_model(payload))
        else:
            backend = OnnxBackend(payload)
        del payload
        conn.send_bytes(_encode({"ok": True, "op": "load"}))
    except BaseException as exc:  # report anything, then exit
        _fail(conn, exc, 3)
        return

    max_request = _MAX_HEADER + _LEN.size + 4096 * dim * 4
    while True:
        try:
            header, payload = _decode(conn.recv_bytes(max_request))
        except (EOFError, OSError, WorkerError):
            os._exit(0)
        op = header.get("op")
        try:
            if op == "close":
                conn.send_bytes(_encode({"ok": True, "op": "close"}))
                os._exit(0)
            elif op == "probe":
                conn.send_bytes(_encode({"ok": True, "probe": _probe(workdir, facts)}))
            elif op == "score":
                rows = int(header["rows"])
                if len(payload) != rows * dim * 4:
                    raise WorkerError("feature payload size mismatch")
                features = np.frombuffer(payload, dtype="<f4").reshape(rows, dim)
                scores = backend.score(np.ascontiguousarray(features, dtype=np.float32))
                conn.send_bytes(_encode({"ok": True, "rows": rows}, scores.astype("<f4").tobytes()))
            else:
                raise WorkerError(f"unknown op {op!r}")
        except InferenceError as exc:
            conn.send_bytes(_encode({"ok": False, "kind": "inference", "error": str(exc)}))
        except MemoryError as exc:
            _fail(conn, exc, 4)
        except Exception as exc:
            conn.send_bytes(_encode({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))


# ---------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------


class IsolatedScorer:
    """:class:`~asso.runtime.scoring.Scorer` running a backend in a contained child process."""

    def __init__(
        self,
        model_bytes: bytes,
        dim: int,
        *,
        backend: BackendKind = "onnx",
        timeout_s: float = 0.1,
        startup_s: float = 60.0,
        policy: IsolationPolicy | None = None,
    ) -> None:
        if timeout_s <= 0 or startup_s <= 0:
            raise ValueError("timeouts must be positive")
        if backend not in ("onnx", "numpy"):
            raise ValueError(f"unknown backend {backend!r}")
        self.dim = dim
        self.timeout_s = timeout_s
        self.backend = backend
        self.name = f"{backend}-isolated"
        self.policy = policy if policy is not None else IsolationPolicy()
        self.facts: dict[str, Any] = {}
        self._lock = threading.RLock()
        self.workdir = tempfile.mkdtemp(prefix="asso-worker-")
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=True)
        self._conn: Any = parent
        self._process = context.Process(
            target=_worker_main,
            args=(child, self.workdir, backend, self.policy.to_dict()),
            name=f"asso-worker-{backend}",
            daemon=True,
        )
        try:
            self._process.start()
        except BaseException:
            shutil.rmtree(self.workdir, ignore_errors=True)
            raise
        child.close()
        try:
            started = time.monotonic()
            header, _ = self._request(None, startup_s, _MAX_CONTROL_REPLY)
            facts = header.get("facts")
            if not isinstance(facts, dict):
                raise WorkerError("worker did not report its containment facts")
            if self.policy.strict:
                missing = [key for key in _REQUIRED_STRICT if facts.get(key) is not True]
                if missing:
                    raise IsolationUnavailable(f"worker reports missing isolation {missing}")
            self.facts = facts
            remaining = max(0.001, startup_s - (time.monotonic() - started))
            self._request(
                _encode({"op": "load", "dim": dim}, model_bytes), remaining, _MAX_CONTROL_REPLY
            )
        except BaseException:
            self.close()
            raise

    @property
    def pid(self) -> int | None:
        return self._process.pid

    @property
    def alive(self) -> bool:
        return self._conn is not None and self._process.is_alive()

    @property
    def certified(self) -> bool:
        """True when strict isolation was requested and confirmed by the worker."""
        return self.policy.strict and all(self.facts.get(k) is True for k in _REQUIRED_STRICT)

    def _request(
        self, message: bytes | None, timeout_s: float, max_reply: int
    ) -> tuple[dict[str, Any], bytes]:
        """Serialize one complete exchange (send + receive) on the shared pipe."""
        with self._lock:
            return self._request_locked(message, timeout_s, max_reply)

    def _request_locked(
        self, message: bytes | None, timeout_s: float, max_reply: int
    ) -> tuple[dict[str, Any], bytes]:
        """Send `message` (unless None) and receive one reply, all within `timeout_s`."""
        conn = self._conn
        if conn is None or not self._process.is_alive():
            self._kill()
            raise WorkerError("worker is not running (no silent restart)")
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            if self._process.is_alive():
                self._process.kill()

        watchdog = threading.Timer(timeout_s, expire)
        watchdog.daemon = True
        watchdog.start()
        try:
            if message is not None:
                conn.send_bytes(message)
            reply = conn.recv_bytes(max_reply)
        except (EOFError, OSError) as exc:
            watchdog.cancel()
            self._kill()
            if expired.is_set():
                raise WorkerTimeout(
                    f"worker exceeded {timeout_s * 1000:.0f} ms and was killed"
                ) from exc
            raise WorkerError(f"worker died or sent an invalid frame: {exc}") from exc
        finally:
            watchdog.cancel()
        if expired.is_set():
            self._kill()
            raise WorkerTimeout(f"worker exceeded {timeout_s * 1000:.0f} ms and was killed")
        if len(reply) > max_reply:
            self._kill()
            raise WorkerError("worker reply exceeds the frame limit")
        try:
            header, payload = _decode(reply)
        except WorkerError:
            self._kill()
            raise
        if not header.get("ok"):
            error = str(header.get("error", "unknown error"))
            kind = header.get("kind")
            if kind == "inference":
                raise InferenceError(error)
            if not self._process.is_alive() or kind in ("load", "isolation"):
                self._kill()
            if kind == "isolation":
                raise IsolationUnavailable(error)
            raise WorkerError(f"worker error: {error}")
        return header, payload

    def score(self, rows: npt.NDArray[np.float32]) -> Scores:
        if rows.dtype != np.float32 or rows.ndim != 2 or rows.shape[1] != self.dim:
            raise WorkerError(f"rows must be float32 [N, {self.dim}]")
        count = int(rows.shape[0])
        payload = np.ascontiguousarray(rows, dtype="<f4").tobytes()
        message = _encode({"op": "score", "rows": count}, payload)
        max_reply = _MAX_HEADER + _LEN.size + count * 4
        header, data = self._request(message, self.timeout_s, max_reply)
        if header.get("rows") != count or len(data) != count * 4:
            self._kill()
            raise WorkerError("worker returned a malformed score payload")
        return check_scores(np.frombuffer(data, dtype="<f4").astype(np.float32), count)

    def probe(self) -> dict[str, Any]:
        """Isolation facts observed *inside* the worker (for tests and audit)."""
        header, _ = self._request(
            _encode({"op": "probe"}), max(self.timeout_s, 10.0), _MAX_CONTROL_REPLY
        )
        probe = header.get("probe")
        if not isinstance(probe, dict):
            raise WorkerError("malformed probe reply")
        return probe

    def _kill(self) -> None:
        with self._lock:
            self._kill_locked()

    def _kill_locked(self) -> None:
        if self._process.is_alive():
            self._process.kill()
        self._process.join(timeout=10)
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        shutil.rmtree(self.workdir, ignore_errors=True)

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._conn is not None and self._process.is_alive():
            try:
                self._conn.send_bytes(_encode({"op": "close"}))
                if self._conn.poll(2.0):
                    self._conn.recv_bytes(_MAX_CONTROL_REPLY)
            except (EOFError, OSError):
                pass
        self._kill()

    def __enter__(self) -> IsolatedScorer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
