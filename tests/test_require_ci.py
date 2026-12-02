"""scripts/require-ci-green.sh: the gate that lets CD publish only after CI passed.

The script talks to GitHub through the ``gh`` CLI. These tests substitute a fake ``gh`` that
replays a scripted sequence of answers, so every situation can be checked without network
access: success, failure, still running, no run yet, a timeout, mixed results, and an
unreadable response.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "require-ci-green.sh"
SHA = "a" * 40
URL = "https://github.com/owner/repo/actions/runs/{n}"

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the gate runs on Linux runners (bash)"),
    pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available"),
    pytest.mark.skipif(shutil.which("jq") is None, reason="jq not available"),
]


def run_info(n: int, status: str, conclusion: str = "", event: str = "push") -> dict:
    return {"status": status, "conclusion": conclusion, "url": URL.format(n=n), "event": event}


def run_gate(
    tmp_path: Path, answers: list[object], *, wait: int = 60, sha: str = SHA
) -> subprocess.CompletedProcess[str]:
    """Run the script with a fake gh that returns ``answers`` one per call (the last repeats).

    An answer is a list of run dicts (printed as JSON) or a string (printed as is, with a
    non-zero exit, to imitate gh failing).
    """
    (tmp_path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    fake = tmp_path / "fake-gh"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "d = os.path.dirname(os.path.abspath(__file__))\n"
        "with open(os.path.join(d, 'calls.log'), 'a') as f:\n"
        "    f.write(' '.join(sys.argv[1:]) + '\\n')\n"
        "answers = json.load(open(os.path.join(d, 'answers.json')))\n"
        "n = sum(1 for _ in open(os.path.join(d, 'calls.log'))) - 1\n"
        "answer = answers[min(n, len(answers) - 1)]\n"
        "if isinstance(answer, str):\n"
        "    print(answer); sys.exit(1)\n"
        "print(json.dumps(answer))\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    env = {
        **os.environ,
        "GH_BIN": str(fake),
        "CI_WAIT_SECONDS": str(wait),
        "CI_POLL_SECONDS": "1",
    }
    return subprocess.run(
        ["bash", str(SCRIPT), sha], capture_output=True, text=True, env=env, timeout=120
    )


def calls(tmp_path: Path) -> list[str]:
    return (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()


def test_passes_when_ci_succeeded_for_the_commit(tmp_path: Path) -> None:
    result = run_gate(tmp_path, [[run_info(1, "completed", "success")]])
    assert result.returncode == 0, result.stderr
    assert "CI passed for " + SHA in result.stdout
    assert URL.format(n=1) in result.stdout
    assert len(calls(tmp_path)) == 1  # no needless waiting


def test_asks_github_about_exactly_this_commit_and_the_ci_workflow(tmp_path: Path) -> None:
    run_gate(tmp_path, [[run_info(1, "completed", "success")]])
    (call,) = calls(tmp_path)
    assert call.startswith("run list ")
    assert "--workflow ci.yml" in call and f"--commit {SHA}" in call and "--json" in call


def test_fails_when_every_ci_run_failed(tmp_path: Path) -> None:
    result = run_gate(
        tmp_path, [[run_info(1, "completed", "failure"), run_info(2, "completed", "cancelled")]]
    )
    assert result.returncode == 1
    assert "did not pass" in result.stderr and "2 run(s)" in result.stderr
    assert URL.format(n=1) in result.stderr  # says where to look
    assert len(calls(tmp_path)) == 1  # a finished failure is not waited on


def test_one_passing_run_is_enough_even_if_an_earlier_attempt_failed(tmp_path: Path) -> None:
    runs = [run_info(1, "completed", "failure"), run_info(2, "completed", "success")]
    assert run_gate(tmp_path, [runs]).returncode == 0  # e.g. CI was re-run and went green


def test_waits_while_ci_is_running_then_passes(tmp_path: Path) -> None:
    answers = [
        [run_info(1, "in_progress")],
        [run_info(1, "queued")],
        [run_info(1, "completed", "success")],
    ]
    result = run_gate(tmp_path, answers)
    assert result.returncode == 0, result.stderr
    assert "still running" in result.stdout
    assert len(calls(tmp_path)) == 3


def test_waits_while_ci_is_running_then_fails(tmp_path: Path) -> None:
    answers = [[run_info(1, "in_progress")], [run_info(1, "completed", "failure")]]
    result = run_gate(tmp_path, answers)
    assert result.returncode == 1 and "did not pass" in result.stderr


def test_waits_for_a_run_that_has_not_been_created_yet(tmp_path: Path) -> None:
    # A tag pushed seconds after the commit can arrive before CI is even queued.
    answers = [[], [], [run_info(1, "completed", "success")]]
    result = run_gate(tmp_path, answers)
    assert result.returncode == 0, result.stderr
    assert "No CI run for " + SHA + " yet" in result.stdout


def test_times_out_when_no_ci_run_ever_appears(tmp_path: Path) -> None:
    result = run_gate(tmp_path, [[]], wait=2)
    assert result.returncode == 1
    assert "No CI run was found" in result.stderr and "pushed to main" in result.stderr


def test_times_out_when_ci_never_finishes(tmp_path: Path) -> None:
    result = run_gate(tmp_path, [[run_info(1, "in_progress")]], wait=2)
    assert result.returncode == 1
    assert "still running after" in result.stderr and "Re-run this job" in result.stderr


def test_a_running_attempt_blocks_a_verdict_of_failure(tmp_path: Path) -> None:
    # One attempt failed but a re-run is in progress: wait for it instead of giving up.
    answers = [
        [run_info(1, "completed", "failure"), run_info(2, "in_progress")],
        [run_info(1, "completed", "failure"), run_info(2, "completed", "success")],
    ]
    assert run_gate(tmp_path, answers).returncode == 0


def test_a_failure_to_read_github_stops_the_release_and_shows_why(tmp_path: Path) -> None:
    result = run_gate(tmp_path, ["HTTP 403: Resource not accessible by integration"])
    assert result.returncode == 1
    assert "Could not read the CI runs" in result.stderr
    assert "HTTP 403" in result.stderr  # the cause is visible, e.g. a missing permission


@pytest.mark.parametrize("bad", ["", "main", "abc123", "A" * 40, "g" * 40, "a" * 39, "a" * 41])
def test_rejects_anything_that_is_not_a_full_commit_sha(tmp_path: Path, bad: str) -> None:
    result = run_gate(tmp_path, [[run_info(1, "completed", "success")]], sha=bad)
    assert result.returncode == 2
    assert "Usage" in result.stderr
    assert not (tmp_path / "calls.log").exists()  # never asked GitHub about a branch name


def test_the_workflow_name_can_be_overridden(tmp_path: Path) -> None:
    (tmp_path / "answers.json").write_text("[[]]", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(SCRIPT), SHA],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "GH_BIN": "/nonexistent-gh",
            "CI_WORKFLOW": "other.yml",
            "CI_WAIT_SECONDS": "1",
            "CI_POLL_SECONDS": "1",
        },
    )
    assert result.returncode == 1  # the missing gh is reported, not hidden
    assert "Could not read the CI runs" in result.stderr
