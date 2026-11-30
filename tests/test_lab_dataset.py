"""P07 — imitation dataset generation, container and hand-level split."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from asso.engine import MOVES_PER_HAND, POSITIONS, deal_hand
from asso.lab import (
    DATASET_VERSION,
    DatasetConfig,
    DatasetError,
    DatasetSplit,
    ImitationDataset,
    generate_dataset,
)
from asso.lab.dataset import DATASET_FILE_VERSION, DATASET_JSON, MEMBER_NAMES
from asso.sdk import (
    AgentLifetimeGuard,
    HandRecord,
    MultiAgentAdapter,
    baseline_factory,
    encode_batch,
    seat_observations,
)
from asso.sdk.baselines import BaselineRandom
from asso.sdk.encoder import FEATURE_DIM

# Deterministic digest pinned by this suite: generation goes through the
# versioned BaselineRandom dealing and pure-integer teacher heuristics, so
# the content bytes are platform independent (ADR-0009).
PINNED_SMALL_DIGEST = "e3ff5319406a3373fed790b246eff193852af6c49b5ead6623fdf94d261ac67a"
SMALL_DATASET_SEEDS = (0, 1, 2, 3)
SMALL = DatasetConfig(seeds=SMALL_DATASET_SEEDS)


def _config(hands: int, start: int = 100) -> DatasetConfig:
    return DatasetConfig(seeds=tuple(range(start, start + hands)))


def _classic_hand(seed: int, hand_number: int = 1) -> HandRecord:
    state = deal_hand(BaselineRandom(seed), hand_number=hand_number)
    adapter = MultiAgentAdapter.clone(baseline_factory("classic"), guard=AgentLifetimeGuard())
    return adapter.play_hand(state)


def test_generation_is_deterministic_and_pinned() -> None:
    first = generate_dataset(SMALL)
    second = generate_dataset(SMALL)
    assert first.digest() == second.digest()
    assert first.n_decisions == second.n_decisions
    assert first.n_rows == second.n_rows
    assert first.n_decisions == 160
    assert first.n_rows == 880
    assert first.digest() == PINNED_SMALL_DIGEST


def test_dataset_structure_is_valid() -> None:
    dataset = generate_dataset(SMALL)
    assert dataset.version == DATASET_VERSION
    assert dataset.hand_keys == tuple(
        f"{seed}:{index}" for index, seed in enumerate(SMALL_DATASET_SEEDS, start=1)
    )
    for hand in dataset.hands:
        assert len(hand.samples) == MOVES_PER_HAND
        assert {sample.seat for sample in hand.samples} == set(POSITIONS)
    for sample in dataset.samples:
        assert sample.rows.dtype == np.float32
        assert sample.rows.ndim == 2
        assert sample.rows.shape[1] == FEATURE_DIM
        assert sample.rows.shape[0] == len(sample.action_ids)
        assert 0 <= sample.target < sample.rows.shape[0]
        assert np.all(np.isfinite(sample.rows))
    assert dataset.n_decisions == MOVES_PER_HAND * len(SMALL_DATASET_SEEDS)


def test_targets_are_exactly_the_teachers_choices() -> None:
    """Regression: the dataset must imitate the Classic teacher faithfully."""
    dataset = generate_dataset(DatasetConfig(seeds=(11,)))
    record = _classic_hand(11)
    for seat in POSITIONS:
        expected = [chosen for _observation, chosen in seat_observations(record, seat)]
        got = [
            sample.action_ids[sample.target]
            for sample in dataset.hands[0].samples
            if sample.seat == seat
        ]
        assert got == expected


def test_rows_are_the_canonical_encoder_rows() -> None:
    dataset = generate_dataset(DatasetConfig(seeds=(7,)))
    sample = next(s for s in dataset.hands[0].samples if s.seat == 1)
    record = _classic_hand(7)
    observation, chosen = seat_observations(record, 1)[0]
    batch = encode_batch(observation)
    assert np.array_equal(sample.rows, np.asarray(batch.rows, dtype=np.float32))
    assert batch.action_ids[sample.target] == chosen
    assert observation.move_number == sample.move_number


def test_teacher_is_used_on_every_seat_with_fresh_agents() -> None:
    """The teacher factory is spawned per (seat, hand) under one guard."""
    dataset = generate_dataset(DatasetConfig(seeds=(3, 4)))
    # two different deals must produce different action streams
    actions_first = [s.action_ids[s.target] for s in dataset.hands[0].samples]
    actions_second = [s.action_ids[s.target] for s in dataset.hands[1].samples]
    assert actions_first != actions_second


def test_seed_controlled_random_teacher() -> None:
    base = DatasetConfig(seeds=(5,), teacher="random", teacher_seed=3)
    same = generate_dataset(base)
    again = generate_dataset(base)
    assert same.digest() == again.digest()
    other = generate_dataset(DatasetConfig(seeds=(5,), teacher="random", teacher_seed=4))
    assert other.digest() != same.digest()
    classic = generate_dataset(DatasetConfig(seeds=(5,), teacher="classic"))
    assert classic.digest() != same.digest()


def test_config_validation_rejects_bad_configs() -> None:
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=())  # empty
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=(0, 0))  # duplicate deal
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=(-1,))
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=(1,), teacher="unknown")
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=(1,), teacher_seed=-2)
    with pytest.raises(DatasetError):
        DatasetConfig(seeds=cast(Any, [1, 2]))  # seeds must be a tuple, not a list


def test_split_has_zero_overlap_full_coverage_and_determinism() -> None:
    dataset = generate_dataset(_config(12))
    first = dataset.split(val_fraction=0.25, seed=0)
    second = dataset.split(val_fraction=0.25, seed=0)
    assert set(first.train.hand_keys).isdisjoint(first.validation.hand_keys)
    assert set(first.train.hand_keys) | set(first.validation.hand_keys) == set(dataset.hand_keys)
    assert first.train.hand_keys == second.train.hand_keys
    assert first.validation.hand_keys == second.validation.hand_keys
    assert isinstance(first, DatasetSplit)
    other = dataset.split(val_fraction=0.25, seed=1)
    assert other.validation.hand_keys != first.validation.hand_keys
    assert first.val_fraction == 0.25
    # no decision of any deal appears on both sides (hand-level disjointness)
    train_decisions = {
        (sample.hand_key, sample.seat, sample.move_number) for sample in first.train.samples
    }
    val_decisions = {
        (sample.hand_key, sample.seat, sample.move_number) for sample in first.validation.samples
    }
    assert train_decisions.isdisjoint(val_decisions)


def test_split_rejects_bad_arguments() -> None:
    dataset = generate_dataset(_config(6))
    with pytest.raises(DatasetError):
        dataset.split(val_fraction=0.0, seed=0)
    with pytest.raises(DatasetError):
        dataset.split(val_fraction=1.0, seed=0)
    with pytest.raises(DatasetError):
        dataset.split(val_fraction=float("nan"), seed=0)
    with pytest.raises(DatasetError):
        dataset.split(val_fraction=0.5, seed=-1)
    tiny = generate_dataset(DatasetConfig(seeds=(1,)))
    with pytest.raises(DatasetError):
        tiny.split(val_fraction=0.5, seed=0)


def test_split_keeps_at_least_one_hand_per_side() -> None:
    dataset = generate_dataset(_config(3))
    split = dataset.split(val_fraction=0.9, seed=0)
    assert len(split.validation.hands) >= 1
    assert len(split.train.hands) >= 1
    assert split.train.n_decisions > 0
    assert split.validation.n_decisions > 0


def test_save_load_roundtrip_is_exact_and_deterministic(tmp_path: Path) -> None:
    dataset = generate_dataset(SMALL)
    path = tmp_path / "dataset.assodset"
    first_bytes = dataset.save(path)
    again_bytes = dataset.save(path)
    assert first_bytes == again_bytes  # deterministic file bytes
    loaded = ImitationDataset.load(path)
    assert loaded.digest() == dataset.digest()
    assert loaded.n_decisions == dataset.n_decisions
    assert loaded.n_rows == dataset.n_rows
    assert loaded.hand_keys == dataset.hand_keys
    assert loaded.config == dataset.config
    for original, restored in zip(dataset.samples, loaded.samples, strict=True):
        assert original.action_ids == restored.action_ids
        assert original.target == restored.target
        assert original.seat == restored.seat
        assert original.move_number == restored.move_number
        assert np.array_equal(original.rows, restored.rows)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert names == {DATASET_JSON, *MEMBER_NAMES}
        header = json.loads(archive.read(DATASET_JSON))
    assert header["file_version"] == DATASET_FILE_VERSION
    assert header["sha256"] == dataset.digest()


def test_load_rejects_tampered_rows(tmp_path: Path) -> None:
    dataset = generate_dataset(DatasetConfig(seeds=(1,)))
    path = tmp_path / "tampered.assodset"
    data = bytearray(dataset.save(path))
    data[len(data) // 2] ^= 0xFF  # corrupt the deflate stream
    path.write_bytes(bytes(data))
    with pytest.raises(DatasetError):
        ImitationDataset.load(path)


def test_load_rejects_hostile_files(tmp_path: Path) -> None:
    path = tmp_path / "hostile.assodset"
    path.write_bytes(b"not a zip at all")
    with pytest.raises(DatasetError):
        ImitationDataset.load(path)

    dataset = generate_dataset(DatasetConfig(seeds=(1,)))
    good = dataset.save(path)
    with zipfile.ZipFile(path, "a") as archive:  # unknown extra member
        archive.writestr("extra.txt", "no")
    with pytest.raises(DatasetError):
        ImitationDataset.load(path)

    path.write_bytes(good)  # tampered header digest
    with zipfile.ZipFile(path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    header = json.loads(members[DATASET_JSON])
    header["sha256"] = "0" * 64
    members[DATASET_JSON] = (json.dumps(header, indent=2, sort_keys=True) + "\n").encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, blob in sorted(members.items()):
            archive.writestr(name, blob)
    with pytest.raises(DatasetError):
        ImitationDataset.load(path)


def test_load_rejects_version_mismatches(tmp_path: Path) -> None:
    dataset = generate_dataset(DatasetConfig(seeds=(1,)))
    path = tmp_path / "versioned.assodset"
    dataset.save(path)
    with zipfile.ZipFile(path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    for mutation in (
        {"file_version": "some-future-version"},
        {"rules_version": "other-rules"},
        {"protocol_version": "other-protocol"},
        {"baselines_version": "other-baselines"},
        {"encoder": "other-encoder"},
    ):
        header = json.loads(members[DATASET_JSON])
        header.update(mutation)
        members[DATASET_JSON] = (json.dumps(header, indent=2, sort_keys=True) + "\n").encode()
        with zipfile.ZipFile(path, "w") as archive:
            for name, blob in sorted(members.items()):
                archive.writestr(name, blob)
        with pytest.raises(DatasetError):
            ImitationDataset.load(path)


def test_load_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(DatasetError):
        ImitationDataset.load(tmp_path / "_definitely_missing.assodset")


def test_decision_sample_validation_is_strict() -> None:
    from asso.lab import DecisionSample

    rows = np.zeros((2, FEATURE_DIM), dtype=np.float32)
    rows[0, 0] = 1.0
    rows[1, 1] = 1.0
    good = DecisionSample(
        hand_key="1:1",
        seat=2,
        move_number=3,
        rows=rows,
        action_ids=("a", "b"),
        target=1,
    )
    assert good.n_candidates == 2
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=5,
            move_number=3,
            rows=rows,
            action_ids=("a", "b"),
            target=1,
        )
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=1,
            move_number=0,
            rows=rows,
            action_ids=("a", "b"),
            target=1,
        )
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=1,
            move_number=3,
            rows=rows,
            action_ids=("a",),
            target=1,
        )
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=1,
            move_number=3,
            rows=rows,
            action_ids=("a", "a"),
            target=1,
        )
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=1,
            move_number=3,
            rows=rows,
            action_ids=("a", "b"),
            target=2,
        )
    nan_rows = rows.copy()
    nan_rows[0, 0] = np.float32("nan")
    with pytest.raises(DatasetError):
        DecisionSample(
            hand_key="1:1",
            seat=1,
            move_number=3,
            rows=nan_rows,
            action_ids=("a", "b"),
            target=1,
        )
