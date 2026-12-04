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
MARKDOWN_JS = (STATIC / "markdown.js").read_text(encoding="utf-8")
SOURCES = {"index.html": HTML, "app.js": JS, "app.css": CSS, "markdown.js": MARKDOWN_JS}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(Settings())) as c:
        yield c


# --- serving -------------------------------------------------------------------------------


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


# --- security headers ----------------------------------------------------------------------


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


# --- source-level guarantees ---------------------------------------------------------------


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
        assert banned not in MARKDOWN_JS, banned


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
    assert "/static/markdown.js" in refs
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


# --- fonts (self-hosted, SIL OFL) ----------------------------------------------------------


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


# --- two-pane layout (files on the left, preview on the right) -----------------------------


def css_block(selector: str) -> str:
    """The declarations of a top-level rule (not one nested inside an @media block)."""
    match = re.search(rf"(?m)^{re.escape(selector)}\s*\{{([^}}]*)\}}", CSS)
    assert match, f"no top-level rule for {selector}"
    return match.group(1)


def test_page_has_a_files_pane_and_a_preview_pane() -> None:
    assert re.search(r'<main class="panes">', HTML)
    assert re.search(r'<section class="pane pane-files" aria-labelledby="files-title">', HTML)
    assert re.search(
        r'<section id="preview" class="pane pane-preview[^"]*" aria-labelledby="preview-name">',
        HTML,
    )
    assert 'id="files-title"' in HTML  # the files pane is named for screen readers
    assert HTML.index("pane-files") < HTML.index("pane-preview")  # files left, preview right


def test_the_action_buttons_are_at_the_top_of_the_files_pane() -> None:
    order = [
        HTML.index(marker)
        for marker in ('id="download-all"', 'id="clear"', 'id="drop"', 'id="files"')
    ]
    assert order == sorted(order), "toolbar must come before the drop zone and the file list"
    assert re.search(r'role="toolbar" aria-label="File actions"', HTML)


def test_the_buttons_are_disabled_not_hidden_so_the_toolbar_never_moves() -> None:
    for button_id in ("download-all", "clear", "copy", "render", "download"):
        tag = re.search(rf'<button id="{button_id}"[^>]*>', HTML).group(0)
        assert " disabled" in tag and " hidden" not in tag, tag
    assert "els.clear.disabled" in JS and "els.downloadAll.disabled" in JS
    assert "els.copy.disabled" in JS
    assert "els.render.disabled" in JS and "els.download.disabled" in JS
    assert (
        "els.actions" not in JS and "els.list.hidden" not in JS and "els.preview.hidden" not in JS
    )


def test_both_panes_scroll_on_their_own_inside_a_bounded_layout() -> None:
    # Every box from the window down to the scrolling element needs a bounded height,
    # otherwise the content grows the page and the toolbar scrolls away again.
    assert "100dvh" in css_block(".app") and "flex-direction: column" in css_block(".app")
    assert "min-height: 0" in css_block(".panes")
    assert "grid-template-rows: minmax(0, 1fr)" in css_block(".panes")
    pane = css_block(".pane")
    assert "min-height: 0" in pane and "overflow: hidden" in pane
    assert "overflow-y: auto" in css_block(".scroll")
    assert "min-height: 0" in css_block(".files") and "flex: 1 1 auto" in css_block(".files")
    assert "min-height: 0" in css_block(".preview-text") and "flex: 1 1 auto" in css_block(
        ".preview-text"
    )
    assert "min-height: 0" in css_block(".rendered") and "flex: 1 1 auto" in css_block(".rendered")
    for element in (
        '<ul id="files" class="files scroll"',
        '<pre id="preview-text" class="preview-text scroll"',
        '<div id="rendered" class="rendered scroll"',
    ):
        assert element in HTML, element


def test_scroll_bars_are_always_drawn_on_macos() -> None:
    # macOS hides overlay scroll bars until you scroll. A styled WebKit scroll bar is drawn
    # permanently in Chrome and Safari; the standard properties would switch it off in Chrome,
    # so they may only appear inside the @supports block for browsers without it.
    assert ".scroll::-webkit-scrollbar {" in CSS and ".scroll::-webkit-scrollbar-thumb {" in CSS
    before, _, after = CSS.partition("@supports not selector(::-webkit-scrollbar)")
    assert after, "missing the fallback for browsers without ::-webkit-scrollbar"
    assert "scrollbar-width" not in before and "scrollbar-color" not in before
    assert "scrollbar-width" in after


def test_empty_panes_say_what_to_do() -> None:
    assert re.search(r"\.files:empty::before\s*\{\s*content: \"No files yet", CSS)
    assert re.search(
        r"\.pane-preview\.is-idle \.preview-text:empty::before"
        r"\s*\{\s*content: \"Select a converted file",
        CSS,
    )
    assert 'class="pane pane-preview is-idle"' in HTML  # idle until a file is selected
    assert (
        'els.preview.classList.remove("is-idle")' in JS
        and 'els.preview.classList.add("is-idle")' in JS
    )


def test_the_previewed_row_is_highlighted_and_a_new_file_starts_at_the_top() -> None:
    assert ".file.is-selected {" in CSS
    assert 'row.classList.toggle("is-selected", state.selectedId === item.id)' in JS
    assert "els.previewText.scrollTop = 0" in JS


def test_narrow_or_short_windows_stack_the_panes() -> None:
    match = re.search(
        r"@media \(max-width: 800px\), \(max-height: 520px\) \{(.*?)\n\}\n", CSS, re.DOTALL
    )
    assert match, "missing the stacked layout for narrow or short windows"
    block = match.group(1)
    assert "grid-template-columns: minmax(0, 1fr)" in block
    assert "height: auto" in block  # the page scrolls instead of the panes
    assert "max-height: 45vh" in block  # the list keeps its own scroll bar


def function_body(source: str, name: str) -> str:
    match = re.search(rf"  function {name}\([^)]*\) \{{(.*?)\n  \}}\n", source, re.DOTALL)
    assert match, f"no function {name}"
    return match.group(1)


# --- the list: newest first, each entry is one selectable row ------------------------------


def test_new_files_go_to_the_top_of_the_list() -> None:
    body = function_body(JS, "buildRow")
    assert "els.list.prepend(row)" in body and "els.list.append(row)" not in JS
    assert "els.list.scrollTop = 0" in function_body(JS, "addItem")  # the newest is in view
    # Converting still goes in the order the files were added.
    assert "state.items.push(item)" in function_body(JS, "addItem")
    assert 'state.items.find((item) => item.status === "queued")' in JS


def test_each_row_is_one_button_that_selects_the_file() -> None:
    body = function_body(JS, "buildRow")
    assert 'choose.className = "file-select"' in body
    assert 'choose.addEventListener("click", () => select(item.id))' in body
    assert "choose.append(name, status)" in body  # the name and status are inside the button
    assert ".file-select {" in CSS and "width: 100%" in css_block(".file-select")


def test_only_converted_files_can_be_chosen() -> None:
    body = function_body(JS, "renderRow")
    assert 'choose.setAttribute("aria-disabled", String(!finished))' in body
    assert "choose.tabIndex = finished ? 0 : -1" in body
    assert 'choose.setAttribute("aria-pressed", String(state.selectedId === item.id))' in body
    assert 'item.status !== "done"' in function_body(JS, "select")  # a click on others does nothing


def test_the_rows_no_longer_have_their_own_preview_and_download_buttons() -> None:
    for gone in ("file-actions", "downloadItem(item));", 'textContent = "Preview"'):
        assert gone not in CSS and gone not in function_body(JS, "buildRow"), gone
    assert "container files" not in CSS and "@container" not in CSS


# --- the right pane: content, then three choices -------------------------------------------


def test_the_right_pane_shows_the_content_then_three_choices() -> None:
    order = [
        HTML.index(marker)
        for marker in (
            'id="preview-text"',
            'id="rendered"',
            'class="pane-foot"',
            'id="copy"',
            'id="render"',
            'id="download"',
        )
    ]
    assert order == sorted(order), "content first, then Copy Markdown, Preview, Download"
    foot = HTML[HTML.index('class="pane-foot"') :]
    labels = re.findall(r"<button [^>]*>([^<]+)</button>", foot)
    assert labels == ["Copy Markdown", "Preview", "Download"]
    head = HTML[HTML.index('class="pane-head">', HTML.index("pane-preview")) :].split("</div>")[0]
    assert "button" not in head  # nothing is left in the header
    assert 'role="toolbar" aria-label="Actions for the selected file"' in HTML
    assert ".pane-foot {" in CSS and "flex: none" in css_block(".pane-foot")  # always in view


def test_choosing_a_file_always_starts_with_the_raw_view() -> None:
    assert 'setView("raw")' in function_body(JS, "select")
    assert 'setView("raw")' in function_body(JS, "clearList")
    assert 'view: "raw"' in JS


def test_preview_is_a_pressed_button_that_toggles_the_formatted_view() -> None:
    assert re.search(r'<button id="render"[^>]*aria-pressed="false"', HTML)
    assert 'els.render.addEventListener("click", () => setView(state.view === "raw"' in JS
    body = function_body(JS, "setView")
    assert 'els.render.setAttribute("aria-pressed", String(formatted))' in body
    assert (
        "els.rendered.hidden = !formatted" in body and "els.previewText.hidden = formatted" in body
    )


def test_download_in_the_right_pane_acts_on_the_chosen_file() -> None:
    assert re.search(
        r'els\.download\.addEventListener\("click".*?downloadItem\(item\)', JS, re.DOTALL
    )
    assert "selectedItem()" in JS


def test_the_formatted_view_is_built_from_dom_nodes_not_html_strings() -> None:
    assert "createTextNode" in JS and "textContent" in function_body(JS, "buildInline")
    assert "window.docmdMarkdown.isSafeUrl(node.href)" in function_body(JS, "buildInline")
    assert 'setAttribute("rel", "noopener noreferrer")' in function_body(JS, "buildInline")
    assert HTML.index("/static/markdown.js") < HTML.index("/static/app.js")  # loaded first
    assert "docmdMarkdown" in MARKDOWN_JS and "isSafeUrl" in MARKDOWN_JS
    assert "innerHTML" not in MARKDOWN_JS and "document." not in MARKDOWN_JS  # no page access


def test_the_formatted_view_is_styled_and_scrolls_on_its_own() -> None:
    for selector in (".rendered table", ".rendered pre", ".rendered blockquote", ".rendered th"):
        assert f"{selector} {{" in CSS, selector
    assert "overflow-x: auto" in css_block(".rendered .md-table")  # wide tables scroll sideways
    assert ".rendered[hidden]" in CSS  # the hidden view takes no space
