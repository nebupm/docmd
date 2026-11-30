from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from docmd.errors import DocmdError, ErrorCode
from docmd.validation import (
    MAX_ZIP_MEMBERS,
    normalize_extension,
    validate_content,
    validate_extension,
)

LIMIT = 500 * 1024 * 1024
ALLOWED = frozenset({".pdf", ".docx", ".txt"})


def make_zip(path: Path, members: dict[str, bytes], *, compress: bool = False) -> Path:
    method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(path, "w", method) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def code_of(exc: pytest.ExceptionInfo[DocmdError]) -> ErrorCode:
    return exc.value.code


# --- extension --------------------------------------------------------------------------------


def test_normalize_extension() -> None:
    assert normalize_extension("Report.PDF") == ".pdf"
    assert normalize_extension("C:\\x\\a.Docx") == ".docx"
    assert normalize_extension("noext") == ""


def test_allowed_extension_passes() -> None:
    validate_extension(".pdf", ALLOWED)


@pytest.mark.parametrize(
    ("ext", "target", "app"),
    [(".doc", ".docx", "Word"), (".ppt", ".pptx", "PowerPoint"), (".xls", ".xlsx", "Excel")],
)
def test_legacy_formats_get_actionable_message(ext: str, target: str, app: str) -> None:
    with pytest.raises(DocmdError) as exc:
        validate_extension(ext, ALLOWED)
    assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE
    assert (
        exc.value.message == f"{ext} isn't supported. Save it as {target} in {app}, then try again."
    )


def test_unknown_and_missing_extensions_rejected() -> None:
    for ext in (".exe", ""):
        with pytest.raises(DocmdError) as exc:
            validate_extension(ext, ALLOWED)
        assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE


# --- magic bytes ------------------------------------------------------------------------------


def test_real_pdf_header_passes(tmp_path: Path) -> None:
    f = tmp_path / "a.pdf"
    f.write_bytes(b"%PDF-1.7\n...")
    validate_content(f, ".pdf", max_unzipped_bytes=LIMIT)


def test_pdf_header_after_short_preamble_passes(tmp_path: Path) -> None:
    f = tmp_path / "a.pdf"
    f.write_bytes(b"\n\n  junk\n%PDF-1.4\n...")
    validate_content(f, ".pdf", max_unzipped_bytes=LIMIT)


def test_text_renamed_to_pdf_rejected(tmp_path: Path, fixtures: Path) -> None:
    with pytest.raises(DocmdError) as exc:
        validate_content(fixtures / "renamed.pdf", ".pdf", max_unzipped_bytes=LIMIT)
    assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE
    assert exc.value.message == (
        "This file doesn't look like a real PDF. It may be damaged or renamed."
    )


def test_empty_file_with_binary_extension_rejected(tmp_path: Path) -> None:
    f = tmp_path / "a.docx"
    f.write_bytes(b"")
    with pytest.raises(DocmdError) as exc:
        validate_content(f, ".docx", max_unzipped_bytes=LIMIT)
    assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE


def test_plain_text_types_have_no_magic_requirement(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(b"")
    validate_content(f, ".txt", max_unzipped_bytes=LIMIT)


def test_rtf_requires_rtf_header(tmp_path: Path) -> None:
    good, bad = tmp_path / "g.rtf", tmp_path / "b.rtf"
    good.write_bytes(b"{\\rtf1\\ansi hello}")
    bad.write_bytes(b"not rtf")
    validate_content(good, ".rtf", max_unzipped_bytes=LIMIT)
    with pytest.raises(DocmdError):
        validate_content(bad, ".rtf", max_unzipped_bytes=LIMIT)


# --- zip containers ---------------------------------------------------------------------------


def test_valid_ooxml_passes(fixtures: Path) -> None:
    for name in ("sample.docx", "sample.pptx", "sample.xlsx"):
        validate_content(fixtures / name, f".{name.split('.')[1]}", max_unzipped_bytes=LIMIT)


def test_odt_passes(fixtures: Path) -> None:
    if not (fixtures / "sample.odt").exists():
        pytest.skip("sample.odt not generated (pandoc missing)")
    validate_content(fixtures / "sample.odt", ".odt", max_unzipped_bytes=LIMIT)


def test_pk_header_but_not_a_zip_rejected(fixtures: Path) -> None:
    with pytest.raises(DocmdError) as exc:
        validate_content(fixtures / "corrupt.docx", ".docx", max_unzipped_bytes=LIMIT)
    assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE


def test_zip_without_content_types_rejected_for_ooxml(tmp_path: Path) -> None:
    f = make_zip(tmp_path / "a.docx", {"word/document.xml": b"<x/>"})
    with pytest.raises(DocmdError) as exc:
        validate_content(f, ".docx", max_unzipped_bytes=LIMIT)
    assert code_of(exc) is ErrorCode.UNSUPPORTED_TYPE


def test_zip_without_content_types_allowed_for_odt(tmp_path: Path) -> None:
    # Only OOXML requires [Content_Types].xml.
    f = make_zip(tmp_path / "a.odt", {"mimetype": b"application/vnd.oasis.opendocument.text"})
    validate_content(f, ".odt", max_unzipped_bytes=LIMIT)


def test_zip_bomb_by_declared_size_rejected(tmp_path: Path) -> None:
    # 6 MB of zeros compresses to a few KB but declares 6 MB uncompressed.
    f = make_zip(
        tmp_path / "bomb.docx",
        {"[Content_Types].xml": b"<x/>", "word/big.bin": b"\0" * (6 * 1024 * 1024)},
        compress=True,
    )
    assert f.stat().st_size < 100 * 1024  # the file on disk is tiny
    with pytest.raises(DocmdError) as exc:
        validate_content(f, ".docx", max_unzipped_bytes=5 * 1024 * 1024)
    assert code_of(exc) is ErrorCode.TOO_LARGE
    assert "5 MB" in exc.value.message


def test_archive_just_under_limit_passes(tmp_path: Path) -> None:
    f = make_zip(
        tmp_path / "ok.docx",
        {"[Content_Types].xml": b"<x/>", "word/big.bin": b"\0" * (1024 * 1024)},
        compress=True,
    )
    validate_content(f, ".docx", max_unzipped_bytes=5 * 1024 * 1024)


def test_too_many_members_rejected(tmp_path: Path) -> None:
    members = {f"f{i}": b"" for i in range(MAX_ZIP_MEMBERS + 1)}
    members["[Content_Types].xml"] = b"<x/>"
    f = make_zip(tmp_path / "many.docx", members)
    with pytest.raises(DocmdError) as exc:
        validate_content(f, ".docx", max_unzipped_bytes=LIMIT)
    assert code_of(exc) is ErrorCode.TOO_LARGE
