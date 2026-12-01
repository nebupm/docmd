from __future__ import annotations

import base64
import io
import json
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from docmd import api
from docmd.config import Settings
from docmd.engines.pandoc_engine import PandocEngine
from docmd.main import create_app
from docmd.runner import Runner

# Pandoc is optional. Tests that expect it to do the conversion skip when it is not installed
# (with it missing, asking for the pandoc engine correctly gives "engine_unavailable").
needs_pandoc = pytest.mark.skipif(not PandocEngine().is_available(), reason="pandoc not installed")


def make_client(**settings: object) -> TestClient:
    return TestClient(create_app(Settings(**settings)))


@pytest.fixture
def client() -> Iterator[TestClient]:
    with make_client() as c:
        yield c


def upload(fixtures: Path, name: str, *, as_name: str | None = None) -> tuple[str, bytes]:
    return (as_name or name, (fixtures / name).read_bytes())


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    return body["error"]


# --- basics -----------------------------------------------------------------------------------


def test_healthz(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_info(client: TestClient) -> None:
    body = client.get("/api/info").json()
    assert body["version"] == "0.1.0"
    assert body["variant"] == "lite"
    assert ".pdf" in body["engines"]["markitdown"]
    assert body["limits"] == {
        "max_upload_mb": 50,
        "max_batch_files": 20,
        "max_unzipped_mb": 500,
        "timeout_s": 120,
    }


def test_openapi_spec_is_served_and_interactive_docs_are_off(client: TestClient) -> None:
    for path in ("/docs", "/redoc"):  # these pages need a CDN, so they are disabled
        assert client.get(path).status_code == 404
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/api/convert", "/api/convert/batch", "/api/bundle", "/api/info", "/healthz"} <= set(
        paths
    )


# --- /api/convert -----------------------------------------------------------------------------


def test_convert_docx(client: TestClient, fixtures: Path) -> None:
    r = client.post("/api/convert", files={"file": upload(fixtures, "sample.docx")})
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
    assert "# Quarterly Report" in r.text
    assert r.headers["x-docmd-engine"] == "markitdown"
    assert int(r.headers["x-docmd-duration-ms"]) > 0
    assert r.headers["x-docmd-warnings"] == "0"
    assert r.headers["content-disposition"].startswith('attachment; filename="sample.md"')


def test_unicode_filename_header_round_trips(client: TestClient, fixtures: Path) -> None:
    r = client.post("/api/convert", files={"file": upload(fixtures, "文書-тест.txt")})
    assert r.status_code == 200
    header = r.headers["content-disposition"]
    assert 'filename="__-____.md"' in header  # ASCII fallback
    assert unquote(header.split("filename*=UTF-8''")[1]) == "文書-тест.md"
    assert "Zürich" in r.text


def test_windows_unsafe_name_is_sanitised(client: TestClient, fixtures: Path) -> None:
    r = client.post(
        "/api/convert", files={"file": upload(fixtures, "sample.txt", as_name="CON.txt")}
    )
    assert 'filename="CON_.md"' in r.headers["content-disposition"]


def test_empty_document_succeeds_with_warning_count(client: TestClient, fixtures: Path) -> None:
    r = client.post("/api/convert", files={"file": upload(fixtures, "empty.txt")})
    assert r.status_code == 200
    assert r.text == ""
    assert r.headers["x-docmd-warnings"] == "1"


@needs_pandoc
def test_pandoc_selected_explicitly(client: TestClient, fixtures: Path) -> None:
    r = client.post(
        "/api/convert", files={"file": upload(fixtures, "sample.odt")}, data={"engine": "auto"}
    )
    assert r.status_code == 200
    assert r.headers["x-docmd-engine"] == "pandoc"


def test_legacy_format_message(client: TestClient, fixtures: Path) -> None:
    err = assert_error(
        client.post("/api/convert", files={"file": upload(fixtures, "legacy.doc")}),
        415,
        "unsupported_type",
    )
    assert err["message"] == ".doc isn't supported. Save it as .docx in Word, then try again."


def test_renamed_file_message(client: TestClient, fixtures: Path) -> None:
    err = assert_error(
        client.post("/api/convert", files={"file": upload(fixtures, "renamed.pdf")}),
        415,
        "unsupported_type",
    )
    assert err["message"] == "This file doesn't look like a real PDF. It may be damaged or renamed."


@needs_pandoc
def test_explicit_engine_that_cannot_read_the_type(client: TestClient, fixtures: Path) -> None:
    assert_error(
        client.post(
            "/api/convert",
            files={"file": upload(fixtures, "sample.csv")},
            data={"engine": "pandoc"},
        ),
        415,
        "unsupported_for_engine",
    )


def test_engine_not_installed(client: TestClient, fixtures: Path) -> None:
    assert_error(
        client.post(
            "/api/convert",
            files={"file": upload(fixtures, "sample.pdf")},
            data={"engine": "docling"},
        ),
        400,
        "engine_unavailable",
    )


def test_missing_file_field(client: TestClient) -> None:
    assert_error(client.post("/api/convert", files={"other": ("a.txt", b"x")}), 400, "bad_request")


def test_not_multipart(client: TestClient) -> None:
    assert_error(client.post("/api/convert", json={"a": 1}), 400, "bad_request")


def test_oversized_upload_is_413() -> None:
    with make_client(max_upload_mb=1) as c:
        big = b"x" * (1024 * 1024 + 10)
        assert_error(c.post("/api/convert", files={"file": ("big.txt", big)}), 413, "too_large")


def test_second_file_to_single_endpoint_is_rejected(client: TestClient) -> None:
    r = client.post("/api/convert", files=[("file", ("a.txt", b"a")), ("file", ("b.txt", b"b"))])
    assert_error(r, 413, "too_many_files")


def test_timeout_is_504(fake_worker: Callable, fixtures: Path) -> None:
    settings = Settings(timeout_s=1)
    runner = Runner(settings, command=fake_worker("slow"))
    with TestClient(create_app(settings, runner=runner)) as c:
        err = assert_error(
            c.post("/api/convert", files={"file": upload(fixtures, "sample.txt")}),
            504,
            "timeout",
        )
    assert err["message"].startswith("Conversion stopped after 1 seconds.")


def test_busy_is_503_with_retry_after(fake_worker: Callable, fixtures: Path) -> None:
    settings = Settings(timeout_s=2, max_concurrent=1)
    runner = Runner(settings, command=fake_worker("slow"), acquire_timeout_s=0.3)
    with TestClient(create_app(settings, runner=runner)) as c:

        def post() -> object:
            return c.post("/api/convert", files={"file": upload(fixtures, "sample.txt")})

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(post)
            second = pool.submit(post)
            responses = [first.result(), second.result()]
    codes = sorted(r.json()["error"]["code"] for r in responses)
    assert codes == ["busy", "timeout"]
    busy = next(r for r in responses if r.status_code == 503)
    assert busy.headers["retry-after"]


# --- /api/convert/batch -----------------------------------------------------------------------


def read_zip(content: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(content))


def test_batch_with_one_corrupt_file_still_returns_200(client: TestClient, fixtures: Path) -> None:
    files = [
        ("files", upload(fixtures, "sample.csv")),
        ("files", upload(fixtures, "corrupt.docx")),
        ("files", upload(fixtures, "sample.html")),
    ]
    r = client.post("/api/convert/batch", files=files)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    zf = read_zip(r.content)
    assert sorted(zf.namelist()) == ["_report.json", "sample (2).md", "sample.md"]
    report = json.loads(zf.read("_report.json"))
    assert report["summary"] == {"total": 3, "succeeded": 2, "failed": 1}
    by_file = {f["file"]: f for f in report["files"]}
    assert by_file["sample.csv"]["status"] == "ok"
    assert by_file["sample.csv"]["engine"] == "markitdown"
    assert by_file["corrupt.docx"]["status"] == "error"
    assert by_file["corrupt.docx"]["error"]["code"] == "unsupported_type"
    assert "| Grace | 98 |" in zf.read("sample.md").decode()


def test_batch_duplicate_names_are_deduplicated_in_order(
    client: TestClient, fixtures: Path
) -> None:
    files = [("files", upload(fixtures, "sample.csv"))] * 3
    zf = read_zip(client.post("/api/convert/batch", files=files).content)
    assert sorted(zf.namelist()) == ["_report.json", "sample (2).md", "sample (3).md", "sample.md"]


def test_batch_oversized_file_is_reported_not_fatal(fixtures: Path) -> None:
    with make_client(max_upload_mb=1) as c:
        files = [
            ("files", ("big.txt", b"x" * (1024 * 1024 + 5))),
            ("files", upload(fixtures, "sample.csv")),
        ]
        r = c.post("/api/convert/batch", files=files)
    assert r.status_code == 200
    report = json.loads(read_zip(r.content).read("_report.json"))
    assert report["files"][0]["error"]["code"] == "too_large"
    assert report["files"][1]["status"] == "ok"


def test_batch_too_many_files() -> None:
    with make_client(max_batch_files=2) as c:
        files = [("files", (f"{i}.txt", b"x")) for i in range(3)]
        assert_error(c.post("/api/convert/batch", files=files), 413, "too_many_files")


def test_batch_without_files(client: TestClient) -> None:
    assert_error(client.post("/api/convert/batch", data={"engine": "auto"}), 400, "bad_request")


def test_batch_unicode_names_in_zip(client: TestClient, fixtures: Path) -> None:
    r = client.post("/api/convert/batch", files=[("files", upload(fixtures, "文書-тест.txt"))])
    zf = read_zip(r.content)
    assert "文書-тест.md" in zf.namelist()
    assert zf.getinfo("文書-тест.md").flag_bits & 0x800  # UTF-8 flag, honoured by Windows Explorer


# --- /api/bundle ------------------------------------------------------------------------------


def test_bundle_names_and_deduplication(client: TestClient) -> None:
    payload = {
        "files": [
            {"name": "report.md", "content": "one"},
            {"name": "report.md", "content": "two"},
            {"name": "CON.md", "content": "three"},
            {"name": "文書.md", "content": "four"},
        ]
    }
    r = client.post("/api/bundle", json=payload)
    assert r.status_code == 200
    zf = read_zip(r.content)
    assert zf.namelist() == ["report.md", "report (2).md", "CON_.md", "文書.md"]
    assert zf.read("report (2).md") == b"two"


@pytest.mark.parametrize(
    "body", [b"not json", b"{}", b'{"files": "x"}', b'{"files": [{"name": "a"}]}', b'{"files": []}']
)
def test_bundle_rejects_malformed_bodies(client: TestClient, body: bytes) -> None:
    r = client.post("/api/bundle", content=body, headers={"content-type": "application/json"})
    assert_error(r, 400, "bad_request")


def test_bundle_body_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "BUNDLE_MAX_BYTES", 1024)
    payload = {"files": [{"name": "a.md", "content": "x" * 2048}]}
    assert_error(client.post("/api/bundle", json=payload), 413, "too_large")


# --- auth -------------------------------------------------------------------------------------


def basic(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def secured() -> Iterator[TestClient]:
    with make_client(auth_user="alice", auth_password="s3cret:with:colons") as c:
        yield c


def test_auth_off_by_default(client: TestClient) -> None:
    assert client.get("/api/info").status_code == 200


def test_auth_required_on_api_routes(secured: TestClient) -> None:
    r = secured.get("/api/info")
    assert_error(r, 401, "unauthorized")
    assert r.headers["www-authenticate"].startswith("Basic")


def test_auth_required_on_spec_and_convert(secured: TestClient, fixtures: Path) -> None:
    assert_error(secured.get("/openapi.json"), 401, "unauthorized")
    r = secured.post("/api/convert", files={"file": upload(fixtures, "sample.csv")})
    assert_error(r, 401, "unauthorized")


def test_healthz_exempt_from_auth(secured: TestClient) -> None:
    assert secured.get("/healthz").status_code == 200


def test_correct_credentials_accepted(secured: TestClient, fixtures: Path) -> None:
    headers = basic("alice", "s3cret:with:colons")
    assert secured.get("/api/info", headers=headers).status_code == 200
    r = secured.post(
        "/api/convert", files={"file": upload(fixtures, "sample.csv")}, headers=headers
    )
    assert r.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        basic("alice", "wrong"),
        basic("mallory", "s3cret:with:colons"),
        basic("", ""),
        {"Authorization": "Basic !!!not-base64!!!"},
        {"Authorization": "Bearer abc"},
        {"Authorization": "Basic " + base64.b64encode(b"nocolon").decode()},
    ],
)
def test_wrong_credentials_rejected(secured: TestClient, headers: dict[str, str]) -> None:
    assert_error(secured.get("/api/info", headers=headers), 401, "unauthorized")


def test_auth_needs_both_variables() -> None:
    with make_client(auth_user="alice") as c:  # no password: auth stays off
        assert c.get("/api/info").status_code == 200


# --- temp files and logging -------------------------------------------------------------------


@pytest.fixture
def tracked_tempdirs(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    created: list[Path] = []
    real = tempfile.mkdtemp

    def tracking(*args: object, **kwargs: object) -> str:
        path = real(*args, **kwargs)
        created.append(Path(path))
        return path

    monkeypatch.setattr(api.tempfile, "mkdtemp", tracking)
    return created


def test_no_temp_dirs_survive_success_or_any_failure(
    tracked_tempdirs: list[Path], fake_worker: Callable, fixtures: Path
) -> None:
    with make_client(max_upload_mb=1) as c:
        c.post("/api/convert", files={"file": upload(fixtures, "sample.csv")})  # success
        c.post("/api/convert", files={"file": upload(fixtures, "renamed.pdf")})  # validation
        c.post("/api/convert", files={"file": upload(fixtures, "legacy.doc")})  # unsupported
        c.post("/api/convert", files={"file": ("big.txt", b"x" * (1024 * 1024 + 1))})  # too large
        c.post("/api/convert", files={"nope": ("a.txt", b"x")})  # bad request
        c.post(  # batch with a failure
            "/api/convert/batch",
            files=[
                ("files", upload(fixtures, "sample.csv")),
                ("files", upload(fixtures, "corrupt.docx")),
            ],
        )
    settings = Settings(timeout_s=1)
    runner = Runner(settings, command=fake_worker("slow"))
    with TestClient(create_app(settings, runner=runner)) as c:  # killed worker
        c.post("/api/convert", files={"file": upload(fixtures, "sample.txt")})
    assert len(tracked_tempdirs) >= 7
    assert [p for p in tracked_tempdirs if p.exists()] == []


def log_lines(out: str) -> list[dict]:
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


def test_logs_have_metadata_but_no_content_or_filenames(
    capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    with make_client() as c:
        c.post(
            "/api/convert",
            files={"file": upload(fixtures, "sample.docx", as_name="secret-plan.docx")},
        )
    out = capsys.readouterr().out
    (record,) = log_lines(out)
    assert record["event"] == "convert"
    assert record["ext"] == ".docx" and record["engine"] == "markitdown"
    assert record["outcome"] == "ok" and record["size"] > 0 and record["duration_ms"] >= 0
    assert record["request_id"]
    assert "secret-plan" not in out
    assert "Quarterly" not in out and "Revenue" not in out


def test_filenames_logged_only_when_enabled(
    capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    with make_client(log_filenames=True) as c:
        c.post(
            "/api/convert", files={"file": upload(fixtures, "sample.csv", as_name="visible.csv")}
        )
    (record,) = log_lines(capsys.readouterr().out)
    assert record["filename"] == "visible.csv"


def test_failed_conversions_are_logged_with_the_error_code(
    capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    with make_client() as c:
        c.post("/api/convert", files={"file": upload(fixtures, "renamed.pdf")})
    records = {r["event"]: r for r in log_lines(capsys.readouterr().out)}
    assert records["convert"]["outcome"] == "unsupported_type"  # the per-file record
    assert records["request_failed"]["code"] == "unsupported_type"  # the request-level record
    assert records["convert"]["request_id"] == records["request_failed"]["request_id"]


# --- timeout hint wiring and disabled docs pages -------------------------------------------------


def test_runner_suggests_docling_only_when_the_registry_has_it() -> None:
    from docmd.engines.registry import Registry

    class WithDocling(Registry):
        @property
        def available(self) -> list[str]:
            return [*super().available, "docling"]

    lite = create_app(Settings())
    full = create_app(Settings(), registry=WithDocling())
    assert lite.state.docmd.runner._suggest_docling is False
    assert full.state.docmd.runner._suggest_docling is True
