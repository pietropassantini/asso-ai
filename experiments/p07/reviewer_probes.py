"""Reviewer-probe reproduction for P07 (adapted to assert the corrections).

The independent review (`docs/review/P07-lab-supervised.md`) shipped two
bounded probes that *asserted the broken behaviour* on the reviewed SHA:

- B1: a seed alias (`2**64`) and a renamed clone could put the same smazzata
  on both sides of a split;
- B2: a supplied `.asso` comparison executed the graph in the caller process,
  ignoring the manifest budget.

This script is the same two probes **adapted to assert the corrected
behaviour**: the alias and the clone must be rejected, and the model calls
must not happen in the caller PID (plus a real timeout on a slow graph with a
1 ms manifest budget). Run it from the repository root:

    .venv/Scripts/python experiments/p07/reviewer_probes.py
"""

from __future__ import annotations

import dataclasses
import multiprocessing
import os
import pathlib
import time
from typing import Any

import numpy as np

from asso.lab import (
    MAX_SEED,
    DatasetConfig,
    DatasetError,
    ImitationDataset,
    development_comparison,
    generate_dataset,
)
from asso.runtime import (
    DEFAULT_LIMITS,
    NumpyBackend,
    RuntimeLimits,
    WorkerTimeout,
    model_bytes,
    write_package,
)
from tests.runtime_support import demo_model, slow_model


def sample_identity(sample: Any) -> tuple[Any, ...]:
    return sample.rows.shape, sample.row_bytes(), sample.action_ids, sample.target


def overlaps(split: Any) -> int:
    return len(
        set(map(sample_identity, split.train.samples))
        & set(map(sample_identity, split.validation.samples))
    )


def probe_b1_seed_alias() -> None:
    try:
        DatasetConfig(seeds=(0, 1, 2, 3, 2**64), teacher="classic")
    except DatasetError as exc:
        print("B1 seed alias             REJECTED:", str(exc)[:80])
    else:  # pragma: no cover - the correction must hold
        raise AssertionError("a seed outside the 64-bit domain was accepted")
    assert MAX_SEED == 2**64
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1, 2, 3)))
    split = dataset.split(val_fraction=0.4, seed=1)
    print(
        "B1 normal split           hand keys disjoint:",
        set(split.train.hand_keys).isdisjoint(split.validation.hand_keys),
        "| duplicate decisions:",
        overlaps(split),
    )
    assert overlaps(split) == 0


def probe_b1_renamed_clone() -> None:
    source = generate_dataset(DatasetConfig(seeds=(0, 1)))
    first = source.hands[0]
    clone = dataclasses.replace(
        first,
        hand_key="renamed",
        samples=tuple(dataclasses.replace(s, hand_key="renamed") for s in first.samples),
    )
    try:
        ImitationDataset(config=source.config, hands=(first, clone))
    except DatasetError as exc:
        print("B1 renamed clone          REJECTED:", str(exc)[:80])
    else:  # pragma: no cover - the correction must hold
        raise AssertionError("a renamed duplicate hand was accepted")


def probe_recheck_copied_samples() -> None:
    """Re-check B1: valid metadata must not be able to relabel another deal.

    The reviewer kept a hand's correct seed/hand_number/deal_id and replaced
    only its samples with copies of another hand's, then built, saved, loaded,
    split and trained. It must now be rejected at construction (and therefore
    never reach the container, a split or a trainer).
    """
    source = generate_dataset(DatasetConfig(seeds=(0, 1, 2, 3, 4)))
    fifth = source.hands[4]
    copied = tuple(
        dataclasses.replace(sample, hand_key=fifth.hand_key) for sample in source.hands[0].samples
    )
    try:
        dataclasses.replace(fifth, samples=copied)
    except DatasetError as exc:
        print("B1 copied hand             REJECTED:", str(exc)[:88])
    else:  # pragma: no cover - the correction must hold
        raise AssertionError("copied samples were accepted under valid metadata")

    # the same binding runs on the load path
    import tempfile

    with tempfile.TemporaryDirectory(prefix="p07-probe-") as tmp:
        path = pathlib.Path(tmp) / "copied.assodset"
        source.save(path)
        loaded = ImitationDataset.load(path)
        assert loaded.digest() == source.digest()
        hand = loaded.hands[4]
        try:
            dataclasses.replace(
                hand,
                samples=tuple(
                    dataclasses.replace(sample, hand_key=hand.hand_key)
                    for sample in loaded.hands[0].samples
                ),
            )
        except DatasetError as exc:
            print("B1 copied hand (loaded)    REJECTED:", str(exc)[:88])
        else:  # pragma: no cover - the correction must hold
            raise AssertionError("the load path accepted copied samples")

    split = source.split(val_fraction=0.4, seed=1)
    print(
        "B1 genuine split           duplicate decisions:",
        overlaps(split),
        "| deal overlap:",
        len(set(split.train.deal_ids) & set(split.validation.deal_ids)),
    )
    assert overlaps(split) == 0


def probe_b2_caller_execution() -> None:
    raw = write_package(
        demo_model(3),
        name="review-benign",
        model_card="# Original reviewer test model.\n",
        decision_ms=100,  # generous budget: this probe is about *where* it runs
        memory_mib=64,
    )
    calls: list[tuple[int, float]] = []
    original = NumpyBackend.score

    def tracked(self: NumpyBackend, rows: np.ndarray) -> np.ndarray:
        started = time.monotonic()
        time.sleep(0.025)  # the reviewer's bounded injected cost
        scores = original(self, rows)
        calls.append((os.getpid(), (time.monotonic() - started) * 1000))
        return scores

    NumpyBackend.score = tracked  # type: ignore[method-assign]
    try:
        result = development_comparison(raw, "random", seeds=[1], strict=False)
    finally:
        NumpyBackend.score = original  # type: ignore[method-assign]
    facts = result.execution
    print(
        "B2 containment            caller pid",
        os.getpid(),
        "| worker pid",
        facts.worker_pid,
        "| caller-side model calls",
        len(calls),
        "| declared",
        facts.decision_ms,
        "ms | completed hands",
        result.hands_played,
    )
    assert facts.worker_pid is not None and facts.worker_pid != os.getpid()
    assert calls == []  # the graph never runs in the caller any more
    alive = {proc.pid for proc in multiprocessing.active_children()}
    assert facts.worker_pid not in alive


def probe_b2_timeout() -> None:
    wide: RuntimeLimits = dataclasses.replace(
        DEFAULT_LIMITS, max_flops_per_row=10**12, max_nodes=4096
    )
    slow = write_package(
        model_bytes(slow_model()),
        name="review-slow",
        model_card="# Slow reference graph (bounded).\n",
        decision_ms=1,
        memory_mib=128,
        limits=wide,
    )
    started = time.monotonic()
    try:
        development_comparison(slow, "random", seeds=[1], strict=False, limits=wide)
    except WorkerTimeout as exc:
        elapsed = time.monotonic() - started
        print(f"B2 timeout                FAILED CLOSED in {elapsed:.2f}s:", str(exc)[:70])
        assert elapsed < 120.0
    else:  # pragma: no cover - the budget must bind
        raise AssertionError("a 1 ms budget did not stop the slow graph")


def main() -> int:
    probe_b1_seed_alias()
    probe_b1_renamed_clone()
    probe_recheck_copied_samples()
    probe_b2_caller_execution()
    probe_b2_timeout()
    print("all reviewer probes hold on the reworked tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
