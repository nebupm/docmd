from __future__ import annotations

import dataclasses

import pytest

from docmd.config import Settings
from docmd.errors import HTTP_STATUS, ErrorCode, error_body


def test_defaults() -> None:
    s = Settings.from_env({})
    assert s.port == 8080
    assert s.max_upload_mb == 50
    assert s.max_upload_bytes == 50 * 1024 * 1024
    assert s.timeout_s == 120
    assert s.default_pdf_engine == "markitdown"
    assert not s.auth_enabled
    assert s.log_filenames is False


def test_overrides_and_normalisation() -> None:
    s = Settings.from_env(
        {
            "DOCMD_PORT": "9000",
            "DOCMD_DEFAULT_PDF_ENGINE": "Docling",
            "DOCMD_LOG_LEVEL": "debug",
            "DOCMD_LOG_FILENAMES": "TRUE",
            "DOCMD_AUTH_USER": "u",
            "DOCMD_AUTH_PASSWORD": "p",
        }
    )
    assert (s.port, s.default_pdf_engine, s.log_level) == (9000, "docling", "DEBUG")
    assert s.log_filenames and s.auth_enabled


def test_blank_values_count_as_unset() -> None:
    s = Settings.from_env({"DOCMD_AUTH_USER": "", "DOCMD_AUTH_PASSWORD": "  ", "DOCMD_PORT": ""})
    assert s.port == 8080 and not s.auth_enabled


def test_auth_needs_both_values() -> None:
    assert not Settings.from_env({"DOCMD_AUTH_USER": "u"}).auth_enabled


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DOCMD_PORT", "abc"),
        ("DOCMD_PORT", "0"),
        ("DOCMD_PORT", "70000"),
        ("DOCMD_MAX_UPLOAD_MB", "-5"),
        ("DOCMD_LOG_FILENAMES", "maybe"),
    ],
)
def test_invalid_values_name_the_variable(name: str, value: str) -> None:
    with pytest.raises(ValueError, match=name):
        Settings.from_env({name: value})


def test_settings_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        Settings().port = 1  # type: ignore[misc]


def test_every_error_code_has_a_status() -> None:
    assert set(HTTP_STATUS) == set(ErrorCode)
    assert HTTP_STATUS[ErrorCode.TIMEOUT] == 504
    assert HTTP_STATUS[ErrorCode.BUSY] == 503


def test_error_body_shape() -> None:
    assert error_body(ErrorCode.TOO_LARGE, "x") == {"error": {"code": "too_large", "message": "x"}}


def test_worker_memory_cap_is_off_by_default_and_zero_is_valid() -> None:
    assert Settings.from_env({}).worker_mem_mb == 0
    assert Settings.from_env({"DOCMD_WORKER_MEM_MB": "0"}).worker_mem_mb == 0
    assert Settings.from_env({"DOCMD_WORKER_MEM_MB": "1024"}).worker_mem_mb == 1024


def test_worker_memory_cap_rejects_negative_and_other_settings_still_need_one() -> None:
    with pytest.raises(ValueError, match="DOCMD_WORKER_MEM_MB must be at least 0"):
        Settings.from_env({"DOCMD_WORKER_MEM_MB": "-1"})
    with pytest.raises(ValueError, match="DOCMD_TIMEOUT_S must be at least 1"):
        Settings.from_env({"DOCMD_TIMEOUT_S": "0"})
