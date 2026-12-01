"""The ``.asso`` package: hardened ZIP reader/writer and manifest (ADR-0007).

Members (flat, exact names; nothing else is accepted)::

    manifest.json      required  strict JSON, schema below
    model.onnx         required  conformant scoring graph (asso.runtime.graph)
    model-card.md      required  UTF-8 text, declared only (never certified)
    checksums.sha256   required  "<sha256>  <name>" per other member, sorted
    encoder.json       optional  declarative pipeline (asso.runtime.pipeline)

Reader hardening (PRD §2): the archive size, entry count, per-member and
total uncompressed sizes and the compression ratio are bounded *before*
decompression, and decompression is streamed with a hard cap (so a lying
header cannot inflate past the budget). Rejected: absolute paths, ``..``,
backslashes, drive letters, directories, symlinks or any non-regular file
mode, duplicate names, encrypted entries, compression methods other than
stored/deflate, overlapping local entries, unknown members, checksum
mismatches. The model is parsed from memory; nothing is extracted to disk
and no pickle is ever used.

``manifest.json`` (exact keys at every level)::

    {"format_version": "asso-format-0.1.0",
     "name": "<[A-Za-z0-9._-]{1,64}>",
     "rules_version": "scopone-0.1.0",
     "protocol_version": "asso-protocol-0.1.0",
     "encoder": {"id": "asso-canonical@0.1.0" | "asso-memory@0.1.0",
                 "spec_sha256": "<spec digest of that official encoder>",
                 "pipeline": "encoder.json" | null},
     "model": {"file": "model.onnx", "sha256": "<hex>", "precision": "fp32",
               "opset": <int>,
               "input":  {"name": "features", "dtype": "float32", "shape": ["<N>", <dim>]},
               "output": {"name": "scores", "dtype": "float32",
                          "shape": ["<N>"] | ["<N>", 1]}},
     "limits": {"decision_ms": <1..budget>, "memory_mib": <1..budget>},
     "declared": {<str>: <str|int|float|bool>, ...}}

``declared`` holds author claims (training data, results, ...): metadata
declared is **not** a certified result (PRD §2) and is reported as such.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import math
import re
import stat
import struct
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from asso.engine import RULES_VERSION
from asso.protocol import PROTOCOL_VERSION
from asso.sdk.encoder import encoder_spec_digest

from .errors import ArchiveError, ManifestError
from .graph import GraphInfo, check_graph, load_model
from .limits import (
    DEFAULT_LIMITS,
    FORMAT_VERSION,
    INPUT_NAME,
    MIB,
    OUTPUT_NAME,
    RuntimeLimits,
)
from .pipeline import (
    ENCODER_ID,
    OFFICIAL_ENCODERS,
    FeaturePipeline,
    official_encoder,
    parse_pipeline,
)

MANIFEST: Final[str] = "manifest.json"
MODEL: Final[str] = "model.onnx"
MODEL_CARD: Final[str] = "model-card.md"
CHECKSUMS: Final[str] = "checksums.sha256"
PIPELINE: Final[str] = "encoder.json"
REQUIRED_MEMBERS: Final[frozenset[str]] = frozenset({MANIFEST, MODEL, MODEL_CARD, CHECKSUMS})
ALLOWED_MEMBERS: Final[frozenset[str]] = REQUIRED_MEMBERS | {PIPELINE}
_TEXT_MEMBERS: Final[frozenset[str]] = frozenset({MANIFEST, MODEL_CARD, CHECKSUMS, PIPELINE})

_NAME_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9._-]{1,64}")
_SYMBOL_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,31}")
_HEX_RE: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
_LOCAL_HEADER: Final[struct.Struct] = struct.Struct("<4s5H3L2H")
_LOCAL_SIGNATURE: Final[bytes] = b"PK\x03\x04"
_ZIP_EPOCH: Final[tuple[int, int, int, int, int, int]] = (1980, 1, 1, 0, 0, 0)
MAX_DECLARED_KEYS: Final[int] = 32


@dataclass(frozen=True, slots=True)
class MemberInfo:
    name: str
    size: int
    compressed_size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Manifest:
    """Validated ``manifest.json``."""

    name: str
    batch_symbol: str
    input_dim: int
    output_rank: int
    opset: int
    model_sha256: str
    pipeline_file: str | None
    decision_ms: int
    memory_mib: int
    declared: Mapping[str, str | int | float | bool]
    raw: Mapping[str, Any] = field(repr=False)
    encoder_id: str = ENCODER_ID


@dataclass(frozen=True, slots=True)
class AssoPackage:
    """A fully validated ``.asso`` package held in memory."""

    archive_sha256: str
    archive_size: int
    members: tuple[MemberInfo, ...]
    manifest: Manifest
    pipeline: FeaturePipeline
    model_bytes: bytes = field(repr=False)
    model_card: str = field(repr=False)
    graph: GraphInfo


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def read_source(source: str | Path | bytes, limits: RuntimeLimits = DEFAULT_LIMITS) -> bytes:
    """Read an archive from bytes or a regular file, bounded by ``max_archive_bytes``."""
    if isinstance(source, bytes | bytearray):
        data = bytes(source)
    else:
        path = Path(source)
        try:
            info = path.lstat()
        except OSError as exc:
            raise ArchiveError(f"cannot stat {path}: {exc}") from exc
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError(f"{path} is not a regular file")
        if info.st_size > limits.max_archive_bytes:
            raise ArchiveError(f"archive exceeds {limits.max_archive_bytes} bytes")
        with path.open("rb") as handle:
            data = handle.read(limits.max_archive_bytes + 1)
    if len(data) > limits.max_archive_bytes:
        raise ArchiveError(f"archive exceeds {limits.max_archive_bytes} bytes")
    return data


def read_members(data: bytes, limits: RuntimeLimits = DEFAULT_LIMITS) -> dict[str, bytes]:
    """Safely decompress every member of a ``.asso`` ZIP into memory."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ArchiveError(f"not a valid ZIP archive: {exc}") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > limits.max_entries:
            raise ArchiveError(f"archive has more than {limits.max_entries} entries")
        seen: set[str] = set()
        total_declared = 0
        for info in infos:
            _check_entry(info, limits)
            if info.filename in seen:
                raise ArchiveError(f"duplicate entry {info.filename!r}")
            seen.add(info.filename)
            total_declared += info.file_size
        if total_declared > limits.max_total_uncompressed:
            raise ArchiveError(
                f"declared uncompressed size exceeds {limits.max_total_uncompressed} bytes"
            )
        _check_no_overlap(data, infos)
        missing = sorted(REQUIRED_MEMBERS - seen)
        if missing:
            raise ArchiveError(f"missing required members {missing}")

        members: dict[str, bytes] = {}
        total = 0
        for info in infos:
            cap = _member_cap(info.filename, limits)
            content = _bounded_read(archive, info, cap)
            total += len(content)
            if total > limits.max_total_uncompressed:
                raise ArchiveError("total uncompressed size exceeds the budget")
            members[info.filename] = content
    return members


def _member_cap(name: str, limits: RuntimeLimits) -> int:
    return limits.max_model_bytes if name == MODEL else limits.max_text_bytes


def _check_entry(info: zipfile.ZipInfo, limits: RuntimeLimits) -> None:
    name = info.filename
    raw = info.orig_filename
    # zipfile truncates names at NUL and rewrites os.sep (Windows) in `filename`;
    # the contract is checked on the raw decoded name, which must be unambiguous.
    if "\x00" in raw:
        raise ArchiveError(f"NUL byte in entry name {raw!r}")
    if "\\" in raw:
        raise ArchiveError(f"illegal non-POSIX path {raw!r}")
    if raw != name:
        raise ArchiveError(f"ambiguous entry name {raw!r} (normalised to {name!r})")
    if not name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ArchiveError(f"illegal absolute or non-POSIX path {name!r}")
    if any(part in ("..", ".") for part in name.split("/")):
        raise ArchiveError(f"path traversal in {name!r}")
    if "\x00" in name:
        raise ArchiveError("NUL byte in entry name")
    if name.endswith("/") or info.is_dir():
        raise ArchiveError(f"directory entries are not allowed ({name!r})")
    if "/" in name:
        raise ArchiveError(f"nested paths are not allowed ({name!r})")
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
        kind = "symlink" if stat.S_ISLNK(mode) else "special file"
        raise ArchiveError(f"{name!r} is a {kind}; only regular files are allowed")
    if info.flag_bits & 0x1:
        raise ArchiveError(f"{name!r} is encrypted")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ArchiveError(f"{name!r} uses unsupported compression {info.compress_type}")
    if name not in ALLOWED_MEMBERS:
        raise ArchiveError(f"unexpected member {name!r} (allowed: {sorted(ALLOWED_MEMBERS)})")
    cap = _member_cap(name, limits)
    if info.file_size > cap:
        raise ArchiveError(f"{name!r} declares {info.file_size} bytes, limit {cap}")
    if info.compress_size > 0:
        ratio = info.file_size / info.compress_size
        if ratio > limits.max_compression_ratio and info.file_size > 4096:
            raise ArchiveError(f"{name!r} compression ratio {ratio:.0f} looks like a zip bomb")
    elif info.file_size > 0:
        raise ArchiveError(f"{name!r} declares content with zero compressed size")


def _check_no_overlap(data: bytes, infos: list[zipfile.ZipInfo]) -> None:
    """Every local entry must occupy its own byte range (no shared-data bombs)."""
    spans: list[tuple[int, int]] = []
    for info in infos:
        offset = info.header_offset
        header = data[offset : offset + _LOCAL_HEADER.size]
        if len(header) != _LOCAL_HEADER.size:
            raise ArchiveError(f"truncated local header for {info.filename!r}")
        fields = _LOCAL_HEADER.unpack(header)
        if fields[0] != _LOCAL_SIGNATURE:
            raise ArchiveError(f"bad local header signature for {info.filename!r}")
        name_len, extra_len = fields[9], fields[10]
        start = offset + _LOCAL_HEADER.size
        local_raw = data[start : start + name_len]
        encoding = "utf-8" if fields[2] & 0x800 else "cp437"
        try:
            local_name = local_raw.decode(encoding)
        except UnicodeDecodeError as exc:
            raise ArchiveError(f"undecodable local name for {info.filename!r}") from exc
        if local_name != info.orig_filename:
            raise ArchiveError(
                f"local header name {local_name!r} differs from central name {info.orig_filename!r}"
            )
        end = start + name_len + extra_len + info.compress_size
        if end > len(data):
            raise ArchiveError(f"entry {info.filename!r} runs past the end of the archive")
        spans.append((offset, end))
    spans.sort()
    for (_, previous_end), (start, _) in itertools.pairwise(spans):
        if start < previous_end:
            raise ArchiveError("overlapping ZIP entries")


def _bounded_read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    try:
        with archive.open(info) as handle:
            while True:
                chunk = handle.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > cap or size > info.file_size:
                    raise ArchiveError(f"{info.filename!r} inflates beyond its declared size")
                chunks.append(chunk)
    except ArchiveError:
        raise
    except (zipfile.BadZipFile, OSError, EOFError, ValueError, RuntimeError) as exc:
        raise ArchiveError(f"cannot decompress {info.filename!r}: {exc}") from exc
    if size != info.file_size:
        raise ArchiveError(f"{info.filename!r} size differs from its header")
    return b"".join(chunks)


def _text(members: Mapping[str, bytes], name: str) -> str:
    try:
        return members[name].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ManifestError(f"{name} is not valid UTF-8") from exc


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_checksums(text: str, members: Mapping[str, bytes]) -> None:
    """Verify ``checksums.sha256`` covers exactly the other members, sorted, and matches."""
    expected = sorted(name for name in members if name != CHECKSUMS)
    if not text.endswith("\n"):
        raise ManifestError("checksums.sha256 must end with a newline")
    lines = text[:-1].split("\n")
    names: list[str] = []
    for line in lines:
        digest, sep, name = line.partition("  ")
        if not sep or not _HEX_RE.fullmatch(digest):
            raise ManifestError(f"malformed checksums line {line!r}")
        if name not in members or name == CHECKSUMS:
            raise ManifestError(f"checksums.sha256 lists unknown member {name!r}")
        if _sha256(members[name]) != digest:
            raise ManifestError(f"checksum mismatch for {name!r}")
        names.append(name)
    if names != expected:
        raise ManifestError(f"checksums.sha256 must list exactly {expected} in sorted order")


def parse_manifest(text: str, limits: RuntimeLimits = DEFAULT_LIMITS) -> Manifest:
    """Strictly parse ``manifest.json``."""
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ManifestError(f"manifest.json is not valid JSON: {exc}") from exc
    root = _exact(
        data,
        {
            "format_version",
            "name",
            "rules_version",
            "protocol_version",
            "encoder",
            "model",
            "limits",
            "declared",
        },
        "manifest",
    )
    _expect(root, "format_version", FORMAT_VERSION, "manifest")
    _expect(root, "rules_version", RULES_VERSION, "manifest")
    _expect(root, "protocol_version", PROTOCOL_VERSION, "manifest")
    name = root["name"]
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ManifestError("manifest.name must match [A-Za-z0-9._-]{1,64}")

    encoder = _exact(root["encoder"], {"id", "spec_sha256", "pipeline"}, "manifest.encoder")
    official = official_encoder(encoder["id"], "manifest.encoder.id")
    _expect(encoder, "spec_sha256", official.spec_digest(), "manifest.encoder")
    pipeline_file = encoder["pipeline"]
    if pipeline_file not in (None, PIPELINE):
        raise ManifestError(f"manifest.encoder.pipeline must be null or {PIPELINE!r}")

    model = _exact(
        root["model"],
        {"file", "sha256", "precision", "opset", "input", "output"},
        "manifest.model",
    )
    _expect(model, "file", MODEL, "manifest.model")
    _expect(model, "precision", "fp32", "manifest.model")
    sha = model["sha256"]
    if not isinstance(sha, str) or not _HEX_RE.fullmatch(sha):
        raise ManifestError("manifest.model.sha256 must be 64 lowercase hex characters")
    opset = model["opset"]
    if not _is_int(opset):
        raise ManifestError("manifest.model.opset must be an integer")
    io_in = _exact(model["input"], {"name", "dtype", "shape"}, "manifest.model.input")
    io_out = _exact(model["output"], {"name", "dtype", "shape"}, "manifest.model.output")
    _expect(io_in, "name", INPUT_NAME, "manifest.model.input")
    _expect(io_out, "name", OUTPUT_NAME, "manifest.model.output")
    _expect(io_in, "dtype", "float32", "manifest.model.input")
    _expect(io_out, "dtype", "float32", "manifest.model.output")
    in_shape = io_in["shape"]
    out_shape = io_out["shape"]
    if (
        not isinstance(in_shape, list)
        or len(in_shape) != 2
        or not isinstance(in_shape[0], str)
        or not _SYMBOL_RE.fullmatch(in_shape[0])
        or not _is_int(in_shape[1])
        or in_shape[1] < 1
    ):
        raise ManifestError('manifest.model.input.shape must be ["<symbol>", <dim>]')
    symbol = in_shape[0]
    if out_shape not in ([symbol], [symbol, 1]):
        raise ManifestError(f'manifest.model.output.shape must be ["{symbol}"] or ["{symbol}", 1]')

    budget = _exact(root["limits"], {"decision_ms", "memory_mib"}, "manifest.limits")
    decision_ms = budget["decision_ms"]
    memory_mib = budget["memory_mib"]
    if not _is_int(decision_ms) or not 1 <= decision_ms <= limits.decision_ms:
        raise ManifestError(f"manifest.limits.decision_ms must be in 1..{limits.decision_ms}")
    if not _is_int(memory_mib) or not 1 <= memory_mib <= limits.memory_mib:
        raise ManifestError(f"manifest.limits.memory_mib must be in 1..{limits.memory_mib}")

    declared = _declared(root["declared"])
    return Manifest(
        name=name,
        batch_symbol=symbol,
        input_dim=int(in_shape[1]),
        output_rank=len(out_shape),
        opset=int(opset),
        model_sha256=sha,
        pipeline_file=pipeline_file,
        decision_ms=int(decision_ms),
        memory_mib=int(memory_mib),
        declared=declared,
        raw=root,
        encoder_id=official.encoder_id,
    )


def _declared(value: object) -> dict[str, str | int | float | bool]:
    if not isinstance(value, Mapping):
        raise ManifestError("manifest.declared must be an object")
    if len(value) > MAX_DECLARED_KEYS:
        raise ManifestError(f"manifest.declared has more than {MAX_DECLARED_KEYS} keys")
    out: dict[str, str | int | float | bool] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            raise ManifestError("manifest.declared keys must be strings of 1..64 characters")
        if isinstance(item, str):
            if len(item) > 512:
                raise ManifestError(f"manifest.declared[{key!r}] longer than 512 characters")
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise ManifestError(f"manifest.declared[{key!r}] must be finite")
        elif not isinstance(item, int | bool):
            raise ManifestError(f"manifest.declared[{key!r}] must be a string, number or bool")
        out[key] = item
    return out


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite JSON constant {name} is not allowed")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _exact(data: object, keys: set[str], context: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ManifestError(f"{context} must be a JSON object")
    found = set(data)
    if found != keys:
        missing, extra = sorted(keys - found), sorted(found - keys)
        raise ManifestError(f"{context}: missing keys {missing}, unexpected keys {extra}")
    return data


def _expect(data: Mapping[str, Any], key: str, expected: object, context: str) -> None:
    if data[key] != expected or type(data[key]) is not type(expected):
        raise ManifestError(f"{context}.{key} must be {expected!r}, got {data[key]!r}")


def load_package(source: str | Path | bytes, limits: RuntimeLimits = DEFAULT_LIMITS) -> AssoPackage:
    """Read, verify and structurally validate a ``.asso`` package (no inference)."""
    data = read_source(source, limits)
    members = read_members(data, limits)
    for name in _TEXT_MEMBERS & set(members):
        _text(members, name)
    parse_checksums(_text(members, CHECKSUMS), members)
    manifest = parse_manifest(_text(members, MANIFEST), limits)

    model_bytes = members[MODEL]
    if _sha256(model_bytes) != manifest.model_sha256:
        raise ManifestError("manifest.model.sha256 does not match model.onnx")
    if manifest.pipeline_file is None:
        if PIPELINE in members:
            raise ManifestError("encoder.json present but manifest.encoder.pipeline is null")
        pipeline = FeaturePipeline((), manifest.encoder_id)
    else:
        if PIPELINE not in members:
            raise ManifestError("manifest references encoder.json but it is missing")
        pipeline = parse_pipeline(_text(members, PIPELINE))
        if pipeline.encoder != manifest.encoder_id:
            raise ManifestError(
                f"encoder.json encoder {pipeline.encoder!r} differs from "
                f"manifest.encoder.id {manifest.encoder_id!r}"
            )
    if pipeline.dim != manifest.input_dim:
        raise ManifestError(
            f"manifest input dim {manifest.input_dim} != pipeline output dim {pipeline.dim}"
        )
    card = _text(members, MODEL_CARD)
    if not card.strip():
        raise ManifestError("model-card.md must not be empty")

    model = load_model(model_bytes, limits)
    graph = check_graph(model, input_dim=manifest.input_dim, limits=limits)
    if graph.opset != manifest.opset:
        raise ManifestError(f"manifest opset {manifest.opset} != graph opset {graph.opset}")
    if graph.batch_symbol != manifest.batch_symbol:
        raise ManifestError("manifest batch symbol differs from the graph's dim_param")
    if graph.output_rank != manifest.output_rank:
        raise ManifestError("manifest output shape differs from the graph output")
    if graph.peak_bytes > manifest.memory_mib * MIB:
        raise ManifestError(
            f"static peak memory {graph.peak_bytes} bytes exceeds the declared "
            f"memory_mib {manifest.memory_mib}"
        )

    infos = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            infos.append(
                MemberInfo(
                    name=info.filename,
                    size=info.file_size,
                    compressed_size=info.compress_size,
                    sha256=_sha256(members[info.filename]),
                )
            )
    return AssoPackage(
        archive_sha256=_sha256(data),
        archive_size=len(data),
        members=tuple(sorted(infos, key=lambda m: m.name)),
        manifest=manifest,
        pipeline=pipeline,
        model_bytes=model_bytes,
        model_card=card,
        graph=graph,
    )


# ---------------------------------------------------------------------------
# Writing (deterministic)
# ---------------------------------------------------------------------------


def build_manifest(
    *,
    name: str,
    model_bytes: bytes,
    input_dim: int,
    opset: int,
    output_rank: int = 1,
    batch_symbol: str = "N",
    pipeline: FeaturePipeline | None = None,
    decision_ms: int = 100,
    memory_mib: int = 512,
    declared: Mapping[str, str | int | float | bool] | None = None,
) -> dict[str, Any]:
    """Manifest dictionary for a package (exact schema of :func:`parse_manifest`)."""
    output_shape: list[Any] = [batch_symbol] if output_rank == 1 else [batch_symbol, 1]
    return {
        "format_version": FORMAT_VERSION,
        "name": name,
        "rules_version": RULES_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "encoder": {
            "id": ENCODER_ID if pipeline is None else pipeline.encoder,
            "spec_sha256": (
                encoder_spec_digest()
                if pipeline is None
                else OFFICIAL_ENCODERS[pipeline.encoder].spec_digest()
            ),
            "pipeline": None if pipeline is None or pipeline.is_identity else PIPELINE,
        },
        "model": {
            "file": MODEL,
            "sha256": _sha256(model_bytes),
            "precision": "fp32",
            "opset": opset,
            "input": {"name": INPUT_NAME, "dtype": "float32", "shape": [batch_symbol, input_dim]},
            "output": {"name": OUTPUT_NAME, "dtype": "float32", "shape": output_shape},
        },
        "limits": {"decision_ms": decision_ms, "memory_mib": memory_mib},
        "declared": dict(declared or {}),
    }


def pack_members(members: Mapping[str, bytes]) -> bytes:
    """Deterministic ZIP (sorted names, fixed timestamps/modes, deflate) of `members`.

    ``checksums.sha256`` is generated from the other members when absent.
    Low-level: used by :func:`write_package` and by tests that craft
    hostile packages.
    """
    contents = dict(members)
    if CHECKSUMS not in contents:
        lines = [f"{_sha256(contents[n])}  {n}\n" for n in sorted(contents)]
        contents[CHECKSUMS] = "".join(lines).encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in sorted(contents):
            info = zipfile.ZipInfo(member, date_time=_ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.create_system = 3
            archive.writestr(info, contents[member], compresslevel=9)
    return buffer.getvalue()


def write_package(
    model_bytes: bytes,
    *,
    name: str,
    model_card: str,
    pipeline: FeaturePipeline | None = None,
    decision_ms: int = 100,
    memory_mib: int = 512,
    declared: Mapping[str, str | int | float | bool] | None = None,
    path: str | Path | None = None,
    limits: RuntimeLimits = DEFAULT_LIMITS,
) -> bytes:
    """Build a validated ``.asso`` archive from ONNX bytes (optionally write it to `path`)."""
    pipe = pipeline or FeaturePipeline()
    model = load_model(model_bytes, limits)
    graph = check_graph(model, input_dim=pipe.dim, limits=limits)
    manifest = build_manifest(
        name=name,
        model_bytes=model_bytes,
        input_dim=pipe.dim,
        opset=graph.opset,
        output_rank=graph.output_rank,
        batch_symbol=graph.batch_symbol,
        pipeline=pipe,
        decision_ms=decision_ms,
        memory_mib=memory_mib,
        declared=declared,
    )
    members: dict[str, bytes] = {
        MANIFEST: (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        MODEL: model_bytes,
        MODEL_CARD: model_card.encode("utf-8"),
    }
    if not pipe.is_identity:
        members[PIPELINE] = (pipe.to_json() + "\n").encode("utf-8")
    data = pack_members(members)
    load_package(data, limits)  # never emit a package the reader would reject
    if path is not None:
        Path(path).write_bytes(data)
    return data
