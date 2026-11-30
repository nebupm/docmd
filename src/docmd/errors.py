"""Error codes, their HTTP status mapping, and the shared JSON error shape (DESIGN §8)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    UNSUPPORTED_TYPE = "unsupported_type"
    UNSUPPORTED_FOR_ENGINE = "unsupported_for_engine"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    TOO_LARGE = "too_large"
    TOO_MANY_FILES = "too_many_files"
    CONVERSION_FAILED = "conversion_failed"
    BUSY = "busy"
    TIMEOUT = "timeout"
    UNAUTHORIZED = "unauthorized"
    BAD_REQUEST = "bad_request"


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.UNSUPPORTED_TYPE: 415,
    ErrorCode.UNSUPPORTED_FOR_ENGINE: 415,
    ErrorCode.ENGINE_UNAVAILABLE: 400,
    ErrorCode.TOO_LARGE: 413,
    ErrorCode.TOO_MANY_FILES: 413,
    ErrorCode.CONVERSION_FAILED: 422,
    ErrorCode.BUSY: 503,
    ErrorCode.TIMEOUT: 504,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.BAD_REQUEST: 400,
}


def error_body(code: ErrorCode | str, message: str) -> dict[str, Any]:
    """Build the shared error payload: ``{"error": {"code": ..., "message": ...}}``."""
    return {"error": {"code": str(code), "message": message}}


class DocmdError(Exception):
    """Base class for every error that is safe to show to the user.

    ``message`` is always user-facing: it must never contain server paths,
    document content, or raw exception text.
    """

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def status_code(self) -> int:
        return HTTP_STATUS[self.code]

    def to_dict(self) -> dict[str, Any]:
        return error_body(self.code, self.message)
