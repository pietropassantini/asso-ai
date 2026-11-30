"""P05 — `asso inspect` / `asso validate` CLI (exit codes, JSON, declared metadata)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from asso.runtime import model_bytes, validate_package
from asso.runtime.cli import EXIT_INVALID, EXIT_OK, EXIT_USAGE, main
from tests.runtime_support import LINUX, demo_package, overflow_model, repack_model

MODE = [] if LINUX else ["--diagnostic"]


@pytest.fixture(scope="module")
def package_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("cli") / "demo.asso"
    path.write_bytes(demo_package(0))
    return path


def test_inspect_text(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", str(package_path)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "demo-0" in out
    assert "DECLARED, NOT CERTIFIED" in out
    assert "asso-canonical@0.1.0" in out


def test_inspect_json(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", str(package_path), "--json"]) == EXIT_OK
    info = json.loads(capsys.readouterr().out)
    assert info["declared"] == {
        "certified": False,
        "values": {"author": "tests", "claimed_win_rate": 0.99},
    }
    assert info["model"]["operators"] == {"Gemm": 3, "Relu": 2, "Reshape": 1}
    assert info["archive_sha256"] == __import__("hashlib").sha256(demo_package(0)).hexdigest()


def test_inspect_invalid(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.asso"
    bad.write_bytes(b"junk")
    assert main(["inspect", str(bad)]) == EXIT_INVALID
    assert "INVALID" in capsys.readouterr().err
    assert main(["inspect", str(bad), "--json"]) == EXIT_INVALID
    assert json.loads(capsys.readouterr().out)["valid"] is False


def test_validate_valid(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["validate", str(package_path), "--json", *MODE])
    report = json.loads(capsys.readouterr().out)
    assert code == EXIT_OK, report
    assert report["valid"] is True
    assert report["certified"] is LINUX
    assert report["isolation"]["mode"] == ("strict" if LINUX else "diagnostic")
    assert report["budget"]["decision_ms"] == 100
    assert report["budget"]["memory_mib"] == 512
    assert report["parity"]["within_tolerance"] is True
    assert report["parity"]["atol"] == 1e-5
    assert report["parity"]["rtol"] == 1e-4
    assert report["play"]["moves"] == 40
    assert report["errors"] == []


def test_validate_nan_model_is_invalid(tmp_path: Path) -> None:
    path = tmp_path / "nan.asso"
    path.write_bytes(repack_model(overflow_model(nan=True)))
    report = validate_package(path, strict=LINUX)
    assert not report.valid
    assert not report.certified
    assert any("non-finite" in error for error in report.errors)


def test_validate_text_and_hostile(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "x.asso"
    path.write_bytes(b"PK\x03\x04 broken")
    assert main(["validate", str(path)]) == EXIT_INVALID
    captured = capsys.readouterr()
    assert "INVALID" in captured.out
    assert "ArchiveError" in captured.err


def test_usage_errors(package_path: Path) -> None:
    assert main([]) == EXIT_USAGE
    assert main(["bogus"]) == EXIT_USAGE
    assert main(["validate", str(package_path), "--hands", "0"]) == EXIT_USAGE
    assert main(["validate", str(package_path), "--timeout-ms", "0"]) == EXIT_USAGE


def test_timeout_override_cannot_relax_budget(
    package_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review B2: a diagnostic override may only tighten the effective budget."""
    assert main(["validate", str(package_path), "--json", "--timeout-ms", "5000", *MODE]) == 1
    report = json.loads(capsys.readouterr().out)
    assert any("relax" in error for error in report["errors"])


@pytest.mark.skipif(LINUX, reason="strict isolation is available on Linux")
def test_strict_validate_fails_closed_on_this_platform(package_path: Path) -> None:
    report = validate_package(package_path)
    assert not report.valid
    assert not report.certified
    assert any("IsolationUnavailable" in error for error in report.errors)


def test_diagnostic_text_label(package_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(package_path), "--diagnostic"]) == EXIT_OK
    assert "DIAGNOSTIC, NOT CERTIFIED" in capsys.readouterr().out


def test_console_entry_point(package_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "asso.runtime.cli", "inspect", str(package_path), "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["name"] == "demo-0"


def test_model_bytes_helper_round_trip() -> None:
    assert model_bytes(overflow_model(nan=False))
