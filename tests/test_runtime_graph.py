"""P05 — ONNX scoring-graph conformance (custom ops, external data, I/O, opset)."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper

from asso.runtime import ModelError, RuntimeLimits, check_graph, load_model, load_package
from asso.runtime.builder import finalize, random_mlp
from tests.runtime_support import linear_model, linear_parts, repack_model


def _check(model: onnx.ModelProto, input_dim: int = 257) -> None:
    check_graph(model, input_dim=input_dim)


def test_reference_graphs_are_conformant() -> None:
    for model in (random_mlp(0), random_mlp(1, output_rank=2, activation="tanh"), linear_model()):
        info = check_graph(model, input_dim=257)
        assert info.batch_symbol == "N"
        assert info.opset == 17


def test_graph_info_counts() -> None:
    info = check_graph(random_mlp(0, hidden=(8,)), input_dim=257)
    assert dict(info.op_counts) == {"Gemm": 2, "Relu": 1, "Reshape": 1}
    assert info.parameters == 257 * 8 + 8 + 8 + 1


def test_protobuf_garbage_and_size_limit() -> None:
    with pytest.raises(ModelError, match="not a valid ONNX"):
        load_model(b"\xff\xff\xff\xff garbage")
    with pytest.raises(ModelError, match="exceeds"):
        load_model(b"\0" * 2048, RuntimeLimits(max_model_bytes=1024))


def _mutated(mutate: Callable[[onnx.ModelProto], None]) -> onnx.ModelProto:
    model = linear_model()
    mutate(model)
    return model


def _custom_op(model: onnx.ModelProto) -> None:
    model.graph.node.append(helper.make_node("Evil", ["scores"], ["x"], domain="com.evil"))
    model.opset_import.append(helper.make_opsetid("com.evil", 1))


def _custom_domain_only_node(model: onnx.ModelProto) -> None:
    model.graph.node[0].domain = "com.microsoft"


def _disallowed_op(model: onnx.ModelProto) -> None:
    model.graph.node.insert(0, helper.make_node("Exp", ["features"], ["e"]))


def _external_data(model: onnx.ModelProto) -> None:
    tensor = model.graph.initializer[0]
    tensor.ClearField("raw_data")
    tensor.data_location = TensorProto.EXTERNAL
    entry = tensor.external_data.add()
    entry.key, entry.value = "location", "../../etc/passwd"


def _nan_weight(model: onnx.ModelProto) -> None:
    model.graph.initializer[0].CopyFrom(
        numpy_helper.from_array(np.full((257, 1), np.nan, dtype=np.float32), "W")
    )


def _inf_weight(model: onnx.ModelProto) -> None:
    model.graph.initializer[0].CopyFrom(
        numpy_helper.from_array(np.full((257, 1), np.inf, dtype=np.float32), "W")
    )


def _double_weight(model: onnx.ModelProto) -> None:
    model.graph.initializer[0].CopyFrom(
        numpy_helper.from_array(np.zeros((257, 1), dtype=np.float64), "W")
    )


def _function(model: onnx.ModelProto) -> None:
    model.functions.append(
        helper.make_function("custom", "F", ["x"], ["y"], [], [helper.make_opsetid("", 17)])
    )


def _sparse(model: onnx.ModelProto) -> None:
    values = numpy_helper.from_array(np.asarray([1.0], dtype=np.float32), "sv")
    indices = numpy_helper.from_array(np.asarray([0], dtype=np.int64), "si")
    model.graph.sparse_initializer.append(helper.make_sparse_tensor(values, indices, [4]))


def _subgraph_attribute(model: onnx.ModelProto) -> None:
    node = model.graph.node[0]
    node.attribute.append(helper.make_attribute("body", helper.make_graph([], "g", [], [])))


def _initializer_as_input(model: onnx.ModelProto) -> None:
    model.graph.input.append(helper.make_tensor_value_info("W", TensorProto.FLOAT, [257, 1]))


def _second_input(model: onnx.ModelProto) -> None:
    model.graph.input.append(helper.make_tensor_value_info("extra", TensorProto.FLOAT, [1]))


def _rename_input(model: onnx.ModelProto) -> None:
    model.graph.input[0].name = "x"


def _rename_output(model: onnx.ModelProto) -> None:
    model.graph.output[0].name = "y"


def _input_dtype(model: onnx.ModelProto) -> None:
    model.graph.input[0].type.tensor_type.elem_type = TensorProto.DOUBLE


def _fixed_batch(model: onnx.ModelProto) -> None:
    dim = model.graph.input[0].type.tensor_type.shape.dim[0]
    dim.ClearField("dim_param")
    dim.dim_value = 4


def _rank3_input(model: onnx.ModelProto) -> None:
    model.graph.input[0].type.tensor_type.shape.dim.add().dim_value = 1


def _output_batch_symbol(model: onnx.ModelProto) -> None:
    model.graph.output[0].type.tensor_type.shape.dim[0].dim_param = "M"


def _output_rank3(model: onnx.ModelProto) -> None:
    shape = model.graph.output[0].type.tensor_type.shape
    shape.dim.add().dim_value = 1
    shape.dim.add().dim_value = 1


def _two_opsets(model: onnx.ModelProto) -> None:
    model.opset_import.append(helper.make_opsetid("ai.onnx.ml", 3))


def _old_opset(model: onnx.ModelProto) -> None:
    model.opset_import[0].version = 11


def _new_opset(model: onnx.ModelProto) -> None:
    model.opset_import[0].version = 25


def _ir_version(model: onnx.ModelProto) -> None:
    model.ir_version = 3


def _training_info(model: onnx.ModelProto) -> None:
    model.training_info.add()


def _broken_wiring(model: onnx.ModelProto) -> None:
    model.graph.node[1].input[0] = "does_not_exist"


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (_custom_op, "opset import|custom domain"),
        (_custom_domain_only_node, "custom domain"),
        (_disallowed_op, "'Exp' is not allowed"),
        (_external_data, "external data"),
        (_nan_weight, "NaN or Inf"),
        (_inf_weight, "NaN or Inf"),
        (_double_weight, "float32 or int64"),
        (_function, "functions"),
        (_sparse, "sparse"),
        (_subgraph_attribute, "graph attributes"),
        (_initializer_as_input, "initializers must not be listed"),
        (_second_input, "exactly one input"),
        (_rename_input, "exactly one input"),
        (_rename_output, "exactly one output"),
        (_input_dtype, "float32 tensor"),
        (_fixed_batch, "symbolic"),
        (_rank3_input, "rank 2"),
        (_output_batch_symbol, "symbolic N"),
        (_output_rank3, r"\[N\] or \[N, 1\]"),
        (_two_opsets, "exactly one opset"),
        (_old_opset, "opset 11 outside"),
        (_new_opset, "opset 25 outside"),
        (_ir_version, "IR version"),
        (_training_info, "training info"),
        (_broken_wiring, "checker rejected"),
    ],
)
def test_non_conformant_graphs_rejected(
    mutate: Callable[[onnx.ModelProto], None], match: str
) -> None:
    with pytest.raises(ModelError, match=match):
        _check(_mutated(mutate))


def test_input_width_must_match_pipeline() -> None:
    with pytest.raises(ModelError, match="second dimension must be 256"):
        _check(linear_model(), input_dim=256)


def test_output_with_two_columns_rejected() -> None:
    nodes, inits = linear_parts()
    nodes = [helper.make_node("MatMul", ["features", "W2"], ["scores"])]
    inits = [numpy_helper.from_array(np.zeros((257, 2), dtype=np.float32), "W2")]
    model = finalize(nodes, inits, input_dim=257, output_rank=2)
    with pytest.raises(ModelError):
        _check(model)


def test_declared_output_rank_differs_from_computed_rank() -> None:
    nodes = [helper.make_node("MatMul", ["features", "W"], ["scores"])]
    inits = [numpy_helper.from_array(np.zeros((257, 1), dtype=np.float32), "W")]
    model = finalize(nodes, inits, input_dim=257, output_rank=1)  # computes [N, 1]
    with pytest.raises(ModelError):
        _check(model)


def test_static_cost_is_reported_and_bounded() -> None:
    info = check_graph(random_mlp(0, hidden=(8,)), input_dim=257)
    assert info.cost_rows == 4096
    # Gemm 257->8 (2*257*8), Relu (8), Gemm 8->1 (2*8); Reshape is data movement.
    assert info.flops == 4096 * (2 * 257 * 8 + 8 + 2 * 8)
    assert info.peak_bytes > 0
    with pytest.raises(ModelError, match="FLOPs per row"):
        check_graph(random_mlp(0), input_dim=257, limits=RuntimeLimits(max_flops_per_row=10))
    with pytest.raises(ModelError, match="static peak memory"):
        check_graph(random_mlp(0), input_dim=257, limits=RuntimeLimits(memory_mib=1))


def test_reviewer_expansion_graph_rejected_before_execution() -> None:
    """Review B1: 22 doubling Concats (2.5 KB file) need 4.3 GB for one row."""
    from tests.runtime_support import expansion_model

    model = expansion_model()
    assert len(model.SerializeToString()) < 4096
    with pytest.raises(ModelError, match="static peak memory"):
        check_graph(model, input_dim=257)


def test_node_limit() -> None:
    with pytest.raises(ModelError, match="more than 2 nodes"):
        check_graph(random_mlp(0), input_dim=257, limits=RuntimeLimits(max_nodes=2))


def test_hostile_graph_inside_package_rejected_by_loader() -> None:
    """Regression: the package loader runs the same conformance checks."""
    with pytest.raises(ModelError, match=r"custom domain|opset import"):
        load_package(repack_model(_mutated(_custom_op)))
    with pytest.raises(ModelError, match="external data"):
        load_package(repack_model(_mutated(_external_data)))
