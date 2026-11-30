"""Isolated inference worker (ADR-0007, PRD §2 "Worker isolato").

:class:`IsolatedScorer` runs ONNX Runtime in a separate ``spawn`` process and
talks to it over a pipe with a **pickle-free** framing: every message is
``<u32 header length><UTF-8 JSON header><raw payload>``; scores and features
travel as little-endian float32 bytes. The parent never unpickles anything
the worker sends (``Connection.send_bytes``/``recv_bytes`` only).

Hardening applied inside the worker before the model is loaded:

- empty private working directory (a fresh temporary directory) and a
  scrubbed environment (only ``PATH``/``SYSTEMROOT``-class keys needed by the
  OS loader survive);
- Python-level network denial: ``socket.socket``, ``create_connection``,
  ``getaddrinfo`` and ``socketpair`` raise (defense in depth: ONNX Runtime
  with the CPU provider has no network feature; the OS-level sandbox —
  namespaces/containers without network — belongs to P11/P13);
- 1 intra-op + 1 inter-op thread (1 core, PRD §5);
- POSIX only: ``RLIMIT_AS`` (memory), ``RLIMIT_CPU`` (CPU seconds) and
  ``RLIMIT_FSIZE = 0`` (no file writes) via :mod:`resource`. On Windows
  these limits are **not enforced** and :meth:`IsolatedScorer.probe` says so.

Time budget: each ``score`` call waits at most ``timeout_s``; on expiry the
worker is killed and :class:`WorkerTimeout` is raised — no score is invented.
A dead worker is never restarted silently: every later call raises.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import struct
import sys
import tempfile
import time
from multiprocessing.connection import Connection
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from .errors import InferenceError, WorkerError, WorkerTimeout
from .scoring import Scores, check_scores

_LEN: Final[struct.Struct] = struct.Struct("<I")
_MAX_HEADER: Final[int] = 64 * 1024
_ENV_KEEP: Final[frozenset[str]] = frozenset(
    {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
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


def _deny_network() -> None:
    import socket

    def denied(*_args: object, **_kwargs: object) -> Any:
        raise PermissionError("network access is disabled in the ASSO worker")

    for name in ("socket", "create_connection", "getaddrinfo", "socketpair", "fromfd"):
        setattr(socket, name, denied)


def _apply_limits(memory_bytes: int | None, cpu_seconds: int | None) -> dict[str, bool]:
    enforced = {"memory": False, "cpu": False, "no_file_writes": False}
    if sys.platform == "win32":
        return enforced
    import resource
    import signal

    # Exceeding RLIMIT_FSIZE must fail the write (EFBIG), not kill the worker.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    if memory_bytes is not None:
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        enforced["memory"] = True
    if cpu_seconds is not None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        enforced["cpu"] = True
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    enforced["no_file_writes"] = True
    return enforced


def _probe(workdir: str, enforced: dict[str, bool]) -> dict[str, Any]:
    import socket

    try:
        socket.socket()
        network_blocked = False
    except PermissionError:
        network_blocked = True
    try:
        with open("probe.txt", "w", encoding="utf-8") as handle:
            handle.write("x" * 16)
            handle.flush()
        file_write_blocked = False
    except OSError:
        file_write_blocked = True
    finally:
        if os.path.exists("probe.txt"):
            os.remove("probe.txt")
    peak_kib: int | None = None
    if sys.platform != "win32":
        import resource

        peak_kib = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return {
        "pid": os.getpid(),
        "cwd": os.getcwd(),
        "workdir": workdir,
        "cwd_entries": sorted(os.listdir(".")),
        "env_keys": sorted(os.environ),
        "network_blocked": network_blocked,
        "file_write_blocked": file_write_blocked,
        "enforced": enforced,
        "peak_rss_kib": peak_kib,
        "platform": sys.platform,
    }


def _worker_main(conn: Connection, memory_bytes: int | None, cpu_seconds: int | None) -> None:
    """Entry point of the spawned worker (module-level so ``spawn`` can import it)."""
    for key in list(os.environ):
        if key.upper() not in _ENV_KEEP:
            del os.environ[key]
    workdir = tempfile.mkdtemp(prefix="asso-worker-")
    os.chdir(workdir)
    _deny_network()
    try:
        from .onnx_backend import OnnxBackend

        message = conn.recv_bytes()
        header, payload = _decode(message)
        if header.get("op") != "load":
            raise WorkerError("first message must be 'load'")
        enforced = _apply_limits(memory_bytes, cpu_seconds)
        backend = OnnxBackend(payload)
        dim = int(header["dim"])
        conn.send_bytes(_encode({"ok": True, "op": "load"}))
    except BaseException as exc:  # report anything, then exit
        try:
            conn.send_bytes(_encode({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        finally:
            os._exit(3)

    while True:
        try:
            header, payload = _decode(conn.recv_bytes())
        except (EOFError, OSError):
            os._exit(0)
        op = header.get("op")
        try:
            if op == "close":
                conn.send_bytes(_encode({"ok": True, "op": "close"}))
                os.chdir(tempfile.gettempdir())
                os.rmdir(workdir)
                os._exit(0)
            elif op == "probe":
                conn.send_bytes(_encode({"ok": True, "probe": _probe(workdir, enforced)}))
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
        except Exception as exc:
            conn.send_bytes(_encode({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))


# ---------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------


class IsolatedScorer:
    """:class:`~asso.runtime.scoring.Scorer` running ONNX Runtime in a child process."""

    name = "onnxruntime-isolated"

    def __init__(
        self,
        model_bytes: bytes,
        dim: int,
        *,
        timeout_s: float = 0.1,
        startup_s: float = 60.0,
        memory_bytes: int | None = None,
        cpu_seconds: int | None = None,
    ) -> None:
        if timeout_s <= 0 or startup_s <= 0:
            raise ValueError("timeouts must be positive")
        self.dim = dim
        self.timeout_s = timeout_s
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=True)
        self._conn: Any = parent
        self._process = context.Process(
            target=_worker_main,
            args=(child, memory_bytes, cpu_seconds),
            name="asso-worker",
            daemon=True,
        )
        self._process.start()
        child.close()
        try:
            self._request(_encode({"op": "load", "dim": dim}, model_bytes), startup_s)
        except BaseException:
            self.close()
            raise

    @property
    def pid(self) -> int | None:
        return self._process.pid

    @property
    def alive(self) -> bool:
        return self._conn is not None and self._process.is_alive()

    def _request(self, message: bytes, timeout_s: float) -> tuple[dict[str, Any], bytes]:
        conn = self._conn
        if conn is None or not self._process.is_alive():
            self._kill()
            raise WorkerError("worker is not running (no silent restart)")
        try:
            conn.send_bytes(message)
            deadline = time.monotonic() + timeout_s
            while not conn.poll(max(0.0, deadline - time.monotonic())):
                if time.monotonic() >= deadline:
                    self._kill()
                    raise WorkerTimeout(f"worker exceeded {timeout_s * 1000:.0f} ms and was killed")
            header, payload = _decode(conn.recv_bytes())
        except (EOFError, OSError, BrokenPipeError) as exc:
            self._kill()
            raise WorkerError(f"worker died: {exc}") from exc
        if not header.get("ok"):
            error = str(header.get("error", "unknown error"))
            if header.get("kind") == "inference":
                raise InferenceError(error)
            raise WorkerError(f"worker error: {error}")
        return header, payload

    def score(self, rows: npt.NDArray[np.float32]) -> Scores:
        if rows.dtype != np.float32 or rows.ndim != 2 or rows.shape[1] != self.dim:
            raise WorkerError(f"rows must be float32 [N, {self.dim}]")
        count = int(rows.shape[0])
        payload = np.ascontiguousarray(rows, dtype="<f4").tobytes()
        message = _encode({"op": "score", "rows": count}, payload)
        header, data = self._request(message, self.timeout_s)
        if header.get("rows") != count or len(data) != count * 4:
            self._kill()
            raise WorkerError("worker returned a malformed score payload")
        return check_scores(np.frombuffer(data, dtype="<f4").astype(np.float32), count)

    def probe(self) -> dict[str, Any]:
        """Isolation facts observed *inside* the worker (for tests and audit)."""
        header, _ = self._request(_encode({"op": "probe"}), max(self.timeout_s, 10.0))
        probe = header.get("probe")
        if not isinstance(probe, dict):
            raise WorkerError("malformed probe reply")
        return probe

    def _kill(self) -> None:
        if self._process.is_alive():
            self._process.kill()
        self._process.join(timeout=10)
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def close(self) -> None:
        if self._conn is not None and self._process.is_alive():
            try:
                self._conn.send_bytes(_encode({"op": "close"}))
                if self._conn.poll(2.0):
                    self._conn.recv_bytes()
            except (EOFError, OSError):
                pass
        self._kill()

    def __enter__(self) -> IsolatedScorer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
