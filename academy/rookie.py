# SPDX-License-Identifier: MIT
"""Compile a Rookie Cup strategy from data into a stateless ASSO model."""

import argparse
import json
from pathlib import Path

import numpy as np

from asso.runtime.archive import write_package
from asso.runtime.builder import mlp_model, model_bytes
from asso.sdk.encoder import ACTION_FEATURE_NAMES, FEATURE_NAMES


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate feature {key!r}")
        result[key] = value
    return result


def read_weights(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError("weight file exceeds 8192 bytes")
    document = json.loads(raw, object_pairs_hook=_unique_pairs)
    if not isinstance(document, dict) or not document:
        raise ValueError("weights must be a non-empty JSON object")
    weights: dict[str, int] = {}
    for key, value in document.items():
        if key not in ACTION_FEATURE_NAMES:
            raise ValueError(f"unknown action feature {key!r}")
        if type(value) is not int or not -100 <= value <= 100:
            raise ValueError(f"{key}: expected an integer in [-100, 100]")
        weights[key] = value
    return weights


def build_rookie(path: Path, name: str) -> bytes:
    weights = read_weights(path)
    column = np.asarray([weights.get(key, 0) for key in FEATURE_NAMES], dtype=np.float32)
    model = mlp_model([(column.reshape(-1, 1), np.zeros(1, dtype=np.float32))])
    return write_package(
        model_bytes(model),
        name=name,
        model_card="# Rookie Cup\n\nDeterministic linear scorer over public candidate features.",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = build_rookie(args.weights, args.name)
        with args.out.open("xb") as stream:
            stream.write(data)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
