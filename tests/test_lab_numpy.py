"""P07 — didactic NumPy network, training, gradient check and .asso export."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any, cast

import numpy as np
import pytest

from asso.lab import (
    DatasetConfig,
    ImitationDataset,
    LabError,
    TrainConfig,
    TrainingError,
    TrainResult,
    declared_metadata,
    export_package,
    generate_dataset,
    model_card,
    train_numpy,
    trusted_teaching_agent_factory,
    weights_digest,
)
from asso.lab.dataset import flatten_samples
from asso.lab.numpy_net import (
    ACTIVATIONS,
    MlpSpec,
    NumPyMlp,
    cross_entropy,
    initialize_layers,
    segment_argmax_matches,
    segment_softmax,
)
from asso.lab.train import NUMPY_TRAINER_VERSION
from asso.runtime import (
    PARITY_ATOL,
    PARITY_RTOL,
    ManifestError,
    NumpyBackend,
    OnnxBackend,
    load_model,
    load_package,
    mlp_model,
    model_bytes,
)
from asso.sdk import check_agent

TINY = DatasetConfig(seeds=(0, 1, 2, 3, 4, 5, 6, 7))
TINY_DATASET: ImitationDataset | None = None  # populated lazily (~1.5 s)


def tiny_dataset() -> ImitationDataset:
    global TINY_DATASET
    if TINY_DATASET is None:
        TINY_DATASET = generate_dataset(TINY)
    return TINY_DATASET


def tiny_config(**overrides: Any) -> TrainConfig:
    defaults: dict[str, Any] = {
        "hidden": (16, 8),
        "epochs": 6,
        "learning_rate": 0.3,
        "batch_decisions": 32,
        "seed": 7,
        "val_fraction": 0.25,
        "split_seed": 0,
        "time_budget_s": 120.0,
    }
    defaults.update(overrides)
    return TrainConfig(**defaults)


# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------


def test_spec_validation_and_layer_sizes() -> None:
    spec = MlpSpec(hidden=(16, 8))
    assert spec.layer_sizes == (257, 16, 8, 1)
    assert spec.activation == "relu"
    with pytest.raises(TrainingError):
        MlpSpec(hidden=())
    with pytest.raises(TrainingError):
        MlpSpec(hidden=(0,))
    with pytest.raises(TrainingError):
        MlpSpec(hidden=(16, 8), activation=cast(Any, "gelu"))
    with pytest.raises(TrainingError):
        MlpSpec(hidden=(16,), input_dim=0)


def test_initialization_is_seeded_and_stable() -> None:
    spec = MlpSpec(hidden=(16, 8))
    first = initialize_layers(spec, seed=3)
    second = initialize_layers(spec, seed=3)
    other = initialize_layers(spec, seed=4)
    assert weights_digest(first) == weights_digest(second)
    assert weights_digest(first) != weights_digest(other)
    for weight, bias in first:
        assert weight.dtype == np.float32
        assert np.all(bias == 0.0)


def test_forward_shapes_and_finiteness() -> None:
    for activation in ACTIVATIONS:
        spec = MlpSpec(hidden=(16, 8), activation=activation)
        net = NumPyMlp.initialize(spec, seed=1)
        rows = np.asarray(
            np.random.Generator(np.random.PCG64(2)).normal(size=(7, 257)), dtype=np.float32
        )
        scores = net.forward(rows)
        assert scores.shape == (7,)
        assert scores.dtype == np.float32
        assert np.all(np.isfinite(scores))
    with pytest.raises(TrainingError):
        net = NumPyMlp.initialize(MlpSpec(hidden=(4,)), seed=1)
        net.forward(np.zeros((3, 25), dtype=np.float32))


def test_segment_softmax_and_cross_entropy_math() -> None:
    scores = np.asarray([0.0, 1.0, 0.0, 2.0], dtype=np.float32)
    offsets = np.asarray([0, 2, 4], dtype=np.int64)
    targets = np.asarray([1, 1], dtype=np.int64)
    probs = segment_softmax(scores, offsets)
    expected = np.exp([0, 1]) / np.exp([0, 1]).sum()
    assert np.allclose(probs[:2], expected)
    expected2 = np.exp([0.0, 2.0]) / np.exp([0.0, 2.0]).sum()
    assert np.allclose(probs[2:], expected2)
    assert cross_entropy(scores, offsets, targets) == pytest.approx(
        float(-(np.log(expected[1]) + np.log(expected2[1])) / 2), rel=1e-6
    )
    assert segment_argmax_matches(scores, offsets, targets).tolist() == [True, True]
    assert segment_argmax_matches(scores, offsets, np.asarray([0, 0], dtype=np.int64)).tolist() == [
        False,
        False,
    ]


def test_segment_softmax_tie_break_is_first_max() -> None:
    scores = np.asarray([5.0, 5.0, 5.0], dtype=np.float32)
    offsets = np.asarray([0, 3], dtype=np.int64)
    matches = segment_argmax_matches(scores, offsets, np.asarray([0], dtype=np.int64))
    assert matches.tolist() == [True]  # first maximal score wins
    matches = segment_argmax_matches(scores, offsets, np.asarray([1], dtype=np.int64))
    assert matches.tolist() == [False]


def test_gradient_check_with_finite_differences() -> None:
    """Day-4 checkpoint: analytic gradients vs central differences (float32).

    The perturbation (h = 0.05) and tolerances are documented for float32
    arithmetic: the loss is O(1), the difference quotient is exact to ~1e-3.
    """
    rng = np.random.Generator(np.random.PCG64(42))
    spec = MlpSpec(hidden=(4,), activation="tanh")
    net = NumPyMlp.initialize(spec, seed=42)
    rows = rng.normal(size=(6, 257)).astype(np.float32)
    counts = [3, 1, 2]
    offsets = np.asarray([0, *np.cumsum(counts)], dtype=np.int64)
    targets = np.asarray([2, 0, 1], dtype=np.int64)

    def loss_of(net: NumPyMlp) -> float:
        loss, _grads = net.loss_and_grad(rows, offsets, targets)
        return loss

    _, grads = net.loss_and_grad(rows, offsets, targets)
    h = np.float32(0.05)
    checked = 0
    for layer_index, (d_weight, _d_bias) in enumerate(grads):
        weight = net._layers[layer_index][0]
        for probe in ((0, 0), (0, 1), (1, 0)):
            if probe[0] >= weight.shape[0] or probe[1] >= weight.shape[1]:
                continue
            original = weight[probe]
            weight[probe] = original + h
            plus = loss_of(net)
            weight[probe] = original - h
            minus = loss_of(net)
            weight[probe] = original
            numeric = (plus - minus) / (2.0 * h)
            analytic = float(d_weight[probe])
            assert analytic == pytest.approx(numeric, rel=5e-2, abs=2e-4), (
                f"layer {layer_index} probe {probe}: analytic {analytic} vs numeric {numeric}"
            )
            checked += 1
    assert checked == 5  # 3 probes on W1 [257, 4] + 2 on W2 [4, 1]


def test_apply_gradients_rejects_bad_input() -> None:
    spec = MlpSpec(hidden=(4,))
    net = NumPyMlp.initialize(spec, seed=0)
    grads = [(np.zeros((257, 4), np.float32), np.zeros((4,), np.float32))]
    with pytest.raises(TrainingError):
        net.apply_gradients(grads, 0.0)
    with pytest.raises(TrainingError):
        net.apply_gradients(grads, float("nan"))
    with pytest.raises(TrainingError):
        net.apply_gradients(grads[:0], 0.1)
    bad = [(np.zeros((3, 3), np.float32), np.zeros((4,), np.float32))]
    with pytest.raises(TrainingError):
        net.apply_gradients(bad, 0.1)


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------


def test_train_numpy_reduces_loss_and_records_metrics() -> None:
    dataset = tiny_dataset()
    result = train_numpy(dataset, tiny_config())
    assert result.trainer == "numpy"
    assert result.trainer_version == NUMPY_TRAINER_VERSION
    assert result.dataset_digest == dataset.digest()
    assert result.epochs_run == 6
    assert not result.stopped_early
    assert result.epochs[0].epoch == 1
    assert result.final_train_loss is not None
    assert result.final_val_loss is not None
    assert result.final_val_loss < result.epochs[0].val_loss
    assert result.final_train_loss < result.epochs[0].train_loss
    assert 0.0 <= (result.final_val_accuracy or 0.0) <= 1.0
    # zero hand overlap recorded in the run
    assert set(result.train_hand_keys).isdisjoint(result.val_hand_keys)
    assert set(result.train_hand_keys) | set(result.val_hand_keys) == set(dataset.hand_keys)


def test_train_numpy_is_deterministic_in_process() -> None:
    dataset = tiny_dataset()
    first = train_numpy(dataset, tiny_config())
    second = train_numpy(dataset, tiny_config())
    assert first.digest() == second.digest()
    assert first.weights_sha256 == second.weights_sha256
    assert first.epochs == second.epochs


def test_train_numpy_respects_the_time_budget() -> None:
    dataset = tiny_dataset()
    result = train_numpy(dataset, tiny_config(epochs=50, time_budget_s=1e-9))
    assert result.stopped_early
    assert result.epochs_run <= 1
    assert result.elapsed_s >= 0.0


def test_train_config_validation_rejects_bad_values() -> None:
    with pytest.raises(TrainingError):
        tiny_config(epochs=0)
    with pytest.raises(TrainingError):
        tiny_config(batch_decisions=0)
    with pytest.raises(TrainingError):
        tiny_config(learning_rate=0.0)
    with pytest.raises(TrainingError):
        tiny_config(learning_rate=float("nan"))
    with pytest.raises(TrainingError):
        tiny_config(hidden=())
    with pytest.raises(TrainingError):
        tiny_config(hidden=(16, 0))
    with pytest.raises(TrainingError):
        tiny_config(val_fraction=0.0)
    with pytest.raises(TrainingError):
        tiny_config(val_fraction=1.0)
    with pytest.raises(TrainingError):
        tiny_config(split_seed=-1)
    with pytest.raises(TrainingError):
        tiny_config(time_budget_s=0)
    with pytest.raises(TrainingError):
        tiny_config(seed=-3)


def test_train_result_digest_excludes_environment_and_timing() -> None:
    """Review N1: the digest pins numbers, not the machine that made them."""
    result = train_numpy(tiny_dataset(), tiny_config())
    payload = result.to_dict()
    assert {"elapsed_s", "stopped_early", "environment"} <= set(payload)
    assert result.digest() == result.digest()  # stable
    tampered = {
        **payload,
        "elapsed_s": payload["elapsed_s"] + 999.0,
        "stopped_early": not payload["stopped_early"],
        "environment": {**payload["environment"], "machine": "some-other-box"},
    }
    filtered = {
        k: v for k, v in tampered.items() if k not in ("elapsed_s", "stopped_early", "environment")
    }
    text = json.dumps(filtered, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == result.digest()
    # and a result carrying a different environment fingerprint keeps its digest
    other_env = dataclasses.replace(result, environment=(("machine", "elsewhere"),))
    assert other_env.digest() == result.digest()
    assert other_env.to_dict()["environment"] == {"machine": "elsewhere"}


def test_train_result_records_deal_ids_and_environment() -> None:
    """Review B1/N1: the run log proves split disjointness and the environment."""
    dataset = tiny_dataset()
    result = train_numpy(dataset, tiny_config())
    assert result.train_deal_ids and result.val_deal_ids
    assert set(result.train_deal_ids).isdisjoint(result.val_deal_ids)
    assert set(result.train_deal_ids) | set(result.val_deal_ids) == set(dataset.deal_ids)
    log = result.to_dict()
    assert log["split"]["train_deal_ids"] == list(result.train_deal_ids)
    assert log["split"]["val_deal_ids"] == list(result.val_deal_ids)
    environment = log["environment"]
    assert environment["python"] and environment["numpy"]
    assert "platform" in environment
    # a split that shares a deal is impossible to record (defence in depth)
    shared = (result.train_deal_ids[0],)
    with pytest.raises(TrainingError, match="shares"):
        dataclasses.replace(result, val_deal_ids=shared)


def test_layers_returns_detached_copies() -> None:
    """Review N2: a snapshot must not alias the live parameters."""
    spec = MlpSpec(hidden=(4,))
    net = NumPyMlp.initialize(spec, seed=0)
    snapshot_a = net.layers()
    snapshot_b = net.layers()
    assert not np.shares_memory(snapshot_a[0][0], snapshot_b[0][0])
    before = net.forward(np.ones((2, 257), dtype=np.float32)).copy()
    snapshot_a[0][0][:] = np.float32(0.0)  # mutate the snapshot only
    after = net.forward(np.ones((2, 257), dtype=np.float32))
    assert np.array_equal(before, after)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def _tiny_trained() -> tuple[ImitationDataset, TrainResult]:
    dataset = tiny_dataset()
    return dataset, train_numpy(dataset, tiny_config())


def test_forward_matches_builder_graph_within_parity() -> None:
    dataset, result = _tiny_trained()
    spec = MlpSpec(hidden=result.config.hidden, activation=result.config.activation)
    net = NumPyMlp(result.layers, spec)
    rows, _offsets, _targets = flatten_samples(dataset.samples[:12])
    reference = net.forward(rows)
    model = mlp_model(result.layers, activation=result.config.activation)
    for backend in (
        NumpyBackend(model),
        OnnxBackend(model_bytes(model)),
    ):
        scores = backend.score(np.ascontiguousarray(rows))
        assert np.allclose(scores, reference, atol=PARITY_ATOL, rtol=PARITY_RTOL), backend.name


def test_exported_package_is_valid_and_reproducible() -> None:
    dataset, result = _tiny_trained()
    data = export_package(result, name="tiny-mlp")
    again = export_package(result, name="tiny-mlp")
    assert data == again  # deterministic bytes for the same weights
    package = load_package(data)
    assert package.manifest.name == "tiny-mlp"
    assert package.manifest.declared["trainer"] == "numpy"
    assert package.manifest.declared["dataset_sha256"] == dataset.digest()
    graph_model = load_model(package.model_bytes)
    scores = NumpyBackend(graph_model).score(
        np.ascontiguousarray(flatten_samples(dataset.samples[:5])[0])
    )
    assert np.all(np.isfinite(scores))


def test_export_rejects_bad_names() -> None:
    _dataset, result = _tiny_trained()
    with pytest.raises(ValueError):
        export_package(result, name="")
    with pytest.raises(ManifestError):
        export_package(result, name="not a valid name!")


def test_model_card_records_provenance_and_disclaimers() -> None:
    _dataset, result = _tiny_trained()
    text = model_card(result, name="tiny-mlp")
    assert "# tiny-mlp" in text
    assert NUMPY_TRAINER_VERSION in text
    assert "Dataset digest" in text
    assert "not a" in text and "certified result" in text
    assert "zero hand overlap" in text
    assert "val accuracy" in text
    extended = model_card(result, name="tiny-mlp", extra="Extra note")
    assert "Extra note" in extended


def test_exported_model_plays_legally_on_every_seat() -> None:
    """CP07: the exported model plays complete hands without violations."""
    _dataset, result = _tiny_trained()
    data = export_package(result, name="tiny-mlp")
    factory = trusted_teaching_agent_factory(data)
    report = check_agent(
        factory,
        seeds=range(4),
        require_deterministic=True,
        require_stateless=True,
    )
    assert report.passed, report.failures
    assert report.hands_played == 4
    assert report.decisions == 4 * 40


def test_declared_metadata_stays_within_the_manifest_limit() -> None:
    _dataset, result = _tiny_trained()
    metadata = declared_metadata(result)
    assert len(metadata) <= 32
    assert all(isinstance(value, str | int | float | bool) for value in metadata.values())
    assert metadata["epochs_run"] == result.epochs_run


def test_lab_error_hierarchy() -> None:
    assert issubclass(TrainingError, LabError)
    assert issubclass(TrainingError, Exception)
