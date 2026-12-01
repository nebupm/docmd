from __future__ import annotations

import asyncio
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from docmd import worker
from docmd.config import Settings
from docmd.engines.docling_engine import DoclingEngine
from docmd.errors import DocmdError, ErrorCode
from docmd.runner import CRASH_MESSAGE, OUT_OF_MEMORY_MESSAGE, Runner

posix_only = pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX-only")


def run(coro):
    return asyncio.run(coro)


def make_runner(command: list[str] | None = None, **kwargs) -> Runner:
    settings = Settings(max_concurrent=kwargs.pop("max_concurrent", 2))
    return Runner(settings, command=command, **kwargs)


def test_real_worker_converts_a_file(fixtures: Path, tmp_path: Path) -> None:
    dst = tmp_path / "out.md"
    outcome = run(make_runner().convert("markitdown", fixtures / "sample.csv", dst))
    assert outcome.engine == "markitdown"
    assert "| Grace | 98 |" in dst.read_text(encoding="utf-8")
    assert outcome.duration_ms > 0


@pytest.mark.skipif(DoclingEngine().is_available(), reason="Docling and its models are installed")
def test_structured_worker_error_keeps_its_code_and_message(fixtures: Path, tmp_path: Path) -> None:
    # Docling isn't usable here, so the real worker reports engine_unavailable on stderr.
    with pytest.raises(DocmdError) as exc:
        run(make_runner().convert("docling", fixtures / "sample.pdf", tmp_path / "o.md"))
    assert exc.value.code is ErrorCode.ENGINE_UNAVAILABLE


def test_worker_failure_maps_to_conversion_failed(fixtures: Path, tmp_path: Path) -> None:
    with pytest.raises(DocmdError) as exc:
        run(make_runner().convert("markitdown", fixtures / "corrupt.docx", tmp_path / "o.md"))
    assert exc.value.code is ErrorCode.CONVERSION_FAILED
    assert exc.value.status_code == 422


def test_fake_structured_error(fake_worker: Callable, tmp_path: Path) -> None:
    runner = make_runner(fake_worker("structured_error"))
    with pytest.raises(DocmdError) as exc:
        run(runner.convert("markitdown", tmp_path / "in", tmp_path / "out"))
    assert exc.value.code is ErrorCode.CONVERSION_FAILED
    assert exc.value.message == "Nope, that failed."


def test_crash_never_leaks_raw_stderr(fake_worker: Callable, tmp_path: Path) -> None:
    runner = make_runner(fake_worker("crash"))
    with pytest.raises(DocmdError) as exc:
        run(runner.convert("markitdown", tmp_path / "in", tmp_path / "out"))
    assert exc.value.code is ErrorCode.CONVERSION_FAILED
    assert exc.value.message == CRASH_MESSAGE
    assert "secret" not in exc.value.message


def test_timeout_kills_the_worker_and_reports_504(fake_worker: Callable, tmp_path: Path) -> None:
    runner = make_runner(fake_worker("slow"))
    started = time.monotonic()
    with pytest.raises(DocmdError) as exc:
        run(runner.convert("markitdown", tmp_path / "in", tmp_path / "out", timeout_s=1))
    assert time.monotonic() - started < 10  # killed at ~1 s, not after the worker's 60 s sleep
    assert exc.value.code is ErrorCode.TIMEOUT
    assert exc.value.status_code == 504
    assert exc.value.message.startswith("Conversion stopped after 1 seconds.")


@posix_only
def test_timeout_leaves_no_orphan_child(fake_worker: Callable, tmp_path: Path) -> None:
    out = tmp_path / "grandchild.pid"
    runner = make_runner(fake_worker("orphan"))
    with pytest.raises(DocmdError):
        run(runner.convert("markitdown", tmp_path / "in", out, timeout_s=1.5))
    pid = int(out.read_text())
    for _ in range(40):  # allow init a moment to reap the killed grandchild
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail(f"grandchild process {pid} is still running after the timeout")


def test_concurrency_never_exceeds_the_limit(
    fake_worker: Callable, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "events.log"
    monkeypatch.setenv("DOCMD_TEST_LOG", str(log))
    runner = make_runner(fake_worker("tracked"), max_concurrent=2)

    async def go() -> None:
        await asyncio.gather(
            *(runner.convert("markitdown", tmp_path / "in", tmp_path / f"o{i}") for i in range(5))
        )

    run(go())
    running = peak = 0
    for word in log.read_text().split():
        running += 1 if word == "start" else -1
        peak = max(peak, running)
    assert peak == 2
    assert running == 0


def test_busy_when_no_slot_frees_up_in_time(fake_worker: Callable, tmp_path: Path) -> None:
    runner = make_runner(fake_worker("slow"), max_concurrent=1, acquire_timeout_s=0.3)

    async def go() -> list[object]:
        first = asyncio.create_task(
            runner.convert("markitdown", tmp_path / "in", tmp_path / "a", timeout_s=2)
        )
        await asyncio.sleep(0.2)  # let the first request take the only slot
        return await asyncio.gather(
            runner.convert("markitdown", tmp_path / "in", tmp_path / "b", timeout_s=2),
            first,
            return_exceptions=True,
        )

    second, first = run(go())
    assert isinstance(second, DocmdError) and second.code is ErrorCode.BUSY
    assert second.status_code == 503
    assert isinstance(first, DocmdError) and first.code is ErrorCode.TIMEOUT


def test_slot_is_released_after_a_failure(fake_worker: Callable, tmp_path: Path) -> None:
    runner = make_runner(fake_worker("crash"), max_concurrent=1, acquire_timeout_s=0.5)

    async def go() -> None:
        for _ in range(3):  # would hang on the 2nd call if the slot leaked
            with pytest.raises(DocmdError) as exc:
                await runner.convert("markitdown", tmp_path / "in", tmp_path / "o")
            assert exc.value.code is ErrorCode.CONVERSION_FAILED

    run(go())


def test_cancelled_conversion_kills_the_worker(fake_worker: Callable, tmp_path: Path) -> None:
    out = tmp_path / "grandchild.pid"
    runner = make_runner(fake_worker("orphan"))

    async def go() -> None:
        task = asyncio.create_task(runner.convert("markitdown", tmp_path / "in", out, timeout_s=30))
        await asyncio.sleep(1.0)
        task.cancel()  # e.g. the client disconnected
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    if os.name == "posix":
        pid = int(out.read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        pytest.fail("worker's child survived cancellation")


# --- worker module ----------------------------------------------------------------------------


def test_worker_success_prints_one_json_line(
    fixtures: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = worker.main(
        [
            "--engine",
            "markitdown",
            "--input",
            str(fixtures / "sample.csv"),
            "--output",
            str(tmp_path / "o.md"),
        ]
    )
    out = capsys.readouterr().out.strip().splitlines()
    assert code == 0 and len(out) == 1
    assert '"engine": "markitdown"' in out[0] and '"duration_ms"' in out[0]


def test_worker_failure_prints_json_error_and_no_traceback(
    fixtures: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = worker.main(
        [
            "--engine",
            "markitdown",
            "--input",
            str(fixtures / "corrupt.docx"),
            "--output",
            str(tmp_path / "o.md"),
        ]
    )
    err = capsys.readouterr().err
    assert code == 1
    assert '"code": "conversion_failed"' in err
    assert "Traceback" not in err and str(tmp_path) not in err


def test_worker_skips_rlimit_off_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    import resource

    def boom(*_args: object) -> None:
        raise AssertionError("setrlimit must not be called off Linux")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(resource, "setrlimit", boom)
    worker._limit_memory(1)  # must be a no-op


# --- timeout hint ---------------------------------------------------------------------------


def timeout_message(command: list[str], tmp_path: Path, engine: str, **runner_kwargs) -> str:
    runner = make_runner(command, **runner_kwargs)
    with pytest.raises(DocmdError) as exc:
        run(runner.convert(engine, tmp_path / "in", tmp_path / "out", timeout_s=1))
    assert exc.value.code is ErrorCode.TIMEOUT
    return exc.value.message


def test_timeout_hint_omits_docling_when_it_is_not_installed(
    fake_worker: Callable, tmp_path: Path
) -> None:
    message = timeout_message(fake_worker("slow"), tmp_path, "markitdown")
    assert message == "Conversion stopped after 1 seconds. Try a smaller or simpler file."
    assert "Docling" not in message


def test_timeout_hint_suggests_docling_when_installed(
    fake_worker: Callable, tmp_path: Path
) -> None:
    message = timeout_message(fake_worker("slow"), tmp_path, "markitdown", suggest_docling=True)
    assert message == (
        "Conversion stopped after 1 seconds. Try a smaller file, "
        "or switch the engine to Docling for complex PDFs."
    )


def test_timeout_hint_never_suggests_the_engine_that_just_timed_out(
    fake_worker: Callable, tmp_path: Path
) -> None:
    message = timeout_message(fake_worker("slow"), tmp_path, "docling", suggest_docling=True)
    assert "Docling" not in message
    assert message.endswith("Try a smaller or simpler file.")


# --- out-of-memory handling and the opt-in cap ------------------------------------------------


@posix_only
def test_unexpected_sigkill_is_reported_as_out_of_memory(
    fake_worker: Callable, tmp_path: Path
) -> None:
    runner = make_runner(fake_worker("sigkill"))
    with pytest.raises(DocmdError) as exc:
        run(runner.convert("markitdown", tmp_path / "in", tmp_path / "out"))
    assert exc.value.code is ErrorCode.CONVERSION_FAILED
    assert exc.value.message == OUT_OF_MEMORY_MESSAGE


@posix_only
def test_our_own_timeout_kill_is_not_mistaken_for_out_of_memory(
    fake_worker: Callable, tmp_path: Path
) -> None:
    runner = make_runner(fake_worker("slow"))
    with pytest.raises(DocmdError) as exc:
        run(runner.convert("markitdown", tmp_path / "in", tmp_path / "out", timeout_s=1))
    assert exc.value.code is ErrorCode.TIMEOUT
    assert exc.value.message != OUT_OF_MEMORY_MESSAGE


def test_worker_applies_no_limit_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    import resource

    calls: list[tuple] = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(resource, "setrlimit", lambda *args: calls.append(args))
    worker._limit_memory(0)
    assert calls == []


def test_worker_opt_in_cap_uses_rlimit_data_not_address_space(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import resource

    calls: list[tuple] = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(resource, "setrlimit", lambda *args: calls.append(args))
    worker._limit_memory(512)
    mb = 512 * 1024 * 1024
    assert calls == [(resource.RLIMIT_DATA, (mb, mb))]
