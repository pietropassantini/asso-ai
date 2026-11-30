"""P07 — optional PyTorch trainer: parity, export, determinism (lab extra)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip(
    "torch",
    reason="the PyTorch trainer needs the optional 'lab' extra "
    '(pip install "asso[lab]" --extra-index-url https://download.pytorch.org/whl/cpu)',
)

import torch

from asso.lab import (
    TORCH_TRAINER_VERSION,
    DatasetConfig,
    ImitationDataset,
    TorchUnavailable,
    TrainConfig,
    export_package,
    generate_dataset,
    train_torch,
    trusted_teaching_agent_factory,
)
from asso.lab.dataset import flatten_samples
from asso.lab.numpy_net import MlpSpec, NumPyMlp
from asso.lab.torch_train import layers_from_torch, torch_mlp_from_layers
from asso.runtime import PARITY_ATOL, PARITY_RTOL
from asso.sdk import check_agent

TINY = DatasetConfig(seeds=(0, 1, 2, 3, 4, 5))
TINY_DATASET: ImitationDataset | None = None


def tiny_dataset() -> ImitationDataset:
    global TINY_DATASET
    if TINY_DATASET is None:
        TINY_DATASET = generate_dataset(TINY)
    return TINY_DATASET


def tiny_config(**overrides: Any) -> TrainConfig:
    defaults: dict[str, Any] = {
        "hidden": (16, 8),
        "epochs": 2,
        "learning_rate": 0.01,
        "batch_decisions": 32,
        "seed": 5,
        "val_fraction": 0.25,
        "split_seed": 0,
        "time_budget_s": 120.0,
    }
    defaults.update(overrides)
    return TrainConfig(**defaults)


def test_torch_mlp_forward_matches_numpy_with_same_weights() -> None:
    result = train_torch(tiny_dataset(), tiny_config())
    spec = MlpSpec(hidden=result.config.hidden, activation=result.config.activation)
    net = NumPyMlp(result.layers, spec)
    module = torch_mlp_from_layers(result.layers, spec)
    rows, _offsets, _targets = flatten_samples(tiny_dataset().samples[:10])
    reference = net.forward(rows)
    torch_scores = module.forward(torch.from_numpy(rows)).detach().numpy()
    assert np.allclose(torch_scores, reference, atol=PARITY_ATOL, rtol=PARITY_RTOL)


def test_layers_roundtrip_torch_numpy_is_lossless() -> None:
    result = train_torch(tiny_dataset(), tiny_config())
    spec = MlpSpec(hidden=result.config.hidden, activation=result.config.activation)
    module = torch_mlp_from_layers(result.layers, spec)
    back = layers_from_torch(module)
    assert len(back) == len(result.layers)
    for (w1, b1), (w2, b2) in zip(result.layers, back, strict=True):
        assert np.array_equal(w1, w2)
        assert np.array_equal(b1, b2)


def test_train_torch_runs_and_records_metrics() -> None:
    result = train_torch(tiny_dataset(), tiny_config())
    assert result.trainer == "torch"
    assert result.trainer_version == TORCH_TRAINER_VERSION
    assert result.epochs_run == 2
    assert result.final_val_loss is not None
    assert 0.0 <= result.final_val_loss < 10.0
    assert 0.0 <= (result.final_val_accuracy or 0.0) <= 1.0
    assert set(result.train_hand_keys).isdisjoint(result.val_hand_keys)


def test_train_torch_is_deterministic_in_process() -> None:
    first = train_torch(tiny_dataset(), tiny_config())
    second = train_torch(tiny_dataset(), tiny_config())
    assert first.digest() == second.digest()
    assert first.weights_sha256 == second.weights_sha256


def test_exported_torch_model_plays_legally() -> None:
    result = train_torch(tiny_dataset(), tiny_config())
    data = export_package(result, name="tiny-torch-mlp")
    factory = trusted_teaching_agent_factory(data)
    report = check_agent(
        factory, seeds=range(2), require_deterministic=True, require_stateless=True
    )
    assert report.passed, report.failures


def test_train_torch_wrapper_reports_a_friendly_error_without_torch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ``sys.modules["torch"] = None`` makes ``import torch`` raise ImportError
    # ("import halted") without uninstalling anything; the wrapper must turn
    # that into TorchUnavailable with the documented install hint.
    monkeypatch.delitem(sys.modules, "asso.lab.torch_train", raising=False)
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(TorchUnavailable) as excinfo:
        train_torch(tiny_dataset(), tiny_config())
    assert "asso[lab]" in str(excinfo.value)
    assert "download.pytorch.org" in str(excinfo.value)


def test_cli_train_torch_backend(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI torch backend trains, exports a valid .asso and logs the run."""
    from asso.lab.__main__ import main
    from asso.runtime import load_package

    dataset_path = tmp_path / "dataset.assodset"
    model_path = tmp_path / "torch-model.asso"
    main(["generate", "--out", str(dataset_path), "--hands", "4", "--seed", "700"])
    capsys.readouterr()
    code = main(
        [
            "train",
            "--data",
            str(dataset_path),
            "--backend",
            "torch",
            "--name",
            "torch-mlp",
            "--out-model",
            str(model_path),
            "--hidden",
            "8",
            "--epochs",
            "1",
            "--lr",
            "0.01",
            "--batch",
            "16",
        ]
    )
    summary = json.loads(capsys.readouterr().out)
    assert code == 0
    assert summary["backend"] == "torch"
    assert summary["epochs_run"] == 1
    assert model_path.is_file()
    package = load_package(model_path.read_bytes())
    assert package.manifest.declared["trainer"] == "torch"


def test_cli_torch_unavailable_is_a_clean_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without torch, ``--backend torch`` exits 1 with the install hint."""
    from asso.lab.__main__ import main

    dataset_path = tmp_path / "dataset.assodset"
    main(["generate", "--out", str(dataset_path), "--hands", "2"])
    capsys.readouterr()

    monkeypatch.delitem(sys.modules, "asso.lab.torch_train", raising=False)
    monkeypatch.setitem(sys.modules, "torch", None)
    code = main(
        [
            "train",
            "--data",
            str(dataset_path),
            "--backend",
            "torch",
            "--out-model",
            str(tmp_path / "m.asso"),
        ]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "asso[lab]" in captured.err
