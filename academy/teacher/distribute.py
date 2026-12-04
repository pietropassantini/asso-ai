# SPDX-License-Identifier: MIT
"""Create an offline learner ZIP from an explicit list of P14 files."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ACADEMY = Path(__file__).resolve().parents[1]
DAYS = ("01", "02", "03", "04", "05")
SHARED = (
    "README.md",
    "teoria.md",
    "journal.md",
    "rubric.md",
    "notebook.py",
    "practice.py",
    "rookie.py",
)
THEORY_HTML = ("index.html", "stile.css", "lezioni.js", *(f"giorno-{n}.html" for n in range(1, 6)))
MATERIALS = (
    "lesson.md",
    "dispensa.md",
    "video.md",
    "guided.ipynb",
    "starter.py",
    "checkpoint.py",
    "quiz.md",
    "challenge.md",
    "benchmark.md",
)


def make_zip(output: Path) -> None:
    paths = [ACADEMY / filename for filename in SHARED]
    paths.extend(ACADEMY / "teoria" / filename for filename in THEORY_HTML)
    for day in DAYS:
        paths.extend(ACADEMY / f"day{day}" / filename for filename in MATERIALS)
    paths.extend((ACADEMY / "day02/weights.json", ACADEMY / "day05/audit.py"))
    root = ACADEMY.parent
    paths.append(root / "LICENSE")
    # Read every required file before opening the destination.
    files = [(path.relative_to(root).as_posix(), path.read_bytes()) for path in paths]
    with ZipFile(output, mode="x") as archive:
        for name, data in files:
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    make_zip(args.output)


if __name__ == "__main__":
    main()
