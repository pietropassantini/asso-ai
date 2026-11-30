"""P05 — NumPy/ONNX parity (CP05 FP32 tolerance), NaN/shape checks, selection."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from asso.runtime import (
    PARITY_ATOL,
    PARITY_RTOL,
    InferenceError,
    NumpyBackend,
    OnnxBackend,
    check_graph,
    check_rows,
    check_scores,
    load_package,
    model_bytes,
    parity,
    random_mlp,
    select_index,
    smoke_observations,
)
from asso.runtime.pipeline import AffineOp, SelectOp, pipeline_from_ops
from tests.runtime_support import all_ops_model, demo_package, overflow_model


def _features(seed: int, rows: int = 64, dim: int = 257) -> np.ndarray[Any, np.dtype[np.float32]]:
    generator = np.random.Generator(np.random.PCG64(seed))
    return (generator.random((rows, dim)) * 2.0 - 1.0).astype(np.float32)


def _assert_parity(a: np.ndarray[Any, Any], b: np.ndarray[Any, Any]) -> None:
    a64, b64 = a.astype(np.float64), b.astype(np.float64)
    assert np.all(np.abs(a64 - b64) <= PARITY_ATOL + PARITY_RTOL * np.abs(b64))


def test_tolerance_constants_match_cp05() -> None:
    assert PARITY_ATOL == 1e-5
    assert PARITY_RTOL == 1e-4


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("activation", ["relu", "tanh", "sigmoid", "leaky_relu"])
def test_numpy_onnx_parity_random_mlps(seed: int, activation: Any) -> None:
    model = random_mlp(seed, hidden=(64, 32), activation=activation, output_rank=1 + seed % 2)
    check_graph(model, input_dim=257)
    rows = _features(seed + 100)
    a = NumpyBackend(model).score(rows)
    b = OnnxBackend(model_bytes(model)).score(rows)
    assert a.shape == b.shape == (64,)
    _assert_parity(a, b)


def test_parity_every_allowed_operator() -> None:
    model = all_ops_model()
    ops = {node.op_type for node in model.graph.node}
    from asso.runtime import ALLOWED_OPS

    assert ops == ALLOWED_OPS
    check_graph(model, input_dim=257)
    rows = _features(5, rows=33)
    _assert_parity(NumpyBackend(model).score(rows), OnnxBackend(model_bytes(model)).score(rows))


def test_parity_on_real_observations_of_a_package() -> None:
    package = load_package(demo_package(2))
    report = parity(package, smoke_observations(seed=11, hands=2))
    assert report.within_tolerance
    assert report.observations == 80
    assert report.rows >= 80
    assert report.max_abs_diff <= PARITY_ATOL


def test_parity_with_declarative_pipeline() -> None:
    pipeline = pipeline_from_ops(
        [
            AffineOp(tuple(2.0 for _ in range(257)), tuple(-0.5 for _ in range(257))),
            SelectOp(tuple(range(0, 257, 2))),
        ]
    )
    package = load_package(demo_package(4, pipeline=pipeline))
    assert package.pipeline.dim == 129
    assert parity(package, smoke_observations(seed=1, hands=1)).within_tolerance


def test_batch_size_one_and_large_batch() -> None:
    model = random_mlp(9)
    numpy_backend, onnx_backend = NumpyBackend(model), OnnxBackend(model_bytes(model))
    for rows in (1, 1000):
        features = _features(rows, rows=rows)
        _assert_parity(numpy_backend.score(features), onnx_backend.score(features))


@pytest.mark.parametrize("nan", [False, True])
def test_non_finite_outputs_rejected_by_both_backends(nan: bool) -> None:
    model = overflow_model(nan=nan)
    rows = np.ones((3, 257), dtype=np.float32)
    with pytest.raises(InferenceError, match="non-finite"):
        NumpyBackend(model).score(rows)
    with pytest.raises(InferenceError, match="non-finite"):
        OnnxBackend(model_bytes(model)).score(rows)


def test_check_scores_contract() -> None:
    good = np.asarray([0.5, -1.0], dtype=np.float32)
    assert check_scores(good, 2).shape == (2,)
    assert check_scores(good.reshape(2, 1), 2).shape == (2,)
    with pytest.raises(InferenceError, match="float32"):
        check_scores(good.astype(np.float64), 2)
    with pytest.raises(InferenceError, match="shape"):
        check_scores(good, 3)
    with pytest.raises(InferenceError, match="shape"):
        check_scores(np.zeros((2, 2), dtype=np.float32), 2)
    with pytest.raises(InferenceError, match="non-finite"):
        check_scores(np.asarray([np.nan, 1.0], dtype=np.float32), 2)
    with pytest.raises(InferenceError, match="non-finite"):
        check_scores(np.asarray([np.inf, 1.0], dtype=np.float32), 2)
    with pytest.raises(InferenceError, match="ndarray"):
        check_scores([0.5, 1.0], 2)


def test_check_rows_contract() -> None:
    rows = np.zeros((2, 257), dtype=np.float32)
    assert check_rows(rows, 257, 10) is not None
    with pytest.raises(InferenceError, match="float32"):
        check_rows(rows.astype(np.float64), 257, 10)
    with pytest.raises(InferenceError, match="shape"):
        check_rows(rows[:, :256], 257, 10)
    with pytest.raises(InferenceError, match="batch size"):
        check_rows(rows, 257, 1)
    with pytest.raises(InferenceError, match="batch size"):
        check_rows(np.zeros((0, 257), dtype=np.float32), 257, 10)
    bad = rows.copy()
    bad[0, 0] = np.nan
    with pytest.raises(InferenceError, match="NaN"):
        check_rows(bad, 257, 10)


def test_select_index_tie_break_first_in_canonical_order() -> None:
    assert select_index(np.asarray([0.1, 0.9, 0.9, 0.2], dtype=np.float32)) == 1
    assert select_index(np.asarray([-0.0, 0.0], dtype=np.float32)) == 0
    assert select_index(np.asarray([3.0], dtype=np.float32)) == 0
    assert select_index(np.asarray([-5.0, -1.0, -1.0], dtype=np.float32)) == 1
    with pytest.raises(InferenceError):
        select_index(np.asarray([], dtype=np.float32))


def test_numpy_backend_rejects_unknown_attributes() -> None:
    from onnx import helper

    from asso.runtime import ModelError

    model = random_mlp(0)
    model.graph.node[1].attribute.append(helper.make_attribute("bogus", 1))
    with pytest.raises(ModelError, match="unsupported attributes"):
        NumpyBackend(model)
