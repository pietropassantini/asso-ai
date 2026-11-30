"""P06 — CLI ``play`` / ``match`` / ``bench`` / ``serve`` end-to-end.

Everything runs through the real ``asso.runtime.cli:main`` entry point (or a
subprocess for the blocking ``serve`` command), so exit codes, JSON layout and
the human-readable text are covered. Deterministic commands are asserted to be
byte-identical across runs; model runs go through the P05 isolated worker.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from asso.runtime.cli import EXIT_INVALID, EXIT_OK, EXIT_USAGE, main
from asso.runtime.play import PLAY_VERSION
from tests.runtime_support import LINUX, demo_package

MODE = [] if LINUX else ["--diagnostic"]


def _run_json(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = main(argv)
    out = capsys.readouterr()
    assert code == EXIT_OK, out.err
    return code, json.loads(out.out)


@pytest.fixture(scope="module")
def package_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("cli-games") / "demo.asso"
    path.write_bytes(demo_package(4))
    return path


# -- play -----------------------------------------------------------------------


def test_play_is_deterministic(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["play", "--seat-agent", "classic", "--opponents", "random", "--seed", "3", "--json"]
    _, first = _run_json(argv, capsys)
    _, second = _run_json(argv, capsys)
    assert first["play_version"] == PLAY_VERSION
    assert first["seat"] == 1 and first["seed"] == 3
    assert first["moves_played"] == 40
    assert len(first["actions"]) == 40
    assert len(first["my_actions"]) == 10
    assert first["seat_agent"] == "classic"
    assert first["final_digest"] == second["final_digest"]
    assert first["my_actions"] == second["my_actions"]
    score = first["hand"]
    assert score["hand_points"]["team_a"] + score["hand_points"]["team_b"] >= 1
    assert first["match"]["target_score"] == 21


def test_play_per_seat_opponent_override(capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "play",
        "--opponents",
        "classic",
        "--opponent-seat",
        "2=greedy",
        "--seat-agent",
        "random",
        "--seed",
        "1",
        "--json",
    ]
    _, report = _run_json(argv, capsys)
    assert report["opponents"] == {"2": "greedy", "3": "classic", "4": "classic"}
    assert report["seat_agent"] == "random"


def test_play_scripted_actions_reproduce_a_greedy_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    greedy = ["play", "--seat-agent", "greedy", "--opponents", "classic", "--seed", "8", "--json"]
    _, reference = _run_json(greedy, capsys)
    script = tmp_path / "actions.json"
    script.write_text(json.dumps(reference["my_actions"]), encoding="utf-8")
    scripted = ["play", "--actions", str(script), "--opponents", "classic", "--seed", "8", "--json"]
    _, replay = _run_json(scripted, capsys)
    assert replay["final_digest"] == reference["final_digest"]
    assert replay["my_actions"] == reference["my_actions"]
    assert replay["scripted"] is True


def test_play_scripted_illegal_action_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "bad.json"
    script.write_text(json.dumps(["9Z:-"]), encoding="utf-8")
    code = main(["play", "--actions", str(script), "--seed", "1"])
    captured = capsys.readouterr()
    assert code == EXIT_INVALID
    assert "AGENT ERROR" in captured.err


def test_play_scripted_exhaustion_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    reference = ["play", "--seat-agent", "greedy", "--opponents", "classic", "--seed", "6"]
    _, greedy = _run_json([*reference, "--json"], capsys)
    script = tmp_path / "short.json"
    script.write_text(json.dumps(greedy["my_actions"][:1]), encoding="utf-8")
    argv = ["play", "--actions", str(script), "--opponents", "classic", "--seed", "6"]
    assert main(argv) == EXIT_INVALID
    assert "script exhausted" in capsys.readouterr().err


def test_play_interactive_eof_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    code = main(["play", "--seed", "2"])
    captured = capsys.readouterr()
    assert code == EXIT_INVALID
    assert "end of input" in captured.err
    assert "your hand" in captured.err


def test_play_interactive_legal_move(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The first client action can be discovered deterministically from a
    # scripted run of the same seed/opponents; feed it and then EOF.
    reference_argv = [
        "play",
        "--seat-agent",
        "random",
        "--opponents",
        "classic",
        "--seed",
        "4",
        "--json",
    ]
    _, reference = _run_json(reference_argv, capsys)
    monkeypatch.setattr(sys, "stdin", io.StringIO(reference["my_actions"][0] + "\n"))
    code = main(["play", "--opponents", "classic", "--seed", "4"])
    captured = capsys.readouterr()
    assert code == EXIT_INVALID  # EOF on the second interactive decision
    assert "end of input" in captured.err


@pytest.mark.parametrize(
    "argv",
    [
        ["play", "--seat", "0"],
        ["play", "--seat", "5"],
        ["play", "--seed", "-1"],
        ["play", "--seat-agent", "classic", "--actions", "x.json"],
        ["play", "--opponent-seat", "1=classic"],
        ["play", "--opponent-seat", "5=classic"],
        ["play", "--opponent-seat", "2"],
        ["play", "--opponents", ""],
    ],
)
def test_play_usage_errors(argv: list[str]) -> None:
    assert main(argv) == EXIT_USAGE


def test_play_unknown_agent_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["play", "--seat-agent", "no-such-agent", "--seed", "1"]) == EXIT_USAGE
    assert "unknown agent" in capsys.readouterr().err


def test_play_actions_file_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["play", "--actions", str(bad)]) == EXIT_USAGE
    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    assert main(["play", "--actions", str(empty)]) == EXIT_USAGE
    assert main(["play", "--actions", str(tmp_path / "missing.json")]) == EXIT_USAGE
    assert "error" in capsys.readouterr().err


# -- match ----------------------------------------------------------------------


def test_match_is_deterministic_and_labelled(capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "match",
        "--team-a",
        "random",
        "--team-b",
        "classic",
        "--seed",
        "1",
        "--target-score",
        "1",
        "--json",
    ]
    _, first = _run_json(argv, capsys)
    _, second = _run_json(argv, capsys)
    assert first["hand_count"] == len(first["hands"]) >= 1
    assert all(hand["moves"] == 40 for hand in first["hands"])
    assert first["winner"] in ("team_a", "team_b")
    assert (
        first["game_points"][first["winner"]]
        > first["game_points"]["team_a" if first["winner"] == "team_b" else "team_b"]
    )
    assert "not the certified P10" in first["note"]
    assert first["hands"][-1]["final_digest"] == second["hands"][-1]["final_digest"]


def test_match_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["match", "--team-a", "random", "--team-b", "greedy", "--seed", "2", "--target-score", "1"]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "MATCH seed 2" in out
    assert "note" in out
    assert "winner" in out


def test_match_text_labels_diagnostic_model(
    package_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review B4: text mode must show that a diagnostic model is not certified."""
    code = main(
        [
            "match",
            "--team-a",
            str(package_path),
            "--team-b",
            "classic",
            "--seed",
            "5",
            "--target-score",
            "1",
            "--diagnostic",
        ]
    )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "isolation" in out
    assert "certified=False" in out
    assert "DIAGNOSTIC, NOT CERTIFIED" in out


def test_match_against_a_model_package(
    package_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "match",
        "--team-a",
        str(package_path),
        "--team-b",
        "classic",
        "--seed",
        "5",
        "--target-score",
        "1",
        *MODE,
        "--json",
    ]
    _, report = _run_json(argv, capsys)
    assert report["hand_count"] >= 1
    assert report["winner"] in ("team_a", "team_b")
    assert report["team_a"] == str(package_path)
    isolation = report["isolation"][str(package_path.resolve())]
    assert isolation["backend"] == "onnx-isolated"
    assert isolation["certified"] is LINUX
    assert isolation["facts"]["telemetry_disabled"] is True


def test_match_usage_errors() -> None:
    assert main(["match", "--seed", "-1"]) == EXIT_USAGE
    assert main(["match", "--target-score", "0"]) == EXIT_USAGE
    assert main(["match", "--max-hands", "0"]) == EXIT_USAGE
    assert main(["match", "--team-a", "nope"]) == EXIT_USAGE


# -- bench ----------------------------------------------------------------------


def test_bench_reports_latency_only(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["bench", str(package_path), "--observations", "4", "--repeats", "2", *MODE, "--json"]
    _, report = _run_json(argv, capsys)
    assert report["observations"] == 4 and report["repeats"] == 2
    assert report["rows_scored"] >= 4
    decision = report["decision_ms"]
    assert decision["count"] == 8
    assert decision["p95"] >= decision["p50"] > 0.0
    assert report["row_ms"]["count"] == 8
    assert "no strength claim" in report["note"]
    assert report["isolation"]["certified"] is LINUX
    assert report["budget"]["decision_ms"] == 100


def test_bench_text_output(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["bench", str(package_path), "--observations", "2", "--repeats", "1", *MODE])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "decision ms" in out
    assert "no strength claim" in out
    assert ("NOT CERTIFIED" in out) is not LINUX


def test_bench_usage_and_invalid_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["bench", "x.asso", "--observations", "0"]) == EXIT_USAGE
    assert main(["bench", "x.asso", "--repeats", "0"]) == EXIT_USAGE
    bad = tmp_path / "bad.asso"
    bad.write_bytes(b"junk")
    assert main(["bench", str(bad), "--observations", "1"]) == EXIT_INVALID
    assert "error" in capsys.readouterr().err


@pytest.mark.skipif(LINUX, reason="strict isolation works on Linux")
def test_bench_strict_fails_closed_without_diagnostic(package_path: Path) -> None:
    assert main(["bench", str(package_path), "--observations", "1"]) == EXIT_INVALID


# -- serve ----------------------------------------------------------------------


def test_serve_requires_a_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ASSO_API_TOKEN", raising=False)
    assert main(["serve", "--port", "0"]) == EXIT_USAGE
    assert "ASSO_API_TOKEN" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["serve", "--token", "t", "--port", "70000"],
        ["serve", "--token", "t", "--port", "-1"],
        ["serve", "--token", "t", "--max-sessions", "0"],
        ["serve", "--token", "t", "--max-decisions", "0"],
        ["serve", "--token", "t", "--max-body-bytes", "0"],
        ["serve", "--token", "t", "--max-observations", "0"],
        ["serve", "--token", "t", "--session-ttl", "-1"],
        ["serve", "--token", "t", "--body-timeout", "0"],
        ["serve", "--token", "t", "--body-timeout", "nan"],
        ["serve", "--token", "t", "--body-timeout", "inf"],
    ],
)
def test_serve_usage_errors(argv: list[str]) -> None:
    assert main(argv) == EXIT_USAGE


def test_serve_rejects_a_missing_model_file(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["serve", "--token", "t", "--port", "0", "--model", "missing.asso"])
    assert code == EXIT_INVALID
    assert "cannot load" in capsys.readouterr().err


def _free_port(proc: subprocess.Popen[str]) -> tuple[int, str]:
    assert proc.stdout is not None
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        if line.startswith("listening"):
            url = line.split()[1]
            return int(url.rsplit(":", 1)[1]), line
    raise AssertionError(f"server did not start: {proc.poll()}")


def test_serve_subprocess_end_to_end() -> None:
    auth = "fixture"  # deterministic fake token: grants nothing
    proc = subprocess.Popen(
        [sys.executable, "-m", "asso.runtime.cli", "serve", "--token", auth, "--port", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        port, banner = _free_port(proc)
        assert auth not in banner

        def call(path: str, *, signed: bool = True) -> tuple[int, dict[str, Any]]:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
            if signed:
                request.add_header("Authorization", f"Bearer {auth}")
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        status, health = call("/health", signed=False)
        assert status == 200
        assert health["status"] == "ok" and health["version"] == "asso-runtime-0.1.0"
        assert health["isolation"] == {"mode": "none", "certified": False}
        assert call("/v1/metrics", signed=False)[0] == 401
        status, metrics = call("/v1/metrics")
        assert status == 200 and metrics["quota"]["max_sessions"] == 8
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:  # pragma: no cover - defensive
            proc.kill()
