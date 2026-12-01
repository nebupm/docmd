"""Engine availability detection and "auto" routing (DESIGN §6.3)."""

from __future__ import annotations

from typing import Any

from docmd.engines.base import Engine
from docmd.engines.docling_engine import DoclingEngine
from docmd.engines.markitdown_engine import MarkItDownEngine
from docmd.engines.pandoc_engine import PandocEngine
from docmd.errors import DocmdError, ErrorCode
from docmd.validation import validate_extension

AUTO = "auto"

# Extensions that "auto" sends to a fixed engine. ".pdf" is configurable and handled separately.
_AUTO_ENGINE = {
    **dict.fromkeys(
        (".docx", ".pptx", ".xlsx", ".csv", ".html", ".htm", ".json", ".xml", ".txt"),
        "markitdown",
    ),
    **dict.fromkeys((".odt", ".epub", ".rtf"), "pandoc"),
    # Images are only readable with OCR, which only Docling provides.
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".tif", ".tiff"), "docling"),
}
_ENGINE_LABELS = {"pandoc": "Pandoc", "docling": "Docling", "markitdown": "MarkItDown"}


class Registry:
    def __init__(self, default_pdf_engine: str = "markitdown") -> None:
        candidates: list[Engine] = [MarkItDownEngine(), PandocEngine(), DoclingEngine()]
        self._all = {e.name: e for e in candidates}
        self._available = {name: e for name, e in self._all.items() if e.is_available()}
        self._default_pdf_engine = default_pdf_engine

    @property
    def available(self) -> list[str]:
        return list(self._available)

    def get(self, name: str) -> Engine:
        return self._available[name]

    def allowed_extensions(self) -> frozenset[str]:
        """Every extension at least one available engine can read."""
        exts: set[str] = set()
        for engine in self._available.values():
            exts |= engine.supported_extensions()
        return frozenset(exts)

    def info(self) -> dict[str, Any]:
        """Engines and their extensions, for ``/api/info``."""
        return {
            name: sorted(engine.supported_extensions()) for name, engine in self._available.items()
        }

    def resolve(self, ext: str, requested: str = AUTO) -> str:
        """Return the engine name to use for ``ext``, or raise a ``DocmdError``.

        An explicitly requested engine that cannot handle the type is an error;
        there is no silent fallback.
        """
        ext = ext.lower()
        requested = (requested or AUTO).lower()
        # Check against every extension any known engine handles, so a type whose
        # engine is missing gets "engine_unavailable" rather than "unsupported".
        known: set[str] = set()
        for engine in self._all.values():
            known |= engine.supported_extensions()
        validate_extension(ext, known)

        if requested == AUTO:
            return self._resolve_auto(ext)

        if requested not in self._available:
            raise DocmdError(
                ErrorCode.ENGINE_UNAVAILABLE,
                f"The {_label(requested)} engine isn't available in this install.",
            )
        if ext not in self._available[requested].supported_extensions():
            raise DocmdError(
                ErrorCode.UNSUPPORTED_FOR_ENGINE,
                f"The {_label(requested)} engine can't read {ext} files. "
                "Choose Auto or another engine.",
            )
        return requested

    def _resolve_auto(self, ext: str) -> str:
        if ext == ".pdf":
            name = self._default_pdf_engine
            # A configured-but-missing PDF engine (e.g. docling in the lite image)
            # falls back to MarkItDown rather than failing every PDF.
            return name if name in self._available else "markitdown"
        name = _AUTO_ENGINE.get(ext)
        if name is None or name not in self._available:
            raise DocmdError(
                ErrorCode.ENGINE_UNAVAILABLE,
                f"Converting {ext} files needs {_label(name or 'another')}, "
                "which isn't available in this install.",
            )
        return name


def _label(name: str) -> str:
    return _ENGINE_LABELS.get(name, name)
