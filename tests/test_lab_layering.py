"""P07 — lab dependency direction and third-party allow-list.

The lab may use the engine, protocol, SDK and runtime plus NumPy; the
PyTorch import is allowed **only** in ``asso.lab.torch_train`` (the optional
``lab`` extra, lazily imported by ``asso.lab.train_torch``). No lower layer
may import the lab, and the engine/protocol/SDK stay NumPy/torch free.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "asso"

LOWER_PACKAGES = ("engine", "protocol", "sdk", "runtime")
LAB_ALLOWED_ROOTS = {"numpy", "torch", "asso"}
LAB_ALLOWED_ASSO_PREFIXES = ("asso.engine", "asso.protocol", "asso.sdk", "asso.runtime")
LAB_TORCH_MODULES = {"torch_train"}
RELATIVE = "<relative>"


def _is_stdlib(name: str) -> bool:
    return name.split(".")[0] in sys.stdlib_module_names


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                names.add(node.module)
            elif node.level:
                names.add(RELATIVE)  # stays inside the same package
    return names


def test_no_lower_layer_imports_the_lab() -> None:
    for package in LOWER_PACKAGES:
        for path in sorted((SRC / package).rglob("*.py")):
            offenders = {
                name
                for name in _imports_of(path)
                if name == "asso.lab" or name.startswith("asso.lab.")
            }
            assert not offenders, f"{path.relative_to(SRC)} imports {sorted(offenders)}"


def test_lab_imports_only_allowed_modules() -> None:
    for path in sorted((SRC / "lab").glob("*.py")):
        for name in _imports_of(path):
            if name == RELATIVE:
                continue
            root = name.split(".")[0]
            if root == "asso":
                assert name == "asso" or name.startswith(LAB_ALLOWED_ASSO_PREFIXES), (
                    f"{path.relative_to(SRC)} imports {name!r}"
                )
            else:
                assert root in LAB_ALLOWED_ROOTS or _is_stdlib(name), (
                    f"{path.relative_to(SRC)} imports {name!r}"
                )


def test_torch_is_imported_only_by_torch_train() -> None:
    for path in sorted((SRC / "lab").glob("*.py")):
        uses_torch = any(name == "torch" or name.startswith("torch.") for name in _imports_of(path))
        if path.stem in LAB_TORCH_MODULES:
            assert uses_torch, f"{path.name} should import torch"
        else:
            assert not uses_torch, f"{path.name} must not import torch"


def test_engine_protocol_sdk_stay_numpy_and_torch_free() -> None:
    for package in ("engine", "protocol", "sdk"):
        for path in sorted((SRC / package).rglob("*.py")):
            for name in _imports_of(path):
                if name == RELATIVE:
                    continue
                root = name.split(".")[0]
                assert root not in {"numpy", "torch"}, f"{path.relative_to(SRC)} imports {name!r}"
