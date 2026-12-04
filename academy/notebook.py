# SPDX-License-Identifier: MIT
"""Run the Academy's Python-only guided notebooks in the offline P13 shell."""

import argparse
import json
from pathlib import Path


def run(path: Path) -> None:
    notebook = json.loads(path.read_text(encoding="utf-8"))
    namespace = {"__name__": "__main__"}
    for index, cell in enumerate(notebook["cells"], start=1):
        source = "".join(cell["source"])
        if cell["cell_type"] == "markdown":
            print(source)
        elif cell["cell_type"] == "code":
            exec(compile(source, f"{path}:cell-{index}", "exec"), namespace)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", choices=("01", "02", "03", "04", "05"))
    args = parser.parse_args()
    run(Path(__file__).parent / f"day{args.day}" / "guided.ipynb")


if __name__ == "__main__":
    main()
