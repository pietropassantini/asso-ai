"""P03 — dependency direction: engine <- protocol <- sdk; no runtime, no third party.

PRD §2: "Il motore non dipende dal runtime". The engine must not import the
protocol or SDK, the protocol must not import the SDK, and none of the three
may import a runtime/ML package (P05 owns NumPy/ONNX).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "asso"

FORBIDDEN = {
    "engine": {"asso.protocol", "asso.sdk", "asso.runtime", "asso.lab", "asso.bench", "asso.arena"},
    "protocol": {"asso.sdk", "asso.runtime", "asso.lab", "asso.bench", "asso.arena"},
    "sdk": {"asso.runtime", "asso.lab", "asso.bench", "asso.arena"},
}


def _imports(path: Path, package: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import stays inside the package
                names.add(f"asso.{package}")
            elif node.module:
                names.add(node.module)
    return names


@pytest.mark.parametrize("package", sorted(FORBIDDEN))
def test_package_imports_respect_layering(package: str) -> None:
    files = sorted((SRC / package).glob("*.py"))
    assert files
    for path in files:
        for name in _imports(path, package):
            top = name.split(".")[0]
            assert top == "asso" or top in sys.stdlib_module_names, f"{path.name}: {name}"
            assert not any(
                name == bad or name.startswith(bad + ".") for bad in FORBIDDEN[package]
            ), f"{path.name} imports {name}"
