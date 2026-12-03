"""scripts/run-tests.sh: the staged test runner described in docs/RUNBOOK.md section 8.

Only ``--list`` and ``--dry-run`` are used here, so the tests never start a second pytest. They
check what a learner relies on: the stages and the exact commands are shown, nothing runs by
accident, bad input is refused, and the script, its stages and the Runbook stay in step.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "run-tests.sh"
RUNBOOK = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8")

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the runner is a bash script"),
    pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available"),
]

STAGES = ["lint", "unit", "ui", "pdf", "docling", "image"]
DOWNLOAD = "uv run --extra docling docling-tools models download layout tableformer rapidocr"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=60, cwd=ROOT
    )


def commands(output: str) -> list[str]:
    """The commands a run printed: the lines that start with '+ '."""
    return [line[2:] for line in output.splitlines() if line.startswith("+ ")]


# --- nothing runs by accident --------------------------------------------------------------


def test_with_no_stage_it_lists_the_stages_and_runs_nothing() -> None:
    done = run()
    assert done.returncode == 2
    for stage in [*STAGES, "all"]:
        assert re.search(rf"^\s+{stage}\s", done.stderr, re.MULTILINE), stage
    assert "Nothing was run" in done.stderr
    assert commands(done.stdout + done.stderr) == []


def test_help_exits_cleanly() -> None:
    done = run("--help")
    assert done.returncode == 0 and "Usage" in done.stdout


@pytest.mark.parametrize("bad", ["bogus", "--nope", "Unit"])
def test_unknown_stages_and_options_are_refused(bad: str) -> None:
    done = run(bad)
    assert done.returncode == 2 and "Unknown stage or option" in done.stderr
    assert commands(done.stdout) == []


# --- --list and --dry-run show the commands without running them ---------------------------


def test_list_shows_every_stage_with_its_commands() -> None:
    done = run("--list")
    assert done.returncode == 0, done.stderr
    for stage in STAGES:
        assert re.search(rf"^== {stage}: ", done.stdout, re.MULTILINE), stage
    shown = commands(done.stdout)
    for expected in (
        "uv run ruff check .",
        "uv run ruff format --check .",
        "uv lock --check",
        "uv run pytest -q -rs",
        "uv run pytest -q -rs tests/test_ui.py tests/test_markdown_js.py",
        "uv run pytest -q -rs tests/test_pdf_text.py",
        "uv run --extra docling pytest -q -rs tests/test_docling.py",
        DOWNLOAD,
        "docker compose build",
        "scripts/ci-image-test.sh lite",
    ):
        assert expected in shown, expected


def test_a_dry_run_prints_the_command_and_says_nothing_was_executed() -> None:
    done = run("unit", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert commands(done.stdout) == ["uv run pytest -q -rs"]
    assert "Dry run: nothing was executed" in done.stdout
    assert "== summary" not in done.stdout  # there is no result to summarise


def test_all_is_lint_unit_ui_pdf_docling_and_not_the_image_stage() -> None:
    done = run("all", "--dry-run")
    headings = re.findall(r"^== (\w+): ", done.stdout, re.MULTILINE)
    assert headings == ["lint", "unit", "ui", "pdf", "docling"]
    assert "docker compose build" not in done.stdout  # slow and needs Docker: ask for it by name


def test_stages_run_in_the_order_they_are_given() -> None:
    done = run("pdf", "lint", "--dry-run")
    assert re.findall(r"^== (\w+): ", done.stdout, re.MULTILINE) == ["pdf", "lint"]


def test_tools_a_stage_needs_are_named_in_the_listing() -> None:
    assert "(needs node:" in run("ui", "--dry-run").stdout
    assert "(needs docker:" in run("image", "--dry-run").stdout


def test_the_docling_download_is_only_ever_offered_never_automatic() -> None:
    done = run("docling", "--dry-run")
    assert "only if the models are missing and --download-models is given" in done.stdout
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'if [[ "$DOWNLOAD" == true ]]' in text  # the fetch sits behind the flag
    assert "--download-models" in text and "NOT RUN" in text


# --- passing arguments through to pytest ---------------------------------------------------


def test_arguments_after_double_dash_go_to_pytest() -> None:
    done = run("unit", "--dry-run", "--", "-k", "release_tag", "-x")
    assert commands(done.stdout) == ["uv run pytest -q -rs -k release_tag -x"]
    done = run("ui", "--dry-run", "--", "-x")
    assert commands(done.stdout)[0].endswith("tests/test_markdown_js.py -x")


@pytest.mark.parametrize("stages", [["unit", "ui"], ["lint"], ["image"], ["all"]])
def test_pytest_arguments_need_exactly_one_pytest_stage(stages: list[str]) -> None:
    done = run(*stages, "--dry-run", "--", "-x")
    assert done.returncode == 2 and "exactly one pytest stage" in done.stderr
    assert commands(done.stdout) == []


# --- the script, the tests and the Runbook agree -------------------------------------------


def test_every_test_file_the_script_names_exists() -> None:
    for path in set(re.findall(r"tests/test_\w+\.py", SCRIPT.read_text(encoding="utf-8"))):
        assert (ROOT / path).is_file(), path


def test_the_runbook_describes_the_runner_and_every_stage() -> None:
    assert "## 8. Running the tests" in RUNBOOK
    guide = RUNBOOK.split("## 8. Running the tests", 1)[1]
    assert "scripts/run-tests.sh" in guide
    for stage in STAGES:
        assert f"scripts/run-tests.sh {stage}" in guide, f"stage {stage} is not in section 8"
    for flag in ("--list", "--dry-run", "--download-models", "-rs"):
        assert flag in guide, flag


def test_the_runbook_names_every_test_file() -> None:
    guide = RUNBOOK.split("## 8. Running the tests", 1)[1]
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        assert path.name in guide, f"{path.name} is missing from the test map in section 8"
