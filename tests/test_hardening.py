"""Phase 7: request ids, behaviour under load, and the shipped settings file."""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from docmd import api
from docmd.config import Settings
from docmd.main import create_app
from docmd.runner import Runner

ROOT = Path(__file__).resolve().parent.parent


def make_client(**settings: object) -> TestClient:
    return TestClient(create_app(Settings(**settings)))


def upload(fixtures: Path, name: str) -> tuple[str, bytes]:
    return name, (fixtures / name).read_bytes()


# --- request ids -------------------------------------------------------------------------


def test_every_kind_of_response_carries_a_request_id(fixtures: Path) -> None:
    with make_client() as c:
        responses = [
            c.get("/healthz"),
            c.get("/"),
            c.get("/api/info"),
            c.get("/no-such-page"),  # 404
            c.post("/api/convert", files={"file": upload(fixtures, "sample.csv")}),  # 200
            c.post("/api/convert", files={"file": upload(fixtures, "legacy.doc")}),  # 415
            c.post("/api/convert", json={"a": 1}),  # 400
        ]
    ids = [r.headers.get("x-request-id") for r in responses]
    assert all(ids), ids
    assert all(re.fullmatch(r"[0-9a-f]{12}", i) for i in ids)
    assert len(set(ids)) == len(ids)  # a fresh id for every request


def test_unauthorised_responses_also_carry_a_request_id() -> None:
    with make_client(auth_user="a", auth_password="b") as c:
        r = c.get("/api/info")
    assert r.status_code == 401 and r.headers["x-request-id"]


def test_a_sensible_incoming_id_is_kept_and_a_strange_one_is_replaced() -> None:
    with make_client() as c:
        kept = c.get("/healthz", headers={"X-Request-Id": "trace-1234.abcd_EF"})
        replaced = [
            c.get("/healthz", headers={"X-Request-Id": bad})
            for bad in ("short", "has spaces in it!", "x" * 65, "semi;colon-injection")
        ]
    assert kept.headers["x-request-id"] == "trace-1234.abcd_EF"
    for r in replaced:
        assert re.fullmatch(r"[0-9a-f]{12}", r.headers["x-request-id"])


def log_lines(out: str) -> list[dict]:
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


def test_the_id_in_the_header_is_the_id_in_the_logs(
    capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    with make_client() as c:
        ok = c.post("/api/convert", files={"file": upload(fixtures, "sample.csv")})
        bad = c.post("/api/convert", files={"file": upload(fixtures, "legacy.doc")})
        rejected = c.post("/api/convert", json={"a": 1})
    records = log_lines(capsys.readouterr().out)
    by_id: dict[str, list[dict]] = {}
    for record in records:
        by_id.setdefault(record["request_id"], []).append(record)

    assert [r["outcome"] for r in by_id[ok.headers["x-request-id"]]] == ["ok"]
    legacy = {r["event"]: r for r in by_id[bad.headers["x-request-id"]]}
    assert legacy["convert"]["outcome"] == "unsupported_type"
    assert legacy["request_failed"]["code"] == "unsupported_type"
    # A request that failed before any file was read is logged too, so its id is traceable.
    (early,) = by_id[rejected.headers["x-request-id"]]
    assert early["event"] == "request_failed" and early["code"] == "bad_request"
    assert early["status"] == 400 and early["path"] == "/api/convert"


def test_failure_logs_hold_no_message_text_filenames_or_content(
    capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    with make_client() as c:
        c.post("/api/convert", files={"file": ("secret-plan.doc", b"\xd0\xcf\x11\xe0 secret body")})
    out = capsys.readouterr().out
    assert "secret-plan" not in out and "secret body" not in out
    assert "isn't supported" not in out  # the user-facing message is not logged


def test_the_batch_report_names_the_request(fixtures: Path) -> None:
    with make_client() as c:
        r = c.post("/api/convert/batch", files=[("files", upload(fixtures, "sample.csv"))])
    report = json.loads(zipfile.ZipFile(BytesIO(r.content)).read("_report.json"))
    assert report["request_id"] == r.headers["x-request-id"]


# --- behaviour under load ------------------------------------------------------------------


def test_three_simultaneous_batches_with_contention_do_not_crash_or_leak(
    fake_worker: Callable, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def tracking(*args: object, **kwargs: object) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(api.tempfile, "mkdtemp", tracking)

    # One slot, workers that never finish before the 1 s timeout, and a short wait for a
    # slot: with three requests of three files each, every file either holds the slot until
    # it times out, or waits and is told the server is busy.
    settings = Settings(timeout_s=1, max_concurrent=1)
    runner = Runner(settings, command=fake_worker("slow"), acquire_timeout_s=0.3)
    with TestClient(create_app(settings, runner=runner)) as c:

        def one_batch(_: int):
            files = [("files", (f"doc-{i}.txt", b"hello")) for i in range(3)]
            return c.post("/api/convert/batch", files=files)

        with ThreadPoolExecutor(3) as pool:
            responses = list(pool.map(one_batch, range(3)))

        assert [r.status_code for r in responses] == [200, 200, 200]  # failures don't fail a batch
        reports = [
            json.loads(zipfile.ZipFile(BytesIO(r.content)).read("_report.json")) for r in responses
        ]
        codes = [f["error"]["code"] for rep in reports for f in rep["files"]]
        assert len(codes) == 9 and set(codes) <= {"timeout", "busy"}
        assert "busy" in codes and "timeout" in codes
        assert len({r.headers["x-request-id"] for r in responses}) == 3
        assert c.get("/healthz").json() == {"status": "ok"}  # still serving afterwards

    assert len(created) == 3
    assert [p for p in created if p.exists()] == []  # nothing left in the temp area


def test_a_flood_of_single_requests_is_answered_with_success_or_a_clean_503(
    fake_worker: Callable, fixtures: Path
) -> None:
    settings = Settings(max_concurrent=2)
    runner = Runner(settings, command=fake_worker("tracked"), acquire_timeout_s=0.2)
    import os

    os.environ["DOCMD_TEST_LOG"] = str(fixtures.parent / "_flood.log")  # read by the fake worker
    try:
        with TestClient(create_app(settings, runner=runner)) as c:

            def one(i: int):
                return c.post("/api/convert", files={"file": (f"f{i}.txt", b"x")})

            with ThreadPoolExecutor(12) as pool:
                responses = list(pool.map(one, range(12)))
            statuses = [r.status_code for r in responses]
            assert set(statuses) <= {200, 503}
            assert 200 in statuses and 503 in statuses
            for r in responses:
                if r.status_code == 503:
                    assert r.json()["error"]["code"] == "busy" and r.headers["retry-after"]
            assert c.get("/healthz").status_code == 200
    finally:
        os.environ.pop("DOCMD_TEST_LOG", None)
        (fixtures.parent / "_flood.log").unlink(missing_ok=True)


# --- the shipped settings file ------------------------------------------------------------


ENV_EXAMPLE = ROOT / ".env.example"
COMPOSE_ONLY = {"DOCMD_VARIANT", "DOCMD_BIND_HOST", "DOCMD_MEM_LIMIT"}
# Advanced compose settings for running a published image. They are deliberately kept out
# of the settings file that non-technical users copy, and documented in the README instead.
COMPOSE_ADVANCED = {"DOCMD_IMAGE_REPO", "DOCMD_IMAGE_TAG"}


def env_example_lines() -> tuple[dict[str, str], set[str]]:
    """Return (active settings, every name mentioned, active or commented out)."""
    active: dict[str, str] = {}
    mentioned: set[str] = set()
    for raw in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(#\s*)?(DOCMD_[A-Z_]+)=(.*)$", raw.strip())
        if not match:
            continue
        comment, name, value = match.groups()
        mentioned.add(name)
        if not comment:
            active[name] = value
    return active, mentioned


def test_env_example_ships_no_active_worker_memory_cap() -> None:
    # An active cap of 2048 MB made every Docling conversion fail. The cap is opt-in.
    active, mentioned = env_example_lines()
    assert "DOCMD_WORKER_MEM_MB" not in active
    assert "DOCMD_WORKER_MEM_MB" in mentioned  # but it is documented


def test_env_example_documents_every_setting_the_app_and_compose_read() -> None:
    _, mentioned = env_example_lines()
    in_code = set(re.findall(r'"(DOCMD_[A-Z_]+)"', (ROOT / "src/docmd/config.py").read_text()))
    assert in_code, "no settings found in config.py"
    assert in_code <= mentioned, f"undocumented settings: {sorted(in_code - mentioned)}"
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    in_compose = set(re.findall(r"\$\{(DOCMD_[A-Z_]+)", compose)) - COMPOSE_ADVANCED
    assert in_compose <= mentioned, (
        f"undocumented compose settings: {sorted(in_compose - mentioned)}"
    )
    assert mentioned >= COMPOSE_ONLY


def test_advanced_image_settings_are_in_compose_and_documented_in_the_readme() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in COMPOSE_ADVANCED:
        assert f"${{{name}" in compose, f"{name} is not used by compose.yaml"
        assert name in readme, f"{name} is not documented in README.md"


def test_env_example_values_are_valid_and_match_the_defaults() -> None:
    active, _ = env_example_lines()
    app_settings = {k: v for k, v in active.items() if k not in COMPOSE_ONLY}
    assert Settings.from_env(app_settings) == Settings()  # copying the file changes nothing
    assert active["DOCMD_VARIANT"] in {"lite", "full"}
    assert re.fullmatch(r"\d+[gGmM]", active["DOCMD_MEM_LIMIT"])
    assert active["DOCMD_BIND_HOST"] == "127.0.0.1"  # localhost-only unless deliberately changed


def test_env_example_never_enables_auth_or_filename_logging_by_default() -> None:
    active, _ = env_example_lines()
    assert "DOCMD_AUTH_USER" not in active and "DOCMD_AUTH_PASSWORD" not in active
    assert active.get("DOCMD_LOG_FILENAMES", "false").lower() == "false"
