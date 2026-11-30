"""Build conformant ONNX scoring graphs from NumPy weights (export helper).

:func:`mlp_model` turns a list of dense layers ``(W [in, out], b [out])`` into
``features [N, in] -> Gemm -> act -> ... -> Gemm -> scores`` with the output
reshaped to ``[N]`` (or kept ``[N, 1]``). It is the export path of the
didactic NumPy network (P07) and the source of the test models.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from typing import Final, Literal

import numpy as np
import numpy.typing as npt
import onnx
from onnx import TensorProto, helper, numpy_helper

from .limits import INPUT_NAME, OUTPUT_NAME

DEFAULT_OPSET: Final[int] = 17
DEFAULT_IR_VERSION: Final[int] = 8

Activation = Literal["relu", "tanh", "sigmoid", "leaky_relu"]
_ACT_OPS: Final[dict[str, str]] = {
    "relu": "Relu",
    "tanh": "Tanh",
    "sigmoid": "Sigmoid",
    "leaky_relu": "LeakyRelu",
}

Layer = tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]


def finalize(
    nodes: Sequence[onnx.NodeProto],
    initializers: Sequence[onnx.TensorProto],
    *,
    input_dim: int,
    output_rank: int = 1,
    batch_symbol: str = "N",
    opset: int = DEFAULT_OPSET,
    ir_version: int = DEFAULT_IR_VERSION,
) -> onnx.ModelProto:
    """Wrap nodes/initializers into a model with the scoring I/O contract."""
    out_shape: list[str | int] = [batch_symbol] if output_rank == 1 else [batch_symbol, 1]
    graph = helper.make_graph(
        list(nodes),
        "asso-scorer",
        [helper.make_tensor_value_info(INPUT_NAME, TensorProto.FLOAT, [batch_symbol, input_dim])],
        [helper.make_tensor_value_info(OUTPUT_NAME, TensorProto.FLOAT, out_shape)],
        initializer=list(initializers),
    )
    model = helper.make_model(
        graph,
        opset_imports=[helper.make_opsetid("", opset)],
        producer_name="asso-runtime",
    )
    model.ir_version = ir_version
    return model


def mlp_model(
    layers: Sequence[Layer],
    *,
    activation: Activation = "relu",
    output_rank: int = 1,
    opset: int = DEFAULT_OPSET,
) -> onnx.ModelProto:
    """Dense MLP scoring graph; the last layer must have one output unit."""
    if not layers:
        raise ValueError("at least one layer is required")
    input_dim = int(layers[0][0].shape[0])
    nodes: list[onnx.NodeProto] = []
    inits: list[onnx.TensorProto] = []
    current = INPUT_NAME
    width = input_dim
    for index, (weight, bias) in enumerate(layers):
        w = np.asarray(weight, dtype=np.float32)
        b = np.asarray(bias, dtype=np.float32)
        if w.ndim != 2 or w.shape[0] != width or b.shape != (w.shape[1],):
            raise ValueError(f"layer {index}: bad shapes {w.shape} / {b.shape}")
        inits.append(numpy_helper.from_array(w, f"W{index}"))
        inits.append(numpy_helper.from_array(b, f"b{index}"))
        out = f"h{index}"
        nodes.append(helper.make_node("Gemm", [current, f"W{index}", f"b{index}"], [out]))
        current = out
        width = int(w.shape[1])
        if index < len(layers) - 1:
            act_out = f"a{index}"
            nodes.append(helper.make_node(_ACT_OPS[activation], [current], [act_out]))
            current = act_out
    if width != 1:
        raise ValueError("the last layer must have exactly one output unit")
    if output_rank == 1:
        inits.append(numpy_helper.from_array(np.asarray([-1], dtype=np.int64), "flat_shape"))
        nodes.append(helper.make_node("Reshape", [current, "flat_shape"], [OUTPUT_NAME]))
    else:
        nodes.append(helper.make_node("Identity", [current], [OUTPUT_NAME]))
    return finalize(nodes, inits, input_dim=input_dim, output_rank=output_rank, opset=opset)


def random_mlp(
    seed: int,
    hidden: Sequence[int] = (64, 32),
    *,
    input_dim: int = 257,
    activation: Activation = "relu",
    output_rank: int = 1,
    scale: float = 0.2,
) -> onnx.ModelProto:
    """Seeded random MLP (``numpy.random.Generator(PCG64(seed))``) for tests/demos."""
    generator = np.random.Generator(np.random.PCG64(seed))
    sizes = [input_dim, *hidden, 1]
    layers: list[Layer] = []
    for fan_in, fan_out in itertools.pairwise(sizes):
        w = (generator.standard_normal((fan_in, fan_out)) * scale).astype(np.float32)
        b = (generator.standard_normal(fan_out) * scale).astype(np.float32)
        layers.append((w, b))
    return mlp_model(layers, activation=activation, output_rank=output_rank)


def model_bytes(model: onnx.ModelProto) -> bytes:
    return bytes(model.SerializeToString())
