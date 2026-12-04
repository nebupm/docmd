"""Spot PDFs whose pages mostly hold no readable text (scans, or text drawn as shapes).

MarkItDown reads a PDF's text layer only. A PDF whose pages are pictures, or whose letters are
drawn as outlines, has little or none of it, and the conversion then looks fine while most of the
content is missing. The check here counts, per page, the characters of real text and lets the
engine warn when most pages are almost empty. It never fails a conversion: any problem reading
the file means "no opinion".
"""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

# A page with fewer non-blank characters than this counts as having no readable text. Real pages
# of a document hold far more; a one-line page still clears it.
SPARSE_PAGE_CHARS = 25
# Only the first pages are looked at, so a huge PDF costs a bounded amount of extra work.
MAX_PAGES_CHECKED = 20


def sparse_pdf_pages(path: Path) -> tuple[int, int] | None:
    """Return ``(pages_with_almost_no_text, pages_checked)``, or None if it cannot be told."""
    try:
        from pdfminer.high_level import extract_pages
        from pdfminer.layout import LTTextContainer

        sparse = checked = 0
        for page in extract_pages(path, maxpages=MAX_PAGES_CHECKED):
            characters = sum(
                len("".join(element.get_text().split()))
                for element in page
                if isinstance(element, LTTextContainer)
            )
            checked += 1
            if characters < SPARSE_PAGE_CHARS:
                sparse += 1
        return (sparse, checked) if checked else None
    except Exception as exc:  # a check must never break a conversion
        log.debug("page text check skipped: %s", type(exc).__name__)
        return None


def mostly_empty_pages_warning(path: Path) -> str | None:
    """A warning when more than half of the pages hold almost no text, else None."""
    counts = sparse_pdf_pages(path)
    if counts is None:
        return None
    sparse, checked = counts
    if sparse * 2 <= checked:
        return None
    which = f"{sparse} of {checked} pages" if checked > 1 else "The page"
    return (
        f"{which} of this PDF contain little or no readable text, so much of the content is "
        "probably missing. The pages may be scans, or built from images or shapes. "
        "The full version can read them with OCR."
    )
