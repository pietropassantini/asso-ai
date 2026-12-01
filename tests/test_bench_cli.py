"""P10 — ``python -m asso.bench`` end to end and layering of ``asso.bench``."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from asso.bench import OFFICIAL_PROTOCOL_DIGEST
from asso.bench.__main__ import main

SRC = Path(__file__).resolve().parents[1] / "src" / "asso"
BASELINES = ["--entrant", "g=baseline:greedy", "--entrant", "r=baseline:random:2"]


def _json_out(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    out = capsys.readouterr().out.strip().splitlines()[-1]
    data: dict[str, Any] = json.loads(out)
    return data


def test_protocol_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["protocol"]) == 0
    data = _json_out(capsys)
    assert data["digest"] == data["pinned"] == OFFICIAL_PROTOCOL_DIGEST


def test_run_then_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    report = tmp_path / "report.json"
    code = main(
        ["run", "--mode", "clone", *BASELINES, "--distributions", "1", "--out", str(report)]
    )
    assert code == 0
    summary = _json_out(capsys)
    assert [row["entrant"] for row in summary["leaderboard"]] == ["g", "r"]
    assert main(["verify", str(report)]) == 0
    assert _json_out(capsys)["replay"] == "replayed"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["plays"][0]["points"] = [0, 0]
    report.write_text(json.dumps(data), encoding="utf-8")
    assert main(["verify", str(report)]) == 1


def test_keygen_plan_holdout_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key, ledger = tmp_path / "holdout.key", tmp_path / "ledger.jsonl"
    plan, report = tmp_path / "plan.json", tmp_path / "holdout.json"
    pilot = tmp_path / "pilot.json"
    assert (
        main(["run", "--mode", "clone", *BASELINES, "--distributions", "1", "--out", str(pilot)])
        == 0
    )
    pilot_digest = _json_out(capsys)["results_digest"]
    assert main(["keygen", "--out", str(key)]) == 0
    commitment = _json_out(capsys)["holdout_commitment"]
    assert main(["keygen", "--out", str(key)]) == 1  # never overwrite a key
    assert (
        main(
            [
                "plan",
                "--mode",
                "clone",
                *BASELINES,
                "--distributions",
                "1",
                "--key",
                str(key),
                "--pilot",
                str(pilot),
                "--ledger",
                str(ledger),
                "--out",
                str(plan),
            ]
        )
        == 0
    )
    frozen = json.loads(plan.read_text(encoding="utf-8"))
    assert frozen["holdout_commitment"] == commitment
    assert frozen["sizing_reference"] == pilot_digest
    assert (
        main(
            [
                "holdout",
                "--plan",
                str(plan),
                *BASELINES,
                "--key",
                str(key),
                "--ledger",
                str(ledger),
                "--out",
                str(report),
            ]
        )
        == 0
    )
    assert _json_out(capsys)["certification"]["claimed"] is True
    assert main(["verify", str(report)]) == 0
    out = _json_out(capsys)
    assert out["replay"].startswith("not replayed") and out["certified"] is False
    assert main(["verify", str(report), "--key", str(key)]) == 0
    out = _json_out(capsys)
    assert out["plays_replayed"] == 8 and out["certified"] is False
    assert main(["verify", str(report), "--key", str(key), "--ledger", str(ledger)]) == 0
    out = _json_out(capsys)
    assert out["registration"] == "verified against the holdout ledger"
    assert out["certified"] is True
    assert main(["verify", str(report), "--ledger", str(tmp_path / "none.jsonl")]) == 1
    report.unlink()
    assert (
        main(
            [
                "holdout",
                "--plan",
                str(plan),
                *BASELINES,
                "--key",
                str(key),
                "--ledger",
                str(ledger),
                "--out",
                str(report),
            ]
        )
        == 1
    )  # no re-run


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--mode", "clone", "--entrant", "bad", "--distributions", "1", "--out", "x"],
        [
            "run",
            "--mode",
            "clone",
            "--entrant",
            "a=baseline:expert",
            "--entrant",
            "b=baseline:greedy",
            "--distributions",
            "1",
            "--out",
            "x",
        ],
        [
            "run",
            "--mode",
            "clone",
            "--entrant",
            "a=package:missing.asso",
            "--entrant",
            "b=baseline:greedy",
            "--distributions",
            "1",
            "--out",
            "x",
        ],
        ["verify", "missing.json"],
        [
            "plan",
            "--mode",
            "clone",
            "--entrant",
            "a=baseline:greedy",
            "--entrant",
            "b=baseline:random",
            "--distributions",
            "1",
            "--key",
            "k",
            "--pilot",
            "missing.json",
            "--ledger",
            "l",
            "--out",
            "p",
        ],
    ],
)
def test_refusals_exit_one(
    argv: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(argv) == 1


@pytest.mark.parametrize("argv", [[], ["run"], ["frobnicate"]])
def test_usage_errors_exit_two(argv: list[str]) -> None:
    assert main(argv) == 2


# -- layering -------------------------------------------------------------------

ALLOWED_ASSO = ("asso.engine", "asso.protocol", "asso.sdk", "asso.runtime")


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def test_bench_imports_only_lower_layers_and_stdlib() -> None:
    files = sorted((SRC / "bench").glob("*.py"))
    assert len(files) >= 9
    for path in files:
        for name in _imports(path):
            root = name.split(".")[0]
            if root == "asso":
                assert name.startswith(ALLOWED_ASSO), f"{path.name} imports {name}"
            else:
                assert root in sys.stdlib_module_names, f"{path.name} imports {name}"


def test_no_other_package_imports_the_bench() -> None:
    for package in ("engine", "protocol", "sdk", "runtime", "lab"):
        for path in sorted((SRC / package).rglob("*.py")):
            offenders = {
                n for n in _imports(path) if n == "asso.bench" or n.startswith("asso.bench.")
            }
            assert not offenders, f"{path.relative_to(SRC)} imports {sorted(offenders)}"
