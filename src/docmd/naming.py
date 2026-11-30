"""Output filenames that are valid on Windows, macOS and Linux (DESIGN §8).

The server runs on Linux, but users download the files to Windows, where
forbidden characters, reserved device names and trailing dots/spaces make a
file impossible to save or extract.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable

MAX_NAME_LENGTH = 150
FALLBACK_STEM = "document"

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def safe_output_name(original: str, extension: str = ".md") -> str:
    """Return a Windows-safe output name: original stem plus ``extension``.

    Any directory part is dropped, forbidden characters become ``_``, trailing
    dots and spaces are trimmed, reserved device names are defused, and the
    whole name is capped at ``MAX_NAME_LENGTH`` characters.
    """
    name = re.split(r"[\\/]", original)[-1]
    stem = unicodedata.normalize("NFC", os.path.splitext(name)[0])
    stem = _FORBIDDEN.sub("_", stem).strip(" ").rstrip(". ")
    stem = stem[: MAX_NAME_LENGTH - len(extension)].rstrip(". ")
    if not stem.strip("._ "):
        stem = FALLBACK_STEM

    # Windows treats "CON", "CON.txt" and "con.tar.gz" alike as the device name.
    head, dot, rest = stem.partition(".")
    if head.upper() in _RESERVED:
        stem = f"{head}_{dot}{rest}"
    return stem + extension


def dedupe(names: Iterable[str]) -> list[str]:
    """Make names unique within a zip: ``report.md``, ``report (2).md``, ...

    Comparison is case-insensitive because Windows and default macOS volumes
    treat ``Report.md`` and ``report.md`` as the same file.
    """
    used: set[str] = set()
    result: list[str] = []
    for name in names:
        stem, ext = os.path.splitext(name)
        candidate, n = name, 1
        while candidate.casefold() in used:
            n += 1
            candidate = f"{stem} ({n}){ext}"
        used.add(candidate.casefold())
        result.append(candidate)
    return result
