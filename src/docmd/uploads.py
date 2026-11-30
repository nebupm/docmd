"""Streaming request-body handling with size limits enforced as bytes arrive.

FastAPI's ``UploadFile`` spools the whole body to disk before the handler runs,
so an oversized upload would be fully written before any check. These helpers
parse the stream directly and stop writing the moment a limit is crossed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from python_multipart import MultipartParser
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import parse_options_header
from starlette.requests import ClientDisconnect, Request

from docmd.errors import DocmdError, ErrorCode
from docmd.validation import normalize_extension

_MB = 1024 * 1024
_SAFE_EXT = re.compile(r"\.[a-z0-9]{1,10}")
MAX_FIELD_BYTES = 1024
FRAMING_ALLOWANCE = _MB  # multipart boundaries and headers, on top of file bytes


@dataclass
class Upload:
    index: int
    filename: str  # as sent by the client; used only to derive the output name
    ext: str  # lower-cased, with dot, from the client's filename
    path: Path  # server-chosen name inside the request's temp dir
    size: int = 0
    error: DocmdError | None = None


@dataclass
class ParsedForm:
    files: list[Upload] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)


def bad_request(message: str) -> DocmdError:
    return DocmdError(ErrorCode.BAD_REQUEST, message)


class _Receiver:
    """Callbacks for ``MultipartParser``; writes file parts straight to disk."""

    def __init__(
        self,
        dest_dir: Path,
        file_fields: tuple[str, ...],
        max_file_bytes: int,
        max_files: int,
        fail_fast: bool,
    ) -> None:
        self.dest_dir = dest_dir
        self.file_fields = file_fields
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.fail_fast = fail_fast
        self.form = ParsedForm()
        self.fatal: DocmdError | None = None

        self._mode = "discard"  # "file" | "field" | "discard"
        self._headers: dict[bytes, bytes] = {}
        self._hfield = b""
        self._hvalue = b""
        self._upload: Upload | None = None
        self._handle: BinaryIO | None = None
        self._field_name = ""
        self._field_buf = bytearray()

    # -- parser callbacks ---------------------------------------------------------

    def on_part_begin(self) -> None:
        self._headers = {}
        self._hfield = self._hvalue = b""
        self._mode = "discard"

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._hfield += data[start:end]

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._hvalue += data[start:end]

    def on_header_end(self) -> None:
        self._headers[self._hfield.lower()] = self._hvalue
        self._hfield = self._hvalue = b""

    def on_headers_finished(self) -> None:
        _, opts = parse_options_header(self._headers.get(b"content-disposition", b""))
        name = opts.get(b"name", b"").decode("utf-8", "replace")
        if b"filename" not in opts:
            self._mode, self._field_name, self._field_buf = "field", name, bytearray()
            return
        filename = opts[b"filename"].decode("utf-8", "replace")
        if name not in self.file_fields or not filename:
            return  # unknown field, or an empty file input: ignore
        if len(self.form.files) >= self.max_files:
            self.fatal = DocmdError(
                ErrorCode.TOO_MANY_FILES,
                f"You can convert up to {self.max_files} files at a time."
                if self.max_files > 1
                else "Send one file at a time to this endpoint.",
            )
            return
        index = len(self.form.files)
        ext = normalize_extension(filename)
        # The on-disk name is ours; the client's name never reaches the filesystem.
        suffix = ext if _SAFE_EXT.fullmatch(ext) else ""
        upload = Upload(index, filename, ext, self.dest_dir / f"upload-{index}{suffix}")
        self.form.files.append(upload)
        self._upload = upload
        self._handle = upload.path.open("wb")
        self._mode = "file"

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        chunk = data[start:end]
        if self._mode == "file":
            assert self._upload is not None and self._handle is not None
            self._upload.size += len(chunk)
            if self._upload.size > self.max_file_bytes:
                self._reject_current_file()
            else:
                self._handle.write(chunk)
        elif self._mode == "field":
            self._field_buf += chunk
            if len(self._field_buf) > MAX_FIELD_BYTES:
                self.fatal = bad_request("A form field in this request is too long.")

    def on_part_end(self) -> None:
        if self._mode == "field":
            self.form.fields[self._field_name] = self._field_buf.decode("utf-8", "replace").strip()
        self._close_file()
        self._mode = "discard"

    # -- helpers -------------------------------------------------------------------

    def _reject_current_file(self) -> None:
        assert self._upload is not None
        mb = self.max_file_bytes // _MB
        error = DocmdError(ErrorCode.TOO_LARGE, f"This file is larger than {mb} MB.")
        self._upload.error = error
        self._close_file()
        self._upload.path.unlink(missing_ok=True)  # drop what was written; keep reading
        self._mode = "discard"
        if self.fail_fast:
            self.fatal = error

    def _close_file(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


async def receive_multipart(
    request: Request,
    dest_dir: Path,
    *,
    file_fields: tuple[str, ...],
    max_file_bytes: int,
    max_files: int,
    fail_fast: bool,
) -> ParsedForm:
    """Stream a multipart upload into ``dest_dir``, enforcing limits while reading.

    With ``fail_fast`` an oversized file raises ``too_large`` immediately and the
    rest of the body is not read. Otherwise the file is recorded with ``error``
    set, its bytes are discarded, and the remaining parts are still processed.
    """
    media, params = parse_options_header(request.headers.get("content-type", "").encode("latin-1"))
    if media.lower() != b"multipart/form-data" or b"boundary" not in params:
        raise bad_request("Send the request as multipart/form-data.")

    mb = max_file_bytes // _MB
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_files * max_file_bytes + FRAMING_ALLOWANCE:
        raise DocmdError(
            ErrorCode.TOO_LARGE,
            f"This file is larger than {mb} MB."
            if max_files == 1
            else f"This upload is too large. The limit is {max_files} files of up to {mb} MB each.",
        )

    receiver = _Receiver(dest_dir, file_fields, max_file_bytes, max_files, fail_fast)
    parser = MultipartParser(
        params[b"boundary"],
        {
            "on_part_begin": receiver.on_part_begin,
            "on_header_field": receiver.on_header_field,
            "on_header_value": receiver.on_header_value,
            "on_header_end": receiver.on_header_end,
            "on_headers_finished": receiver.on_headers_finished,
            "on_part_data": receiver.on_part_data,
            "on_part_end": receiver.on_part_end,
        },
    )
    try:
        async for chunk in request.stream():
            parser.write(chunk)
            if receiver.fatal is not None:
                raise receiver.fatal
        parser.finalize()
    except FormParserError:
        raise bad_request("The upload was malformed. Try again.") from None
    except ClientDisconnect:
        raise bad_request("The upload was interrupted.") from None
    finally:
        receiver._close_file()
    return receiver.form


async def read_body_limited(request: Request, max_bytes: int) -> bytes:
    """Read a request body, rejecting it as soon as it exceeds ``max_bytes``."""
    mb = max_bytes // _MB
    too_large = DocmdError(ErrorCode.TOO_LARGE, f"This request is larger than {mb} MB.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise too_large
    chunks: list[bytes] = []
    total = 0
    try:
        async for chunk in request.stream():
            total += len(chunk)
            if total > max_bytes:
                raise too_large
            chunks.append(chunk)
    except ClientDisconnect:
        raise bad_request("The request was interrupted.") from None
    return b"".join(chunks)
