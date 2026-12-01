"""Input validation: extension allowlist, magic bytes, zip-bomb guard (DESIGN §9.2).

The zip guard trusts the sizes declared in the archive's central directory, so
a forged archive can still lie. The real containment for that is the worker
subprocess's memory limit and timeout (DESIGN §7.2).
"""

from __future__ import annotations

import zipfile
from collections.abc import Collection
from pathlib import Path

from docmd.errors import DocmdError, ErrorCode

MAX_ZIP_MEMBERS = 10_000
_PDF_SCAN_BYTES = 1024  # Acrobat accepts the %PDF- header anywhere in the first 1 KB.
_ZIP_MAGIC = b"PK\x03\x04"

_OOXML = frozenset({".docx", ".pptx", ".xlsx"})
_IMAGE_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
}
# A small file can declare enormous dimensions and exhaust memory when decoded
# (a "decompression bomb"). The header is read without decoding the pixels.
MAX_IMAGE_PIXELS = 80_000_000
_ZIP_BASED = _OOXML | {".odt", ".epub"}

_LABELS = {
    ".pdf": "PDF",
    ".docx": "Word document",
    ".pptx": "PowerPoint file",
    ".xlsx": "Excel file",
    ".odt": "OpenDocument file",
    ".epub": "EPUB",
    ".rtf": "RTF document",
    ".png": "PNG image",
    ".jpg": "JPEG image",
    ".jpeg": "JPEG image",
    ".tif": "TIFF image",
    ".tiff": "TIFF image",
}

# Legacy binary formats: not supported, but we can say exactly what to do.
LEGACY_HINTS = {
    ".doc": ("Word", ".docx"),
    ".ppt": ("PowerPoint", ".pptx"),
    ".xls": ("Excel", ".xlsx"),
}


def normalize_extension(filename: str) -> str:
    """Lower-cased extension including the dot, or ``""`` if there is none."""
    return Path(filename.replace("\\", "/")).suffix.lower()


def validate_extension(ext: str, allowed: Collection[str]) -> None:
    """Raise ``unsupported_type`` unless ``ext`` is in ``allowed``."""
    if ext in allowed:
        return
    if ext in LEGACY_HINTS:
        app, target = LEGACY_HINTS[ext]
        raise DocmdError(
            ErrorCode.UNSUPPORTED_TYPE,
            f"{ext} isn't supported. Save it as {target} in {app}, then try again.",
        )
    shown = ext if ext else "This kind of file"
    suffix = " isn't supported." if ext else " isn't supported (it has no file extension)."
    raise DocmdError(ErrorCode.UNSUPPORTED_TYPE, f"{shown}{suffix}")


def validate_content(path: Path, ext: str, *, max_unzipped_bytes: int) -> None:
    """Check magic bytes and, for zip-based formats, the archive structure and size."""
    with path.open("rb") as fh:
        head = fh.read(_PDF_SCAN_BYTES)

    if ext == ".pdf" and b"%PDF-" not in head:
        raise _not_real(ext)
    if ext == ".rtf" and not head.lstrip().startswith(b"{\\rtf"):
        raise _not_real(ext)
    if ext in _ZIP_BASED:
        if not head.startswith(_ZIP_MAGIC):
            raise _not_real(ext)
        _check_zip(path, ext, max_unzipped_bytes)
    if ext in _IMAGE_MAGIC:
        if not head.startswith(_IMAGE_MAGIC[ext]):
            raise _not_real(ext)
        _check_image(path, ext)


def _check_zip(path: Path, ext: str, max_unzipped_bytes: int) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            members = zf.infolist()
            if len(members) > MAX_ZIP_MEMBERS:
                raise _too_unpacked(max_unzipped_bytes)
            if sum(m.file_size for m in members) > max_unzipped_bytes:
                raise _too_unpacked(max_unzipped_bytes)
            if ext in _OOXML and "[Content_Types].xml" not in zf.namelist():
                raise _not_real(ext)
    except zipfile.BadZipFile:
        raise _not_real(ext) from None


def _check_image(path: Path, ext: str) -> None:
    """Reject images that will not decode or that declare an absurd pixel count."""
    from PIL import Image  # Pillow ships with MarkItDown, so it is always present

    try:
        with Image.open(path) as image:
            width, height = image.size
    except Image.DecompressionBombError:
        raise _image_too_large() from None
    except (OSError, ValueError, SyntaxError):
        raise _not_real(ext) from None
    if width * height > MAX_IMAGE_PIXELS:
        raise _image_too_large()


def _image_too_large() -> DocmdError:
    megapixels = MAX_IMAGE_PIXELS // 1_000_000
    return DocmdError(
        ErrorCode.TOO_LARGE,
        f"This image has more than {megapixels} megapixels, which is over the limit.",
    )


def _not_real(ext: str) -> DocmdError:
    label = _LABELS.get(ext, "document")
    return DocmdError(
        ErrorCode.UNSUPPORTED_TYPE,
        f"This file doesn't look like a real {label}. It may be damaged or renamed.",
    )


def _too_unpacked(limit_bytes: int) -> DocmdError:
    mb = limit_bytes // (1024 * 1024)
    return DocmdError(
        ErrorCode.TOO_LARGE,
        f"This file expands to more than {mb} MB when unpacked, which is over the limit.",
    )
