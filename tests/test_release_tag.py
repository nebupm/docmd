"""scripts/release-tag.sh: the two-step release (prepare on a branch, tag on main).

Each test builds a throwaway repository with a local bare repository as its "remote", a fake
``uv`` and a fake CI check, so nothing real is touched. What matters:

* ``prepare`` refuses to run on main, shows the old and new version, and can be declined;
  it pushes the branch only, never main, and never creates the tag.
* ``tag`` runs on main after the merge, takes the version from pyproject.toml, checks CI,
  and pushes only the tag, on the commit that is on main (not the one from the branch).
* every refusal happens before anything is changed, and a half-finished push is reported
  clearly instead of being undone.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release-tag.sh"

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="release tagging runs under bash"),
    pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
]

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, env={**os.environ, **GIT_ENV}
    )
    assert done.returncode == 0, f"git {' '.join(args)} failed: {done.stderr}"
    return done.stdout.strip()


def make_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A work tree on main, in step with a bare remote called origin."""
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    git(tmp_path, "init", "--bare", "-q", str(remote))
    # Point the remote at main whatever this machine's default branch name is (CI runners say
    # master), or a clone of it would have no HEAD.
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    git(tmp_path, "init", "-q", str(work))
    git(work, "checkout", "-q", "-b", "main")
    git(work, "remote", "add", "origin", str(remote))
    (work / "scripts").mkdir()
    shutil.copy(SCRIPT, work / "scripts" / "release-tag.sh")
    (work / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
    )
    (work / "uv.lock").write_text("# lock\n", encoding="utf-8")
    make_executable(
        tmp_path / "fake-uv",
        '#!/bin/sh\nif [ -n "$FAKE_UV_FAIL" ]; then echo "resolution failed" >&2; exit 1; fi\n'
        'echo "# locked by fake uv" >> uv.lock\n',
    )
    make_executable(
        tmp_path / "fake-ci",
        f'#!/bin/sh\necho "$1" >> "{tmp_path}/ci.log"\n'
        'if [ -n "$FAKE_CI_FAIL" ]; then echo "CI failed" >&2; exit 1; fi\n',
    )
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "start")
    git(work, "push", "-q", "origin", "main")
    return work


def run(
    repo: Path, *args: str, answer: str = "y\n", **env: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(repo / "scripts" / "release-tag.sh"), *args],
        cwd=repo,
        input=answer,
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            **GIT_ENV,
            "UV_BIN": str(repo.parent / "fake-uv"),
            "REQUIRE_CI_BIN": str(repo.parent / "fake-ci"),
            **env,
        },
    )


def remote_of(repo: Path) -> Path:
    return repo.parent / "remote.git"


def ci_calls(repo: Path) -> list[str]:
    log = repo.parent / "ci.log"
    return log.read_text().split() if log.exists() else []


def pyproject_version(repo: Path) -> str:
    line = next(
        ln for ln in (repo / "pyproject.toml").read_text().splitlines() if ln.startswith("version")
    )
    return line.split('"')[1]


def block_pushes(repo: Path, ref_prefix: str) -> None:
    """Make the remote reject pushes of the refs that start with ref_prefix."""
    hook = remote_of(repo) / "hooks" / "pre-receive"
    make_executable(
        hook,
        "#!/bin/sh\nwhile read old new ref; do\n"
        f'  case "$ref" in {ref_prefix}*) echo "rejected by test" >&2; exit 1;; esac\n'
        "done\n",
    )


def on_branch(repo: Path, name: str = "release/0.2.0") -> None:
    git(repo, "checkout", "-q", "-b", name)


def merge_into_main(repo: Path, branch: str = "release/0.2.0") -> None:
    """Squash-merge the branch into main and push, like a pull request does."""
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--squash", branch)
    git(repo, "commit", "-q", "-m", "Merged pull request")
    git(repo, "push", "-q", "origin", "main")


def release_merged(repo: Path, version: str = "0.2.0") -> None:
    on_branch(repo, f"release/{version}")
    assert run(repo, "prepare", version).returncode == 0
    merge_into_main(repo, f"release/{version}")


# === prepare ===================================================================================


def test_prepare_shows_old_and_new_version_commits_and_pushes_only_the_branch(repo: Path) -> None:
    on_branch(repo)
    main_before = git(remote_of(repo), "rev-parse", "main")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 0, done.stderr
    assert "Current version : 0.1.0" in done.stdout
    assert "New version     : 0.2.0" in done.stdout and "v0.2.0" in done.stdout
    assert "Proceed? [y/N]" in done.stdout

    assert pyproject_version(repo) == "0.2.0"
    assert "locked by fake uv" in (repo / "uv.lock").read_text()
    assert git(repo, "log", "-1", "--format=%s") == "Release 0.2.0"
    remote = remote_of(repo)
    assert git(remote, "rev-parse", "release/0.2.0") == git(repo, "rev-parse", "HEAD")
    assert git(remote, "rev-parse", "main") == main_before  # main is never pushed
    assert git(repo, "tag") == "" and git(remote, "tag") == ""  # the tag comes later
    assert "gh pr create" in done.stdout and "release-tag.sh tag" in done.stdout


def test_prepare_refuses_to_run_on_main(repo: Path) -> None:
    before = git(repo, "rev-parse", "HEAD")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1
    assert "you are on main" in done.stderr and "git switch -c release/0.2.0" in done.stderr
    assert pyproject_version(repo) == "0.1.0" and git(repo, "rev-parse", "HEAD") == before
    assert "Proceed?" not in done.stdout  # refused before asking


def test_prepare_refuses_a_detached_head(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1 and "detached HEAD" in done.stderr


def test_prepare_accepts_the_v_prefix_and_y_or_yes(repo: Path) -> None:
    on_branch(repo)
    assert run(repo, "prepare", "v0.2.0", answer="YES\n").returncode == 0
    assert pyproject_version(repo) == "0.2.0"


def test_prepare_edits_only_the_project_version_line(repo: Path) -> None:
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n\n[tool.other]\nversion = "9.9.9"\n',
        encoding="utf-8",
    )
    git(repo, "commit", "-q", "-am", "more config")
    git(repo, "push", "-q", "origin", "main")
    on_branch(repo)
    assert run(repo, "prepare", "0.2.0").returncode == 0
    text = (repo / "pyproject.toml").read_text()
    assert 'version = "0.2.0"' in text and 'version = "9.9.9"' in text


@pytest.mark.parametrize("answer", ["n\n", "\n", "", "ye\n", "no\n", "yep\n"])
def test_prepare_changes_nothing_unless_the_answer_is_y(repo: Path, answer: str) -> None:
    on_branch(repo)
    before = git(repo, "rev-parse", "HEAD")
    done = run(repo, "prepare", "0.2.0", answer=answer)
    assert done.returncode == 1 and "Nothing was changed" in done.stdout
    assert pyproject_version(repo) == "0.1.0" and git(repo, "rev-parse", "HEAD") == before
    assert git(repo, "status", "--porcelain") == ""
    assert "release" not in git(remote_of(repo), "branch", "--list")  # nothing was pushed


@pytest.mark.parametrize("bad", ["", "1.2", "abc", "1.2.3.4", "v1.2", "1.2.x", "-1.0.0"])
def test_prepare_rejects_a_version_that_is_not_x_y_z(repo: Path, bad: str) -> None:
    on_branch(repo)
    args = ["prepare", bad] if bad else ["prepare"]
    done = run(repo, *args)
    assert done.returncode == 2 and "Usage" in done.stderr
    assert git(repo, "status", "--porcelain") == ""


def test_prepare_refuses_the_current_version(repo: Path) -> None:
    on_branch(repo)
    done = run(repo, "prepare", "0.1.0")
    assert done.returncode == 1 and "already at 0.1.0" in done.stderr


def test_prepare_refuses_a_lower_version(repo: Path) -> None:
    on_branch(repo)
    done = run(repo, "prepare", "0.0.9")
    assert done.returncode == 1 and "not higher than the current version 0.1.0" in done.stderr


def test_prepare_compares_versions_by_number_not_by_text(repo: Path) -> None:
    (repo / "pyproject.toml").write_text('[project]\nversion = "0.9.0"\n', encoding="utf-8")
    git(repo, "commit", "-q", "-am", "bump")
    git(repo, "push", "-q", "origin", "main")
    on_branch(repo, "release/0.10.0")
    assert run(repo, "prepare", "0.10.0").returncode == 0  # "0.10.0" < "0.9.0" as text, but higher


def test_prepare_refuses_uncommitted_changes(repo: Path) -> None:
    on_branch(repo)
    (repo / "notes.txt").write_text("unrelated work\n", encoding="utf-8")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1 and "uncommitted changes" in done.stderr
    assert "notes.txt" in done.stderr and pyproject_version(repo) == "0.1.0"


def test_prepare_refuses_when_the_tag_already_exists_locally_or_remotely(repo: Path) -> None:
    on_branch(repo)
    git(repo, "tag", "v0.2.0")
    assert "already exists here" in run(repo, "prepare", "0.2.0").stderr
    git(repo, "tag", "-d", "v0.2.0")
    other = repo.parent / "other"
    git(repo.parent, "clone", "-q", str(remote_of(repo)), str(other))
    git(other, "tag", "v0.2.0")
    git(other, "push", "-q", "origin", "v0.2.0")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1 and "already exists" in done.stderr


def test_prepare_refuses_a_branch_that_misses_the_latest_main(repo: Path) -> None:
    on_branch(repo)
    other = repo.parent / "other"
    git(repo.parent, "clone", "-q", str(remote_of(repo)), str(other))
    (other / "x.txt").write_text("x\n", encoding="utf-8")
    git(other, "add", "x.txt")
    git(other, "commit", "-q", "-m", "someone else")
    git(other, "push", "-q", "origin", "main")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1 and "does not include the latest origin/main" in done.stderr
    assert pyproject_version(repo) == "0.1.0"


def test_prepare_with_a_failing_uv_lock_puts_the_files_back(repo: Path) -> None:
    on_branch(repo)
    before = git(repo, "rev-parse", "HEAD")
    done = run(repo, "prepare", "0.2.0", FAKE_UV_FAIL="1")
    assert done.returncode == 1 and "uv lock failed" in done.stderr
    assert pyproject_version(repo) == "0.1.0" and git(repo, "rev-parse", "HEAD") == before
    assert git(repo, "status", "--porcelain") == ""


def test_prepare_reports_a_failed_branch_push_and_undoes_nothing(repo: Path) -> None:
    on_branch(repo)
    block_pushes(repo, "refs/heads/release")
    done = run(repo, "prepare", "0.2.0")
    assert done.returncode == 1 and "push of release/0.2.0 failed" in done.stderr
    assert "git push -u origin release/0.2.0" in done.stderr
    assert "git reset --hard HEAD~1" in done.stderr
    assert git(repo, "log", "-1", "--format=%s") == "Release 0.2.0"  # the commit is still there


# === tag =======================================================================================


def test_tag_tags_the_commit_on_main_and_pushes_only_the_tag(repo: Path) -> None:
    git(repo, "tag", "-a", "v0.1.0", "-m", "first")
    git(repo, "push", "-q", "origin", "v0.1.0")
    release_merged(repo)
    branch_commit = git(repo, "rev-parse", "release/0.2.0")
    main_commit = git(repo, "rev-parse", "main")
    assert branch_commit != main_commit  # a squash merge makes a different commit

    done = run(repo, "tag")
    assert done.returncode == 0, done.stderr
    assert "Last release    : v0.1.0" in done.stdout
    assert "New release     : v0.2.0" in done.stdout and "from pyproject.toml" in done.stdout
    assert "Proceed? [y/N]" in done.stdout

    assert git(repo, "cat-file", "-t", "v0.2.0") == "tag"  # annotated
    assert git(repo, "rev-parse", "v0.2.0^{commit}") == main_commit  # on main, not the branch
    assert 'version = "0.2.0"' in git(repo, "show", "v0.2.0:pyproject.toml")
    remote = remote_of(repo)
    assert git(remote, "rev-parse", "v0.2.0^{commit}") == main_commit
    assert git(repo, "rev-parse", "HEAD") == main_commit  # no new commit was made
    assert ci_calls(repo) == [main_commit]  # CI was checked on exactly that commit


def test_tag_works_when_there_is_no_earlier_release(repo: Path) -> None:
    release_merged(repo)
    done = run(repo, "tag")
    assert done.returncode == 0 and "Last release    : none" in done.stdout


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_tag_changes_nothing_unless_the_answer_is_y(repo: Path, answer: str) -> None:
    release_merged(repo)
    done = run(repo, "tag", answer=answer)
    assert done.returncode == 1 and "Nothing was changed" in done.stdout
    assert git(repo, "tag") == "" and git(remote_of(repo), "tag") == ""


def test_tag_refuses_when_ci_has_not_passed_and_creates_nothing(repo: Path) -> None:
    release_merged(repo)
    done = run(repo, "tag", FAKE_CI_FAIL="1")
    assert done.returncode == 1
    assert "CI has not passed" in done.stderr and "--skip-ci-check" in done.stderr
    assert "Proceed?" not in done.stdout
    assert git(repo, "tag") == "" and git(remote_of(repo), "tag") == ""


def test_skip_ci_check_does_not_call_the_check(repo: Path) -> None:
    release_merged(repo)
    done = run(repo, "tag", "--skip-ci-check", FAKE_CI_FAIL="1")
    assert done.returncode == 0, done.stderr
    assert "Skipping the CI check" in done.stdout and ci_calls(repo) == []
    assert git(repo, "tag") == "v0.2.0"


def test_tag_refuses_to_run_anywhere_but_main(repo: Path) -> None:
    on_branch(repo)
    done = run(repo, "tag")
    assert done.returncode == 1 and "tag main after the pull request is merged" in done.stderr
    assert git(repo, "tag") == ""


def test_tag_refuses_when_the_release_was_not_merged_yet(repo: Path) -> None:
    git(repo, "tag", "-a", "v0.1.0", "-m", "first")
    git(repo, "push", "-q", "origin", "v0.1.0")
    done = run(repo, "tag")  # pyproject.toml on main still says 0.1.0
    assert done.returncode == 1
    assert "already exists" in done.stderr  # v0.1.0 is taken: nothing new to release
    assert git(repo, "tag") == "v0.1.0"


def test_tag_refuses_a_version_below_the_last_release(repo: Path) -> None:
    git(repo, "tag", "-a", "v0.5.0", "-m", "newer")
    git(repo, "push", "-q", "origin", "v0.5.0")
    done = run(repo, "tag")  # main says 0.1.0 but 0.5.0 was released
    assert done.returncode == 1 and "not higher than the last release v0.5.0" in done.stderr


def test_tag_refuses_uncommitted_changes(repo: Path) -> None:
    release_merged(repo)
    (repo / "notes.txt").write_text("x\n", encoding="utf-8")
    done = run(repo, "tag")
    assert done.returncode == 1 and "uncommitted changes" in done.stderr


def test_tag_refuses_when_main_is_behind_or_ahead_of_the_remote(repo: Path) -> None:
    release_merged(repo)
    (repo / "y.txt").write_text("y\n", encoding="utf-8")
    git(repo, "add", "y.txt")
    git(repo, "commit", "-q", "-m", "local only")  # ahead
    done = run(repo, "tag")
    assert done.returncode == 1 and "not in step with origin/main" in done.stderr
    git(repo, "reset", "-q", "--hard", "HEAD~2")  # behind
    done = run(repo, "tag")
    assert done.returncode == 1 and "not in step with origin/main" in done.stderr


def test_tag_refuses_when_the_tag_exists_on_the_remote_only(repo: Path) -> None:
    release_merged(repo)
    other = repo.parent / "other"
    git(repo.parent, "clone", "-q", str(remote_of(repo)), str(other))
    git(other, "tag", "v0.2.0")
    git(other, "push", "-q", "origin", "v0.2.0")
    done = run(repo, "tag")
    assert done.returncode == 1 and "already exists" in done.stderr


def test_tag_reports_a_failed_push_and_keeps_the_local_tag(repo: Path) -> None:
    release_merged(repo)
    block_pushes(repo, "refs/tags/")
    done = run(repo, "tag")
    assert done.returncode == 1
    assert "Pushing the tag v0.2.0 failed" in done.stderr
    assert "git push origin v0.2.0" in done.stderr and "git tag -d v0.2.0" in done.stderr
    assert git(repo, "tag") == "v0.2.0"  # nothing is deleted behind the user's back


# === usage =====================================================================================


@pytest.mark.parametrize(
    "args", [[], ["bump"], ["tag", "0.2.0"], ["tag", "--yes"], ["prepare", "1.0.0", "x"]]
)
def test_unknown_commands_and_arguments_print_usage(repo: Path, args: list[str]) -> None:
    done = run(repo, *args)
    assert done.returncode == 2 and "Usage" in done.stderr
    assert git(repo, "status", "--porcelain") == ""
