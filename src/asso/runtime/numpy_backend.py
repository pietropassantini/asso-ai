"""Didactic NumPy backend: a reference interpreter of the allowed ONNX subset.

It executes a graph already accepted by :func:`asso.runtime.graph.check_graph`
node by node in float32, with the ONNX semantics of each operator in
:data:`~asso.runtime.limits.ALLOWED_OPS` (broadcasting, Gemm alpha/beta/trans,
Reshape ``0``/``-1``, opset-13 ``axes`` inputs). Its purpose is
transparency (learners can read every step) and parity with ONNX Runtime
(CP05: ``|numpy - ort| <= 1e-5 + 1e-4 * |ort|``); ONNX Runtime CPU is the
official tournament backend.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

import numpy as np
import numpy.typing as npt
import onnx
from onnx import helper, numpy_helper

from .errors import InferenceError, ModelError
from .limits import INPUT_NAME, OUTPUT_NAME
from .scoring import check_scores

Array = npt.NDArray[Any]
_Attrs = Mapping[str, Any]
_Kernel = Callable[[list[Array | None], _Attrs], Array]

# Attributes each operator may carry (anything else is rejected at load time).
_ALLOWED_ATTRS: Final[dict[str, frozenset[str]]] = {
    "Add": frozenset(),
    "Sub": frozenset(),
    "Mul": frozenset(),
    "Div": frozenset(),
    "MatMul": frozenset(),
    "Gemm": frozenset({"alpha", "beta", "transA", "transB"}),
    "Relu": frozenset(),
    "LeakyRelu": frozenset({"alpha"}),
    "Tanh": frozenset(),
    "Sigmoid": frozenset(),
    "Identity": frozenset(),
    "Flatten": frozenset({"axis"}),
    "Reshape": frozenset({"allowzero"}),
    "Squeeze": frozenset(),
    "Unsqueeze": frozenset(),
    "Concat": frozenset({"axis"}),
}


def _f32(value: Array) -> Array:
    return np.asarray(value, dtype=np.float32)


def _binary(fn: Callable[[Array, Array], Array]) -> _Kernel:
    def kernel(inputs: list[Array | None], _attrs: _Attrs) -> Array:
        a, b = _need(inputs, 2)
        return np.asarray(fn(a, b))

    return kernel


def _unary(fn: Callable[[Array], Array]) -> _Kernel:
    def kernel(inputs: list[Array | None], _attrs: _Attrs) -> Array:
        (x,) = _need(inputs, 1)
        return np.asarray(fn(x), dtype=x.dtype)

    return kernel


def _need(inputs: list[Array | None], count: int) -> list[Array]:
    present = [value for value in inputs[:count] if value is not None]
    if len(present) != count:
        raise InferenceError(f"operator expects {count} inputs")
    return present


def _gemm(inputs: list[Array | None], attrs: _Attrs) -> Array:
    a, b = _need(inputs, 2)
    c = inputs[2] if len(inputs) > 2 else None
    if int(attrs.get("transA", 0)):
        a = a.T
    if int(attrs.get("transB", 0)):
        b = b.T
    alpha = np.float32(attrs.get("alpha", 1.0))
    beta = np.float32(attrs.get("beta", 1.0))
    out = np.matmul(a, b).astype(np.float32) * alpha
    if c is not None:
        out = out + beta * c
    return _f32(out)


def _sigmoid(x: Array) -> Array:
    with np.errstate(over="ignore"):
        return 1.0 / (1.0 + np.exp(-x))


def _leaky_relu(inputs: list[Array | None], attrs: _Attrs) -> Array:
    (x,) = _need(inputs, 1)
    alpha = np.float32(attrs.get("alpha", 0.01))
    return _f32(np.where(x >= 0, x, x * alpha))


def _flatten(inputs: list[Array | None], attrs: _Attrs) -> Array:
    (x,) = _need(inputs, 1)
    axis = int(attrs.get("axis", 1))
    if axis < 0:
        axis += x.ndim
    lead = int(np.prod(x.shape[:axis], dtype=np.int64))
    return x.reshape(lead, -1)


def _reshape(inputs: list[Array | None], attrs: _Attrs) -> Array:
    x, shape = _need(inputs, 2)
    target = [int(v) for v in shape.reshape(-1)]
    if not int(attrs.get("allowzero", 0)):
        target = [x.shape[i] if v == 0 else v for i, v in enumerate(target)]
    return x.reshape(target)


def _axes(inputs: list[Array | None]) -> tuple[int, ...] | None:
    if len(inputs) < 2 or inputs[1] is None:
        return None
    return tuple(int(v) for v in inputs[1].reshape(-1))


def _squeeze(inputs: list[Array | None], _attrs: _Attrs) -> Array:
    x = _need(inputs, 1)[0]
    axes = _axes(inputs)
    return np.squeeze(x) if axes is None else np.squeeze(x, axis=axes)


def _unsqueeze(inputs: list[Array | None], _attrs: _Attrs) -> Array:
    x = _need(inputs, 1)[0]
    axes = _axes(inputs)
    if axes is None:
        raise InferenceError("Unsqueeze requires axes")
    rank = x.ndim + len(axes)
    for axis in sorted(a + rank if a < 0 else a for a in axes):
        x = np.expand_dims(x, axis)
    return x


def _concat(inputs: list[Array | None], attrs: _Attrs) -> Array:
    present = [value for value in inputs if value is not None]
    return np.concatenate(present, axis=int(attrs["axis"]))


def _identity(inputs: list[Array | None], _attrs: _Attrs) -> Array:
    return _need(inputs, 1)[0]


_KERNELS: Final[dict[str, _Kernel]] = {
    "Add": _binary(np.add),
    "Sub": _binary(np.subtract),
    "Mul": _binary(np.multiply),
    "Div": _binary(np.divide),
    "MatMul": _binary(np.matmul),
    "Gemm": _gemm,
    "Relu": _unary(lambda x: np.maximum(x, np.float32(0.0))),
    "LeakyRelu": _leaky_relu,
    "Tanh": _unary(np.tanh),
    "Sigmoid": _unary(_sigmoid),
    "Identity": _identity,
    "Flatten": _flatten,
    "Reshape": _reshape,
    "Squeeze": _squeeze,
    "Unsqueeze": _unsqueeze,
    "Concat": _concat,
}


class NumpyBackend:
    """Executes a conformant scoring graph with NumPy (float32)."""

    name = "numpy"

    def __init__(self, model: onnx.ModelProto) -> None:
        self._initializers: dict[str, Array] = {
            tensor.name: numpy_helper.to_array(tensor) for tensor in model.graph.initializer
        }
        self._nodes: list[tuple[str, list[str], list[str], dict[str, Any]]] = []
        for node in model.graph.node:
            if node.op_type not in _KERNELS:
                raise ModelError(f"NumPy backend does not implement {node.op_type!r}")
            attrs = {a.name: helper.get_attribute_value(a) for a in node.attribute}
            unknown = set(attrs) - _ALLOWED_ATTRS[node.op_type]
            if unknown:
                raise ModelError(f"{node.op_type}: unsupported attributes {sorted(unknown)}")
            self._nodes.append((node.op_type, list(node.input), list(node.output), attrs))
        # Free every intermediate after its last consumer (matches the static
        # peak-memory estimate of asso.runtime.graph.estimate_cost).
        last: dict[str, int] = {}
        for index, (_, inputs, _, _) in enumerate(self._nodes):
            for name in inputs:
                if name and name not in self._initializers:
                    last[name] = index
        last[OUTPUT_NAME] = len(self._nodes)
        self._dead: list[list[str]] = [[] for _ in self._nodes]
        for index, (_, inputs, outputs, _) in enumerate(self._nodes):
            for name in {*inputs, *outputs}:
                if name and name not in self._initializers and last.get(name, -1) <= index:
                    self._dead[index].append(name)

    def score(self, rows: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
        """Return the ``N`` scores for float32 ``[N, dim]`` rows (finiteness checked)."""
        values: dict[str, Array] = dict(self._initializers)
        values[INPUT_NAME] = rows
        with np.errstate(all="ignore"):
            for index, (op_type, inputs, outputs, attrs) in enumerate(self._nodes):
                args: list[Array | None] = [values[name] if name else None for name in inputs]
                result = _KERNELS[op_type](args, attrs)
                values[outputs[0]] = result
                del args, result
                for name in self._dead[index]:
                    values.pop(name, None)
        return check_scores(values[OUTPUT_NAME], rows.shape[0])
