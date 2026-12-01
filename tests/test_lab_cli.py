"""P07 — lab CLI (``python -m asso.lab``) end-to-end and argument validation."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from asso.lab import ImitationDataset
from asso.lab.__main__ import main


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = main(list(argv))
    captured = capsys.readouterr()
    if code == 0:
        return code, json.loads(captured.out)
    return code, {"stderr": captured.err}


def test_cli_generate_train_export_compare_end_to_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset_path = tmp_path / "dataset.assodset"
    model_path = tmp_path / "model.asso"
    compare_path = tmp_path / "compare.json"

    code, summary = _run(
        capsys,
        "generate",
        "--out",
        str(dataset_path),
        "--hands",
        "6",
        "--seed",
        "500",
        "--teacher",
        "classic",
    )
    assert code == 0
    assert summary["hands"] == 6
    assert summary["teacher"] == "classic"
    assert len(summary["digest"]) == 64
    assert dataset_path.is_file()
    dataset = ImitationDataset.load(dataset_path)
    assert dataset.digest() == summary["digest"]

    code, summary = _run(
        capsys,
        "train",
        "--data",
        str(dataset_path),
        "--backend",
        "numpy",
        "--name",
        "e2e-mlp",
        "--out-model",
        str(model_path),
        "--hidden",
        "16",
        "8",
        "--epochs",
        "3",
        "--batch",
        "32",
        "--lr",
        "0.3",
        "--time-budget",
        "120",
    )
    assert code == 0
    assert summary["backend"] == "numpy"
    assert summary["epochs_run"] == 3
    assert summary["dataset_sha256"] == dataset.digest()
    assert summary["val_hands"] >= 1
    assert summary["final_val_loss"] is not None
    assert Path(summary["log_path"]).is_file()
    assert Path(summary["model_path"]).is_file()
    assert len(summary["model_sha256"]) == 64
    log = json.loads(Path(summary["log_path"]).read_text(encoding="utf-8"))
    assert log["digest"] == summary["run_sha256"]
    assert log["trainer"] == "numpy"
    assert len(log["epochs"]) == 3
    assert log["split"]["train_hand_keys"] and log["split"]["val_hand_keys"]
    assert set(log["split"]["train_hand_keys"]).isdisjoint(log["split"]["val_hand_keys"])

    code, summary = _run(
        capsys,
        "compare",
        "--model",
        str(model_path),
        "--against",
        "random",
        "--seeds",
        "2",
        "--seed-base",
        "0",
        "--diagnostic",  # explicit opt-in: strict is the default (review B2)
        "--out",
        str(compare_path),
    )
    assert code == 0
    assert summary["hands_played"] == 4  # 2 seeds x 2 orientations
    assert summary["wins_a"] + summary["draws"] + summary["wins_b"] == 4
    assert len(summary["digest"]) == 64
    execution = summary["execution"]
    assert execution["isolation_mode"] == "diagnostic"
    assert execution["certified"] is False
    assert execution["backend"] == "onnx"
    assert execution["decision_ms"] >= 1
    assert execution["worker_pid"] != os.getpid()
    assert compare_path.is_file()
    recorded = json.loads(compare_path.read_text(encoding="utf-8"))
    assert recorded["paired"]["summary"]["hands_played"] == 4
    assert recorded["execution"]["isolation_mode"] == "diagnostic"
    assert "P10" in recorded["note"]


def test_cli_compare_numpy_backend_and_budget_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review B2: the CLI exposes backend and a tighten-only budget override."""
    dataset_path = tmp_path / "dataset.assodset"
    model_path = tmp_path / "model.asso"
    _run(capsys, "generate", "--out", str(dataset_path), "--hands", "4", "--seed", "11")
    _run(
        capsys,
        "train",
        "--data",
        str(dataset_path),
        "--out-model",
        str(model_path),
        "--hidden",
        "8",
        "--epochs",
        "1",
    )
    code, summary = _run(
        capsys,
        "compare",
        "--model",
        str(model_path),
        "--seeds",
        "1",
        "--backend",
        "numpy",
        "--timeout-ms",
        "50",
        "--diagnostic",
    )
    assert code == 0
    assert summary["execution"]["backend"] == "numpy"
    assert summary["execution"]["decision_ms"] == 50
    assert summary["execution"]["budget_sources"]["decision_ms"] == "override"
    # a relaxing override is refused
    code, payload = _run(
        capsys,
        "compare",
        "--model",
        str(model_path),
        "--seeds",
        "1",
        "--timeout-ms",
        "1000",
        "--diagnostic",
    )
    assert code == 1
    assert "relax" in payload["stderr"]


@pytest.mark.skipif(sys.platform == "linux", reason="strict containment is Linux-only")
def test_cli_compare_strict_is_the_default_and_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review B2: no silent downgrade — strict is the default and fails closed."""
    dataset_path = tmp_path / "dataset.assodset"
    model_path = tmp_path / "model.asso"
    _run(capsys, "generate", "--out", str(dataset_path), "--hands", "2", "--seed", "21")
    _run(
        capsys,
        "train",
        "--data",
        str(dataset_path),
        "--out-model",
        str(model_path),
        "--hidden",
        "8",
        "--epochs",
        "1",
    )
    code, payload = _run(capsys, "compare", "--model", str(model_path), "--seeds", "1")
    assert code == 1
    assert "isolation" in payload["stderr"].lower()


def test_cli_train_writes_a_reproducible_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Same dataset + config -> byte-identical .asso and identical run digest."""
    dataset_path = tmp_path / "dataset.assodset"
    _run(capsys, "generate", "--out", str(dataset_path), "--hands", "4", "--seed", "900")
    capsys.readouterr()
    args = [
        "train",
        "--data",
        str(dataset_path),
        "--out-model",
        str(tmp_path / "m.asso"),
        "--hidden",
        "8",
        "--epochs",
        "2",
        "--seed",
        "3",
    ]
    first = main(args)
    first_summary = json.loads(capsys.readouterr().out)
    second = main(args)
    second_summary = json.loads(capsys.readouterr().out)
    assert first == 0 and second == 0
    assert first_summary["run_sha256"] == second_summary["run_sha256"]
    assert first_summary["model_sha256"] == second_summary["model_sha256"]


def test_cli_train_rejects_missing_dataset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, payload = _run(
        capsys,
        "train",
        "--data",
        str(tmp_path / "missing.assodset"),
        "--out-model",
        str(tmp_path / "m.asso"),
    )
    assert code == 1
    assert "error" in payload["stderr"].lower()


def test_cli_rejects_bad_arguments(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "d.assodset"
    with pytest.raises(SystemExit) as excinfo:
        main(["generate", "--out", str(out), "--teacher", "unknown"])
    assert excinfo.value.code == 2
    capsys.readouterr()
    code = main(["generate", "--out", str(out), "--hands", "0"])
    captured = capsys.readouterr()
    assert code == 1
    assert "hands" in captured.err
    code = main(["generate", "--out", str(out), "--hands", "2", "--seed", "-1"])
    assert code == 1
    capsys.readouterr()
    code = main(
        [
            "train",
            "--data",
            str(out),
            "--out-model",
            str(tmp_path / "m.asso"),
            "--epochs",
            "0",
        ]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "epochs" in captured.err
    capsys.readouterr()
    code = main(["compare", "--model", str(tmp_path / "nope.asso"), "--seeds", "1"])
    captured = capsys.readouterr()
    assert code == 1
    code = main(["compare", "--model", str(tmp_path / "nope.asso"), "--seeds", "0"])
    captured = capsys.readouterr()
    assert code == 1
    assert "seeds" in captured.err


def test_cli_compare_rejects_unknown_opponent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = tmp_path / "model.asso"
    model.write_bytes(b"junk")
    capsys.readouterr()
    with pytest.raises(SystemExit) as excinfo:
        main(["compare", "--model", str(model), "--against", "unknown"])
    assert excinfo.value.code == 2
