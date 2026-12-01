"""Static UI: serving, headers, and source-level guarantees from DESIGN §10 and CLAUDE.md."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import docmd
from docmd.config import Settings
from docmd.errors import ErrorCode
from docmd.main import create_app

STATIC = Path(docmd.__file__).parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
SOURCES = {"index.html": HTML, "app.js": JS, "app.css": CSS}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(Settings())) as c:
        yield c


# --- serving ------------------------------------------------------------------------------


def test_index_is_served_at_root(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert "<title>docmd" in r.text
    assert r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    ("path", "content_type"),
    [("/static/app.js", "text/javascript"), ("/static/app.css", "text/css")],
)
def test_assets_have_correct_content_types(
    client: TestClient, path: str, content_type: str
) -> None:
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(content_type)
    assert len(r.content) > 500


@pytest.mark.parametrize(
    "path",
    [
        "/static/nope.js",
        "/static/%2e%2e/%2e%2e/pyproject.toml",
        "/static/..%2f..%2fpyproject.toml",
        "/static/fonts/%2e%2e/app.js",
        "/static/fonts/.gitkeep",
        "/static/",
        "/static/fonts",
    ],
)
def test_only_allowlisted_files_are_served(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


def test_python_modules_are_not_served(client: TestClient) -> None:
    assert client.get("/static/../main.py").status_code == 404
    assert client.get("/static/main.py").status_code == 404


# --- security headers ---------------------------------------------------------------------


def test_csp_and_hardening_headers_on_ui(client: TestClient) -> None:
    for path in ("/", "/static/app.js", "/api/info", "/healthz"):
        h = client.get(path).headers
        assert "default-src 'self'" in h["content-security-policy"], path
        assert "frame-ancestors 'none'" in h["content-security-policy"], path
        assert h["x-content-type-options"] == "nosniff", path
        assert h["referrer-policy"] == "no-referrer", path


def test_csp_forbids_inline_and_remote_sources(client: TestClient) -> None:
    csp = client.get("/").headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert not re.search(r"https?:|\*", csp)


def test_no_route_is_exempt_from_the_csp(client: TestClient) -> None:
    for path in ("/", "/openapi.json", "/api/info", "/healthz", "/docs", "/redoc", "/nope"):
        r = client.get(path)
        assert "default-src 'self'" in r.headers["content-security-policy"], path
        assert r.headers["x-content-type-options"] == "nosniff", path


def test_security_headers_also_on_401_and_auth_covers_the_ui() -> None:
    with TestClient(create_app(Settings(auth_user="a", auth_password="b"))) as c:
        for path in ("/", "/static/app.js", "/static/app.css"):
            r = c.get(path)
            assert r.status_code == 401, path
            assert "default-src 'self'" in r.headers["content-security-policy"]
        assert c.get("/healthz").status_code == 200


# --- source-level guarantees ----------------------------------------------------------------


def test_no_external_urls_in_any_static_file() -> None:
    for name, text in SOURCES.items():
        assert not re.search(r"https?://", text), name
        assert not re.search(r"(?<![:\w])//[A-Za-z0-9-]+\.[A-Za-z]{2,}", text), name
        for url in re.findall(r"url\(\s*[\"']?([^)\"']+)", text):
            assert url.startswith("/static/"), f"{name}: {url}"


def test_no_unsafe_dom_apis() -> None:
    for banned in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert banned not in JS, banned


def test_no_inline_handlers_scripts_or_styles() -> None:
    assert not re.search(r"\son[a-z]+\s*=", HTML, re.IGNORECASE)
    assert not re.search(r"\sstyle\s*=", HTML, re.IGNORECASE)
    assert not re.search(r"<style\b", HTML, re.IGNORECASE)
    # every <script> must load a file
    for tag in re.findall(r"<script\b[^>]*>", HTML):
        assert "src=" in tag


def test_html_only_references_files_that_exist() -> None:
    refs = re.findall(r"""(?:href|src)="(/static/[^"]+)\"""", HTML)
    assert "/static/app.css" in refs and "/static/app.js" in refs
    for ref in refs:
        assert (STATIC / ref.removeprefix("/static/")).is_file(), ref


def test_every_element_id_used_by_the_script_exists_in_the_page() -> None:
    used = set(re.findall(r'\$\("([\w-]+)"\)', JS))
    assert len(used) >= 10
    declared = set(re.findall(r'\bid="([\w-]+)"', HTML))
    assert used <= declared, used - declared


@pytest.mark.parametrize("code", [c.value for c in ErrorCode])
def test_every_api_error_code_has_a_plain_language_message(code: str) -> None:
    match = re.search(rf"^\s*{code}:\s*\n?\s*\"([^\"]{{15,}})\"", JS, re.MULTILINE)
    assert match, f"no message for {code} in ERROR_MESSAGES"
    assert match.group(1)[0].isupper()  # sentence case


def test_client_side_failures_have_messages() -> None:
    for key in ("network", "server"):
        assert re.search(rf"^\s*{key}:\s*\n?\s*\"", JS, re.MULTILINE), key


def test_accessibility_basics_present() -> None:
    assert 'aria-live="polite"' in HTML
    assert 'lang="en"' in HTML
    assert 'name="viewport"' in HTML
    assert 'role="button"' in HTML and 'tabindex="0"' in HTML
    assert 'type="file" multiple' in HTML
    assert "prefers-reduced-motion" in CSS
    assert ":focus-visible" in CSS and "var(--blueprint)" in CSS
    assert "prefers-color-scheme: dark" in CSS and "color-scheme: light dark" in CSS


@pytest.mark.parametrize(
    ("token", "light", "dark"),
    [
        ("paper", "#f5f7fa", "#121a23"),
        ("ink", "#1b2b3a", "#e6edf5"),
        ("graphite", "#5a6b7b", "#9aa9b8"),
        ("rule", "#d3dce6", "#2a3845"),
        ("blueprint", "#2457c5", "#7aa2ff"),
        ("ok", "#1f7a4d", "#4cc38a"),
        ("error", "#b42318", "#f97066"),
    ],
)
def test_visual_tokens_match_design(token: str, light: str, dark: str) -> None:
    light_block, dark_block = CSS.split("@media (prefers-color-scheme: dark)", 1)
    assert re.search(rf"--{token}:\s*{light}\b", light_block, re.IGNORECASE)
    assert re.search(rf"--{token}:\s*{dark}\b", dark_block, re.IGNORECASE)


# --- fonts (self-hosted, SIL OFL) -------------------------------------------------------------


def test_font_files_are_self_hosted_and_licensed() -> None:
    faces = re.findall(r'url\("/static/fonts/([^"]+\.woff2)"\)', CSS)
    assert len(faces) >= 3
    for name in faces:
        path = STATIC / "fonts" / name
        assert path.is_file(), f"missing font file {name}"
        assert path.read_bytes()[:4] == b"wOF2", f"{name} is not a woff2 file"
    licences = list((STATIC / "fonts").glob("OFL*.txt"))
    assert licences, "the SIL OFL licence text must ship with the fonts"
    assert all("SIL OPEN FONT LICENSE" in p.read_text(encoding="utf-8").upper() for p in licences)


def test_fonts_are_served(client: TestClient) -> None:
    for font in (STATIC / "fonts").glob("*.woff2"):
        r = client.get(f"/static/fonts/{font.name}")
        assert r.status_code == 200
        assert r.headers["content-type"] == "font/woff2"
    for licence in (STATIC / "fonts").glob("OFL*.txt"):
        assert client.get(f"/static/fonts/{licence.name}").status_code == 200


def test_fallback_timeout_message_does_not_promise_an_unavailable_engine() -> None:
    match = re.search(r'^\s*timeout:\s*\n?\s*"([^"]+)"', JS, re.MULTILINE)
    assert match and "Docling" not in match.group(1)


def test_no_text_hint_depends_on_whether_the_image_can_do_ocr() -> None:
    lite = re.search(r"NO_TEXT_LITE\s*=\s*\n?\s*\"([^\"]+)\"", JS)
    full = re.search(r"NO_TEXT_FULL\s*=\s*\n?\s*\"([^\"]+)\"", JS)
    assert lite and "needs the full version" in lite.group(1)
    assert full and "even after OCR" in full.group(1)
    assert "needs the full version" not in full.group(1)  # the full image *is* the full version
    assert 'info.variant === "full"' in JS  # chosen from /api/info


def test_errors_show_the_request_id_as_a_reference() -> None:
    assert 'headers.get("X-Request-Id")' in JS
    assert "Reference:" in JS  # shown so a user can quote it when reporting a problem
