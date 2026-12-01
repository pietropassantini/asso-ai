"""Official encoders + declarative feature pipeline (``encoder.json``, ADR-0007/0011).

The model input is always produced by an **official versioned encoder**
(:data:`OFFICIAL_ENCODERS`): ``asso-canonical@0.1.0`` (ADR-0005, 257 columns,
the default) or ``asso-memory@0.1.0`` (ADR-0011, P09: canonical row plus
the public-memory block, 417 columns). A package selects one through
``manifest.encoder.id``; it may customise the rows only through the
*declarative* operations below — never arbitrary Python (PRD §2):

- ``{"op": "select", "indices": [i, ...]}`` keeps the listed columns, in the
  listed order (indices unique, within the current width, at least one);
- ``{"op": "affine", "scale": [...], "shift": [...]}`` maps column ``j`` to
  ``x * scale[j] + shift[j]`` (finite float32 values, one per current column).

``encoder.json`` (exact keys)::

    {"version": "asso-pipeline-0.1.0",
     "encoder": "asso-canonical@0.1.0" | "asso-memory@0.1.0",
     "encoder_spec_sha256": "<spec digest of that encoder>",
     "ops": [ ... at most 16 ... ]}

Without ``encoder.json`` the pipeline is the identity of the manifest's
encoder (257 or 417 columns). Canonical packages are unchanged byte for byte.
Rows are float32 ``[N, dim]`` in canonical legal-action order.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from asso.protocol import Observation
from asso.sdk.encoder import (
    ENCODER_NAME,
    ENCODER_VERSION,
    FEATURE_DIM,
    EncodedBatch,
    encode_batch,
    encoder_spec_digest,
)
from asso.sdk.memory_encoder import (
    MEMORY_ENCODER_ID,
    MEMORY_FEATURE_DIM,
    encode_memory_batch,
    memory_encoder_spec_digest,
)

from .errors import InferenceError, ManifestError
from .limits import PIPELINE_VERSION

ENCODER_ID: Final[str] = f"{ENCODER_NAME}@{ENCODER_VERSION}"


@dataclass(frozen=True, slots=True)
class OfficialEncoder:
    """One official encoder the runtime can compute (no arbitrary code)."""

    encoder_id: str
    dim: int
    spec_digest: Callable[[], str]
    encode: Callable[[Observation], EncodedBatch]


OFFICIAL_ENCODERS: Final[Mapping[str, OfficialEncoder]] = MappingProxyType(
    {
        ENCODER_ID: OfficialEncoder(ENCODER_ID, FEATURE_DIM, encoder_spec_digest, encode_batch),
        MEMORY_ENCODER_ID: OfficialEncoder(
            MEMORY_ENCODER_ID,
            MEMORY_FEATURE_DIM,
            memory_encoder_spec_digest,
            encode_memory_batch,
        ),
    }
)
"""Encoder id -> official encoder (ADR-0011 registry; canonical is the default)."""


def official_encoder(encoder_id: object, context: str = "encoder") -> OfficialEncoder:
    """The registered encoder for `encoder_id` (``ManifestError`` otherwise)."""
    if not isinstance(encoder_id, str) or encoder_id not in OFFICIAL_ENCODERS:
        raise ManifestError(
            f"{context}: unsupported encoder {encoder_id!r} (official: {sorted(OFFICIAL_ENCODERS)})"
        )
    return OFFICIAL_ENCODERS[encoder_id]


MAX_OPS: Final[int] = 16
_FLOAT32_MAX: Final[float] = float(np.finfo(np.float32).max)

FloatMatrix = npt.NDArray[np.float32]


@dataclass(frozen=True, slots=True)
class SelectOp:
    indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AffineOp:
    scale: tuple[float, ...]
    shift: tuple[float, ...]


PipelineOp = SelectOp | AffineOp


@dataclass(frozen=True, slots=True)
class FeaturePipeline:
    """Validated declarative pipeline over the canonical encoder."""

    ops: tuple[PipelineOp, ...] = ()
    encoder: str = ENCODER_ID

    def __post_init__(self) -> None:
        official_encoder(self.encoder)

    @property
    def base_dim(self) -> int:
        """Width of the official encoder's rows, before the ops."""
        return OFFICIAL_ENCODERS[self.encoder].dim

    @property
    def dim(self) -> int:
        width = self.base_dim
        for op in self.ops:
            if isinstance(op, SelectOp):
                width = len(op.indices)
        return width

    @property
    def is_identity(self) -> bool:
        return not self.ops

    def apply(self, rows: FloatMatrix) -> FloatMatrix:
        """Apply the ops to encoder rows ``[N, base_dim]`` (float32 in, float32 out)."""
        base = self.base_dim
        if rows.ndim != 2 or rows.shape[1] != base or rows.dtype != np.float32:
            raise InferenceError(f"pipeline expects float32 [N, {base}], got {rows.shape}")
        out = rows
        for op in self.ops:
            if isinstance(op, SelectOp):
                out = out[:, np.asarray(op.indices, dtype=np.int64)]
            else:
                scale = np.asarray(op.scale, dtype=np.float32)
                shift = np.asarray(op.shift, dtype=np.float32)
                with np.errstate(over="ignore", invalid="ignore"):
                    out = (out * scale + shift).astype(np.float32, copy=False)
        out = np.ascontiguousarray(out, dtype=np.float32)
        if not np.all(np.isfinite(out)):
            raise InferenceError("pipeline produced non-finite features")
        return out

    def encode(self, observation: Observation) -> tuple[tuple[str, ...], FloatMatrix]:
        """Encode every legal action of `observation` (canonical order)."""
        batch = OFFICIAL_ENCODERS[self.encoder].encode(observation)
        if not batch.rows:
            raise InferenceError("observation has no legal actions (not the observer's turn)")
        rows = np.asarray(batch.rows, dtype=np.float32)
        return batch.action_ids, self.apply(rows)

    def to_dict(self) -> dict[str, Any]:
        ops: list[dict[str, Any]] = []
        for op in self.ops:
            if isinstance(op, SelectOp):
                ops.append({"op": "select", "indices": list(op.indices)})
            else:
                ops.append({"op": "affine", "scale": list(op.scale), "shift": list(op.shift)})
        return {
            "version": PIPELINE_VERSION,
            "encoder": self.encoder,
            "encoder_spec_sha256": OFFICIAL_ENCODERS[self.encoder].spec_digest(),
            "ops": ops,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))


def parse_pipeline(text: str) -> FeaturePipeline:
    """Parse and fully validate ``encoder.json``."""
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ManifestError(f"encoder.json is not valid JSON: {exc}") from exc
    root = _exact(data, {"version", "encoder", "encoder_spec_sha256", "ops"}, "encoder.json")
    if root["version"] != PIPELINE_VERSION:
        raise ManifestError(f"unsupported pipeline version {root['version']!r}")
    official = official_encoder(root["encoder"])
    if root["encoder_spec_sha256"] != official.spec_digest():
        raise ManifestError("encoder_spec_sha256 does not match the official encoder spec")
    raw_ops = root["ops"]
    if not isinstance(raw_ops, list):
        raise ManifestError("encoder.json ops must be a list")
    if len(raw_ops) > MAX_OPS:
        raise ManifestError(f"encoder.json has more than {MAX_OPS} ops")
    ops: list[PipelineOp] = []
    width = official.dim
    for position, raw in enumerate(raw_ops):
        context = f"encoder.json ops[{position}]"
        if not isinstance(raw, Mapping) or "op" not in raw:
            raise ManifestError(f"{context} must be an object with 'op'")
        kind = raw["op"]
        if kind == "select":
            body = _exact(raw, {"op", "indices"}, context)
            indices = _int_list(body["indices"], context)
            if not indices:
                raise ManifestError(f"{context}: select needs at least one index")
            if len(set(indices)) != len(indices):
                raise ManifestError(f"{context}: duplicate select indices")
            if any(index < 0 or index >= width for index in indices):
                raise ManifestError(f"{context}: select index out of range 0..{width - 1}")
            ops.append(SelectOp(tuple(indices)))
            width = len(indices)
        elif kind == "affine":
            body = _exact(raw, {"op", "scale", "shift"}, context)
            scale = _float_list(body["scale"], width, f"{context}.scale")
            shift = _float_list(body["shift"], width, f"{context}.shift")
            ops.append(AffineOp(scale, shift))
        else:
            raise ManifestError(f"{context}: unknown op {kind!r} (allowed: select, affine)")
    return FeaturePipeline(tuple(ops), official.encoder_id)


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite JSON constant {name} is not allowed")


def _exact(data: object, keys: set[str], context: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ManifestError(f"{context} must be a JSON object")
    found = set(data)
    if found != keys:
        missing = sorted(keys - found)
        extra = sorted(found - keys)
        raise ManifestError(f"{context}: missing keys {missing}, unexpected keys {extra}")
    return data


def _int_list(value: object, context: str) -> list[int]:
    if not isinstance(value, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        raise ManifestError(f"{context}: indices must be a list of integers")
    return list(value)


def _float_list(value: object, width: int, context: str) -> tuple[float, ...]:
    if not isinstance(value, list) or len(value) != width:
        raise ManifestError(f"{context} must be a list of {width} numbers")
    out: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int | float):
            raise ManifestError(f"{context} must contain numbers only")
        number = float(item)
        if not math.isfinite(number) or abs(number) > _FLOAT32_MAX:
            raise ManifestError(f"{context} values must be finite float32")
        out.append(number)
    return tuple(out)


def identity_pipeline(encoder: str = ENCODER_ID) -> FeaturePipeline:
    return FeaturePipeline((), encoder)


def pipeline_from_ops(ops: Sequence[PipelineOp], encoder: str = ENCODER_ID) -> FeaturePipeline:
    """Build (and re-validate through JSON) a pipeline from op objects."""
    return parse_pipeline(FeaturePipeline(tuple(ops), encoder).to_json())
