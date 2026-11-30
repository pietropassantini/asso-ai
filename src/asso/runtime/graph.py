"""ONNX graph conformance (ADR-0007, PRD §2 ".asso ... grafi non conformi").

A conformant scoring graph:

- parses as an ONNX ``ModelProto`` of at most ``max_model_bytes``;
- IR version in ``[MIN_IR_VERSION, MAX_IR_VERSION]``; imports exactly one
  opset, the default domain (``""``/``ai.onnx``), version in
  ``[MIN_OPSET, MAX_OPSET]`` — any other domain (custom operators,
  ``com.microsoft``, ``ai.onnx.ml``) is rejected;
- has no model-local functions, no training info, no sparse initializers,
  no sub-graphs and only operators from :data:`ALLOWED_OPS`;
- every initializer is embedded (no external data), float32 (weights) or
  int64 (shape/axes constants), and finite; initializers are not graph inputs;
- has exactly one input ``features`` float32 ``[N, dim]`` (``N`` symbolic) and
  one output ``scores`` float32 ``[N]`` or ``[N, 1]`` (same symbolic ``N``);
- passes ``onnx.checker`` (full check) and strict shape inference, and the
  inferred output shape agrees with the declared one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
import onnx
from onnx import numpy_helper

from .errors import ModelError
from .limits import (
    ALLOWED_OPS,
    DEFAULT_LIMITS,
    INPUT_NAME,
    MAX_IR_VERSION,
    MAX_OPSET,
    MIB,
    MIN_IR_VERSION,
    MIN_OPSET,
    OUTPUT_NAME,
    RuntimeLimits,
)

_DEFAULT_DOMAINS = frozenset({"", "ai.onnx"})
_FLOAT = onnx.TensorProto.FLOAT
_INT64 = onnx.TensorProto.INT64


@dataclass(frozen=True, slots=True)
class GraphInfo:
    """Facts extracted from a conformant graph (reported by ``inspect``)."""

    ir_version: int
    opset: int
    input_dim: int
    output_rank: int
    batch_symbol: str
    op_counts: tuple[tuple[str, int], ...]
    parameters: int
    nodes: int
    peak_bytes: int
    flops: int
    cost_rows: int


def load_model(model_bytes: bytes, limits: RuntimeLimits = DEFAULT_LIMITS) -> onnx.ModelProto:
    """Parse ONNX bytes (size-bounded) without touching the filesystem."""
    if len(model_bytes) > limits.max_model_bytes:
        raise ModelError(f"model.onnx exceeds {limits.max_model_bytes} bytes")
    try:
        model = onnx.load_model_from_string(model_bytes)
    except Exception as exc:  # protobuf DecodeError and friends
        raise ModelError(f"model.onnx is not a valid ONNX protobuf: {exc}") from exc
    return model


def check_graph(
    model: onnx.ModelProto,
    *,
    input_dim: int,
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> GraphInfo:
    """Validate `model` against the scoring-graph contract; return its facts."""
    if not MIN_IR_VERSION <= model.ir_version <= MAX_IR_VERSION:
        raise ModelError(
            f"IR version {model.ir_version} outside [{MIN_IR_VERSION}, {MAX_IR_VERSION}]"
        )
    opset = _check_opsets(model)
    if len(model.functions):
        raise ModelError("model-local functions are not allowed")
    if len(model.training_info):
        raise ModelError("training info is not allowed")
    graph = model.graph
    if len(graph.sparse_initializer):
        raise ModelError("sparse initializers are not allowed")
    if len(graph.node) > limits.max_nodes:
        raise ModelError(f"graph has more than {limits.max_nodes} nodes")

    initializer_names: set[str] = set()
    parameters = 0
    for tensor in graph.initializer:
        _check_initializer(tensor)
        if tensor.name in initializer_names:
            raise ModelError(f"duplicate initializer {tensor.name!r}")
        initializer_names.add(tensor.name)
        if tensor.data_type == _FLOAT:
            parameters += int(np.prod(tensor.dims, dtype=np.int64))

    counts: Counter[str] = Counter()
    for node in graph.node:
        if node.domain not in _DEFAULT_DOMAINS:
            raise ModelError(f"operator {node.op_type!r} uses custom domain {node.domain!r}")
        if node.op_type not in ALLOWED_OPS:
            raise ModelError(f"operator {node.op_type!r} is not allowed")
        for attribute in node.attribute:
            if attribute.type in (
                onnx.AttributeProto.GRAPH,
                onnx.AttributeProto.GRAPHS,
                onnx.AttributeProto.TENSOR,
                onnx.AttributeProto.TENSORS,
                onnx.AttributeProto.SPARSE_TENSOR,
                onnx.AttributeProto.SPARSE_TENSORS,
            ):
                raise ModelError(f"{node.op_type}: tensor/graph attributes are not allowed")
            if attribute.ref_attr_name:
                raise ModelError(f"{node.op_type}: attribute references are not allowed")
        counts[node.op_type] += 1

    symbol = _check_io(graph, initializer_names, input_dim)
    output_rank = len(graph.output[0].type.tensor_type.shape.dim)

    try:
        onnx.checker.check_model(model, full_check=True)
        inferred = onnx.shape_inference.infer_shapes(model, check_type=True, strict_mode=True)
    except Exception as exc:
        raise ModelError(f"ONNX checker rejected the graph: {exc}") from exc
    _check_inferred_output(inferred, symbol, output_rank)
    peak_bytes, flops = estimate_cost(inferred, symbol, limits.max_candidates)
    if peak_bytes > limits.memory_mib * MIB:
        raise ModelError(
            f"static peak memory {peak_bytes} bytes at N={limits.max_candidates} exceeds "
            f"{limits.memory_mib} MiB"
        )
    if flops > limits.max_flops_per_row * limits.max_candidates:
        raise ModelError(
            f"static cost {flops} FLOPs at N={limits.max_candidates} exceeds "
            f"{limits.max_flops_per_row} FLOPs per row"
        )

    return GraphInfo(
        ir_version=int(model.ir_version),
        opset=opset,
        input_dim=input_dim,
        output_rank=output_rank,
        batch_symbol=symbol,
        op_counts=tuple(sorted(counts.items())),
        parameters=parameters,
        nodes=len(graph.node),
        peak_bytes=peak_bytes,
        flops=flops,
        cost_rows=limits.max_candidates,
    )


_ZERO_COST_OPS = frozenset({"Concat", "Flatten", "Identity", "Reshape", "Squeeze", "Unsqueeze"})


def _elements(info: onnx.ValueInfoProto | None, symbol: str, rows: int, name: str) -> int:
    """Element count of a tensor with every dim known (the batch symbol evaluated at `rows`)."""
    if info is None or not info.type.tensor_type.HasField("shape"):
        raise ModelError(f"tensor {name!r} has no inferable shape (unbounded cost)")
    count = 1
    for dim in info.type.tensor_type.shape.dim:
        kind = dim.WhichOneof("value")
        if kind == "dim_value" and dim.dim_value >= 0:
            count *= int(dim.dim_value)
        elif kind == "dim_param" and dim.dim_param == symbol:
            count *= rows
        else:
            raise ModelError(f"tensor {name!r} has an unknown dimension (unbounded cost)")
    return count


def estimate_cost(model: onnx.ModelProto, symbol: str, rows: int) -> tuple[int, int]:
    """Static upper estimate ``(peak_bytes, flops)`` for a batch of `rows` candidates.

    Uses the strictly inferred shapes (every intermediate must be fully known,
    the batch symbol being the only free dimension). Memory = initializers +
    the peak of tensors alive in node order (a tensor dies after its last
    consumer; both backends follow that order). FLOPs = ``2*M*K*N`` for
    MatMul/Gemm, one per output element for element-wise ops, zero for pure
    data movement. All tensors are 4 or 8 bytes (float32 / int64).
    """
    graph = model.graph
    infos: dict[str, onnx.ValueInfoProto] = {}
    for value in (*graph.input, *graph.value_info, *graph.output):
        infos[value.name] = value
    initializers = {tensor.name for tensor in graph.initializer}
    resident = sum(
        int(np.prod(t.dims, dtype=np.int64)) * (8 if t.data_type == _INT64 else 4)
        for t in graph.initializer
    )
    sizes: dict[str, int] = {}

    def size_of(name: str) -> int:
        if name not in sizes:
            info = infos.get(name)
            width = 8 if info is not None and info.type.tensor_type.elem_type == _INT64 else 4
            sizes[name] = _elements(info, symbol, rows, name) * width
        return sizes[name]

    last_use: dict[str, int] = {}
    for index, node in enumerate(graph.node):
        for name in node.input:
            if name:
                last_use[name] = index
    for value in graph.output:
        last_use[value.name] = len(graph.node)

    freed: set[str] = set()
    live = size_of(INPUT_NAME)
    peak = live
    flops = 0
    for index, node in enumerate(graph.node):
        for name in node.output:
            live += size_of(name)
        peak = max(peak, live)
        out_elements = size_of(node.output[0]) // 4
        if node.op_type in ("MatMul", "Gemm"):
            first = infos.get(node.input[0])
            dims = list(first.type.tensor_type.shape.dim) if first is not None else []
            if node.input[0] in initializers or not dims:
                inner_dims = [t.dims for t in graph.initializer if t.name == node.input[0]]
                dims_values = list(inner_dims[0]) if inner_dims else []
            else:
                dims_values = [
                    d.dim_value if d.WhichOneof("value") == "dim_value" else rows for d in dims
                ]
            if not dims_values:
                raise ModelError(f"{node.op_type}: cannot bound the inner dimension")
            trans_a = any(a.name == "transA" and a.i for a in node.attribute)
            inner = int(dims_values[0] if trans_a and len(dims_values) == 2 else dims_values[-1])
            flops += 2 * out_elements * inner
        elif node.op_type not in _ZERO_COST_OPS:
            flops += out_elements
        for name in {*node.input, *node.output}:
            dead = name and name not in initializers and last_use.get(name, -1) <= index
            if dead and name not in freed:
                live -= size_of(name)
                freed.add(name)
    return resident + peak, flops


def _check_opsets(model: onnx.ModelProto) -> int:
    imports = list(model.opset_import)
    if len(imports) != 1:
        domains = sorted(item.domain for item in imports)
        raise ModelError(f"exactly one opset import (default domain) allowed, got {domains}")
    only = imports[0]
    if only.domain not in _DEFAULT_DOMAINS:
        raise ModelError(f"opset domain {only.domain!r} is not allowed")
    if not MIN_OPSET <= only.version <= MAX_OPSET:
        raise ModelError(f"opset {only.version} outside [{MIN_OPSET}, {MAX_OPSET}]")
    return int(only.version)


def _check_initializer(tensor: onnx.TensorProto) -> None:
    if tensor.data_location == onnx.TensorProto.EXTERNAL or len(tensor.external_data):
        raise ModelError(f"initializer {tensor.name!r} uses external data")
    if tensor.data_type not in (_FLOAT, _INT64):
        raise ModelError(f"initializer {tensor.name!r} must be float32 or int64")
    if tensor.segment.begin or tensor.segment.end:
        raise ModelError(f"initializer {tensor.name!r} uses segments")
    try:
        array = numpy_helper.to_array(tensor)
    except Exception as exc:
        raise ModelError(f"initializer {tensor.name!r} is unreadable: {exc}") from exc
    expected = tuple(int(d) for d in tensor.dims)
    if tuple(array.shape) != expected:
        raise ModelError(f"initializer {tensor.name!r} data does not match its dims")
    if tensor.data_type == _FLOAT and not np.all(np.isfinite(array)):
        raise ModelError(f"initializer {tensor.name!r} contains NaN or Inf")


def _check_io(graph: onnx.GraphProto, initializers: set[str], input_dim: int) -> str:
    inputs = list(graph.input)
    if any(value.name in initializers for value in inputs):
        raise ModelError("initializers must not be listed as graph inputs")
    if len(inputs) != 1 or inputs[0].name != INPUT_NAME:
        raise ModelError(f"graph must have exactly one input named {INPUT_NAME!r}")
    outputs = list(graph.output)
    if len(outputs) != 1 or outputs[0].name != OUTPUT_NAME:
        raise ModelError(f"graph must have exactly one output named {OUTPUT_NAME!r}")

    in_type = inputs[0].type
    if in_type.WhichOneof("value") != "tensor_type" or in_type.tensor_type.elem_type != _FLOAT:
        raise ModelError("input 'features' must be a float32 tensor")
    if not in_type.tensor_type.HasField("shape"):
        raise ModelError("input 'features' must declare its shape")
    in_dims = list(in_type.tensor_type.shape.dim)
    if len(in_dims) != 2:
        raise ModelError("input 'features' must have rank 2 [N, dim]")
    batch, width = in_dims
    if batch.WhichOneof("value") != "dim_param" or not batch.dim_param:
        raise ModelError("input batch dimension must be symbolic (dim_param)")
    if width.WhichOneof("value") != "dim_value" or width.dim_value != input_dim:
        raise ModelError(f"input 'features' second dimension must be {input_dim}")

    out_type = outputs[0].type
    if out_type.WhichOneof("value") != "tensor_type" or out_type.tensor_type.elem_type != _FLOAT:
        raise ModelError("output 'scores' must be a float32 tensor")
    if not out_type.tensor_type.HasField("shape"):
        raise ModelError("output 'scores' must declare its shape")
    out_dims = list(out_type.tensor_type.shape.dim)
    if len(out_dims) not in (1, 2):
        raise ModelError("output 'scores' must be [N] or [N, 1]")
    if out_dims[0].WhichOneof("value") != "dim_param" or out_dims[0].dim_param != batch.dim_param:
        raise ModelError("output batch dimension must be the input's symbolic N")
    if len(out_dims) == 2 and (
        out_dims[1].WhichOneof("value") != "dim_value" or out_dims[1].dim_value != 1
    ):
        raise ModelError("output 'scores' second dimension must be 1")
    return str(batch.dim_param)


def _check_inferred_output(model: onnx.ModelProto, symbol: str, rank: int) -> None:
    graph = model.graph
    produced: dict[str, onnx.ValueInfoProto] = {v.name: v for v in graph.value_info}
    produced.update({v.name: v for v in graph.output})
    info = produced.get(OUTPUT_NAME)
    if info is None:
        raise ModelError("shape inference lost the output")
    dims = list(info.type.tensor_type.shape.dim)
    if len(dims) != rank:
        raise ModelError("inferred output rank differs from the declared rank")
    # The node producing `scores` must be inferable to the declared shape: look at
    # what inference derived for that node's output when the declaration is absent.
    producer_dims = _producer_dims(model)
    if producer_dims is not None:
        if len(producer_dims) != rank:
            raise ModelError("graph computes an output of a different rank than declared")
        if rank == 2 and producer_dims[1] not in (None, 1):
            raise ModelError("graph computes an output whose second dimension is not 1")


def _producer_dims(model: onnx.ModelProto) -> list[int | None] | None:
    """Shape inferred for `scores` with the output declaration stripped."""
    probe = onnx.ModelProto()
    probe.CopyFrom(model)
    out = probe.graph.output[0]
    out.type.tensor_type.ClearField("shape")
    try:
        inferred = onnx.shape_inference.infer_shapes(probe, check_type=True, strict_mode=True)
    except Exception as exc:
        raise ModelError(f"shape inference failed: {exc}") from exc
    for value in inferred.graph.output:
        if value.name == OUTPUT_NAME and value.type.tensor_type.HasField("shape"):
            return [
                int(d.dim_value) if d.WhichOneof("value") == "dim_value" else None
                for d in value.type.tensor_type.shape.dim
            ]
    return None
