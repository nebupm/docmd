"""Runs conversions in worker subprocesses with a concurrency limit and a timeout."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docmd.config import Settings
from docmd.errors import DocmdError, ErrorCode

WORKER_COMMAND: tuple[str, ...] = (sys.executable, "-m", "docmd.worker")
ACQUIRE_TIMEOUT_S = 30.0

BUSY_MESSAGE = "The server is busy converting other files. Wait a moment and try again."
CRASH_MESSAGE = "The converter stopped unexpectedly. The file may be damaged or too complex."
OUT_OF_MEMORY_MESSAGE = (
    "This file needs more memory than is available. Try a smaller or simpler file."
)


@dataclass(frozen=True)
class ConversionOutcome:
    engine: str
    title: str | None
    warnings: list[str] = field(default_factory=list)
    duration_ms: int = 0


class Runner:
    """Limits concurrent conversions and runs each in a killable subprocess.

    ``command`` is the worker argv prefix; tests substitute a fake worker.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        command: Sequence[str] | None = None,
        acquire_timeout_s: float = ACQUIRE_TIMEOUT_S,
        suggest_docling: bool = False,
    ) -> None:
        self._settings = settings
        self._suggest_docling = suggest_docling
        self._command = tuple(command) if command is not None else WORKER_COMMAND
        self._acquire_timeout_s = acquire_timeout_s
        self._slots = asyncio.Semaphore(settings.max_concurrent)

    async def convert(
        self, engine: str, src: Path, dst: Path, *, timeout_s: float | None = None
    ) -> ConversionOutcome:
        timeout_s = self._settings.timeout_s if timeout_s is None else timeout_s
        try:
            await asyncio.wait_for(self._slots.acquire(), self._acquire_timeout_s)
        except TimeoutError:
            raise DocmdError(ErrorCode.BUSY, BUSY_MESSAGE) from None
        try:
            return await self._run(engine, src, dst, timeout_s)
        finally:
            self._slots.release()

    def _timeout_message(self, seconds: float, engine: str) -> str:
        """Only suggest Docling when it exists and is not the engine that just timed out."""
        message = f"Conversion stopped after {seconds} seconds."
        if self._suggest_docling and engine != "docling":
            return (
                f"{message} Try a smaller file, or switch the engine to Docling for complex PDFs."
            )
        return f"{message} Try a smaller or simpler file."

    async def _run(self, engine: str, src: Path, dst: Path, timeout_s: float) -> ConversionOutcome:
        # Argument list, never a shell. On POSIX the worker gets its own session so
        # the whole process group (e.g. a Pandoc child) can be killed together.
        proc = await asyncio.create_subprocess_exec(
            *self._command,
            "--engine",
            engine,
            "--input",
            str(src),
            "--output",
            str(dst),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=os.name == "posix",
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout_s)
        except TimeoutError:
            await _kill(proc)
            seconds = int(timeout_s) if float(timeout_s).is_integer() else timeout_s
            raise DocmdError(ErrorCode.TIMEOUT, self._timeout_message(seconds, engine)) from None
        finally:
            # Also covers cancellation (client disconnect): never leave a worker running.
            if proc.returncode is None:
                await _kill(proc)

        if proc.returncode != 0:
            raise _error_from_stderr(stderr, proc.returncode)
        summary = _last_json_line(stdout)
        if summary is None or not dst.exists():
            raise DocmdError(ErrorCode.CONVERSION_FAILED, CRASH_MESSAGE)
        return ConversionOutcome(
            engine=str(summary.get("engine", engine)),
            title=summary.get("title"),
            warnings=[str(w) for w in summary.get("warnings", [])],
            duration_ms=int(summary.get("duration_ms", 0)),
        )


async def _kill(proc: asyncio.subprocess.Process) -> None:
    """Kill the worker and everything it started, then wait for it to exit."""
    with contextlib.suppress(ProcessLookupError):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)  # pgid == pid because of start_new_session
        else:
            proc.kill()
    await proc.wait()


def _last_json_line(data: bytes) -> dict[str, Any] | None:
    for line in reversed(data.decode("utf-8", "replace").splitlines()):
        if line.strip():
            try:
                parsed = json.loads(line)
            except ValueError:
                return None
            return parsed if isinstance(parsed, dict) else None
    return None


def _error_from_stderr(stderr: bytes, returncode: int | None = None) -> DocmdError:
    """Map the worker's structured error line to a ``DocmdError``.

    Anything that isn't a well-formed error line (a crash, an argparse failure)
    becomes a generic ``conversion_failed``; raw stderr is never shown to the user.
    A worker that was SIGKILLed when we did not send the signal (we only do that on
    timeout or cancellation, which return different errors) is most likely the
    kernel's out-of-memory killer, so it gets the memory message. That is a
    heuristic: another process could have sent the signal.
    """
    data = _last_json_line(stderr)
    if data and isinstance(data.get("error"), str):
        try:
            code = ErrorCode(data.get("code"))
        except ValueError:
            code = ErrorCode.CONVERSION_FAILED
        return DocmdError(code, data["error"])
    if hasattr(signal, "SIGKILL") and returncode == -signal.SIGKILL:
        return DocmdError(ErrorCode.CONVERSION_FAILED, OUT_OF_MEMORY_MESSAGE)
    return DocmdError(ErrorCode.CONVERSION_FAILED, CRASH_MESSAGE)
