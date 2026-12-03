"""MarkItDown engine (default). Always converts a local file, never a URL."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

from docmd.engines.base import (
    NO_TEXT_WARNING,
    ConversionError,
    EngineResult,
    first_heading,
    normalize_images,
    write_markdown,
)
from docmd.engines.pdf_text import mostly_empty_pages_warning

log = logging.getLogger(__name__)

_EXTENSIONS = frozenset(
    {".pdf", ".docx", ".pptx", ".xlsx", ".csv", ".html", ".htm", ".json", ".xml", ".txt"}
)

FAILURE_MESSAGE = (
    "This file couldn't be converted. It may be damaged, password-protected, "
    "or built in a way this engine can't read."
)


class MarkItDownEngine:
    name = "markitdown"

    def is_available(self) -> bool:
        return importlib.util.find_spec("markitdown") is not None

    def supported_extensions(self) -> frozenset[str]:
        return _EXTENSIONS

    def convert(self, src: Path, dst: Path) -> EngineResult:
        # Imported here so merely importing the registry stays cheap.
        from markitdown import MarkItDown

        try:
            # Plugins off; no LLM client, Azure endpoint or other network features.
            converter = MarkItDown(enable_plugins=False)
            result = converter.convert_local(src, file_extension=src.suffix.lower())
        except MemoryError:
            raise  # the worker reports this as a memory problem, not a damaged file
        except Exception as exc:
            # Raw exception text can contain server paths or document content,
            # so only the type name is logged and the user sees a fixed message.
            log.debug("markitdown failed: %s", type(exc).__name__)
            raise ConversionError(FAILURE_MESSAGE) from None

        text = normalize_images(result.markdown)
        warnings: list[str] = []
        if not text.strip():
            warnings.append(NO_TEXT_WARNING)
        elif src.suffix.lower() == ".pdf" and (warning := mostly_empty_pages_warning(src)):
            # Some text was found, but most pages have almost none (scans, or text drawn as shapes).
            warnings.append(warning)
        write_markdown(dst, text)
        return EngineResult(
            engine=self.name,
            title=result.title or first_heading(text),
            warnings=warnings,
        )
