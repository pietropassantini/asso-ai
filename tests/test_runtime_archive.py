"""P05 — `.asso` archive and manifest: positive, hostile-archive and regression tests."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path
from typing import Any

import pytest

from asso.runtime import (
    ArchiveError,
    ManifestError,
    RuntimeLimits,
    load_package,
    pack_members,
    write_package,
)
from asso.runtime.archive import parse_manifest
from tests.runtime_support import (
    CARD,
    CHECKSUMS,
    MANIFEST,
    MODEL,
    MODEL_CARD,
    PIPELINE,
    central_records,
    demo_members,
    demo_model,
    demo_package,
    manifest_of,
    patch,
    raw_zip,
    valid_entries,
    with_manifest,
)

# --------------------------------------------------------------------------- positive


def test_valid_package_round_trip(tmp_path: Path) -> None:
    data = demo_package(0)
    path = tmp_path / "demo.asso"
    path.write_bytes(data)
    for source in (data, path, str(path)):
        package = load_package(source)
        assert package.archive_sha256 == hashlib.sha256(data).hexdigest()
        assert package.manifest.name == "demo-0"
        assert package.manifest.input_dim == 257
        assert package.pipeline.is_identity
        assert [m.name for m in package.members] == sorted([CHECKSUMS, MANIFEST, MODEL, MODEL_CARD])
        assert package.model_card == CARD
        assert dict(package.manifest.declared) == {"author": "tests", "claimed_win_rate": 0.99}


def test_writer_is_deterministic() -> None:
    assert demo_package(3) == demo_package(3)
    assert demo_package(3) != demo_package(4)


def test_manifest_bytes_are_canonical_regression() -> None:
    """Pinned manifest of the seed-0 demo (schema, key order, model hash)."""
    members = demo_members(0)
    manifest = manifest_of(members)
    assert sorted(manifest) == [
        "declared",
        "encoder",
        "format_version",
        "limits",
        "model",
        "name",
        "protocol_version",
        "rules_version",
    ]
    assert manifest["format_version"] == "asso-format-0.1.0"
    assert manifest["encoder"]["id"] == "asso-canonical@0.1.0"
    assert manifest["model"]["input"] == {
        "name": "features",
        "dtype": "float32",
        "shape": ["N", 257],
    }
    assert manifest["model"]["output"]["shape"] == ["N"]
    assert manifest["model"]["sha256"] == hashlib.sha256(members[MODEL]).hexdigest()
    assert manifest["model"]["sha256"] == (
        "8f048e2a6b4027169a1082af3e4e454ee780c151f89f1e3f57ec6df470ce9d4d"
    )


def test_checksums_file_format() -> None:
    with zipfile.ZipFile(io.BytesIO(demo_package(0))) as archive:
        text = archive.read(CHECKSUMS).decode()
        lines = text.splitlines()
        assert [line.split("  ")[1] for line in lines] == sorted([MANIFEST, MODEL, MODEL_CARD])
        for line in lines:
            digest, name = line.split("  ")
            assert digest == hashlib.sha256(archive.read(name)).hexdigest()


def test_members_are_regular_files_with_fixed_metadata() -> None:
    with zipfile.ZipFile(io.BytesIO(demo_package(0))) as archive:
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert stat.S_ISREG(info.external_attr >> 16)


# --------------------------------------------------------------------------- hostile ZIPs


def _bad(data: bytes, match: str, error: type[Exception] = ArchiveError) -> None:
    with pytest.raises(error, match=match):
        load_package(data)


@pytest.mark.parametrize(
    "name",
    ["../model.onnx", "/model.onnx", "C:/model.onnx", "./model.onnx", "sub/../model.onnx"],
)
def test_path_traversal_and_absolute_paths_rejected(name: str) -> None:
    _bad(raw_zip([*valid_entries(), (name, b"x")]), "traversal|absolute|non-POSIX")


def test_backslash_name_rejected() -> None:
    data = raw_zip([*valid_entries(), ("..Xevil.onnx", b"x")])
    data = data.replace(b"..Xevil.onnx", b"..\\evil.onnx")
    _bad(data, "non-POSIX")


def test_nul_byte_name_rejected() -> None:
    data = raw_zip([*valid_entries(), ("evilXname", b"x")]).replace(b"evilXname", b"evil\x00name")
    _bad(data, "NUL byte")


@pytest.mark.parametrize("member", [MODEL, MANIFEST, MODEL_CARD, CHECKSUMS])
def test_nul_suffix_alias_of_required_member_rejected(member: str) -> None:
    """Review B3: `model.onnx<NUL>junk` must not alias the required member."""
    alias = member + "Xjunk"
    entries = [(alias if name == member else name, data) for name, data in valid_entries()]
    data = raw_zip(entries).replace(alias.encode(), (member + "\x00junk").encode())
    _bad(data, "NUL byte")


def test_local_and_central_names_must_agree() -> None:
    data = demo_package(0)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        offset = archive.getinfo(MODEL_CARD).header_offset
    buffer = bytearray(data)
    start = offset + 30
    buffer[start : start + len(MODEL_CARD)] = b"model-card.mX"
    _bad(bytes(buffer), "local header name")


def test_symlink_rejected() -> None:
    link = zipfile.ZipInfo("encoder.json")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    _bad(raw_zip([*valid_entries(), (link, b"/etc/passwd")]), "symlink")


def test_special_file_rejected() -> None:
    fifo = zipfile.ZipInfo("encoder.json")
    fifo.external_attr = (stat.S_IFIFO | 0o644) << 16
    _bad(raw_zip([*valid_entries(), (fifo, b"")]), "special file")


def test_directory_and_nested_entries_rejected() -> None:
    _bad(raw_zip([*valid_entries(), ("dir/", b"")]), "directory")
    _bad(raw_zip([*valid_entries(), ("dir/model.onnx", b"x")]), "nested")


def test_unknown_member_rejected() -> None:
    _bad(raw_zip([*valid_entries(), ("payload.py", b"import os")]), "unexpected member")


def test_external_file_reference_rejected() -> None:
    _bad(raw_zip([*valid_entries(), ("weights.bin", b"\0" * 16)]), "unexpected member")


def test_missing_required_member_rejected() -> None:
    entries = [e for e in valid_entries() if e[0] != MODEL_CARD]
    _bad(raw_zip(entries), "missing required members")


def test_duplicate_member_rejected() -> None:
    _bad(raw_zip([*valid_entries(), (MODEL_CARD, b"again")]), "duplicate")


def test_too_many_entries_rejected() -> None:
    entries = [*valid_entries(), (PIPELINE, b"{}"), ("a", b""), ("b", b"")]
    _bad(raw_zip(entries), "more than 5 entries")


def test_not_a_zip_and_truncated_rejected() -> None:
    _bad(b"definitely not a zip", "not a valid ZIP")
    data = demo_package(0)
    _bad(data[: len(data) // 2], "not a valid ZIP")


def test_archive_size_limit(tmp_path: Path) -> None:
    data = demo_package(0)
    small = RuntimeLimits(max_archive_bytes=1024)
    with pytest.raises(ArchiveError, match="exceeds"):
        load_package(data, small)
    path = tmp_path / "big.asso"
    path.write_bytes(data)
    with pytest.raises(ArchiveError, match="exceeds"):
        load_package(path, small)


def test_source_must_be_a_regular_file(tmp_path: Path) -> None:
    with pytest.raises(ArchiveError, match="not a regular file"):
        load_package(tmp_path)
    with pytest.raises(ArchiveError, match="cannot stat"):
        load_package(tmp_path / "missing.asso")


def test_zip_bomb_ratio_rejected() -> None:
    bomb = b"\0" * (200 * 1024)
    _bad(raw_zip([*valid_entries(), (PIPELINE, bomb)]), "zip bomb")


def test_declared_size_over_member_cap_rejected() -> None:
    big = bytes(range(256)) * 1100  # 281 600 bytes > 256 KiB text cap, poorly compressible
    _bad(raw_zip([*valid_entries(), (PIPELINE, big)]), "declares")


def test_total_uncompressed_budget() -> None:
    limits = RuntimeLimits(max_total_uncompressed=10_000)
    with pytest.raises(ArchiveError, match="declared uncompressed size"):
        load_package(demo_package(0), limits)


def test_lying_header_rejected() -> None:
    """Central directory claims a smaller size than the real deflated content."""
    data = demo_package(0)
    offset = central_records(data)[MODEL_CARD]
    data = patch(data, offset + 24, "<I", 4)  # uncompressed size field
    with pytest.raises(ArchiveError):
        load_package(data)


def test_overlapping_entries_rejected() -> None:
    data = demo_package(0)
    records = central_records(data)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        target = archive.getinfo(MANIFEST).header_offset
    data = patch(data, records[MODEL_CARD] + 42, "<I", target)
    _bad(data, "overlapping|differ|bad local header|past the end")


def test_encrypted_entry_rejected() -> None:
    data = demo_package(0)
    offset = central_records(data)[MODEL_CARD]
    data = patch(data, offset + 8, "<H", 0x1)
    _bad(data, "encrypted")


def test_unsupported_compression_rejected() -> None:
    data = demo_package(0)
    offset = central_records(data)[MODEL_CARD]
    data = patch(data, offset + 10, "<H", 12)  # bzip2
    _bad(data, "unsupported compression")


# --------------------------------------------------------------------------- checksums


def _pack(members: dict[str, bytes], checksums: str | None = None) -> bytes:
    out = dict(members)
    if checksums is not None:
        out[CHECKSUMS] = checksums.encode()
    return pack_members(out)


def _checksums(members: dict[str, bytes], names: list[str] | None = None) -> str:
    names = sorted(members) if names is None else names
    return "".join(f"{hashlib.sha256(members[n]).hexdigest()}  {n}\n" for n in names)


def test_checksum_mismatch_rejected() -> None:
    members = demo_members(0)
    text = _checksums(members)
    members[MODEL_CARD] = b"# tampered after hashing\n"
    _bad(_pack(members, text), "checksum mismatch", ManifestError)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda m: _checksums(m)[:-1], "end with a newline"),
        (lambda m: _checksums(m, sorted(m)[:-1]), "must list exactly"),
        (lambda m: _checksums(m, sorted(m, reverse=True)), "sorted order"),
        (lambda m: _checksums(m) + "0" * 64 + "  ghost.txt\n", "unknown member"),
        (lambda m: "not a checksum line\n", "malformed"),
        (lambda m: _checksums(m).replace("  ", " "), "malformed"),
    ],
)
def test_checksums_contract(mutate: Any, match: str) -> None:
    members = demo_members(0)
    _bad(_pack(members, mutate(members)), match, ManifestError)


# --------------------------------------------------------------------------- manifest


def _manifest_case(change: Any) -> bytes:
    members = demo_members(0)
    manifest = manifest_of(members)
    change(manifest)
    return _pack(with_manifest(members, manifest))


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda m: m.update(format_version="asso-format-9.9.9"), "format_version"),
        (lambda m: m.update(rules_version="scopone-9"), "rules_version"),
        (lambda m: m.update(protocol_version="x"), "protocol_version"),
        (lambda m: m.update(name="../evil"), "manifest.name"),
        (lambda m: m.update(extra=1), "unexpected keys"),
        (lambda m: m.pop("declared"), "missing keys"),
        (lambda m: m["encoder"].update(id="other@1"), "encoder.id"),
        (lambda m: m["encoder"].update(spec_sha256="0" * 64), "spec_sha256"),
        (lambda m: m["encoder"].update(pipeline="other.json"), "pipeline must be"),
        (lambda m: m["model"].update(file="other.onnx"), "model.file"),
        (lambda m: m["model"].update(precision="fp16"), "precision"),
        (lambda m: m["model"].update(sha256="ABC"), "sha256 must be"),
        (lambda m: m["model"].update(sha256="0" * 64), "does not match model.onnx"),
        (lambda m: m["model"].update(opset=True), "opset must be an integer"),
        (lambda m: m["model"].update(opset=16), "opset 16 != graph opset"),
        (lambda m: m["model"]["input"].update(dtype="float64"), "input.dtype"),
        (lambda m: m["model"]["input"].update(name="x"), "input.name"),
        (lambda m: m["model"]["input"].update(shape=[1, 257]), "input.shape"),
        (lambda m: m["model"]["input"].update(shape=["N", 256]), "pipeline output dim"),
        (lambda m: m["model"]["output"].update(shape=["M"]), "output.shape"),
        (lambda m: m["model"]["output"].update(shape=["N", 1]), "output shape differs"),
        (
            lambda m: (
                m["model"]["input"].update(shape=["B", 257]),
                m["model"]["output"].update(shape=["B"]),
            ),
            "batch symbol",
        ),
        (lambda m: m["limits"].update(decision_ms=101), "decision_ms"),
        (lambda m: m["limits"].update(memory_mib=0), "memory_mib"),
        (lambda m: m.update(declared=[]), "declared must be an object"),
        (lambda m: m["declared"].update(nested={"a": 1}), "must be a string"),
        (lambda m: m["declared"].update({"x" * 65: 1}), "keys must be strings"),
        (lambda m: m["declared"].update(long="y" * 513), "longer than 512"),
        (lambda m: m.update(declared={f"k{i}": i for i in range(33)}), "more than 32"),
    ],
)
def test_manifest_contract(change: Any, match: str) -> None:
    _bad(_manifest_case(change), match, ManifestError)


def test_manifest_rejects_non_finite_and_invalid_json() -> None:
    members = demo_members(0)
    members[MANIFEST] = members[MANIFEST].replace(b'"claimed_win_rate": 0.99', b'"x": NaN')
    _bad(_pack(members), "not valid JSON", ManifestError)
    members[MANIFEST] = b"{not json"
    _bad(_pack(members), "not valid JSON", ManifestError)


def test_text_members_must_be_utf8_and_card_non_empty() -> None:
    members = demo_members(0)
    members[MODEL_CARD] = b"\xff\xfe broken"
    _bad(_pack(members), "UTF-8", ManifestError)
    members[MODEL_CARD] = b"   \n"
    _bad(_pack(members), "must not be empty", ManifestError)


def test_pipeline_presence_must_match_manifest() -> None:
    members = demo_members(0)
    members[PIPELINE] = b"{}"
    _bad(_pack(members), "manifest.encoder.pipeline is null", ManifestError)
    members = demo_members(0)
    manifest = manifest_of(members)
    manifest["encoder"]["pipeline"] = PIPELINE
    _bad(_pack(with_manifest(members, manifest)), "missing", ManifestError)


def test_manifest_limits_cannot_exceed_runtime_budget() -> None:
    text = demo_members(0)[MANIFEST].decode()
    strict = RuntimeLimits(decision_ms=50)
    with pytest.raises(ManifestError, match=r"decision_ms must be in 1\.\.50"):
        parse_manifest(text, strict)


def test_writer_refuses_invalid_package() -> None:
    with pytest.raises(ManifestError):
        write_package(demo_model(0), name="bad name!", model_card=CARD)
    with pytest.raises(ManifestError):
        write_package(demo_model(0), name="ok", model_card="")


def test_declared_metadata_is_not_validated_as_result() -> None:
    """Regression: claims in `declared` load as plain metadata, nothing more."""
    package = load_package(demo_package(0))
    assert package.manifest.declared["claimed_win_rate"] == 0.99
    raw = json.loads(json.dumps(package.manifest.raw))
    assert "certified" not in json.dumps(raw)
