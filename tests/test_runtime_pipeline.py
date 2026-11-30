"""P05 — declarative encoder pipeline (`encoder.json`)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from asso.runtime import (
    InferenceError,
    ManifestError,
    load_package,
    parse_pipeline,
    smoke_observations,
)
from asso.runtime.pipeline import (
    AffineOp,
    FeaturePipeline,
    SelectOp,
    pipeline_from_ops,
)
from asso.sdk import FEATURE_DIM, encode_batch, encoder_spec_digest
from tests.runtime_support import demo_package


def _doc(ops: list[Any], **over: Any) -> str:
    doc: dict[str, Any] = {
        "version": "asso-pipeline-0.1.0",
        "encoder": "asso-canonical@0.1.0",
        "encoder_spec_sha256": encoder_spec_digest(),
        "ops": ops,
    }
    doc.update(over)
    return json.dumps(doc)


def test_identity_pipeline_matches_official_encoder() -> None:
    observation = smoke_observations(seed=3, hands=1)[5]
    ids, rows = FeaturePipeline().encode(observation)
    batch = encode_batch(observation)
    assert ids == batch.action_ids
    assert rows.dtype == np.float32
    assert rows.shape == (len(batch), FEATURE_DIM)
    assert np.array_equal(rows, np.asarray(batch.rows, dtype=np.float32))


def test_select_and_affine_semantics() -> None:
    pipeline = parse_pipeline(
        _doc(
            [
                {"op": "affine", "scale": [2.0] * 257, "shift": [1.0] * 257},
                {"op": "select", "indices": [256, 0, 3]},
                {"op": "affine", "scale": [1.0, 0.5, -1.0], "shift": [0, 0, 0]},
            ]
        )
    )
    assert pipeline.dim == 3
    rows = np.zeros((2, 257), dtype=np.float32)
    rows[:, 0] = 1.0
    rows[:, 256] = 3.0
    out = pipeline.apply(rows)
    assert out.tolist() == [[7.0, 1.5, -1.0], [7.0, 1.5, -1.0]]


def test_round_trip_through_json() -> None:
    pipeline = pipeline_from_ops([SelectOp((1, 2, 3)), AffineOp((1.0, 2.0, 3.0), (0.0, 0.0, 0.0))])
    assert parse_pipeline(pipeline.to_json()) == pipeline
    assert json.loads(pipeline.to_json())["encoder_spec_sha256"] == encoder_spec_digest()


def test_package_with_pipeline_loads() -> None:
    pipeline = pipeline_from_ops([SelectOp(tuple(range(160)))])
    package = load_package(demo_package(1, pipeline=pipeline))
    assert package.manifest.pipeline_file == "encoder.json"
    assert package.pipeline == pipeline


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("not json", "not valid JSON"),
        ('{"version": NaN}', "not valid JSON"),
        (_doc([], version="asso-pipeline-9"), "unsupported pipeline version"),
        (_doc([], encoder="other@1"), "unsupported encoder"),
        (_doc([], encoder_spec_sha256="0" * 64), "encoder_spec_sha256"),
        (_doc({}), "must be a list"),  # type: ignore[arg-type]
        (_doc([{"op": "python", "code": "import os"}]), "unknown op"),
        (_doc([{"op": "eval"}]), "unknown op"),
        (_doc(["select"]), "must be an object"),
        (_doc([{"op": "select", "indices": []}]), "at least one"),
        (_doc([{"op": "select", "indices": [1, 1]}]), "duplicate"),
        (_doc([{"op": "select", "indices": [257]}]), "out of range"),
        (_doc([{"op": "select", "indices": [-1]}]), "out of range"),
        (_doc([{"op": "select", "indices": [True]}]), "integers"),
        (_doc([{"op": "select", "indices": [0], "x": 1}]), "unexpected keys"),
        (_doc([{"op": "affine", "scale": [1.0], "shift": [0.0]}]), "list of 257"),
        (_doc([{"op": "affine", "scale": ["a"] * 257, "shift": [0] * 257}]), "numbers only"),
        (_doc([{"op": "affine", "scale": [1e39] * 257, "shift": [0] * 257}]), "finite float32"),
        (_doc([{"op": "select", "indices": [0]}] * 17), "more than 16"),
        (json.dumps({"version": "asso-pipeline-0.1.0"}), "missing keys"),
    ],
)
def test_invalid_pipelines_rejected(text: str, match: str) -> None:
    with pytest.raises(ManifestError, match=match):
        parse_pipeline(text)


def test_select_after_select_uses_current_width() -> None:
    with pytest.raises(ManifestError, match=r"out of range 0\.\.2"):
        parse_pipeline(
            _doc([{"op": "select", "indices": [0, 1, 2]}, {"op": "select", "indices": [3]}])
        )


def test_apply_rejects_wrong_input_and_overflow() -> None:
    pipeline = pipeline_from_ops([AffineOp(tuple([3.0e38] * 257), tuple([0.0] * 257))])
    with pytest.raises(InferenceError, match="float32"):
        pipeline.apply(np.zeros((1, 256), dtype=np.float32))
    with pytest.raises(InferenceError, match="non-finite"):
        pipeline.apply(np.full((1, 257), 10.0, dtype=np.float32))


def test_encode_requires_legal_actions() -> None:
    observation = smoke_observations(seed=0, hands=1)[0]
    from asso.engine import deal_hand
    from asso.protocol import observe
    from asso.sdk import BaselineRandom

    state = deal_hand(BaselineRandom(0))
    waiting = next(seat for seat in (1, 2, 3, 4) if seat != state.hand.turn)
    with pytest.raises(InferenceError, match="no legal actions"):
        FeaturePipeline().encode(observe(state, waiting))
    assert observation.legal_actions
