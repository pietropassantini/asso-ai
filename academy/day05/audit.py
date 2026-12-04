# SPDX-License-Identifier: MIT
"""Audit the same deal split used by the P07 training command."""

import argparse
import json
from pathlib import Path

from asso.lab.dataset import ImitationDataset

from .starter import audit_split


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--split-seed", type=int, default=0)
    parser.add_argument("--val-fraction", type=float, default=0.2)
    args = parser.parse_args()
    dataset = ImitationDataset.load(args.dataset)
    split = dataset.split(seed=args.split_seed, val_fraction=args.val_fraction)
    train, validation = audit_split(split.train.deal_ids, split.validation.deal_ids)
    print(
        json.dumps(
            {
                "dataset_digest": dataset.digest(),
                "split_seed": args.split_seed,
                "val_fraction": args.val_fraction,
                "train_deals": train,
                "validation_deals": validation,
            }
        )
    )


if __name__ == "__main__":
    main()
