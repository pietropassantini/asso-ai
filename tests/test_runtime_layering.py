"""P05 — runtime dependency direction and third-party allow-list.

The runtime may use the engine, protocol and SDK plus exactly NumPy, ONNX and
ONNX Runtime; it must not import lab/bench/arena, and no lower layer may
import the runtime (also covered by ``test_protocol_layering``).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "asso"
THIRD_PARTY = {"numpy", "onnx", "onnxruntime"}
FORBIDDEN = {"asso.lab", "asso.bench", "asso.arena"}


def _imports(path: Path, package: str = "runtime") -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names.add(f"asso.{package}")
            elif node.module:
                names.add(node.module)
    return names


def test_runtime_imports_allow_list() -> None:
    files = sorted((SRC / "runtime").glob("*.py"))
    assert len(files) > 5
    for path in files:
        for name in _imports(path):
            top = name.split(".")[0]
            assert top == "asso" or top in THIRD_PARTY or top in sys.stdlib_module_names, (
                f"{path.name}: {name}"
            )
            assert not any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN)
            assert "pickle" not in name, f"{path.name} imports {name}"


def test_lower_layers_never_import_runtime_or_numpy() -> None:
    for package in ("engine", "protocol", "sdk"):
        for path in sorted((SRC / package).glob("*.py")):
            for name in _imports(path, package):
                assert not name.startswith("asso.runtime"), f"{path}: {name}"
                assert name.split(".")[0] not in THIRD_PARTY, f"{path}: {name}"
