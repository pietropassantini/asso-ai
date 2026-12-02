"""Streaming multipart ingestion: the archive cap is enforced while reading.

Starlette's ``request.form()`` parses the whole body and spools the file part
to a temporary file before any size check can run, so a chunked upload
without ``Content-Length`` was counted only after the parser had acquired
it. This module feeds ``request.stream()`` straight into a
:class:`python_multipart.MultipartParser` and enforces both limits **as the
bytes arrive**:

- the total body is capped at ``max_body_bytes`` (multipart overhead
  included), counted per received chunk;
- the archive part is capped at the canonical ``max_archive_bytes``; the
  exception is raised on the chunk that exceeds it, so the arena never holds
  more than the limit and never writes a temporary file;
- text fields are capped individually and in count.

Nothing is extracted to disk, and the archive bytes are returned to be
hashed and stored in the same transaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header

from .errors import ArchiveTooLarge, BodyTooLarge, ValidationFailed

_FIELD_CAP = 4096
_MAX_FIELDS = 8


@dataclass
class ArchiveUpload:
    """One parsed upload: the archive bytes plus its text fields."""

    data: bytes
    filename: str
    fields: dict[str, str] = field(default_factory=dict)

    def require(self, name: str) -> str:
        value = self.fields.get(name, "").strip()
        if not value:
            raise ValidationFailed(f"multipart field {name!r} is required")
        return value


class _Collector:
    """Multipart callbacks enforcing the caps part by part."""

    def __init__(self, max_archive_bytes: int) -> None:
        self._max_archive_bytes = max_archive_bytes
        self._headers: dict[str, bytes] = {}
        self._field: bytes | None = None
        self._value: bytes | None = None
        self._part_name = ""
        self._part_filename: str | None = None
        self._buffer: list[bytes] = []
        self._received = 0
        self.archive: bytes | None = None
        self.archive_filename: str | None = None
        self.fields: dict[str, str] = {}

    # --- callbacks --------------------------------------------------------
    def part_begin(self) -> None:
        self._headers = {}
        self._field = None
        self._value = None
        self._part_name = ""
        self._part_filename = None
        self._buffer = []
        self._received = 0

    def header_field(self, data: bytes, start: int, end: int) -> None:
        self._field = (self._field or b"") + data[start:end]

    def header_value(self, data: bytes, start: int, end: int) -> None:
        self._value = (self._value or b"") + data[start:end]

    def header_end(self) -> None:
        if self._field is not None and self._value is not None:
            self._headers[self._field.decode("latin-1").lower()] = self._value
        self._field = None
        self._value = None

    def headers_finished(self) -> None:
        disposition = self._headers.get("content-disposition", b"").decode("latin-1")
        _, options = parse_options_header(disposition)
        name = options.get(b"name")
        filename = options.get(b"filename")
        self._part_name = name.decode("latin-1") if name else ""
        self._part_filename = filename.decode("latin-1") if filename else None
        if not self._part_name:
            raise ValidationFailed("multipart part without a field name")

    def part_data(self, data: bytes, start: int, end: int) -> None:
        chunk = bytes(data[start:end])
        self._received += len(chunk)
        if self._part_filename is not None:
            if self._received > self._max_archive_bytes:
                # Raised on the offending chunk: the arena never buffers past it.
                raise ArchiveTooLarge(self._received, self._max_archive_bytes)
            self._buffer.append(chunk)
            return
        if self._received > _FIELD_CAP:
            raise ValidationFailed(f"multipart field {self._part_name!r} is too long")
        self._buffer.append(chunk)

    def part_end(self) -> None:
        payload = b"".join(self._buffer)
        if self._part_filename is not None:
            if self.archive is not None:
                raise ValidationFailed("exactly one .asso archive is allowed")
            if not payload:
                raise ValidationFailed("the uploaded archive is empty")
            self.archive = payload
            self.archive_filename = self._part_filename
            return
        if len(self.fields) >= _MAX_FIELDS:
            raise ValidationFailed("too many multipart fields")
        self.fields[self._part_name] = payload.decode("utf-8", errors="replace")


def _parser(collector: _Collector, boundary: bytes) -> MultipartParser:
    return MultipartParser(
        boundary,
        {
            "on_part_begin": collector.part_begin,
            "on_header_field": collector.header_field,
            "on_header_value": collector.header_value,
            "on_header_end": collector.header_end,
            "on_headers_finished": collector.headers_finished,
            "on_part_data": collector.part_data,
            "on_part_end": collector.part_end,
        },
    )


async def read_archive_upload(
    request: Request, *, max_archive_bytes: int, max_body_bytes: int
) -> ArchiveUpload:
    """Read exactly one ``.asso`` part plus its text fields, cap-first.

    Raises :class:`BodyTooLarge` when the body exceeds the total cap (even
    without ``Content-Length``), :class:`ArchiveTooLarge` when the archive part
    exceeds the canonical limit, and :class:`ValidationFailed` for a malformed
    or unexpected form.
    """
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared = int(content_length)
        except ValueError as exc:
            raise ValidationFailed("invalid Content-Length") from exc
        if declared > max_body_bytes:
            # Cheapest possible refusal: before touching the body at all.
            raise BodyTooLarge(declared, max_body_bytes)

    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        raise ValidationFailed("Content-Type must be multipart/form-data")
    _, options = parse_options_header(content_type)
    boundary = options.get(b"boundary")
    if not boundary:
        raise ValidationFailed("multipart request without a boundary")

    collector = _Collector(max_archive_bytes)
    parser = _parser(collector, boundary)
    total = 0
    try:
        async for chunk in request.stream():
            total += len(chunk)
            if total > max_body_bytes:
                raise BodyTooLarge(total, max_body_bytes)
            if chunk:
                parser.write(chunk)
    except MultipartParseError as exc:
        raise ValidationFailed(f"malformed multipart body: {exc}") from exc

    if collector.archive is None or collector.archive_filename is None:
        raise ValidationFailed("multipart field 'file' is required")
    return ArchiveUpload(
        data=collector.archive,
        filename=collector.archive_filename,
        fields=collector.fields,
    )
