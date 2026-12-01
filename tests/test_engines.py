"""Engine and routing tests. Assertions are on content, never on exact output."""

from __future__ import annotations

from pathlib import Path

import pytest

from docmd.engines.base import NO_TEXT_WARNING, ConversionError, normalize_images, write_markdown
from docmd.engines.markitdown_engine import MarkItDownEngine
from docmd.engines.pandoc_engine import PandocEngine
from docmd.engines.registry import Registry
from docmd.errors import DocmdError, ErrorCode
from docmd.validation import validate_content

MAX_UNZIPPED = 500 * 1024 * 1024

markitdown = MarkItDownEngine()
pandoc = PandocEngine()
needs_pandoc = pytest.mark.skipif(not pandoc.is_available(), reason="pandoc not installed")


def convert(engine, src: Path, tmp_path: Path):
    dst = tmp_path / "out.md"
    result = engine.convert(src, dst)
    raw = dst.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "BOM present"
    assert b"\r" not in raw, "CRLF present"
    assert raw == b"" or raw.endswith(b"\n")
    return result, raw.decode("utf-8")


# --- MarkItDown: content per format -----------------------------------------------------------


def test_docx(fixtures: Path, tmp_path: Path) -> None:
    result, md = convert(markitdown, fixtures / "sample.docx", tmp_path)
    assert "# Quarterly Report" in md
    assert "## Highlights" in md
    assert "* Alpha item" in md or "- Alpha item" in md
    assert "Widget" in md and "42" in md
    assert result.title == "Quarterly Report"


def test_pptx(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "sample.pptx", tmp_path)
    for title in ("Roadmap Overview", "Key Results", "Next Steps"):
        assert title in md


def test_xlsx_has_both_sheets_and_cells(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "sample.xlsx", tmp_path)
    assert "Sales" in md and "Costs" in md
    assert "North" in md and "1200" in md and "Rent" in md


def test_pdf_text_and_table_cells(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "sample.pdf", tmp_path)
    assert "Quarterly Report" in md
    assert "Revenue grew steadily" in md
    assert "Widget" in md and "42" in md


def test_csv_becomes_table(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "sample.csv", tmp_path)
    assert "| Name | Score |" in md
    assert "| Grace | 98 |" in md


def test_html(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "sample.html", tmp_path)
    assert "# Quarterly Report" in md
    assert "Alpha item" in md
    assert "Widget" in md


@pytest.mark.parametrize(("name", "needle"), [("sample.json", "docmd"), ("sample.xml", "Alpha")])
def test_structured_text(fixtures: Path, tmp_path: Path, name: str, needle: str) -> None:
    _, md = convert(markitdown, fixtures / name, tmp_path)
    assert needle in md


def test_unicode_content_and_filename_survive(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(markitdown, fixtures / "文書-тест.txt", tmp_path)
    assert "Zürich" in md and "日本語" in md and "Привет" in md


def test_empty_text_file_warns_not_fails(fixtures: Path, tmp_path: Path) -> None:
    result, md = convert(markitdown, fixtures / "empty.txt", tmp_path)
    assert md == ""
    assert result.warnings == [NO_TEXT_WARNING]


def test_empty_docx_warns_not_fails(fixtures: Path, tmp_path: Path) -> None:
    result, md = convert(markitdown, fixtures / "empty.docx", tmp_path)
    assert md.strip() == ""
    assert NO_TEXT_WARNING in result.warnings


def test_images_become_placeholders(fixtures: Path, tmp_path: Path) -> None:
    for name in ("sample.docx", "sample.pptx"):
        _, md = convert(markitdown, fixtures / name, tmp_path)
        assert "data:" not in md
        assert "base64" not in md
        assert "](image-1)" in md


def test_failure_message_hides_internals(fixtures: Path, tmp_path: Path) -> None:
    # A zip-looking but broken .docx makes MarkItDown raise internally.
    bad = tmp_path / "secret-path-name.docx"
    bad.write_bytes((fixtures / "corrupt.docx").read_bytes())
    with pytest.raises(ConversionError) as exc:
        markitdown.convert(bad, tmp_path / "out.md")
    assert exc.value.code is ErrorCode.CONVERSION_FAILED
    assert "secret-path-name" not in exc.value.message
    assert str(tmp_path) not in exc.value.message
    assert "Traceback" not in exc.value.message


# --- Pandoc -----------------------------------------------------------------------------------


@needs_pandoc
def test_odt_via_pandoc(fixtures: Path, tmp_path: Path) -> None:
    if not (fixtures / "sample.odt").exists():
        pytest.skip("sample.odt not generated")
    result, md = convert(pandoc, fixtures / "sample.odt", tmp_path)
    assert "# Quarterly Report" in md
    assert "Widget" in md and "42" in md
    assert "<span" not in md
    assert result.title == "Quarterly Report"


@needs_pandoc
def test_rtf_via_pandoc(fixtures: Path, tmp_path: Path) -> None:
    if not (fixtures / "sample.rtf").exists():
        pytest.skip("sample.rtf not generated")
    _, md = convert(pandoc, fixtures / "sample.rtf", tmp_path)
    assert "Quarterly Report" in md and "Widget" in md


@needs_pandoc
def test_docx_via_pandoc_when_selected(fixtures: Path, tmp_path: Path) -> None:
    _, md = convert(pandoc, fixtures / "sample.docx", tmp_path)
    assert "Quarterly Report" in md and "Alpha item" in md
    assert "media/" not in md  # image paths replaced by placeholders


@needs_pandoc
def test_pandoc_failure_is_conversion_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.odt"
    bad.write_bytes(b"PK\x03\x04 not really")
    with pytest.raises(ConversionError) as exc:
        pandoc.convert(bad, tmp_path / "out.md")
    assert str(tmp_path) not in exc.value.message


# --- Shared helpers ---------------------------------------------------------------------------


def test_normalize_images() -> None:
    text = (
        "![](data:image/png;base64...) and ![Logo](media/image1.png) and "
        '![x](https://example.com/a_(b).png "title")'
    )
    assert normalize_images(text) == ("![image](image-1) and ![Logo](image-2) and ![x](image-3)")


def test_write_markdown_normalises_endings(tmp_path: Path) -> None:
    dst = tmp_path / "o.md"
    write_markdown(dst, "﻿a\r\nb\rc\n\n\n")
    assert dst.read_bytes() == b"a\nb\nc\n"


# --- Registry and routing ---------------------------------------------------------------------


def test_registry_reports_engines() -> None:
    reg = Registry()
    assert "markitdown" in reg.available
    assert ".pdf" in reg.allowed_extensions()
    assert set(reg.info()["markitdown"]) >= {".docx", ".pdf", ".csv"}


@pytest.mark.parametrize(
    "ext", [".pdf", ".docx", ".pptx", ".xlsx", ".csv", ".html", ".htm", ".json", ".xml", ".txt"]
)
def test_auto_routes_core_formats_to_markitdown(ext: str) -> None:
    assert Registry().resolve(ext) == "markitdown"


@needs_pandoc
@pytest.mark.parametrize("ext", [".odt", ".epub", ".rtf"])
def test_auto_routes_pandoc_formats(ext: str) -> None:
    assert Registry().resolve(ext) == "pandoc"


def test_extension_matching_is_case_insensitive() -> None:
    assert Registry().resolve(".DOCX") == "markitdown"


def test_legacy_formats_rejected_with_hint() -> None:
    with pytest.raises(DocmdError) as exc:
        Registry().resolve(".doc")
    assert exc.value.code is ErrorCode.UNSUPPORTED_TYPE
    assert "Save it as .docx" in exc.value.message


def test_unknown_extension_rejected() -> None:
    with pytest.raises(DocmdError) as exc:
        Registry().resolve(".exe")
    assert exc.value.code is ErrorCode.UNSUPPORTED_TYPE


@needs_pandoc
def test_explicit_engine_must_support_type() -> None:
    with pytest.raises(DocmdError) as exc:
        Registry().resolve(".csv", "pandoc")
    assert exc.value.code is ErrorCode.UNSUPPORTED_FOR_ENGINE


def test_explicit_engine_not_installed() -> None:
    with pytest.raises(DocmdError) as exc:
        Registry().resolve(".pdf", "docling")
    assert exc.value.code is ErrorCode.ENGINE_UNAVAILABLE
    assert exc.value.status_code == 400


@needs_pandoc
def test_explicit_pandoc_for_docx_is_allowed() -> None:
    assert Registry().resolve(".docx", "pandoc") == "pandoc"


def test_missing_pandoc_gives_engine_unavailable_not_unsupported(monkeypatch) -> None:
    monkeypatch.setattr(PandocEngine, "is_available", lambda self: False)
    with pytest.raises(DocmdError) as exc:
        Registry().resolve(".odt")
    assert exc.value.code is ErrorCode.ENGINE_UNAVAILABLE
    assert "Pandoc" in exc.value.message


def test_missing_pdf_engine_falls_back_to_markitdown() -> None:
    assert Registry(default_pdf_engine="docling").resolve(".pdf") == "markitdown"


# --- Acceptance: every fixture converts or fails with a documented code -----------------------

DOCUMENTED = {c for c in ErrorCode}


def test_every_fixture_converts_or_fails_with_documented_code(
    fixtures: Path, tmp_path: Path
) -> None:
    reg = Registry()
    converted = failed = 0
    for src in sorted(fixtures.iterdir()):
        ext = src.suffix.lower()
        try:
            name = reg.resolve(ext)
            validate_content(src, ext, max_unzipped_bytes=MAX_UNZIPPED)
            result = reg.get(name).convert(src, tmp_path / "out.md")
            assert result.engine == name
            converted += 1
        except DocmdError as err:
            assert err.code in DOCUMENTED
            failed += 1
    assert converted >= 10
    # corrupt.docx, renamed.pdf, legacy.doc, empty.docx(no: converts with warning)
    assert failed >= 3


def test_markitdown_lets_memory_errors_through(
    fixtures: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import markitdown

    def out_of_memory(*_args, **_kwargs):
        raise MemoryError

    monkeypatch.setattr(markitdown.MarkItDown, "convert_local", out_of_memory)
    with pytest.raises(MemoryError):  # the worker maps this to "needs more memory"
        MarkItDownEngine().convert(fixtures / "sample.csv", tmp_path / "o.md")
