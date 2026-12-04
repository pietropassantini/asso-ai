"""Write N distinct, valid demo ``.asso`` packages (random MLPs, one seed each).

For acceptance runs of a deployed stack when no trained models exist yet: the
packages are structurally valid and play legally but make **no strength claim**.
Needs the ``asso`` runtime (run it inside the arena image)::

    python -m infra.tools.demo_packages --out /out --learners ada alan grace
    python -m infra.tools.demo_packages --out /out --count 12 --prefix learner
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

from asso.runtime import model_bytes, random_mlp, write_package

CARD = "# Demo model\n\nAcceptance fixture (P13). Random weights; declared metadata only.\n"


def write_demo_packages(out: Path, learners: list[str], *, seed_base: int = 0) -> dict[str, str]:
    """One ``<learner>.asso`` each; returns learner -> SHA-256. Refuses duplicate content."""
    out.mkdir(parents=True, exist_ok=True)
    digests: dict[str, str] = {}
    for index, learner in enumerate(learners):
        data = write_package(
            model_bytes(random_mlp(seed_base + index, input_dim=257)),
            name=f"demo-{learner}",
            model_card=CARD,
            declared={"author": learner},
        )
        (out / f"{learner}.asso").write_bytes(data)
        digests[learner] = hashlib.sha256(data).hexdigest()
    if len(set(digests.values())) != len(digests):
        raise SystemExit("generated packages are not distinct")
    return digests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="demo_packages")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--learners", nargs="+")
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--prefix", default="learner")
    parser.add_argument("--seed-base", type=int, default=0)
    args = parser.parse_args(argv)
    learners = args.learners or [f"{args.prefix}-{i:02d}" for i in range(args.count)]
    for learner, digest in write_demo_packages(
        args.out, learners, seed_base=args.seed_base
    ).items():
        print(f"{learner} {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
