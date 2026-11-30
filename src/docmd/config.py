"""Settings read from environment variables with safe defaults (DESIGN §5).

Defaults are the "lite" image values. The "full" image overrides
``DOCMD_TIMEOUT_S`` and ``DOCMD_DEFAULT_PDF_ENGINE`` through its own ``ENV``.
Compose-only variables (``DOCMD_VARIANT``, ``DOCMD_BIND_HOST``, ``DOCMD_MEM_LIMIT``)
are not read here.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

_MB = 1024 * 1024
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8080
    max_upload_mb: int = 50
    max_batch_files: int = 20
    max_unzipped_mb: int = 500
    timeout_s: int = 120
    max_concurrent: int = 2
    worker_mem_mb: int = 0  # 0 = no per-worker cap; the container memory limit is the guard
    default_pdf_engine: str = "markitdown"
    auth_user: str | None = None
    auth_password: str | None = None
    log_level: str = "INFO"
    log_filenames: bool = False

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * _MB

    @property
    def max_unzipped_bytes(self) -> int:
        return self.max_unzipped_mb * _MB

    @property
    def auth_enabled(self) -> bool:
        return bool(self.auth_user and self.auth_password)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from ``env`` (defaults to ``os.environ``).

        Blank values count as unset, so ``DOCMD_AUTH_USER=`` in an ``.env`` file
        leaves auth off. Invalid numbers raise ``ValueError`` naming the variable.
        """
        e = os.environ if env is None else env
        d = cls()
        return cls(
            host=_text(e, "DOCMD_HOST") or d.host,
            port=_int(e, "DOCMD_PORT", d.port, maximum=65535),
            max_upload_mb=_int(e, "DOCMD_MAX_UPLOAD_MB", d.max_upload_mb),
            max_batch_files=_int(e, "DOCMD_MAX_BATCH_FILES", d.max_batch_files),
            max_unzipped_mb=_int(e, "DOCMD_MAX_UNZIPPED_MB", d.max_unzipped_mb),
            timeout_s=_int(e, "DOCMD_TIMEOUT_S", d.timeout_s),
            max_concurrent=_int(e, "DOCMD_MAX_CONCURRENT", d.max_concurrent),
            worker_mem_mb=_int(e, "DOCMD_WORKER_MEM_MB", d.worker_mem_mb, minimum=0),
            default_pdf_engine=(
                _text(e, "DOCMD_DEFAULT_PDF_ENGINE") or d.default_pdf_engine
            ).lower(),
            auth_user=_text(e, "DOCMD_AUTH_USER"),
            auth_password=_text(e, "DOCMD_AUTH_PASSWORD"),
            log_level=(_text(e, "DOCMD_LOG_LEVEL") or d.log_level).upper(),
            log_filenames=_bool(e, "DOCMD_LOG_FILENAMES", d.log_filenames),
        )


def _text(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    if value is None or not value.strip():
        return None
    return value.strip()


def _int(
    env: Mapping[str, str],
    name: str,
    default: int,
    *,
    minimum: int = 1,
    maximum: int | None = None,
) -> int:
    raw = _text(env, name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from None
    if value < minimum or (maximum is not None and value > maximum):
        limit = f"between {minimum} and {maximum}" if maximum else f"at least {minimum}"
        raise ValueError(f"{name} must be {limit}, got {value}")
    return value


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _text(env, name)
    if raw is None:
        return default
    low = raw.lower()
    if low in _TRUE:
        return True
    if low in _FALSE:
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")
