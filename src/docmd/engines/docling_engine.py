"""Docling engine (optional, "full" image): better layout, tables and reading order, plus OCR.

Everything runs locally and offline. The models are baked into the image at build time
(``docling-tools models download``) and found through ``DOCLING_ARTIFACTS_PATH``. The
engine is only *available* when Docling is importable AND that model directory exists,
so a machine with the Python package but no models never silently downloads anything.
"""

from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path

from docmd.engines.base import (
    NO_TEXT_AFTER_OCR_WARNING,
    ConversionError,
    EngineResult,
    first_heading,
    normalize_images,
    write_markdown,
)

log = logging.getLogger(__name__)

_EXTENSIONS = frozenset(
    {".pdf", ".docx", ".pptx", ".html", ".htm", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
)

FAILURE_MESSAGE = (
    "This file couldn't be converted. It may be damaged, password-protected, or too complex."
)
MAX_THREADS = 4


def models_dir() -> Path:
    """Where the prefetched Docling models live."""
    configured = os.environ.get("DOCLING_ARTIFACTS_PATH")
    return Path(configured) if configured else Path.home() / ".cache" / "docling" / "models"


class DoclingEngine:
    name = "docling"

    def is_available(self) -> bool:
        return importlib.util.find_spec("docling") is not None and models_dir().is_dir()

    def supported_extensions(self) -> frozenset[str]:
        return _EXTENSIONS

    def convert(self, src: Path, dst: Path) -> EngineResult:
        # Never reach the network. With these set, a missing model fails loudly instead
        # of being fetched from the Hugging Face hub.
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

        try:
            # Imported here: Docling's import cost is only paid when this engine runs.
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import AcceleratorOptions, PdfPipelineOptions
            from docling.document_converter import (
                DocumentConverter,
                ImageFormatOption,
                PdfFormatOption,
            )

            options = PdfPipelineOptions(
                artifacts_path=models_dir(),
                do_ocr=True,
                do_table_structure=True,
                enable_remote_services=False,
                allow_external_plugins=False,
                # The containers have no GPU; "cpu" avoids probing for accelerators.
                accelerator_options=AcceleratorOptions(
                    device="cpu", num_threads=min(MAX_THREADS, os.cpu_count() or 1)
                ),
            )
            converter = DocumentConverter(
                allowed_formats=[
                    InputFormat.PDF,
                    InputFormat.DOCX,
                    InputFormat.PPTX,
                    InputFormat.HTML,
                    InputFormat.IMAGE,
                ],
                format_options={
                    InputFormat.PDF: PdfFormatOption(pipeline_options=options),
                    InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
                },
            )
            result = converter.convert(src)
            # escape_html defaults to True, which writes "&" as "&amp;" and "<" as "&lt;" in the
            # output. The MarkItDown engine writes them as they are, and so does this one.
            markdown = result.document.export_to_markdown(escape_html=False)
        except MemoryError:
            raise  # the worker reports this as a memory problem, not a damaged file
        except Exception as exc:
            # Raw exception text can contain paths or document content: log only the type.
            log.debug("docling failed: %s", type(exc).__name__)
            raise ConversionError(FAILURE_MESSAGE) from None

        text = normalize_images(markdown)
        warnings = [] if text.strip() else [NO_TEXT_AFTER_OCR_WARNING]
        write_markdown(dst, text)
        return EngineResult(engine=self.name, title=first_heading(text), warnings=warnings)
