"""P05 — isolated worker: isolation, timeout, crash handling, pickle-free IPC."""

from __future__ import annotations

import ast
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from asso.runtime import (
    InferenceError,
    IsolatedScorer,
    OnnxBackend,
    WorkerError,
    WorkerTimeout,
    model_bytes,
)
from tests.runtime_support import demo_model, overflow_model, slow_model

WORKER_SOURCE = Path(__file__).resolve().parents[1] / "src" / "asso" / "runtime" / "worker.py"


@pytest.fixture(scope="module")
def scorer() -> object:
    os.environ["ASSO_TEST_SECRET"] = "must-not-leak"
    try:
        with IsolatedScorer(demo_model(0), 257, timeout_s=10.0) as worker:
            yield worker
    finally:
        os.environ.pop("ASSO_TEST_SECRET", None)


def test_worker_scores_like_in_process_onnx(scorer: IsolatedScorer) -> None:
    rows = np.random.Generator(np.random.PCG64(1)).random((17, 257), dtype=np.float32)
    expected = OnnxBackend(demo_model(0)).score(rows)
    got = scorer.score(rows)
    assert got.dtype == np.float32
    assert np.array_equal(got, expected)


def test_worker_isolation_probe(scorer: IsolatedScorer) -> None:
    probe = scorer.probe()
    assert probe["pid"] != os.getpid()
    assert probe["pid"] == scorer.pid
    assert probe["network_blocked"] is True
    assert probe["cwd"] == probe["workdir"]
    assert probe["cwd_entries"] == []
    assert Path(probe["cwd"]).resolve() != Path.cwd().resolve()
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
    if sys.platform == "win32":
        assert probe["enforced"] == {"memory": False, "cpu": False, "no_file_writes": False}
    else:
        assert probe["enforced"]["no_file_writes"] is True
        assert probe["file_write_blocked"] is True
        assert probe["peak_rss_kib"] > 0


def test_worker_rejects_bad_rows(scorer: IsolatedScorer) -> None:
    with pytest.raises(WorkerError, match="float32"):
        scorer.score(np.zeros((2, 257), dtype=np.float64))
    with pytest.raises(WorkerError, match="float32"):
        scorer.score(np.zeros((2, 10), dtype=np.float32))
    assert scorer.alive  # a refused request does not kill the worker


def test_worker_reports_non_finite_scores_as_inference_error() -> None:
    with IsolatedScorer(model_bytes(overflow_model(nan=True)), 257, timeout_s=10.0) as worker:
        with pytest.raises(InferenceError, match="non-finite"):
            worker.score(np.ones((4, 257), dtype=np.float32))
        assert worker.alive


def test_worker_timeout_kills_and_never_restarts() -> None:
    worker = IsolatedScorer(model_bytes(slow_model()), 257, timeout_s=0.2)
    try:
        rows = np.ones((1024, 257), dtype=np.float32)
        started = time.monotonic()
        with pytest.raises(WorkerTimeout, match="killed"):
            worker.score(rows)
        assert time.monotonic() - started < 15.0
        assert not worker.alive
        with pytest.raises(WorkerError, match="not running"):
            worker.score(rows[:1])
    finally:
        worker.close()


def test_invalid_model_fails_at_startup() -> None:
    with pytest.raises(WorkerError, match="worker error"):
        IsolatedScorer(b"not an onnx model", 257, timeout_s=1.0)


def test_closed_worker_refuses_requests() -> None:
    worker = IsolatedScorer(demo_model(1), 257, timeout_s=10.0)
    worker.close()
    assert not worker.alive
    with pytest.raises(WorkerError, match="not running"):
        worker.score(np.zeros((1, 257), dtype=np.float32))


def test_invalid_timeouts() -> None:
    with pytest.raises(ValueError):
        IsolatedScorer(demo_model(0), 257, timeout_s=0)


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_AS is POSIX-only")
def test_memory_limit_is_enforced_on_posix() -> None:
    with pytest.raises(WorkerError):
        IsolatedScorer(demo_model(0), 257, timeout_s=10.0, memory_bytes=32 * 1024 * 1024)
    with IsolatedScorer(
        demo_model(0), 257, timeout_s=10.0, memory_bytes=8 * 1024**3, cpu_seconds=60
    ) as worker:
        assert worker.probe()["enforced"] == {"memory": True, "cpu": True, "no_file_writes": True}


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
