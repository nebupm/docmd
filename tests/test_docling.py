"""The Docling engine, image validation, and the routing around them (DESIGN 6.2, 9.2).

Tests marked ``real_docling`` run the real engine: they need Docling and its prefetched
models (``uv sync --extra docling`` then ``uv run docling-tools models download layout
tableformer rapidocr``, or the full image) and skip themselves otherwise. Everything else
here runs on any install.
"""

from __future__ import annotations

import struct
import warnings
import zlib
from pathlib import Path

import pytest
from PIL import Image

from docmd.engines.base import (
    NO_TEXT_AFTER_OCR_WARNING,
    ConversionError,
    normalize_images,
)
from docmd.engines.docling_engine import DoclingEngine
from docmd.engines.registry import Registry
from docmd.errors import DocmdError, ErrorCode
from docmd.validation import MAX_IMAGE_PIXELS, validate_content

LIMIT = 500 * 1024 * 1024
REAL_DOCLING = DoclingEngine().is_available()  # evaluated before the autouse patch
needs_docling = [
    pytest.mark.real_docling,
    pytest.mark.skipif(not REAL_DOCLING, reason="Docling or its models are not installed"),
]


def convert(src: Path, tmp_path: Path):
    dst = tmp_path / "out.md"
    result = DoclingEngine().convert(src, dst)
    raw = dst.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    return result, raw.decode("utf-8")


# --- the real engine ----------------------------------------------------------------------


@pytest.mark.real_docling
@pytest.mark.skipif(not REAL_DOCLING, reason="Docling or its models are not installed")
class TestRealDocling:
    def test_scanned_pdf_is_read_with_ocr(self, fixtures: Path, tmp_path: Path) -> None:
        result, md = convert(fixtures / "scanned.pdf", tmp_path)
        assert "invoice" in md.lower()
        assert "450" in md
        assert result.warnings == []

    def test_png_image_is_read_with_ocr(self, fixtures: Path, tmp_path: Path) -> None:
        _, md = convert(fixtures / "scanned.png", tmp_path)
        assert "invoice 2026" in md.lower()
        assert "total due" in md.lower()

    def test_two_columns_are_read_in_reading_order(self, fixtures: Path, tmp_path: Path) -> None:
        _, md = convert(fixtures / "twocolumn.pdf", tmp_path)
        assert md.index("Left column sentence number 8") < md.index(
            "Right column sentence number 1"
        )

    def test_pdf_table_becomes_a_markdown_table(self, fixtures: Path, tmp_path: Path) -> None:
        _, md = convert(fixtures / "sample.pdf", tmp_path)
        # Whether the title is tagged as a heading varies between platforms, so only the
        # content is asserted.
        assert "Quarterly Report" in md and "Revenue grew steadily" in md
        row = next(line for line in md.splitlines() if "Widget" in line)
        assert row.startswith("|") and "42" in row  # the cells share a table row

    def test_docx_and_pptx_are_selectable(self, fixtures: Path, tmp_path: Path) -> None:
        _, docx = convert(fixtures / "sample.docx", tmp_path)
        assert "Quarterly Report" in docx and "Alpha item" in docx and "Widget" in docx
        _, pptx = convert(fixtures / "sample.pptx", tmp_path)
        assert "Roadmap Overview" in pptx

    def test_html_is_selectable(self, fixtures: Path, tmp_path: Path) -> None:
        _, md = convert(fixtures / "sample.html", tmp_path)
        assert "Quarterly Report" in md and "Alpha item" in md

    def test_ampersands_and_angle_brackets_are_written_as_they_are(self, tmp_path: Path) -> None:
        # Docling's export escapes these as HTML by default ("&amp;"); the lite engine does not.
        page = tmp_path / "terms.html"
        page.write_text(
            "<html><body><h1>Terms &amp; Conditions</h1>"
            "<p>Fish &amp; Chips, and 3 &lt; 5 &gt; 1.</p></body></html>",
            encoding="utf-8",
        )
        _, md = convert(page, tmp_path)
        assert "Terms & Conditions" in md and "Fish & Chips" in md
        assert "3 < 5 > 1" in md
        assert "&amp;" not in md and "&lt;" not in md and "&gt;" not in md

    def test_a_literal_ampersand_entity_in_the_source_is_not_decoded_twice(
        self, tmp_path: Path
    ) -> None:
        page = tmp_path / "literal.html"
        page.write_text(
            "<html><body><p>Write &amp;amp; for an ampersand.</p></body></html>", encoding="utf-8"
        )
        _, md = convert(page, tmp_path)
        assert "Write &amp; for an ampersand." in md  # what the author meant, not "&"

    def test_a_memory_error_is_not_disguised_as_a_damaged_file(
        self, fixtures: Path, tmp_path: Path, monkeypatch
    ) -> None:
        import docling.document_converter as dc

        def out_of_memory(*_args, **_kwargs):
            raise MemoryError

        monkeypatch.setattr(dc.DocumentConverter, "convert", out_of_memory)
        with pytest.raises(MemoryError):  # the worker turns this into the memory message
            convert(fixtures / "sample.pdf", tmp_path)

    def test_blank_page_warns_that_ocr_found_nothing(self, tmp_path: Path) -> None:
        blank = tmp_path / "blank.png"
        Image.new("L", (800, 600), 255).save(blank)
        result, md = convert(blank, tmp_path)
        assert md.strip() == ""
        assert result.warnings == [NO_TEXT_AFTER_OCR_WARNING]

    def test_failure_hides_internals(self, tmp_path: Path) -> None:
        bad = tmp_path / "secret-name.pdf"
        bad.write_bytes(b"%PDF-1.4\n" + b"not really a pdf " * 50)
        try:
            convert(bad, tmp_path)
        except ConversionError as exc:  # a failure is expected; the message must be clean
            assert str(tmp_path) not in exc.message and "secret-name" not in exc.message
            assert exc.code is ErrorCode.CONVERSION_FAILED

    def test_runs_without_network_access(self, fixtures: Path, tmp_path: Path, monkeypatch) -> None:
        import socket

        def refuse(*_args, **_kwargs):
            raise AssertionError("the engine tried to open a network connection")

        monkeypatch.setattr(socket.socket, "connect", refuse)
        _, md = convert(fixtures / "scanned.png", tmp_path)
        assert "invoice" in md.lower()


# --- availability and routing --------------------------------------------------------------


def test_available_only_when_the_package_and_models_exist(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.undo()  # drop the autouse patch so the real method runs
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", str(tmp_path / "missing"))
    assert DoclingEngine().is_available() is False
    (tmp_path / "models").mkdir()
    monkeypatch.setenv("DOCLING_ARTIFACTS_PATH", str(tmp_path / "models"))
    import importlib.util

    assert DoclingEngine().is_available() is (importlib.util.find_spec("docling") is not None)


def test_images_route_to_docling_when_it_is_available(monkeypatch) -> None:
    monkeypatch.setattr(DoclingEngine, "is_available", lambda self: True)
    reg = Registry()
    for ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        assert reg.resolve(ext) == "docling"
        assert ext in reg.allowed_extensions()


def test_images_are_rejected_clearly_without_docling() -> None:
    reg = Registry()  # autouse fixture: Docling unavailable
    assert ".png" not in reg.allowed_extensions()
    with pytest.raises(DocmdError) as exc:
        reg.resolve(".png")
    assert exc.value.code is ErrorCode.ENGINE_UNAVAILABLE
    assert "Docling" in exc.value.message


def test_pdf_goes_to_docling_when_it_is_the_default_and_available(monkeypatch) -> None:
    monkeypatch.setattr(DoclingEngine, "is_available", lambda self: True)
    assert Registry(default_pdf_engine="docling").resolve(".pdf") == "docling"
    assert Registry(default_pdf_engine="markitdown").resolve(".pdf") == "markitdown"


def test_docling_is_never_auto_selected_for_office_formats(monkeypatch) -> None:
    monkeypatch.setattr(DoclingEngine, "is_available", lambda self: True)
    assert Registry(default_pdf_engine="docling").resolve(".docx") == "markitdown"
    assert Registry().resolve(".docx", "docling") == "docling"  # but it can be chosen


def test_docling_placeholder_comments_become_numbered_image_references() -> None:
    text = "Intro\n\n<!-- image -->\n\nMiddle <!--image--> and ![Logo](media/x.png)\n"
    assert normalize_images(text) == (
        "Intro\n\n![image](image-1)\n\nMiddle ![image](image-2) and ![Logo](image-3)\n"
    )


# --- image validation (runs on every install) ----------------------------------------------


def png_with_declared_size(width: int, height: int) -> bytes:
    """A PNG whose header claims a size; there is no pixel data, so the file is tiny."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def test_real_images_of_each_type_pass_validation(fixtures: Path, tmp_path: Path) -> None:
    validate_content(fixtures / "scanned.png", ".png", max_unzipped_bytes=LIMIT)
    picture = Image.new("RGB", (64, 48), (200, 30, 30))
    for name, ext in (
        ("a.jpg", ".jpg"),
        ("b.jpeg", ".jpeg"),
        ("c.tif", ".tif"),
        ("d.tiff", ".tiff"),
    ):
        path = tmp_path / name
        picture.save(path)
        validate_content(path, ext, max_unzipped_bytes=LIMIT)


@pytest.mark.parametrize("ext", [".png", ".jpg", ".jpeg", ".tif", ".tiff"])
def test_text_renamed_to_an_image_is_rejected(tmp_path: Path, ext: str) -> None:
    path = tmp_path / f"fake{ext}"
    path.write_text("this is not an image\n")
    with pytest.raises(DocmdError) as exc:
        validate_content(path, ext, max_unzipped_bytes=LIMIT)
    assert exc.value.code is ErrorCode.UNSUPPORTED_TYPE
    assert "doesn't look like a real" in exc.value.message


def test_image_type_must_match_its_extension(fixtures: Path, tmp_path: Path) -> None:
    path = tmp_path / "actually-png.jpg"
    path.write_bytes((fixtures / "scanned.png").read_bytes())
    with pytest.raises(DocmdError) as exc:
        validate_content(path, ".jpg", max_unzipped_bytes=LIMIT)
    assert exc.value.code is ErrorCode.UNSUPPORTED_TYPE


def test_truncated_image_with_a_valid_signature_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "cut.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 10)
    with pytest.raises(DocmdError) as exc:
        validate_content(path, ".png", max_unzipped_bytes=LIMIT)
    assert exc.value.code is ErrorCode.UNSUPPORTED_TYPE


@pytest.mark.parametrize(
    ("width", "height"),
    [(10_000, 10_000), (20_000, 20_000), (60_000, 60_000)],  # 100, 400 and 3600 megapixels
)
def test_decompression_bomb_is_rejected_from_the_header_alone(
    tmp_path: Path, width: int, height: int
) -> None:
    path = tmp_path / "bomb.png"
    path.write_bytes(png_with_declared_size(width, height))
    assert path.stat().st_size < 200  # tiny on disk, enormous when decoded
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # Pillow warns about large images before we reject
        with pytest.raises(DocmdError) as exc:
            validate_content(path, ".png", max_unzipped_bytes=LIMIT)
    assert exc.value.code is ErrorCode.TOO_LARGE
    assert "megapixels" in exc.value.message


def test_image_just_under_the_pixel_limit_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "big-but-ok.png"
    path.write_bytes(png_with_declared_size(8_000, MAX_IMAGE_PIXELS // 8_000))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        validate_content(path, ".png", max_unzipped_bytes=LIMIT)
