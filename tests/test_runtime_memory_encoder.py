"""P09 — runtime registry of official encoders (canonical + ``asso-memory@0.1.0``)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from asso.runtime import (
    OFFICIAL_ENCODERS,
    FeaturePipeline,
    ManifestError,
    NumpyBackend,
    SelectOp,
    identity_pipeline,
    load_model,
    load_package,
    mlp_model,
    model_bytes,
    model_factory,
    parse_pipeline,
    pipeline_from_ops,
    validate_package,
    write_package,
)
from asso.runtime.archive import pack_members
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import MEMORY_ENCODER_ID, MEMORY_FEATURE_DIM, check_agent
from asso.sdk.encoder import FEATURE_DIM


def _layers(dim: int) -> tuple[tuple[Any, Any], ...]:
    rng = np.random.Generator(np.random.PCG64(1))
    return (
        (rng.standard_normal((dim, 8)).astype(np.float32) * 0.1, np.zeros(8, np.float32)),
        (rng.standard_normal((8, 1)).astype(np.float32) * 0.1, np.zeros(1, np.float32)),
    )


def _package(encoder: str, dim: int, pipeline: FeaturePipeline | None = None) -> bytes:
    return write_package(
        model_bytes(mlp_model(_layers(dim), activation="relu")),
        name="mem-test",
        model_card="# test\n",
        pipeline=pipeline if pipeline is not None else identity_pipeline(encoder),
    )


def test_registry_lists_both_official_encoders() -> None:
    assert set(OFFICIAL_ENCODERS) == {ENCODER_ID, MEMORY_ENCODER_ID}
    assert OFFICIAL_ENCODERS[ENCODER_ID].dim == FEATURE_DIM
    assert OFFICIAL_ENCODERS[MEMORY_ENCODER_ID].dim == MEMORY_FEATURE_DIM


def test_canonical_package_manifest_is_unchanged() -> None:
    data = _package(ENCODER_ID, FEATURE_DIM)
    package = load_package(data)
    assert package.manifest.raw["encoder"]["id"] == ENCODER_ID
    assert package.manifest.raw["encoder"]["pipeline"] is None
    assert package.pipeline == FeaturePipeline()
    # the default pipeline is still the canonical identity (P05 contract)
    assert FeaturePipeline().encoder == ENCODER_ID and FeaturePipeline().dim == FEATURE_DIM


def test_memory_package_round_trips_validates_and_plays_legally() -> None:
    data = _package(MEMORY_ENCODER_ID, MEMORY_FEATURE_DIM)
    package = load_package(data)
    assert package.manifest.encoder_id == MEMORY_ENCODER_ID
    assert package.pipeline.encoder == MEMORY_ENCODER_ID
    assert package.pipeline.dim == MEMORY_FEATURE_DIM
    assert package.manifest.input_dim == MEMORY_FEATURE_DIM
    report = validate_package(data, strict=False)
    assert report.valid, report.errors
    assert report.parity is not None and report.parity["within_tolerance"]
    scorer = NumpyBackend(load_model(package.model_bytes))
    conformance = check_agent(model_factory(package.pipeline, scorer), seeds=range(2))
    assert conformance.passed, conformance.failures


def test_memory_pipeline_with_ops_reduces_width() -> None:
    pipeline = pipeline_from_ops([SelectOp(tuple(range(300)))], MEMORY_ENCODER_ID)
    assert pipeline.encoder == MEMORY_ENCODER_ID and pipeline.dim == 300
    package = load_package(_package(MEMORY_ENCODER_ID, 300, pipeline))
    assert package.pipeline == pipeline
    assert json.loads(pipeline.to_json())["encoder"] == MEMORY_ENCODER_ID


def test_unknown_encoder_and_wrong_spec_digest_are_rejected() -> None:
    text = json.loads(identity_pipeline(MEMORY_ENCODER_ID).to_json())
    bad = dict(text, encoder="asso-memory@9.9.9")
    with pytest.raises(ManifestError, match="unsupported encoder"):
        parse_pipeline(json.dumps(bad))
    wrong = dict(text, encoder_spec_sha256="0" * 64)
    with pytest.raises(ManifestError, match="encoder_spec_sha256"):
        parse_pipeline(json.dumps(wrong))
    # the canonical digest is not accepted for the memory encoder
    from asso.sdk import encoder_spec_digest

    mixed = dict(text, encoder_spec_sha256=encoder_spec_digest())
    with pytest.raises(ManifestError, match="encoder_spec_sha256"):
        parse_pipeline(json.dumps(mixed))
    with pytest.raises(ManifestError, match="unsupported encoder"):
        FeaturePipeline((), "asso-gru@0.1.0")


def _members(data: bytes) -> dict[str, bytes]:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            name: archive.read(name) for name in archive.namelist() if name != "checksums.sha256"
        }


def test_encoder_json_must_match_manifest_encoder_id() -> None:
    pipeline = pipeline_from_ops([SelectOp(tuple(range(FEATURE_DIM)))], MEMORY_ENCODER_ID)
    members = _members(_package(MEMORY_ENCODER_ID, FEATURE_DIM, pipeline))
    manifest = json.loads(members["manifest.json"])
    from asso.sdk import encoder_spec_digest

    manifest["encoder"]["id"] = ENCODER_ID
    manifest["encoder"]["spec_sha256"] = encoder_spec_digest()
    members["manifest.json"] = json.dumps(manifest).encode()
    with pytest.raises(ManifestError, match=r"differs from manifest.encoder.id"):
        load_package(pack_members(members))


def test_memory_manifest_with_a_canonical_width_model_is_rejected() -> None:
    members = _members(_package(ENCODER_ID, FEATURE_DIM))
    manifest = json.loads(members["manifest.json"])
    manifest["encoder"]["id"] = MEMORY_ENCODER_ID
    manifest["encoder"]["spec_sha256"] = OFFICIAL_ENCODERS[MEMORY_ENCODER_ID].spec_digest()
    members["manifest.json"] = json.dumps(manifest).encode()
    with pytest.raises(ManifestError, match="input dim"):
        load_package(pack_members(members))
