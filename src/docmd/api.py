"""HTTP route handlers (DESIGN §8)."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ValidationError

from docmd import __version__
from docmd.bundling import REPORT_NAME, build_report, build_zip
from docmd.config import Settings
from docmd.engines.registry import Registry
from docmd.errors import DocmdError
from docmd.logs import log_event
from docmd.naming import dedupe, safe_output_name
from docmd.runner import Runner
from docmd.uploads import Upload, bad_request, read_body_limited, receive_multipart
from docmd.validation import validate_content

BUNDLE_MAX_BYTES = 50 * 1024 * 1024

router = APIRouter()


@dataclass
class AppState:
    settings: Settings
    registry: Registry
    runner: Runner


@dataclass
class Converted:
    upload: Upload
    engine: str
    title: str | None
    warnings: list[str]
    duration_ms: int
    markdown: bytes


def _state(request: Request) -> AppState:
    return request.app.state.docmd


# --- shared conversion path ----------------------------------------------------------


async def _convert_upload(
    state: AppState, upload: Upload, engine_requested: str, workdir: Path, request_id: str
) -> Converted:
    """Validate, route and convert one uploaded file. Raises ``DocmdError``."""
    started = time.monotonic()
    engine: str | None = None
    try:
        if upload.error is not None:
            raise upload.error
        engine = state.registry.resolve(upload.ext, engine_requested)
        validate_content(
            upload.path, upload.ext, max_unzipped_bytes=state.settings.max_unzipped_bytes
        )
        dst = workdir / f"out-{upload.index}.md"
        outcome = await state.runner.convert(engine, upload.path, dst)
        markdown = dst.read_bytes()
    except DocmdError as exc:
        _log(state, request_id, upload, engine, started, exc.code.value)
        raise
    _log(state, request_id, upload, engine, started, "ok")
    return Converted(
        upload, outcome.engine, outcome.title, outcome.warnings, outcome.duration_ms, markdown
    )


def _log(
    state: AppState,
    request_id: str,
    upload: Upload,
    engine: str | None,
    started: float,
    outcome: str,
) -> None:
    fields: dict[str, Any] = {
        "request_id": request_id,
        "ext": upload.ext,
        "size": upload.size,
        "engine": engine,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "outcome": outcome,
    }
    if state.settings.log_filenames:
        fields["filename"] = upload.filename
    log_event("convert", **fields)


def content_disposition(filename: str) -> str:
    """``attachment`` header with an ASCII fallback and an RFC 5987 ``filename*``."""
    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


# --- endpoints ------------------------------------------------------------------------


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/info")
async def info(request: Request) -> dict[str, Any]:
    state = _state(request)
    s = state.settings
    return {
        "version": __version__,
        "variant": "full" if "docling" in state.registry.available else "lite",
        "engines": state.registry.info(),
        "default_pdf_engine": state.registry.resolve(".pdf"),
        "limits": {
            "max_upload_mb": s.max_upload_mb,
            "max_batch_files": s.max_batch_files,
            "max_unzipped_mb": s.max_unzipped_mb,
            "timeout_s": s.timeout_s,
        },
    }


_CONVERT_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "engine": {"type": "string", "default": "auto"},
                    },
                }
            }
        },
    }
}
_BATCH_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["files"],
                    "properties": {
                        "files": {
                            "type": "array",
                            "items": {"type": "string", "format": "binary"},
                        },
                        "engine": {"type": "string", "default": "auto"},
                    },
                }
            }
        },
    }
}
_BUNDLE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "required": ["files"],
                    "properties": {
                        "files": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["name", "content"],
                                "properties": {
                                    "name": {"type": "string"},
                                    "content": {"type": "string"},
                                },
                            },
                        }
                    },
                }
            }
        },
    }
}


@router.post("/api/convert", openapi_extra=_CONVERT_BODY)
async def convert(request: Request) -> Response:
    """Convert one document. Multipart fields: ``file`` and optional ``engine``."""
    state = _state(request)
    request_id = request.state.request_id
    workdir = Path(tempfile.mkdtemp(prefix="docmd-"))
    try:
        form = await receive_multipart(
            request,
            workdir,
            file_fields=("file",),
            max_file_bytes=state.settings.max_upload_bytes,
            max_files=1,
            fail_fast=True,
        )
        if not form.files:
            raise bad_request("No file was uploaded. Send a document in the `file` field.")
        result = await _convert_upload(
            state, form.files[0], form.fields.get("engine", "auto"), workdir, request_id
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)  # a killed worker can't clean up after itself

    return Response(
        content=result.markdown,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": content_disposition(safe_output_name(result.upload.filename)),
            "X-Docmd-Engine": result.engine,
            "X-Docmd-Duration-Ms": str(result.duration_ms),
            "X-Docmd-Warnings": str(len(result.warnings)),
        },
    )


@router.post("/api/convert/batch", openapi_extra=_BATCH_BODY)
async def convert_batch(request: Request) -> Response:
    """Convert several documents into one zip. Failures are listed in ``_report.json``."""
    state = _state(request)
    request_id = request.state.request_id
    workdir = Path(tempfile.mkdtemp(prefix="docmd-"))
    try:
        form = await receive_multipart(
            request,
            workdir,
            file_fields=("files",),
            max_file_bytes=state.settings.max_upload_bytes,
            max_files=state.settings.max_batch_files,
            fail_fast=False,
        )
        if not form.files:
            raise bad_request("No files were uploaded. Send documents in the `files` field.")
        engine_requested = form.fields.get("engine", "auto")

        converted: list[Converted | None] = []
        errors: list[DocmdError | None] = []
        for upload in form.files:
            try:
                converted.append(
                    await _convert_upload(state, upload, engine_requested, workdir, request_id)
                )
                errors.append(None)
            except DocmdError as exc:
                converted.append(None)
                errors.append(exc)

        names = iter(
            dedupe(safe_output_name(c.upload.filename) for c in converted if c is not None)
        )
        entries: list[tuple[str, bytes]] = []
        report: list[dict[str, Any]] = []
        for upload, result, error in zip(form.files, converted, errors, strict=True):
            if result is not None:
                name = next(names)
                entries.append((name, result.markdown))
                report.append(
                    {
                        "file": upload.filename,
                        "status": "ok",
                        "output": name,
                        "engine": result.engine,
                        "duration_ms": result.duration_ms,
                        "warnings": result.warnings,
                    }
                )
            else:
                assert error is not None
                report.append(
                    {
                        "file": upload.filename,
                        "status": "error",
                        "error": {"code": error.code.value, "message": error.message},
                    }
                )
        entries.append((REPORT_NAME, build_report(report, request_id)))
        archive = build_zip(entries)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    return Response(
        content=archive,
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition("docmd-batch.zip")},
    )


class BundleFile(BaseModel):
    name: str
    content: str


class BundleRequest(BaseModel):
    files: list[BundleFile]


@router.post("/api/bundle", openapi_extra=_BUNDLE_BODY)
async def bundle(request: Request) -> Response:
    """Zip already-converted Markdown, so the UI's "Download all" converts nothing twice."""
    body = await read_body_limited(request, BUNDLE_MAX_BYTES)
    try:
        payload = BundleRequest.model_validate(json.loads(body))
    except (ValueError, ValidationError):
        raise bad_request(
            'Send JSON like {"files": [{"name": "a.md", "content": "..."}]}.'
        ) from None
    if not payload.files:
        raise bad_request("There are no files to bundle.")

    names = dedupe(safe_output_name(f.name) for f in payload.files)
    archive = build_zip(
        (name, f.content.encode("utf-8")) for name, f in zip(names, payload.files, strict=True)
    )
    return Response(
        content=archive,
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition("docmd-markdown.zip")},
    )
