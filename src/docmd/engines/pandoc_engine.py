"""Pandoc engine (optional): ODT, EPUB, RTF, plus DOCX and HTML on request."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

from docmd.engines.base import (
    NO_TEXT_WARNING,
    ConversionError,
    EngineResult,
    first_heading,
    normalize_images,
    write_markdown,
)

log = logging.getLogger(__name__)

# File extension -> pandoc input format.
_FORMATS = {
    ".odt": "odt",
    ".epub": "epub",
    ".rtf": "rtf",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
}

# Empty anchors pandoc emits for ODT/DOCX bookmarks, e.g. <span id="anchor"></span>.
_EMPTY_SPAN = re.compile(r"<span\b[^>]*></span>")

FAILURE_MESSAGE = (
    "This file couldn't be converted. It may be damaged or built in a way Pandoc can't read."
)


class PandocEngine:
    name = "pandoc"

    def is_available(self) -> bool:
        # shutil.which also finds pandoc.exe on Windows.
        return shutil.which("pandoc") is not None

    def supported_extensions(self) -> frozenset[str]:
        return frozenset(_FORMATS)

    def convert(self, src: Path, dst: Path) -> EngineResult:
        exe = shutil.which("pandoc")
        fmt = _FORMATS.get(src.suffix.lower())
        if exe is None or fmt is None:
            raise ConversionError(FAILURE_MESSAGE)

        # Argument list, never a shell. --sandbox stops pandoc reading other local
        # files or fetching URLs while it converts.
        cmd = [exe, "--sandbox", "-f", fmt, "-t", "gfm", "--wrap=none", str(src), "-o", str(dst)]
        try:
            proc = subprocess.run(cmd, capture_output=True, check=False)
        except OSError as exc:
            log.debug("pandoc could not start: %s", type(exc).__name__)
            raise ConversionError(FAILURE_MESSAGE) from None
        if proc.returncode != 0 or not dst.exists():
            log.debug("pandoc exited with status %s", proc.returncode)
            raise ConversionError(FAILURE_MESSAGE)

        text = dst.read_text(encoding="utf-8", errors="replace")
        text = normalize_images(_EMPTY_SPAN.sub("", text))
        warnings = [] if text.strip() else [NO_TEXT_WARNING]
        write_markdown(dst, text)
        return EngineResult(engine=self.name, title=first_heading(text), warnings=warnings)
