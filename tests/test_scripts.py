"""Static checks for the launcher and build scripts.

The Windows batch files cannot be run on a developer's Mac, so these tests catch the
mistakes that most often break them: a `goto` to a label that does not exist, non-ASCII
characters, and wrong line-ending rules. They are a safety net, not a substitute for
running the launcher on Windows.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
BATCH_FILES = ["start-windows.bat", "stop-windows.bat"]
SHELL_SCRIPTS = [
    "smoke.sh",
    "build-image.sh",
    "export-image.sh",
    "make-release.sh",
    "ci-image-test.sh",
    "require-ci-green.sh",
    "start-mac.command",
    "stop-mac.command",
]


def lines(name: str) -> list[str]:
    return (SCRIPTS / name).read_bytes().decode("ascii").replace("\r\n", "\n").split("\n")


@pytest.mark.parametrize("name", BATCH_FILES)
def test_batch_files_are_pure_ascii(name: str) -> None:
    data = (SCRIPTS / name).read_bytes()
    assert all(b < 128 for b in data), "non-ASCII byte found; cmd.exe would misread it"


@pytest.mark.parametrize("name", BATCH_FILES)
def test_every_goto_target_exists(name: str) -> None:
    text = "\n".join(lines(name))
    labels = {m.lower() for m in re.findall(r"^:(\w+)", text, re.MULTILINE)}
    targets = {m.lower() for m in re.findall(r"\bgoto\s+:(\w+)", text, re.IGNORECASE)}
    targets |= {m.lower() for m in re.findall(r"\bcall\s+:(\w+)", text, re.IGNORECASE)}
    targets.discard("eof")
    assert targets <= labels, f"missing labels: {targets - labels}"
    # A label defined twice makes the first one win silently.
    defined = re.findall(r"^:(\w+)", text, re.MULTILINE)
    assert len(defined) == len({d.lower() for d in defined}), "duplicate label"


@pytest.mark.parametrize("name", BATCH_FILES)
def test_batch_files_follow_the_documented_rules(name: str) -> None:
    # Comments (rem lines) may explain why PowerShell is avoided; only real commands count.
    code = "\n".join(line for line in lines(name) if not line.lower().startswith("rem"))
    assert 'cd /d "%~dp0\\.."' in code  # works when double-clicked from Explorer
    assert "powershell" not in code.lower()  # no execution-policy dependency
    assert "timeout /t" not in code.lower()  # fails without a console; ping is used instead


def test_windows_launcher_does_the_documented_steps() -> None:
    text = "\n".join(lines("start-windows.bat"))
    assert "info >nul" in text  # runtime check
    assert 'copy ".env.example" ".env"' in text
    assert "load -i" in text  # image from the bundled tar
    assert "up -d --no-build" in text
    assert "/healthz" in text
    assert 'start "" "http://localhost:%PORT%"' in text
    assert "DOCMD_NO_BROWSER" in text


def test_mac_launcher_does_the_documented_steps() -> None:
    text = (SCRIPTS / "start-mac.command").read_text(encoding="utf-8")
    assert "info >/dev/null" in text
    assert "cp .env.example .env" in text
    assert 'load -i "$TAR"' in text
    assert "up -d --no-build" in text
    assert "/healthz" in text
    assert 'open "$url"' in text
    assert "DOCMD_NO_BROWSER" in text


@pytest.mark.parametrize("name", SHELL_SCRIPTS)
def test_shell_scripts_are_executable_with_a_shebang(name: str) -> None:
    path = SCRIPTS / name
    assert os.access(path, os.X_OK), f"{name} is not executable"
    assert path.read_bytes().startswith(b"#!/usr/bin/env bash\n")
    assert b"\r" not in path.read_bytes(), "shell scripts must use LF endings"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="`bash` on Windows is normally the WSL stub, which only prints an error. These "
    "scripts are for macOS and Linux, and the Linux lint job runs shellcheck over all of them.",
)
@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize("name", SHELL_SCRIPTS)
def test_shell_scripts_parse(name: str) -> None:
    result = subprocess.run(["bash", "-n", str(SCRIPTS / name)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("scripts/start-windows.bat", "crlf"),
        ("scripts/stop-windows.bat", "crlf"),
        ("scripts/smoke.ps1", "crlf"),
        ("scripts/start-mac.command", "lf"),
        ("scripts/smoke.sh", "lf"),
        ("Dockerfile", "lf"),
        ("compose.yaml", "lf"),
    ],
)
def test_gitattributes_line_endings(path: str, expected: str) -> None:
    result = subprocess.run(
        ["git", "check-attr", "eol", "--", path], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    assert result.stdout.strip().endswith(f"eol: {expected}"), result.stdout


def test_release_script_normalises_batch_files_to_crlf() -> None:
    # The working tree may hold LF (e.g. a fresh checkout on Linux), so the bundle step
    # must convert instead of trusting .gitattributes.
    text = (SCRIPTS / "make-release.sh").read_text(encoding="utf-8")
    assert "to_crlf" in text and "\\r" in text
    assert "start-windows.bat" in text and "stop-windows.bat" in text


def test_release_script_selects_the_variant_and_drops_the_stale_memory_cap() -> None:
    text = (SCRIPTS / "make-release.sh").read_text(encoding="utf-8")
    assert "DOCMD_VARIANT=${VARIANT}" in text
    assert "DOCMD_MEM_LIMIT=${MEMORY}" in text and "MEMORY=6g" in text
    assert "# DOCMD_WORKER_MEM_MB=" in text  # an active cap is commented out in the bundle
    assert '[[ "$VARIANT" == lite ]] || NAME=' in text  # variants never overwrite each other


def test_the_pandoc_download_is_selected_by_target_architecture() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "TARGETARCH" in dockerfile
    assert "linux-{arch}" in dockerfile
    assert "linux-arm64" not in dockerfile and "linux-amd64" not in dockerfile


@pytest.mark.parametrize("name", ["smoke.sh", "smoke.ps1"])
def test_smoke_scripts_read_the_image_variant_and_check_the_scanned_fixtures(name: str) -> None:
    text = "\n".join(lines(name))
    assert "variant" in text.lower() and "/api/info" in text
    for needle in ("scanned.pdf", "scanned.png", "twocolumn.pdf", "engine_unavailable", "invoice"):
        assert needle in text, f"{name} does not mention {needle}"
