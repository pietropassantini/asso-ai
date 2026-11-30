"""P05 — isolated worker: containment, deadlines, crash handling, pickle-free IPC.

Review rework B1/B2/B4/N2: strict isolation (native no-egress + memory cap)
is required by default and fails closed where unavailable; deadlines cover
send/compute/receive; the parent owns and removes the working directory.
Re-check rework B4/B2: the seccomp filter is synchronized across the whole
worker thread group (TSYNC) and the one-core mask is verified on every
thread — not only on the main one.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from asso.runtime import (
    InferenceError,
    IsolatedScorer,
    IsolationPolicy,
    IsolationUnavailable,
    OnnxBackend,
    WorkerError,
    WorkerTimeout,
    model_bytes,
)
from asso.runtime.sandbox import seccomp_program, thread_states
from asso.runtime.worker import _encode
from tests.runtime_support import (
    LINUX,
    demo_model,
    expansion_model,
    isolation_policy,
    overflow_model,
    slow_model,
)

WORKER_SOURCE = Path(__file__).resolve().parents[1] / "src" / "asso" / "runtime" / "worker.py"
SANDBOX_SOURCE = Path(__file__).resolve().parents[1] / "src" / "asso" / "runtime" / "sandbox.py"


@pytest.fixture(scope="module")
def scorer() -> Iterator[IsolatedScorer]:
    os.environ["ASSO_TEST_SECRET"] = "must-not-leak"
    try:
        with IsolatedScorer(
            demo_model(0), 257, timeout_s=10.0, policy=isolation_policy()
        ) as worker:
            yield worker
    finally:
        os.environ.pop("ASSO_TEST_SECRET", None)


def test_worker_scores_like_in_process_onnx(scorer: IsolatedScorer) -> None:
    rows = np.random.Generator(np.random.PCG64(1)).random((17, 257), dtype=np.float32)
    expected = OnnxBackend(demo_model(0)).score(rows)
    got = scorer.score(rows)
    assert got.dtype == np.float32
    assert np.array_equal(got, expected)


def test_numpy_backend_worker_matches_reference() -> None:
    rows = np.random.Generator(np.random.PCG64(2)).random((9, 257), dtype=np.float32)
    with IsolatedScorer(
        demo_model(0), 257, backend="numpy", timeout_s=10.0, policy=isolation_policy()
    ) as worker:
        got = worker.score(rows)
        assert worker.facts["backend"] == "numpy"
    expected = OnnxBackend(demo_model(0)).score(rows)
    assert np.allclose(got, expected, atol=1e-5, rtol=1e-4)


def test_worker_isolation_probe(scorer: IsolatedScorer) -> None:
    probe = scorer.probe()
    facts = probe["facts"]
    assert probe["pid"] != os.getpid()
    assert probe["pid"] == scorer.pid
    assert probe["python_network_blocked"] is True
    assert probe["cwd"] == probe["workdir"] == scorer.workdir
    assert probe["cwd_entries"] == []
    assert "ASSO_TEST_SECRET" not in probe["env_keys"]
    assert set(probe["env_keys"]) <= {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
    }
    assert facts["telemetry_disabled"] is True
    assert facts["memory_limit"] is True  # Linux rlimit / Windows Job object
    assert facts["memory_cap_bytes"] == facts["baseline_bytes"] + 512 * 1024 * 1024
    assert facts["single_core"] is True
    if LINUX:
        assert scorer.certified
        assert facts["native_network_denied"] is True
        assert probe["native_network_blocked"] is True  # C-level _socket, not the Python mock
        assert facts["no_exec"] is True
        assert probe["file_write_blocked"] is True
        assert facts["thread_group_synchronized"] is True  # TSYNC: every thread, not just main
    else:
        assert not scorer.certified  # diagnostic mode: never certified
        assert facts["strict"] is False


@pytest.mark.skipif(LINUX, reason="strict isolation is available on Linux")
def test_strict_isolation_fails_closed_without_native_no_egress() -> None:
    with pytest.raises(IsolationUnavailable, match="native_network_denied"):
        IsolatedScorer(demo_model(0), 257, timeout_s=10.0, policy=IsolationPolicy())


def test_default_policy_is_strict() -> None:
    assert IsolationPolicy().strict is True
    assert IsolationPolicy().memory_mib == 512


def test_seccomp_program_shape() -> None:
    for machine in ("x86_64", "aarch64"):
        program = seccomp_program(machine)
        assert program[0] == (0x20, 0, 0, 4)  # load arch first
        assert program[-1] == (0x06, 0, 0, 0x00050000 | 13)  # default for socket: EACCES
    with pytest.raises(IsolationUnavailable):
        seccomp_program("riscv64")


def test_seccomp_filter_is_installed_with_thread_synchronization() -> None:
    """Re-check B4: the filter must be installed via the seccomp(2) syscall with
    ``SECCOMP_FILTER_FLAG_TSYNC`` for the whole thread group, never through a
    per-thread prctl install that leaves import-time threads unprotected."""
    source = SANDBOX_SOURCE.read_text(encoding="utf-8")
    assert "_SECCOMP_FILTER_FLAG_TSYNC" in source
    assert "_SYS_SECCOMP" in source
    assert "PR_SET_SECCOMP" not in source
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert any(
        isinstance(node.func, ast.Attribute) and node.func.attr == "syscall" for node in calls
    )


_THREAD_PROBE_SOURCE = textwrap.dedent(
    """
    import json
    import threading

    import numpy  # the worker imports NumPy first: import-time threads must exist

    import _socket
    from asso.runtime.sandbox import IsolationPolicy, apply_containment

    result = {}
    ready = threading.Event()
    go = threading.Event()


    def native_denied():
        try:
            sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        except OSError:
            return True
        sock.close()  # no connection, packet or external request is ever made
        return False


    def old_thread():
        ready.set()
        go.wait(10)
        result["old_thread"] = native_denied()


    existing = threading.Thread(target=old_thread)
    existing.start()
    ready.wait()
    facts = apply_containment(IsolationPolicy())
    go.set()
    existing.join(10)


    def new_thread():
        result["new_thread"] = native_denied()


    later = threading.Thread(target=new_thread)
    later.start()
    later.join(10)
    result["main_thread"] = native_denied()
    result["thread_group_synchronized"] = facts["thread_group_synchronized"]
    result["single_core"] = facts["single_core"]
    print(json.dumps(result))
    assert result["main_thread"] and result["old_thread"] and result["new_thread"]
    assert facts["thread_group_synchronized"] and facts["single_core"]
    """
)


@pytest.mark.skipif(not LINUX, reason="seccomp TSYNC is Linux-only")
def test_containment_covers_pre_existing_and_new_threads() -> None:
    """Re-check B4 (reviewer's reproduction): a thread that already exists when
    containment is applied, the main thread and a thread created afterwards
    must all be denied native AF_INET socket creation. Runs in a disposable
    child because the seccomp filter is irreversible; nothing connects."""
    completed = subprocess.run(
        [sys.executable, "-c", _THREAD_PROBE_SOURCE],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["main_thread"] is True
    assert result["old_thread"] is True
    assert result["new_thread"] is True
    assert result["thread_group_synchronized"] is True
    assert result["single_core"] is True


@pytest.mark.skipif(not LINUX, reason="per-thread /proc states are Linux-only")
def test_every_worker_thread_shares_the_boundary() -> None:
    """Re-check B4/B2: every thread of an actual NumPy and ONNX worker — inspected
    from the parent through /proc, not only the child's self-report — carries
    the same seccomp filter stack and the one-core mask after initialization."""
    for backend in ("numpy", "onnx"):
        with IsolatedScorer(
            demo_model(0), 257, backend=backend, timeout_s=10.0, policy=isolation_policy()
        ) as worker:
            assert worker.pid is not None
            worker.score(np.zeros((4, 257), dtype=np.float32))  # fully initialize the backend
            probe = worker.probe()
            assert probe["facts"]["thread_group_synchronized"] is True
            report = probe["thread_containment"]
            assert report is not None
            assert report["ok"] is True
            assert report["threads"] >= 1
            states = thread_states(worker.pid)
            assert states, "no worker thread states readable from /proc"
            counts = {count for count, _cpus in states.values()}
            masks = {cpus for _count, cpus in states.values()}
            assert len(counts) == 1  # every thread carries the same filter stack
            assert len(masks) == 1
            mask = next(iter(masks))
            assert "-" not in mask and "," not in mask  # one CPU, worker-wide


def test_worker_rejects_bad_rows(scorer: IsolatedScorer) -> None:
    with pytest.raises(WorkerError, match="float32"):
        scorer.score(np.zeros((2, 257), dtype=np.float64))
    with pytest.raises(WorkerError, match="float32"):
        scorer.score(np.zeros((2, 10), dtype=np.float32))
    assert scorer.alive


def test_worker_reports_non_finite_scores_as_inference_error() -> None:
    with IsolatedScorer(
        model_bytes(overflow_model(nan=True)), 257, timeout_s=10.0, policy=isolation_policy()
    ) as worker:
        with pytest.raises(InferenceError, match="non-finite"):
            worker.score(np.ones((4, 257), dtype=np.float32))
        assert worker.alive


def test_worker_timeout_kills_and_never_restarts() -> None:
    worker = IsolatedScorer(
        model_bytes(slow_model()), 257, timeout_s=0.2, policy=isolation_policy()
    )
    workdir = Path(worker.workdir)
    try:
        rows = np.ones((1024, 257), dtype=np.float32)
        started = time.monotonic()
        with pytest.raises(WorkerTimeout, match="killed"):
            worker.score(rows)
        assert time.monotonic() - started < 15.0
        assert not worker.alive
        assert not workdir.exists()  # N2: parent-owned cleanup on the timeout path
        with pytest.raises(WorkerError, match="not running"):
            worker.score(rows[:1])
    finally:
        worker.close()


class _SlowPipe:
    """Transport double: each direction takes 60 ms (review B2 probe)."""

    def __init__(self, reply: bytes) -> None:
        self.reply = reply

    def send_bytes(self, _message: bytes) -> None:
        time.sleep(0.06)

    def recv_bytes(self, _maxlength: int | None = None) -> bytes:
        time.sleep(0.06)
        return self.reply

    def close(self) -> None:
        pass


def test_deadline_covers_send_and_receive() -> None:
    worker = IsolatedScorer(
        demo_model(0), 257, timeout_s=0.005, startup_s=60.0, policy=isolation_policy()
    )
    reply = _encode({"ok": True, "rows": 1}, np.zeros(1, dtype="<f4").tobytes())
    worker._conn = _SlowPipe(reply)
    with pytest.raises(WorkerTimeout):
        worker.score(np.zeros((1, 257), dtype=np.float32))
    assert not worker.alive
    worker.close()


class _OversizedPipe(_SlowPipe):
    def send_bytes(self, _message: bytes) -> None:
        pass

    def recv_bytes(self, _maxlength: int | None = None) -> bytes:
        return self.reply


def test_oversized_reply_frame_rejected() -> None:
    worker = IsolatedScorer(demo_model(0), 257, timeout_s=5.0, policy=isolation_policy())
    reply = _encode({"ok": True, "rows": 1}, b"\0" * (1024 * 1024))
    worker._conn = _OversizedPipe(reply)
    with pytest.raises(WorkerError, match="frame limit"):
        worker.score(np.zeros((1, 257), dtype=np.float32))
    assert not worker.alive
    worker.close()


def test_memory_cap_contains_expansion_graph_in_worker() -> None:
    """B1: the reviewer's expansion graph exhausts only the worker; the parent stays alive."""
    model = model_bytes(expansion_model())
    started = time.monotonic()
    worker = IsolatedScorer(
        model, 257, backend="numpy", timeout_s=30.0, policy=isolation_policy(memory_mib=64)
    )
    workdir = Path(worker.workdir)
    try:
        with pytest.raises(WorkerError):
            worker.score(np.ones((1, 257), dtype=np.float32))
        assert not worker.alive
    finally:
        worker.close()
    assert not workdir.exists()
    assert time.monotonic() - started < 60.0
    with IsolatedScorer(demo_model(0), 257, timeout_s=10.0, policy=isolation_policy()) as w:
        assert w.score(np.zeros((2, 257), dtype=np.float32)).shape == (2,)  # parent responsive


def test_invalid_model_fails_at_startup_and_cleans_up() -> None:
    before = set(Path(tempfile.gettempdir()).glob("asso-worker-*"))
    with pytest.raises(WorkerError, match=r"worker error|ModelError"):
        IsolatedScorer(b"not an onnx model", 257, timeout_s=1.0, policy=isolation_policy())
    after = set(Path(tempfile.gettempdir()).glob("asso-worker-*"))
    assert after <= before


def test_closed_worker_refuses_requests() -> None:
    worker = IsolatedScorer(demo_model(1), 257, timeout_s=10.0, policy=isolation_policy())
    workdir = Path(worker.workdir)
    worker.close()
    assert not worker.alive
    assert not workdir.exists()
    with pytest.raises(WorkerError, match="not running"):
        worker.score(np.zeros((1, 257), dtype=np.float32))


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError):
        IsolatedScorer(demo_model(0), 257, timeout_s=0)
    with pytest.raises(ValueError):
        IsolatedScorer(demo_model(0), 257, backend="python")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        IsolationPolicy(memory_mib=0)


@pytest.mark.skipif(not LINUX, reason="seccomp/rlimits are Linux-only")
def test_linux_memory_and_cpu_limits_reported() -> None:
    policy = IsolationPolicy(strict=True, memory_mib=256, cpu_seconds=60)
    with IsolatedScorer(demo_model(0), 257, timeout_s=10.0, policy=policy) as worker:
        facts: dict[str, Any] = worker.probe()["facts"]
        assert facts["cpu_seconds"] == 60
        assert facts["memory_cap_bytes"] - facts["baseline_bytes"] == 256 * 1024 * 1024


def test_ipc_is_pickle_free() -> None:
    """Regression: the worker framing never uses pickle (only send_bytes/recv_bytes)."""
    source = WORKER_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all("pickle" not in alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert "pickle" not in (node.module or "")
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"send", "recv"}, node.attr
    assert "send_bytes" in source
    assert "recv_bytes" in source
    assert sys.platform  # keep import used on every platform
