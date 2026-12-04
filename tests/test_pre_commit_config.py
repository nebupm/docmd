"""The lint hooks: .pre-commit-config.yaml and scripts/lint-docker.sh.

The config is the one definition of the lint rules; git runs it on commit and push, and CI runs it
with --all-files. These tests pin what that relies on: every check CI used to run is still there,
the fast ones run on commit and the Docker ones on push, no hook changes a file (so line endings
and formatting are never rewritten behind your back), external tools are pinned, and the Docker
helper fails loudly instead of passing when Docker is missing. They read the files; they do not
run pre-commit or Docker.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
LINT_DOCKER = ROOT / "scripts" / "lint-docker.sh"

FAST = {"ruff-check", "ruff-format", "uv-lock", "shellcheck", "gitleaks"}
DOCKER = {"hadolint", "actionlint", "compose-config"}
MANUAL = {"gitleaks-history"}  # the same tool over the whole history; only CI runs it


def hooks() -> dict[str, dict[str, Any]]:
    # A hook is addressed by its alias when it has one (the same upstream id can appear twice).
    return {
        hook.get("alias", hook["id"]): hook for repo in CONFIG["repos"] for hook in repo["hooks"]
    }


# --- what is checked --------------------------------------------------------------------------


def test_every_check_that_ci_used_to_run_is_a_hook() -> None:
    assert set(hooks()) == FAST | DOCKER | MANUAL


def test_fast_checks_run_on_commit_and_docker_checks_on_push() -> None:
    assert CONFIG["default_stages"] == ["pre-commit"]  # a hook with no stages would run on push too
    for hook_id in FAST:
        assert "stages" not in hooks()[hook_id], hook_id  # so they take the commit default
    for hook_id in DOCKER:
        assert hooks()[hook_id]["stages"] == ["pre-push"], hook_id
    assert set(CONFIG["default_install_hook_types"]) == {"pre-commit", "pre-push"}


def test_ruff_and_uv_run_from_the_locked_environment_without_changing_files() -> None:
    h = hooks()
    assert h["ruff-check"]["entry"] == "uv run --frozen ruff check --force-exclude"
    assert h["ruff-format"]["entry"] == "uv run --frozen ruff format --check --force-exclude"
    assert h["uv-lock"]["entry"] == "uv lock --check"
    for hook in h.values():
        assert "--fix" not in " ".join([hook.get("entry", ""), *hook.get("args", [])])
    assert "ruff" not in " ".join(  # no second copy of ruff to keep in step with uv.lock
        repo["repo"] for repo in CONFIG["repos"] if repo["repo"] != "local"
    )


def test_secret_scan_runs_on_commit_and_over_the_whole_history_in_ci() -> None:
    h = hooks()
    assert h["gitleaks"]["id"] == "gitleaks" and "stages" not in h["gitleaks"]  # staged, on commit
    history = h["gitleaks-history"]
    assert history["id"] == "gitleaks" and history["stages"] == [
        "manual"
    ]  # never on commit or push
    # The upstream entry says --staged, which in CI (nothing staged) would scan nothing and pass.
    assert history["entry"].startswith("gitleaks git ") and "--staged" not in history["entry"]
    assert "--pre-commit" not in history["entry"]  # that mode only looks at uncommitted changes
    assert "--redact" in history["entry"]  # a finding must not print the secret into the CI log


def test_no_hook_rewrites_line_endings_or_whitespace() -> None:
    # .bat files must stay CRLF and the rest LF (.gitattributes); a fixer would break that.
    forbidden = {
        "trailing-whitespace",
        "end-of-file-fixer",
        "mixed-line-ending",
        "fix-byte-order-marker",
    }
    assert not forbidden & set(hooks())
    assert "pre-commit-hooks" not in " ".join(repo["repo"] for repo in CONFIG["repos"])


def test_external_tools_are_pinned_to_a_release() -> None:
    for repo in CONFIG["repos"]:
        if repo["repo"] == "local":
            continue
        assert re.fullmatch(r"v?\d+(\.\d+)+", repo["rev"]), (
            f"{repo['repo']} is not pinned: {repo['rev']}"
        )


def test_each_hook_only_looks_at_the_files_it_is_about() -> None:
    h = hooks()
    assert h["ruff-check"]["types"] == ["python"] and h["ruff-format"]["types"] == ["python"]
    lock = re.compile(h["uv-lock"]["files"])
    assert lock.search("pyproject.toml") and lock.search("uv.lock") and not lock.search("README.md")
    shell = re.compile(h["shellcheck"]["files"])
    for path in ("scripts/smoke.sh", "scripts/start-mac.command", "scripts/run-tests.sh"):
        assert shell.search(path), path
    for path in ("scripts/start-windows.bat", "scripts/release-readme-macos.txt", "tests/x.sh"):
        assert not shell.search(path), path  # .bat and text files are not shell scripts
    assert "-x" in h["shellcheck"]["args"]
    assert re.search(h["hadolint"]["files"], "Dockerfile")
    assert re.search(h["actionlint"]["files"], ".github/workflows/ci.yml")
    assert re.search(h["compose-config"]["files"], "compose.yaml")
    for hook_id in ("uv-lock", *DOCKER):
        assert h[hook_id]["pass_filenames"] is False, hook_id  # they check a whole thing


def test_every_script_a_hook_calls_exists_and_is_a_known_check() -> None:
    for hook_id in DOCKER:
        script, check = hooks()[hook_id]["entry"].split()
        assert script == "scripts/lint-docker.sh" and (ROOT / script).is_file()
        assert check in {"hadolint", "actionlint", "compose"}


# --- scripts/lint-docker.sh --------------------------------------------------------------------

needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="bash script"
)


def run_lint_docker(tmp_path: Path, *args: str, docker_running: bool = True):
    """Run the script with a fake `docker` first on the PATH that records its arguments."""
    log = tmp_path / "docker.log"
    log.unlink(missing_ok=True)  # one test makes several runs; each must see only its own calls
    fake = tmp_path / "bin" / "docker"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text(
        f'#!/bin/sh\necho "$@" >> "{log}"\n'
        + ('if [ "$1" = info ]; then exit 1; fi\n' if not docker_running else "")
        + "cat > /dev/null 2>&1 < /dev/null; exit 0\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    done = subprocess.run(
        ["bash", str(LINT_DOCKER), *args],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"},
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return done, calls


@needs_bash
@pytest.mark.parametrize("bad", [[], ["ruff"], ["HADOLINT"]])
def test_lint_docker_rejects_an_unknown_check_before_touching_docker(
    tmp_path: Path, bad: list[str]
) -> None:
    done, calls = run_lint_docker(tmp_path, *bad)
    assert done.returncode == 2 and "Usage" in done.stderr
    assert calls == []


@needs_bash
def test_lint_docker_fails_loudly_when_docker_is_not_running(tmp_path: Path) -> None:
    done, calls = run_lint_docker(tmp_path, "hadolint", docker_running=False)
    assert done.returncode == 1  # never "passes" by doing nothing
    assert "Docker is not running" in done.stderr and "SKIP=hadolint git push" in done.stderr
    assert calls == ["info"]  # it looked, found it down, and ran no container


@needs_bash
def test_lint_docker_runs_each_check_with_its_pinned_tool(tmp_path: Path) -> None:
    script = LINT_DOCKER.read_text(encoding="utf-8")
    hadolint = re.search(r'HADOLINT_IMAGE="([^"]+)"', script).group(1)
    actionlint = re.search(r'ACTIONLINT_IMAGE="([^"]+)"', script).group(1)
    for image in (hadolint, actionlint):
        assert not image.endswith((":latest", ":stable")) and re.search(r":v?\d", image), image

    _, calls = run_lint_docker(tmp_path, "hadolint")
    assert calls == ["info", f"run --rm -i {hadolint} hadolint -"]
    _, calls = run_lint_docker(tmp_path, "actionlint")
    assert calls[0] == "info" and calls[1].endswith(f"-w /repo {actionlint} -color")
    _, calls = run_lint_docker(tmp_path, "compose")
    assert calls == ["info", "compose config -q"]
