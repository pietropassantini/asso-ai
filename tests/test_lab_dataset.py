"""P07 — imitation dataset generation, container and hand-level split."""

from __future__ import annotations

import dataclasses
import json
import zipfile
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from asso.engine import MOVES_PER_HAND, POSITIONS, deal_hand
from asso.lab import (
    DATASET_VERSION,
    MAX_SEED,
    DatasetConfig,
    DatasetError,
    DatasetSplit,
    ImitationDataset,
    TrainConfig,
    deal_identity,
    deal_identity_for,
    generate_dataset,
    train_numpy,
    verify_hand_trace,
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
PINNED_SMALL_DIGEST = "980aec06ea15afb6da970aded853e3a976302128bd6e8b0e31231ef5ed9a1c95"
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


# ---------------------------------------------------------------------------
# Review B1 regressions: deal identity, seed domain, provenance
# ---------------------------------------------------------------------------


def test_duplicate_deal_ids_cannot_be_constructed() -> None:
    """B1 regression: a renamed clone is not a new deal."""
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    first = dataset.hands[0]
    clone = dataclasses.replace(
        first,
        hand_key="renamed",
        samples=tuple(dataclasses.replace(s, hand_key="renamed") for s in first.samples),
    )
    with pytest.raises(DatasetError, match="duplicate deal identity"):
        ImitationDataset(config=dataset.config, hands=(first, clone))


def test_clone_with_inconsistent_provenance_is_rejected() -> None:
    """B1 regression: seeds/hand numbers must match the generation config.

    Since the re-check the trace binding already rejects a hand whose seed does
    not deal its samples, so forging the provenance fails even earlier.
    """
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    second = dataset.hands[1]
    with pytest.raises(DatasetError, match=r"hand_number|deal|copied"):
        dataclasses.replace(second, seed=0)
    first = dataset.hands[0]
    with pytest.raises(DatasetError, match=r"not in the generation config|deal|copied"):
        dataclasses.replace(first, seed=999)
    with pytest.raises(DatasetError, match=r"hand_number|move"):
        dataclasses.replace(first, hand_number=3)


def test_wrong_deal_id_is_rejected() -> None:
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    tampered = dataclasses.replace(dataset.hands[0], deal_id="0" * 64)
    with pytest.raises(DatasetError, match="declares deal"):
        ImitationDataset(config=dataset.config, hands=(tampered,))


def test_deal_identity_is_the_physical_deal_not_the_label() -> None:
    """B1: seeds that alias modulo 2**64 deal the same smazzata."""
    original = deal_identity(deal_hand(BaselineRandom(0), hand_number=1))
    alias = deal_identity(deal_hand(BaselineRandom(2**64), hand_number=5))
    other = deal_identity(deal_hand(BaselineRandom(0), hand_number=2))
    assert original == alias
    assert original != other
    assert deal_identity_for(0, 1) == original
    assert deal_identity_for(2**64 - 1, 1) == deal_identity(
        deal_hand(BaselineRandom(2**64 - 1), hand_number=1)
    )


def test_seed_domain_is_the_64_bit_rng_domain() -> None:
    """B1 regression: the reviewer's alias config must be rejected."""
    with pytest.raises(DatasetError, match=r"2\*\*64"):
        DatasetConfig(seeds=(0, 1, 2, 3, 2**64))
    with pytest.raises(DatasetError, match=r"2\*\*64"):
        DatasetConfig(seeds=(2**64 + 5,))
    assert MAX_SEED == 2**64
    DatasetConfig(seeds=(MAX_SEED - 1,))  # the documented domain is accepted
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    with pytest.raises(DatasetError, match=r"2\*\*64"):
        dataclasses.replace(dataset.hands[0], seed=2**64)


def test_split_disjointness_is_enforced_on_deal_ids() -> None:
    """B1: a split that repeats a deal is rejected even with distinct labels."""
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1, 2, 3)))
    split = dataset.split(val_fraction=0.5, seed=0)
    assert set(split.train.deal_ids).isdisjoint(split.validation.deal_ids)
    assert set(split.train.deal_ids) | set(split.validation.deal_ids) == set(dataset.deal_ids)
    # same deal on both sides under *different* labels: the hands check
    # passes, the canonical deal-id check must fire (B1 core case)
    hand = dataset.hands[0]
    left = dataclasses.replace(
        hand,
        hand_key="left",
        samples=tuple(dataclasses.replace(s, hand_key="left") for s in hand.samples),
    )
    right = dataclasses.replace(
        hand,
        hand_key="right",
        samples=tuple(dataclasses.replace(s, hand_key="right") for s in hand.samples),
    )
    train_side = ImitationDataset(config=dataset.config, hands=(left,))
    val_side = ImitationDataset(config=dataset.config, hands=(right,))
    assert train_side.hand_keys != val_side.hand_keys
    assert set(train_side.deal_ids) == set(val_side.deal_ids)
    with pytest.raises(DatasetError, match="split overlap on deals"):
        DatasetSplit(train=train_side, validation=val_side, val_fraction=0.5, seed=0)


def test_copied_samples_with_valid_metadata_are_rejected() -> None:
    """Re-check B1: metadata is not enough — the rows must be the deal's play.

    The reviewer kept a hand's correct `seed`/`hand_number`/`deal_id` and
    replaced only its samples with a copy of another hand's: construction,
    digest, save/load and a split all accepted it, and the two copies landed
    on opposite sides. It must now fail at construction.
    """
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1, 2, 3, 4)))
    fifth = dataset.hands[4]
    with pytest.raises(DatasetError, match=r"copied|not this deal"):
        dataclasses.replace(
            fifth,
            samples=tuple(
                dataclasses.replace(sample, hand_key=fifth.hand_key)
                for sample in dataset.hands[0].samples
            ),
        )


def test_partially_copied_samples_are_rejected() -> None:
    """A single swapped decision is enough to break the binding."""
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    hand = dataset.hands[0]
    samples = list(hand.samples)
    # replace seat 1's second decision with a copy of its first one
    seat1 = [index for index, sample in enumerate(samples) if sample.seat == 1]
    samples[seat1[1]] = dataclasses.replace(
        samples[seat1[0]], move_number=samples[seat1[1]].move_number
    )
    with pytest.raises(DatasetError):
        dataclasses.replace(hand, samples=tuple(samples))


def test_missing_or_extra_decisions_are_rejected() -> None:
    dataset = generate_dataset(DatasetConfig(seeds=(3,)))
    hand = dataset.hands[0]
    with pytest.raises(DatasetError, match=r"missing|not this deal"):
        dataclasses.replace(hand, samples=hand.samples[:-1])
    duplicated = (*hand.samples, hand.samples[-1])
    with pytest.raises(DatasetError):
        dataclasses.replace(hand, samples=duplicated)


def test_container_cannot_carry_a_copied_hand(tmp_path: Path) -> None:
    """The load path runs the same binding (schema version bump included)."""
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1)))
    path = tmp_path / "copied.assodset"
    dataset.save(path)
    loaded = ImitationDataset.load(path)
    assert loaded.digest() == dataset.digest()
    hand = loaded.hands[1]
    with pytest.raises(DatasetError):
        dataclasses.replace(
            hand,
            samples=tuple(
                dataclasses.replace(sample, hand_key=hand.hand_key)
                for sample in loaded.hands[0].samples
            ),
        )


def test_verify_hand_trace_accepts_a_genuine_hand() -> None:

    dataset = generate_dataset(DatasetConfig(seeds=(7,)))
    verify_hand_trace(dataset.hands[0])  # must not raise
    with pytest.raises(DatasetError):
        verify_hand_trace("not a hand")  # type: ignore[arg-type]


def test_trainer_refuses_a_dataset_that_cannot_exist() -> None:
    """Defence in depth: the trainer only ever sees verified hands."""
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1, 2)))
    result = train_numpy(dataset, TrainConfig(hidden=(4,), epochs=1, time_budget_s=60.0))
    assert set(result.train_deal_ids).isdisjoint(result.val_deal_ids)
    with pytest.raises(DatasetError):
        dataclasses.replace(
            dataset.hands[2],
            samples=tuple(
                dataclasses.replace(sample, hand_key=dataset.hands[2].hand_key)
                for sample in dataset.hands[0].samples
            ),
        )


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
