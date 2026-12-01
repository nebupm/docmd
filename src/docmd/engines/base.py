"""Engine protocol, result type, and output helpers shared by every engine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from docmd.errors import DocmdError, ErrorCode

NO_TEXT_AFTER_OCR_WARNING = (
    "No text was found in this document, even after OCR. "
    "The page may be blank, or the scan too faint to read."
)
NO_TEXT_WARNING = (
    "No text was found in this document. If it is a scanned PDF, it needs OCR, "
    "which is only available in the full version."
)


class ConversionError(DocmdError):
    """An engine failed to convert a file. ``message`` must be user-safe."""

    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.CONVERSION_FAILED, message)


@dataclass
class EngineResult:
    engine: str
    title: str | None = None
    warnings: list[str] = field(default_factory=list)


class Engine(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def supported_extensions(self) -> frozenset[str]: ...

    def convert(self, src: Path, dst: Path) -> EngineResult:
        """Write UTF-8 Markdown (no BOM, LF endings) to ``dst``.

        Raises ``ConversionError`` with a user-safe message on failure.
        """
        ...


# Markdown ![alt](target) (target may contain one level of balanced parentheses),
# a raw HTML <img ...> tag (pandoc emits these for images with explicit sizes), or
# the "<!-- image -->" comment Docling leaves where it found a picture.
_IMAGE = re.compile(
    r"!\[(?P<md_alt>[^\]]*)\]\((?:[^()]|\([^()]*\))*\)"
    r"|(?P<html><img\b[^>]*>)"
    r"|(?P<comment><!--\s*image\s*-->)",
    re.IGNORECASE,
)
_HTML_ALT = re.compile(r"""\balt\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def normalize_images(text: str) -> str:
    """Replace every image reference with a numbered placeholder.

    Engines may emit truncated data URIs, internal media paths or remote URLs.
    None of them are usable offline, so each becomes ``![alt](image-N)``
    (``alt`` defaults to ``image``). Image extraction is a later enhancement.
    """
    count = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        if match.group("comment"):
            alt = ""
        elif match.group("html"):
            found = _HTML_ALT.search(match.group("html"))
            alt = (found.group(1) or found.group(2) or "") if found else ""
        else:
            alt = match.group("md_alt")
        alt = " ".join(alt.replace("[", "").replace("]", "").split()) or "image"
        return f"![{alt}](image-{count})"

    return _IMAGE.sub(repl, text)


def first_heading(text: str) -> str | None:
    match = _HEADING.search(text)
    return match.group(1).strip() if match else None


def write_markdown(dst: Path, text: str) -> None:
    """Write ``text`` as UTF-8 with LF endings, no BOM, and one trailing newline."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    text = text.rstrip("\n")
    dst.write_bytes((text + "\n" if text else "").encode("utf-8"))
