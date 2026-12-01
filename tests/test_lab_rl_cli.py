"""P08 — ``python -m asso.lab rl`` end-to-end and the contained comparison of a DQN."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from asso.lab import DqnConfig, development_comparison, export_dqn_package, train_dqn
from asso.lab.__main__ import main
from asso.runtime import load_package

TINY = [
    "--episodes",
    "3",
    "--buffer",
    "64",
    "--warmup",
    "16",
    "--batch",
    "8",
    "--updates",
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


def test_cli_rl_trains_exports_and_logs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    model = tmp_path / "dqn.asso"
    code, summary = _run(capsys, "rl", "--out-model", str(model), "--name", "dqn-cli", *TINY)
    assert code == 0
    assert summary["command"] == "rl"
    assert summary["trainer_version"] == "asso-dqn-0.1.0"
    assert summary["episodes_run"] == 3
    assert summary["initial_eval_mean_diff"] is not None
    assert "no improvement is claimed" in summary["note"]
    package = load_package(model.read_bytes())
    assert package.manifest.name == "dqn-cli"
    log = json.loads(Path(summary["log_path"]).read_text(encoding="utf-8"))
    assert log["digest"] == summary["run_sha256"]
    assert [e["episode"] for e in log["evaluations"]] == [0, 2, 3]
    assert log["reward_version"] == "asso-team-reward-0.1.0"
    # same command, same numbers (timings excluded from the digest)
    model2 = tmp_path / "dqn2.asso"
    code, again = _run(capsys, "rl", "--out-model", str(model2), "--name", "dqn-cli", *TINY)
    assert code == 0
    assert again["run_sha256"] == summary["run_sha256"]
    assert model2.read_bytes() == model.read_bytes()


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        (["--eval-seeds", "0"], 1),
        (["--gamma", "0"], 1),
        (["--eval-seed-base", "10000", "--eval-seeds", "2"], 1),  # overlaps training deals
        (["--episodes", "0"], 1),
    ],
)
def test_cli_rl_rejects_invalid_configs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str], expected: int
) -> None:
    code, out = _run(capsys, "rl", "--out-model", str(tmp_path / "m.asso"), *TINY, *extra)
    assert code == expected
    assert out["stderr"].startswith("error:")
    assert not (tmp_path / "m.asso").exists()


def test_cli_rl_usage_errors_exit_2(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as info:
        main(["rl", "--out-model", str(tmp_path / "m.asso"), "--opponent", "expert"])
    assert info.value.code == 2


def test_dqn_model_runs_in_the_contained_comparison() -> None:
    result = train_dqn(
        DqnConfig(
            episodes=2,
            buffer_capacity=64,
            warmup_transitions=16,
            batch_transitions=8,
            updates_per_episode=1,
            eval_every=5,
            eval_seeds=(500,),
            hidden=(8,),
        )
    )
    data = export_dqn_package(result, name="dqn-contained")
    contained = development_comparison(data, "classic", seeds=[0], strict=False, backend="numpy")
    assert contained.hands_played == 2
    assert contained.execution.isolation_mode == "diagnostic"
    assert not contained.execution.certified
    assert contained.execution.worker_pid not in (None, os.getpid())
