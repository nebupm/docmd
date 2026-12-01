from __future__ import annotations

import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _docling_unavailable_by_default(request: pytest.FixtureRequest, monkeypatch) -> None:
    """Tests describe the "lite" install unless they ask for the real Docling engine.

    Without this, results would depend on whether the machine running the tests happens
    to have Docling and its models. Tests marked ``real_docling`` opt out.
    """
    if request.node.get_closest_marker("real_docling"):
        return
    from docmd.engines.docling_engine import DoclingEngine

    monkeypatch.setattr(DoclingEngine, "is_available", lambda self: False)


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


# --- fake workers -----------------------------------------------------------------------------
# Small scripts that stand in for `python -m docmd.worker`, so runner and API tests can
# exercise timeouts, crashes and concurrency without a real conversion.

_HEADER = """
import json, os, subprocess, sys, time
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
out = args["--output"]
def ok():
    with open(out, "w") as f:
        f.write("# fake\\n")
    summary = {"engine": args["--engine"], "title": "fake", "warnings": [], "duration_ms": 1}
    print(json.dumps(summary))
"""

FAKE_WORKERS = {
    "ok": "ok()",
    "slow": "time.sleep(60)",
    "orphan": """
p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(out, "w") as f:
    f.write(str(p.pid))
time.sleep(60)
""",
    "structured_error": """
sys.stderr.write(json.dumps({"error": "Nope, that failed.", "code": "conversion_failed"}) + "\\n")
sys.exit(1)
""",
    "crash": """
sys.stderr.write("Traceback (most recent call last): /secret/path leaked\\n")
os._exit(3)
""",
    "sigkill": """
os.kill(os.getpid(), 9)
""",
    "tracked": """
# DOCMD_TEST_LOG is a directory. Each event is its own file, named <time>-<pid>-<event>, so
# no two processes ever write the same file. (Appending to one shared file can lose a write
# when several processes do it at once, which Windows did.) perf_counter_ns is a clock shared
# by all processes on the machine, so the names sort into the true order of events.
log = os.environ["DOCMD_TEST_LOG"]
os.makedirs(log, exist_ok=True)
def mark(word):
    name = f"{time.perf_counter_ns()}-{os.getpid()}-{word}"
    open(os.path.join(log, name), "w").close()
mark("start")
time.sleep(0.4)
mark("end")
ok()
""",
}


@pytest.fixture
def fake_worker(tmp_path: Path) -> Callable[[str], list[str]]:
    """Return a factory: fake_worker("slow") -> argv prefix for ``Runner(command=...)``."""

    def make(kind: str) -> list[str]:
        script = tmp_path / f"fake_{kind}.py"
        script.write_text(_HEADER + textwrap.dedent(FAKE_WORKERS[kind]), encoding="utf-8")
        return [sys.executable, str(script)]

    return make
