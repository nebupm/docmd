"""Zip assembly and the batch ``_report.json``."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterable
from typing import Any

REPORT_NAME = "_report.json"


def build_zip(entries: Iterable[tuple[str, bytes]]) -> bytes:
    """Zip ``(name, content)`` pairs. Non-ASCII names get the UTF-8 flag, which
    Windows Explorer honours."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buffer.getvalue()


def build_report(files: list[dict[str, Any]], request_id: str | None = None) -> bytes:
    failed = sum(1 for f in files if f["status"] != "ok")
    report = {
        "request_id": request_id,
        "summary": {"total": len(files), "succeeded": len(files) - failed, "failed": failed},
        "files": files,
    }
    return json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
