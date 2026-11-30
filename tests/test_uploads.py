"""Streaming upload limits: oversized bodies must be cut off while still arriving."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from starlette.requests import Request

from docmd.errors import DocmdError, ErrorCode
from docmd.uploads import receive_multipart

BOUNDARY = "testboundary"
MB = 1024 * 1024
CHUNK = 64 * 1024


def multipart_body(files: list[tuple[str, bytes]], field: str = "file") -> bytes:
    parts = []
    for name, data in files:
        head = (
            f"--{BOUNDARY}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        parts.append(head + data + b"\r\n")
    return b"".join(parts) + f"--{BOUNDARY}--\r\n".encode()


class Stream:
    """A fake ASGI receive channel that counts how many chunks the app actually read."""

    def __init__(self, body: bytes, *, declare_length: bool = False) -> None:
        self.chunks = [body[i : i + CHUNK] for i in range(0, len(body), CHUNK)]
        self.consumed = 0
        headers = [(b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode())]
        if declare_length:
            headers.append((b"content-length", str(len(body)).encode()))
        self.request = Request(
            {"type": "http", "method": "POST", "path": "/", "headers": headers}, self.receive
        )

    async def receive(self) -> dict:
        if self.consumed < len(self.chunks):
            chunk = self.chunks[self.consumed]
            self.consumed += 1
            return {"type": "http.request", "body": chunk, "more_body": True}
        return {"type": "http.request", "body": b"", "more_body": False}


def receive(stream: Stream, dest: Path, **kwargs):
    defaults = {"file_fields": ("file",), "max_file_bytes": MB, "max_files": 1, "fail_fast": True}
    return asyncio.run(receive_multipart(stream.request, dest, **(defaults | kwargs)))


def test_oversized_upload_is_cut_off_before_it_is_fully_read(tmp_path: Path) -> None:
    stream = Stream(multipart_body([("big.txt", b"x" * (8 * MB))]))
    with pytest.raises(DocmdError) as exc:
        receive(stream, tmp_path)
    assert exc.value.code is ErrorCode.TOO_LARGE
    assert exc.value.message == "This file is larger than 1 MB."
    # 8 MB is 128 chunks; the 1 MB limit trips after about 17.
    assert stream.consumed < 25 < len(stream.chunks)
    assert list(tmp_path.iterdir()) == []  # the partial file was removed


def test_file_at_exactly_the_limit_is_accepted(tmp_path: Path) -> None:
    form = receive(Stream(multipart_body([("a.txt", b"x" * MB)])), tmp_path)
    assert form.files[0].size == MB
    assert form.files[0].path.stat().st_size == MB
    assert form.files[0].error is None


def test_one_byte_over_the_limit_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(DocmdError) as exc:
        receive(Stream(multipart_body([("a.txt", b"x" * (MB + 1))])), tmp_path)
    assert exc.value.code is ErrorCode.TOO_LARGE


def test_declared_content_length_over_the_cap_is_rejected_without_reading(tmp_path: Path) -> None:
    stream = Stream(multipart_body([("a.txt", b"x" * (3 * MB))]), declare_length=True)
    with pytest.raises(DocmdError) as exc:
        receive(stream, tmp_path)
    assert exc.value.code is ErrorCode.TOO_LARGE
    assert stream.consumed == 0


def test_batch_mode_records_oversized_file_and_keeps_going(tmp_path: Path) -> None:
    body = multipart_body([("big.txt", b"x" * (2 * MB)), ("ok.txt", b"hello")], field="files")
    form = receive(Stream(body), tmp_path, file_fields=("files",), max_files=5, fail_fast=False)
    big, ok = form.files
    assert big.error is not None and big.error.code is ErrorCode.TOO_LARGE
    assert not big.path.exists()
    assert ok.error is None and ok.path.read_bytes() == b"hello"


def test_too_many_files(tmp_path: Path) -> None:
    body = multipart_body([("a.txt", b"1"), ("b.txt", b"2"), ("c.txt", b"3")], field="files")
    with pytest.raises(DocmdError) as exc:
        receive(Stream(body), tmp_path, file_fields=("files",), max_files=2, fail_fast=False)
    assert exc.value.code is ErrorCode.TOO_MANY_FILES


def test_client_filename_never_reaches_the_filesystem(tmp_path: Path) -> None:
    form = receive(Stream(multipart_body([("../../etc/pass wd.TXT", b"hi")])), tmp_path)
    upload = form.files[0]
    assert upload.path == tmp_path / "upload-0.txt"
    assert upload.ext == ".txt"
    assert upload.filename == "../../etc/pass wd.TXT"  # kept only to derive the output name


def test_odd_extension_is_not_used_on_disk(tmp_path: Path) -> None:
    form = receive(Stream(multipart_body([("a.t x;t", b"hi")])), tmp_path)
    assert form.files[0].path.name == "upload-0"


def test_non_file_fields_are_collected(tmp_path: Path) -> None:
    body = (
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="engine"\r\n\r\npandoc\r\n'
    ).encode() + multipart_body([("a.txt", b"hi")])
    form = receive(Stream(body), tmp_path)
    assert form.fields == {"engine": "pandoc"}
    assert len(form.files) == 1


def test_wrong_content_type_is_a_bad_request(tmp_path: Path) -> None:
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [(b"content-type", b"text/plain")],
        },
        Stream(b"").receive,
    )
    with pytest.raises(DocmdError) as exc:
        asyncio.run(
            receive_multipart(
                request,
                tmp_path,
                file_fields=("file",),
                max_file_bytes=MB,
                max_files=1,
                fail_fast=True,
            )
        )
    assert exc.value.code is ErrorCode.BAD_REQUEST
