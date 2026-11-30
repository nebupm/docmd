"""Structured JSON logging to stdout (DESIGN §9.5).

Log records carry request id, extension, size, engine, duration and outcome.
Document content is never logged, and original filenames only when
``DOCMD_LOG_FILENAMES=true``.
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

LOGGER_NAME = "docmd"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Send ``docmd.*`` logs to stdout as JSON. Safe to call more than once."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False


def log_event(event: str, **fields: Any) -> None:
    logging.getLogger(f"{LOGGER_NAME}.access").info(event, extra={"fields": fields})


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]
