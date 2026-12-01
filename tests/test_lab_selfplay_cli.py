"""P09 — ``python -m asso.lab selfplay`` end-to-end and argument validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from asso.lab.__main__ import main
from asso.runtime import load_package
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import MEMORY_ENCODER_ID

TINY = [
    "--episodes",
    "3",
    "--checkpoint-every",
    "2",
    "--pool-size",
    "1",
    "--eval-every",
    "2",
    "--eval-seeds",
    "1",
    "--hidden",
    "8",
]


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = main(list(argv))
    captured = capsys.readouterr()
    if code == 0:
        return code, json.loads(captured.out)
    return code, {"stderr": captured.err}


@pytest.mark.parametrize(("memory", "encoder"), [("on", MEMORY_ENCODER_ID), ("off", ENCODER_ID)])
def test_cli_selfplay_trains_and_exports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], memory: str, encoder: str
) -> None:
    model = tmp_path / "zero.asso"
    code, summary = _run(capsys, "selfplay", "--out-model", str(model), "--memory", memory, *TINY)
    assert code == 0, summary
    assert summary["encoder"] == encoder
    assert summary["checkpoints"] == [2]
    assert summary["episodes_run"] == 3
    assert "no improvement is claimed" in summary["note"]
    assert load_package(model.read_bytes()).pipeline.encoder == encoder
    log = json.loads(Path(summary["log_path"]).read_text(encoding="utf-8"))
    assert log["digest"] == summary["run_sha256"]


@pytest.mark.parametrize(
    "extra",
    [
        ["--eval-seeds", "0"],
        ["--pool-size", "0"],
        ["--partners", "checkpoint"],
        ["--eval-seed-base", "20000"],
    ],
)
def test_cli_selfplay_rejects_invalid_configs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    code, out = _run(capsys, "selfplay", "--out-model", str(tmp_path / "m.asso"), *TINY, *extra)
    assert code == 1
    assert out["stderr"].startswith("error:")
    assert not (tmp_path / "m.asso").exists()


def test_cli_selfplay_usage_errors_exit_2(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as info:
        main(["selfplay", "--out-model", str(tmp_path / "m.asso"), "--partners", "expert"])
    assert info.value.code == 2
