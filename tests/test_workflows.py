"""Static checks for the CI/CD workflows.

The workflows themselves can only really run on GitHub, so these tests guard the properties
that matter and are easy to break by accident: that images are tested before they are
pushed, that tags move only after every build passed, that credentials never appear in the
repository, and that nothing is pinned to a moving target. CI also runs actionlint over the
files; that and these tests are a safety net, not a substitute for a first real run.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
NAMES = ["ci.yml", "cd.yml"]


def load(name: str) -> dict[str, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    # YAML 1.1 reads the key `on` as the boolean True.
    data["on"] = data.pop(True, data.get("on"))
    return data


def text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job["steps"]


def step_index(job: dict[str, Any], needle: str) -> int:
    for i, step in enumerate(steps(job)):
        if needle in step.get("name", ""):
            return i
    raise AssertionError(f"no step named like {needle!r}")


# --- both workflows ---------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_workflow_parses_and_has_least_privilege_permissions(name: str) -> None:
    wf = load(name)
    assert wf["permissions"] == {"contents": "read"}
    assert "write-all" not in text(name)


@pytest.mark.parametrize("name", NAMES)
def test_every_action_is_pinned_to_a_version(name: str) -> None:
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text(name), re.MULTILINE)
    assert uses, "no actions used?"
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@(v\d+(\.\d+){0,2}|[0-9a-f]{40})", ref), ref


@pytest.mark.parametrize("name", NAMES)
def test_tool_images_run_by_docker_are_pinned(name: str) -> None:
    for image in re.findall(
        r"docker run[^\n]*?\b((?:hadolint|koalaman|rhysd)/[\w.-]+:[\w.-]+)", text(name)
    ):
        assert not image.endswith((":latest", ":stable")), image


@pytest.mark.parametrize("name", NAMES)
def test_secrets_are_never_interpolated_into_shell_commands(name: str) -> None:
    for job in load(name)["jobs"].values():
        for step in steps(job):
            assert "secrets." not in step.get("run", ""), step.get("name")


@pytest.mark.parametrize("name", NAMES)
def test_no_credentials_are_written_into_the_workflow(name: str) -> None:
    for match in re.finditer(r"^\s*(username|password|token):\s*(.+)$", text(name), re.MULTILINE):
        value = match.group(2).strip()
        assert value.startswith("${{"), f"literal {match.group(1)} in {name}: {value}"


@pytest.mark.parametrize("name", NAMES)
def test_dangerous_triggers_are_not_used(name: str) -> None:
    assert "pull_request_target" not in load(name)["on"]


def test_dependabot_keeps_the_actions_current() -> None:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert [u["package-ecosystem"] for u in config["updates"]] == ["github-actions"]


# --- CI --------------------------------------------------------------------------------------


def test_ci_runs_on_pull_requests_and_main() -> None:
    on = load("ci.yml")["on"]
    assert "pull_request" in on
    assert on["push"]["branches"] == ["main"]


def test_ci_lint_runs_the_pre_commit_hooks_for_both_stages_with_a_pinned_tool() -> None:
    lint = load("ci.yml")["jobs"]["lint"]
    commands = [s.get("run", "") for s in steps(lint)]
    commit = next(c for c in commands if "pre-commit" in c and "--hook-stage" not in c)
    push = next(c for c in commands if "--hook-stage pre-push" in c)
    for command in (commit, push):
        assert command.startswith('uvx "pre-commit@$PRE_COMMIT_VERSION" run')
        assert "--all-files" in command  # CI checks the whole tree, not just what changed
    assert re.fullmatch(r"\d+\.\d+\.\d+", str(load("ci.yml")["env"]["PRE_COMMIT_VERSION"]))
    # The secret scan reads every commit, so it needs them all and its own stage.
    secrets = next(c for c in commands if "--hook-stage manual" in c)
    assert (
        secrets.startswith('uvx "pre-commit@$PRE_COMMIT_VERSION" run') and "--all-files" in secrets
    )
    checkout = next(s for s in steps(lint) if str(s.get("uses", "")).startswith("actions/checkout"))
    assert checkout["with"]["fetch-depth"] == 0  # a shallow clone would scan only the last commit
    # The rules live in .pre-commit-config.yaml, not repeated here (see test_pre_commit_config.py).
    for repeated in ("ruff check", "ruff format", "hadolint", "actionlint", "shellcheck"):
        assert repeated not in " ".join(commands), f"{repeated} is defined twice"


def test_ci_uses_no_secrets() -> None:
    assert "secrets." not in text("ci.yml")  # safe to run for pull requests from forks


def test_ci_runs_lint_first_then_everything_else_in_parallel() -> None:
    jobs = load("ci.yml")["jobs"]
    assert set(jobs) == {"lint", "test-linux", "test-windows", "image-smoke"}
    assert "needs" not in jobs["lint"]  # stage 1: nothing before it
    # Stage 2: all three wait for lint only, so none waits for another and they run in parallel.
    for name in ("test-linux", "test-windows", "image-smoke"):
        assert jobs[name]["needs"] == "lint", name
        # A lint failure must skip them: no job may override the default 'if success()'.
        assert jobs[name].get("if") is None, f"{name} must not override the default 'if success()'"


def test_ci_keeps_the_documented_job_names_used_by_branch_protection() -> None:
    names = {key: job["name"] for key, job in load("ci.yml")["jobs"].items()}
    assert names == {
        "lint": "Lint and format",
        "test-linux": "Tests (ubuntu-latest)",
        "test-windows": "Tests (windows-latest)",
        "image-smoke": "Image smoke test (lite)",
    }


def test_ci_tests_linux_as_required_and_windows_as_informational() -> None:
    jobs = load("ci.yml")["jobs"]
    assert jobs["test-linux"]["runs-on"] == "ubuntu-latest"
    assert "continue-on-error" not in jobs["test-linux"]  # required
    assert jobs["test-windows"]["runs-on"] == "windows-latest"
    assert (
        jobs["test-windows"]["continue-on-error"] is True
    )  # informational: reported, not blocking


def test_ci_smoke_tests_the_built_image() -> None:
    job = load("ci.yml")["jobs"]["image-smoke"]
    commands = " ".join(s.get("run", "") for s in steps(job))
    assert "scripts/ci-image-test.sh lite" in commands
    build = next(s for s in steps(job) if s.get("uses", "").startswith("docker/build-push-action"))
    assert build["with"]["load"] is True and build["with"]["target"] == "lite"


def test_the_uv_version_matches_the_dockerfile() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    in_docker = re.search(r"ghcr\.io/astral-sh/uv:([\d.]+)", dockerfile).group(1)
    in_ci = load("ci.yml")["env"]["UV_VERSION"]
    assert in_ci == in_docker


# --- CD ----------------------------------------------------------------------------------------


def test_cd_publishes_on_version_tags_and_can_be_run_by_hand_as_a_dry_run() -> None:
    on = load("cd.yml")["on"]
    assert on["push"]["tags"] == ["v*.*.*"]
    push_input = on["workflow_dispatch"]["inputs"]["push"]
    assert push_input["type"] == "boolean" and push_input["default"] is False


def test_cd_guards_the_tag_against_the_package_version_and_the_branch() -> None:
    script = "\n".join(s.get("run", "") for s in steps(load("cd.yml")["jobs"]["prepare"]))
    assert "does not match the version" in script
    assert "refs/heads/main | refs/tags/v*" in script
    assert "IMAGE_NAME must be lower case" in script


def test_cd_builds_both_variants_for_both_architectures_on_native_runners() -> None:
    build = load("cd.yml")["jobs"]["build"]
    combos = {
        (m["variant"], m["arch"], m["platform"]) for m in build["strategy"]["matrix"]["include"]
    }
    assert combos == {
        ("lite", "amd64", "linux/amd64"),
        ("lite", "arm64", "linux/arm64"),
        ("full", "amd64", "linux/amd64"),
        ("full", "arm64", "linux/arm64"),
    }
    runners = {m["arch"]: m["runner"] for m in build["strategy"]["matrix"]["include"]}
    assert runners["amd64"] == "ubuntu-latest"
    assert "vars.ARM64_RUNNER" in runners["arm64"]  # configurable, with a native default


def test_cd_tests_each_image_before_it_is_pushed() -> None:
    build = load("cd.yml")["jobs"]["build"]
    test = step_index(build, "Test the image")
    push = step_index(build, "Push by digest")
    assert test < push, "the image must be tested before it is pushed"
    assert steps(build)[push]["if"] == "needs.prepare.outputs.push == 'true'"
    pushed = steps(build)[push]["with"]
    assert "push-by-digest=true" in pushed["outputs"]  # untagged: nothing can pull it yet
    assert "tags" not in pushed


def test_cd_creates_tags_only_after_every_build_passed() -> None:
    wf = load("cd.yml")
    merge = wf["jobs"]["merge"]
    assert set(merge["needs"]) == {"prepare", "build"}  # `build` means every matrix leg
    assert merge["if"] == "needs.prepare.outputs.push == 'true'"
    for step in steps(wf["jobs"]["build"]):
        args = step.get("with", {})
        if "push=true" in args.get("outputs", ""):
            assert "tags" not in args  # pushed untagged
        elif "tags" in args:
            assert args["load"] is True  # a tag in the build job is only a local test name
            assert args["tags"].startswith("docmd:")
    assert "imagetools create" in text("cd.yml")


def test_cd_publishes_the_documented_tags() -> None:
    cd = text("cd.yml")
    assert "type=raw,value=${{ matrix.variant }}" in cd
    assert "type=raw,value=${{ needs.prepare.outputs.version }}-${{ matrix.variant }}" in cd
    assert "type=raw,value=latest,enable=${{ matrix.variant == 'lite' }}" in cd


def test_cd_verifies_that_each_tag_holds_both_architectures() -> None:
    cd = text("cd.yml")
    assert "linux/amd64,linux/arm64" in cd and "imagetools inspect" in cd


def test_cd_reads_registry_details_from_variables_and_secrets_only() -> None:
    cd = text("cd.yml")
    assert "vars.REGISTRY" in cd and "vars.IMAGE_NAME" in cd
    assert "secrets.REGISTRY_USERNAME" in cd and "secrets.REGISTRY_PASSWORD" in cd
    for job in ("build", "merge"):
        assert load("cd.yml")["jobs"][job]["environment"] == "release"


def test_cd_does_not_publish_provenance_attestations_that_would_confuse_the_merge() -> None:
    cd = text("cd.yml")
    assert cd.count("provenance: false") >= 2 and "sbom: false" in cd


def test_ci_installs_pandoc_on_both_operating_systems_so_its_tests_run() -> None:
    jobs = load("ci.yml")["jobs"]
    linux = {s["name"]: s for s in steps(jobs["test-linux"]) if "name" in s}
    windows = {s["name"]: s for s in steps(jobs["test-windows"]) if "name" in s}
    assert "apt-get install" in linux["Install Pandoc"]["run"]
    assert "choco install pandoc" in windows["Install Pandoc"]["run"]
    # A Chocolatey install does not reach later steps' PATH by itself.
    assert "GITHUB_PATH" in windows["Install Pandoc"]["run"]
    # The installed version is shown, and the install step fails if Pandoc cannot be found.
    names = [s.get("name") for s in steps(jobs["test-windows"])]
    assert names.index("Show the Pandoc version") > names.index("Install Pandoc")
    assert "pandoc --version" in windows["Show the Pandoc version"]["run"]


# --- CD requires a green CI run before it publishes ------------------------------------------


def test_cd_requires_a_passing_ci_run_on_the_commit_before_publishing() -> None:
    prepare = load("cd.yml")["jobs"]["prepare"]
    gate = next(s for s in steps(prepare) if "CI run" in s.get("name", ""))
    assert gate["if"] == "steps.meta.outputs.push == 'true'"  # a dry run publishes nothing
    assert gate["run"].startswith("./scripts/require-ci-green.sh")
    assert gate["env"]["SHA"] == "${{ github.sha }}"  # exactly the commit that was tagged
    order = [s.get("name") for s in steps(prepare)]
    assert order.index(gate["name"]) > order.index("Decide the version and whether to push")


def test_only_the_prepare_job_can_read_actions_results() -> None:
    wf = load("cd.yml")
    assert wf["permissions"] == {"contents": "read"}  # the workflow default stays minimal
    assert wf["jobs"]["prepare"]["permissions"] == {"contents": "read", "actions": "read"}
    for name in ("build", "merge"):  # the jobs that handle registry credentials
        assert "actions" not in wf["jobs"][name]["permissions"], name
    assert "actions: read" not in text("ci.yml")  # CI itself never reads run results


def test_cd_publishing_jobs_still_depend_on_prepare_and_so_on_the_gate() -> None:
    jobs = load("cd.yml")["jobs"]
    assert jobs["build"]["needs"] == "prepare"
    assert "prepare" in jobs["merge"]["needs"] and "build" in jobs["merge"]["needs"]


def test_cd_release_job_is_the_only_one_that_can_write_and_only_for_version_tags() -> None:
    wf = load("cd.yml")
    release = wf["jobs"]["release"]
    assert release["permissions"] == {"contents": "write"}
    assert set(release["needs"]) == {"prepare", "merge"}  # after every tag was verified
    assert "needs.prepare.outputs.push == 'true'" in release["if"]
    assert "startsWith(github.ref, 'refs/tags/v')" in release["if"]  # never a manual dry run
    assert "environment" not in release  # it handles no registry credentials
    for name, job in wf["jobs"].items():
        if name != "release":
            assert "write" not in str(job["permissions"].get("contents")), name


def test_cd_release_attaches_the_starter_zip_and_checksum() -> None:
    release = load("cd.yml")["jobs"]["release"]
    code = "\n".join(s.get("run", "") for s in steps(release))
    assert "scripts/make-starter.sh" in code and "$REGISTRY/$IMAGE_NAME" in code
    assert "sha256sum" in code and "SHA256SUMS" in code
    # Both variants are offered: lite is the default download, full adds OCR for scans.
    assert re.search(r'make-starter\.sh "\$REGISTRY/\$IMAGE_NAME" "\$VERSION" lite', code)
    assert re.search(r'make-starter\.sh "\$REGISTRY/\$IMAGE_NAME" "\$VERSION" full', code)
    assert "docmd-${VERSION}-starter.zip" in code and "docmd-${VERSION}-starter-full.zip" in code
    assert "gh release create" in code and "--verify-tag" in code
    assert "--clobber" in code  # a re-run replaces the files instead of failing
    assert "secrets." not in str(release)  # the built-in token is enough
