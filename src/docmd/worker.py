"""Conversion subprocess entry point.

Usage: ``python -m docmd.worker --engine E --input SRC --output DST``

Runs in its own process so the parent can kill a hung or memory-hungry parse.
Imports only the selected engine, so a MarkItDown conversion never pays for
Docling's imports. On success it prints a one-line JSON summary to stdout and
exits 0; on failure it prints ``{"error": ..., "code": ...}`` to stderr and
exits non-zero. Tracebacks and raw exception text are never printed, because
they can contain paths or document content.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import sys
import time
from pathlib import Path

from docmd.config import Settings
from docmd.errors import DocmdError, ErrorCode

# engine name -> (module, class). Loaded lazily so only one engine is imported.
_ENGINES = {
    "markitdown": ("docmd.engines.markitdown_engine", "MarkItDownEngine"),
    "pandoc": ("docmd.engines.pandoc_engine", "PandocEngine"),
    "docling": ("docmd.engines.docling_engine", "DoclingEngine"),
}

GENERIC_FAILURE = "This file couldn't be converted. It may be damaged or too complex."
OUT_OF_MEMORY = "This file needs more memory than is allowed. Try a smaller or simpler file."


def _limit_memory(megabytes: int) -> None:
    """Optionally cap writable memory on Linux; 0 (the default) means no cap.

    The container's memory limit is the real guard. This opt-in cap uses
    ``RLIMIT_DATA``, which counts writable private memory. ``RLIMIT_AS`` was
    rejected: it counts reserved address space (thread stacks, malloc arenas),
    grows with the CPU count, and made the worker hang instead of fail.
    The ``resource`` module does not exist on Windows.
    """
    if megabytes <= 0 or not sys.platform.startswith("linux"):
        return
    import resource

    limit = megabytes * 1024 * 1024
    # If a lower hard limit is already in force, keep that one.
    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))


def _load_engine(name: str):
    unavailable = DocmdError(
        ErrorCode.ENGINE_UNAVAILABLE, f"The {name} engine isn't available in this install."
    )
    try:
        module_name, class_name = _ENGINES[name]
        engine = getattr(importlib.import_module(module_name), class_name)()
    except (KeyError, ImportError, AttributeError):
        raise unavailable from None
    if not engine.is_available():  # e.g. Docling installed, but its models are not
        raise unavailable
    return engine


def _fail(code: ErrorCode, message: str) -> int:
    print(json.dumps({"error": message, "code": str(code)}), file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docmd.worker")
    parser.add_argument("--engine", required=True, choices=sorted(_ENGINES))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)

    started = time.monotonic()
    try:
        _limit_memory(Settings.from_env().worker_mem_mb)
        engine = _load_engine(args.engine)
        result = engine.convert(args.input, args.output)
    except DocmdError as exc:
        return _fail(exc.code, exc.message)
    except MemoryError:
        return _fail(ErrorCode.CONVERSION_FAILED, OUT_OF_MEMORY)
    except Exception:
        return _fail(ErrorCode.CONVERSION_FAILED, GENERIC_FAILURE)

    summary = {
        "engine": result.engine,
        "title": result.title,
        "warnings": result.warnings,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
