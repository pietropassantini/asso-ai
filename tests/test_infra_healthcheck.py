"""P13 — monitoring probe: verdicts, exit codes, Prometheus output."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from infra.tools.healthcheck import (
    CRIT,
    OK,
    WARN,
    Check,
    check_backup_age,
    check_disk,
    check_http_health,
    check_memory,
    check_workspaces,
    overall,
    prometheus_text,
)


def _fetch(code: int, body: bytes = b"", delay: float = 0.0):  # type: ignore[no-untyped-def]
    def fetch(url: str, timeout: float) -> tuple[int, bytes]:
        if delay:
            time.sleep(delay)
        return code, body

    return fetch


def test_api_health_ok() -> None:
    body = json.dumps({"status": "ok", "version": "0.1.0"}).encode()
    assert (
        check_http_health("api", "http://x/health", _fetch(200, body), expect_json=True).status
        == OK
    )


def test_degraded_api_is_critical_even_with_http_200() -> None:
    """Regression: /health answers 200 with status=degraded when the database is down."""
    body = json.dumps({"status": "degraded"}).encode()
    assert (
        check_http_health("api", "http://x/health", _fetch(200, body), expect_json=True).status
        == CRIT
    )


def test_non_json_and_non_200_are_critical() -> None:
    assert (
        check_http_health("api", "http://x", _fetch(200, b"<html>"), expect_json=True).status
        == CRIT
    )
    assert check_http_health("api", "http://x", _fetch(502), expect_json=True).status == CRIT


def test_unreachable_is_critical() -> None:
    def refuse(url: str, timeout: float) -> tuple[int, bytes]:
        raise ConnectionRefusedError("down")

    check = check_http_health("api", "http://x", refuse, expect_json=True)
    assert check.status == CRIT
    assert "unreachable" in check.detail


def test_slow_answer_warns() -> None:
    body = json.dumps({"status": "ok"}).encode()
    result = check_http_health("api", "http://x", _fetch(200, body, delay=1.1), expect_json=True)
    assert result.status == WARN


def test_disk_thresholds(tmp_path: Path) -> None:
    assert check_disk("disk", tmp_path, warn_free=0.0, crit_free=0.0).status == OK
    assert check_disk("disk", tmp_path, warn_free=1.1, crit_free=0.0).status == WARN
    assert check_disk("disk", tmp_path, warn_free=1.1, crit_free=1.1).status == CRIT
    assert check_disk("disk", tmp_path / "missing").status == CRIT


def test_backup_age(tmp_path: Path) -> None:
    assert check_backup_age(tmp_path).status == CRIT  # nothing to restore from
    bundle = tmp_path / "asso-backup-20270101T000000Z"
    bundle.mkdir()
    manifest = bundle / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    now = time.time()
    assert check_backup_age(tmp_path, now=now).status == OK
    old = now - 30 * 3600
    os.utime(manifest, (old, old))
    assert check_backup_age(tmp_path, now=now).status == WARN
    older = now - 60 * 3600
    os.utime(manifest, (older, older))
    assert check_backup_age(tmp_path, now=now).status == CRIT


def test_workspace_quota_warns_when_exceeded(tmp_path: Path) -> None:
    (tmp_path / "ada").mkdir()
    (tmp_path / "ada" / "f").write_bytes(b"x" * 50)
    assert check_workspaces(tmp_path, 1000).status == OK
    result = check_workspaces(tmp_path, 10)
    assert result.status == WARN
    assert "ada" in result.detail


def test_memory_parsing() -> None:
    info = "MemTotal:  8000000 kB\nMemAvailable:  4000000 kB\n"
    assert check_memory(info) is not None and check_memory(info).status == OK  # type: ignore[union-attr]
    low = "MemTotal:  8000000 kB\nMemAvailable:  200000 kB\n"
    assert check_memory(low) is not None and check_memory(low).status == CRIT  # type: ignore[union-attr]
    assert check_memory("garbage") is None


def test_overall_takes_the_worst_status_and_prometheus_is_numeric() -> None:
    checks = [Check("a", OK, "", 1.0), Check("b", WARN, "", 2.5), Check("c", CRIT, "")]
    assert overall(checks) == CRIT
    assert overall(checks[:2]) == WARN
    assert overall([]) == OK
    text = prometheus_text(checks)
    assert 'asso_check_status{check="c"} 2' in text
    assert 'asso_check_value{check="b"} 2.5' in text
    assert 'asso_check_value{check="c"}' not in text
