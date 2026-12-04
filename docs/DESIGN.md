# docmd: Design Document

Document-to-Markdown conversion service for a very small user base (2–3 people), run as a local container on a macOS or Windows laptop.

| | |
|---|---|
| Status | v0.1.0: implemented and verified on macOS arm64 (see PLAN.md for the one pending Windows run) |
| Primary dev platform | macOS on Apple Silicon (M4, `linux/arm64` containers) |
| Secondary target | Windows 11 on x86-64 (`linux/amd64` containers via WSL2) |
| Conversion engine | Microsoft MarkItDown (default), Pandoc (optional), Docling (optional, "full" image) |

Throughout this document, notes marked **Windows/amd64 note** call out decisions that exist specifically to keep the project portable to Windows on x86-64. Appendix A collects them into a checklist.

---

## 1. Goals and non-goals

### Goals

1. A non-technical user opens a browser, drops in one or more documents, and gets Markdown back, with no Python, venvs, or command line involved.
2. Supported inputs in v1: PDF, DOCX, PPTX, XLSX, CSV, HTML, JSON, XML, TXT. ODT, EPUB and RTF through Pandoc. In the "full" image, also scanned PDFs and images (PNG, JPEG, TIFF) through OCR.
3. Runs as a single container on a laptop (macOS arm64 or Windows amd64) with one command or a double-clickable launcher.
4. Documents never leave the machine. No outbound network calls at runtime.
5. One codebase that also runs natively (outside a container) on macOS and Windows, so a desktop launcher can be added later without refactoring.

### Non-goals (v1)

- Multi-tenant hosting, user accounts, or persistence of documents or results.
- Legacy binary formats (`.doc`, `.ppt`, `.xls` via LibreOffice). See section 13.
- OCR of scanned PDFs in the default ("lite") image. Available only in the "full" image via Docling.
- Pixel-perfect layout fidelity. The target is clean, structured Markdown (headings, lists, tables), not visual reproduction.
- TLS termination. If the service is ever exposed beyond localhost, put a reverse proxy in front (section 9.4).

---

## 2. Architecture overview

```
 Browser (localhost:8080)
        │  HTML/JS UI, multipart upload
        ▼
┌───────────────────────────── container (Linux) ─────────────────────────────┐
│  uvicorn + FastAPI  (docmd.main)                                            │
│   ├─ static UI (index.html, app.js, app.css, fonts)                         │
│   ├─ /api/convert, /api/convert/batch, /api/bundle, /api/info, /healthz     │
│   ├─ validation: size, extension allowlist, magic bytes, zip-bomb guard     │
│   └─ runner: asyncio semaphore → spawns worker subprocess with timeout      │
│              │                                                              │
│              ▼                                                              │
│   python -m docmd.worker --engine X --input f --output f.md                │
│     └─ engines/: markitdown | pandoc (binary) | docling (optional)          │
│                                                                             │
│  /tmp (tmpfs): per-request temp dirs, deleted after each request            │
└─────────────────────────────────────────────────────────────────────────────┘
```

Key properties:

- **Stateless.** No volumes, no database. Each request gets a private temp dir that is removed when the response is sent.
- **Process isolation per conversion.** Each conversion runs in a short-lived subprocess so a hung or memory-hungry parse can be killed on timeout without taking down the server (Python threads cannot be killed).
- **Engine abstraction.** Engines implement one interface; the registry reports which are available at startup.

---

## 3. Technology choices

| Concern | Choice | Rationale |
|---|---|---|
| Language/runtime | Python 3.12 | MarkItDown and Docling are Python; 3.12 is well supported by both. |
| Package/env manager | `uv` with a committed `uv.lock` | Fast, reproducible. The lockfile is universal (resolves for macOS, Linux arm64/amd64, and Windows from one file). |
| Web framework | FastAPI + uvicorn | Async, multipart support via `python-multipart`, and a generated OpenAPI spec at `/openapi.json`. The interactive `/docs` and `/redoc` pages are disabled (they load from a CDN). |
| Frontend | Static HTML + vanilla JS + CSS, no build step | Nothing to compile; works offline; trivial to serve from the package. |
| Default engine | `markitdown` with selective extras (`pdf`, `docx`, `pptx`, `xlsx`) | Broad format coverage, modest footprint. Verify extra names against the current MarkItDown README before pinning. |
| Optional engine | Pandoc (binary) | Higher-fidelity DOCX and adds ODT/EPUB/RTF input. |
| Optional engine | Docling | Better layout, table, and reading-order handling for complex PDFs, plus OCR. Heavy (PyTorch). |
| Lint/format | `ruff` | Single tool for lint and format. |
| Tests | `pytest`, `httpx` (FastAPI TestClient) | Standard. |
| Container | Multi-stage `Dockerfile`, targets `lite` and `full`; `compose.yaml` | One file, two variants. Works with Docker Desktop, OrbStack, Colima, Podman. |

> **Dependency pin:** `lxml` is capped below 6.2 (`[tool.uv] constraint-dependencies`). lxml 6.2.0 makes MarkItDown 0.1.9's DOCX pre-processing drop XML namespace prefixes, so every `.docx` fails with "Could not find the body element". 6.0.2, 6.1.x and 5.4.0 work. Lift the cap once MarkItDown or lxml fixes it, and re-run the engine tests.

> **Windows/amd64 note:** `uvicorn[standard]` pulls `uvloop`, which does not support Windows. Its dependency marker skips it on Windows, so this is safe, but the code must never import `uvloop` directly or assume it is present.

---

## 4. Repository layout

```
docmd/
├── CLAUDE.md                    # Context for Claude Code
├── README.md                    # Non-technical user page: get the starter zip, start, use
├── docs/
│   ├── RUNBOOK.md               # Everything technical: deployment, operations, CI/CD, development
│   ├── DESIGN.md                # This document
│   └── PLAN.md                  # Phased implementation plan
├── pyproject.toml
├── uv.lock
├── .python-version              # 3.12
├── .gitattributes               # Line-ending rules (see 11.3)
├── .gitignore
├── .dockerignore
├── .env.example                 # DOCMD_PORT, DOCMD_VARIANT, limits, auth
├── Dockerfile                   # targets: lite, full
├── .github/
│   ├── workflows/ci.yml, cd.yml # CI (lint, tests, image smoke) and CD (build, test, publish)
│   └── dependabot.yml           # keeps pinned actions current
├── compose.yaml
├── src/docmd/
│   ├── __init__.py              # __version__
│   ├── main.py                  # create_app(): FastAPI factory, static mount
│   ├── api.py                   # Route handlers
│   ├── config.py                # Settings from env with defaults
│   ├── errors.py                # Error codes → HTTP status, JSON shape
│   ├── validation.py            # Size, allowlist, magic bytes, zip-bomb guard
│   ├── uploads.py               # Streaming multipart receive with per-file size limit
│   ├── assets.py                # Serves / and /static/* from package resources (allowlist)
│   ├── security.py              # CSP and hardening headers middleware
│   ├── auth.py                  # Optional HTTP Basic auth middleware
│   ├── logs.py                  # JSON log formatter, request ids
│   ├── runner.py                # Semaphore + subprocess spawn with timeout
│   ├── worker.py                # Subprocess entry point
│   ├── naming.py                # Safe output filenames (cross-platform)
│   ├── bundling.py              # Zip assembly + _report.json
│   ├── engines/
│   │   ├── __init__.py
│   │   ├── base.py              # Engine protocol, EngineResult
│   │   ├── registry.py          # Availability detection, "auto" routing
│   │   ├── pdf_text.py          # Lite warning: most PDF pages have no text layer
│   │   ├── markitdown_engine.py
│   │   ├── pandoc_engine.py
│   │   └── docling_engine.py
│   └── static/
│       ├── index.html
│       ├── app.js
│       ├── markdown.js          # Markdown to an object tree for the formatted Preview (no DOM, no HTML)
│       ├── app.css
│       └── fonts/               # Self-hosted woff2 files
├── tests/
│   ├── conftest.py
│   ├── fixtures/                # Small committed sample documents
│   ├── make_fixtures.py         # Regenerates fixtures
│   ├── test_validation.py
│   ├── test_naming.py
│   ├── test_engines.py
│   ├── test_runner.py
│   ├── test_api.py
│   ├── test_ui.py
│   ├── test_scripts.py
│   └── test_docling.py          # Docling engine + image validation (real engine tests skip if absent)
├── licenses/                    # Third-party model licences and attribution (full image)
└── scripts/
    ├── start-mac.command        # Double-click launcher (macOS)
    ├── stop-mac.command
    ├── start-windows.bat        # Double-click launcher (Windows)
    ├── stop-windows.bat
    ├── smoke.sh                 # Posts fixtures to a running instance
    ├── smoke.ps1                # Windows equivalent
    ├── build-image.sh           # Build for a given platform/variant
    ├── ci-image-test.sh         # Start a built image via compose, check hardening, smoke test (CI/CD and local)
    ├── export-image.sh          # Image tar for transfer (buildx --output type=docker)
    ├── make-release.sh          # Zip an offline release bundle (windows | macos); built by hand
    ├── release-tag.sh           # prepare: bump + lock + commit + push a branch; tag: tag merged main, push the tag (starts CD)
    ├── make-starter.sh          # Small starter zip (both OSes, no image); CD attaches it to the GitHub Release
    ├── release-readme-starter.txt   # Plain-text README placed in the starter zip
    ├── release-readme-windows.txt   # Plain-text README placed in the bundle
    └── release-readme-macos.txt
```

Static assets are loaded with `importlib.resources`, never by a hard-coded filesystem path, so the package works inside the container, from a source checkout, and in a future PyInstaller bundle.

---

## 5. Configuration

All configuration comes from environment variables with safe defaults. `config.py` exposes a single frozen settings object.

| Variable | Default | Purpose |
|---|---|---|
| `DOCMD_HOST` | `0.0.0.0` in container, `127.0.0.1` native | Informational: the container's `CMD` passes `--host 0.0.0.0` to uvicorn. For a native run, pass `--host` yourself. |
| `DOCMD_PORT` | `8080` | Host-side port in compose. The container always listens on 8080; for a native run, pass `--port` to uvicorn. |
| `DOCMD_MAX_UPLOAD_MB` | `50` | Per-file upload limit. |
| `DOCMD_MAX_BATCH_FILES` | `20` | Files per batch request. |
| `DOCMD_MAX_UNZIPPED_MB` | `500` | Total uncompressed size allowed for OOXML/EPUB containers. |
| `DOCMD_TIMEOUT_S` | `120` (lite), `300` (full) | Per-conversion wall-clock limit. The code default is the lite value; the full image sets its own via `ENV`. |
| `DOCMD_MAX_CONCURRENT` | `2` | Concurrent conversions (semaphore size). |
| `DOCMD_WORKER_MEM_MB` | `0` (off) | Optional memory cap for each conversion subprocess, in MB. Linux only. `0` means no cap: the container memory limit (`DOCMD_MEM_LIMIT`) is the real guard. When set, it applies `RLIMIT_DATA`. |
| `DOCMD_DEFAULT_PDF_ENGINE` | `markitdown` (lite), `docling` (full) | Engine used for PDFs when the user selects "Auto". |
| `DOCMD_AUTH_USER` / `DOCMD_AUTH_PASSWORD` | unset | If both set, HTTP Basic auth is required on all routes except `/healthz`. |
| `DOCMD_LOG_LEVEL` | `INFO` | Logging level. |
| `DOCMD_LOG_FILENAMES` | `false` | Whether original filenames appear in logs. |

Compose-only variables (read by `compose.yaml`, not by the app): `DOCMD_VARIANT` (`lite` or `full`), `DOCMD_BIND_HOST` (host interface for the published port, default `127.0.0.1`), and `DOCMD_MEM_LIMIT` (default `2g`; use `6g` for full). Two advanced compose-only variables, `DOCMD_IMAGE_REPO` (default `docmd`) and `DOCMD_IMAGE_TAG` (default: the variant), select a published image to pull instead of a local build or loaded tar (`image: ${DOCMD_IMAGE_REPO:-docmd}:${DOCMD_IMAGE_TAG:-${DOCMD_VARIANT:-lite}}`). They are documented in the README rather than in the `.env.example` that non-technical users copy.

> **Windows/amd64 note:** Read every path-like setting with `pathlib.Path` and get temp space from `tempfile`, never a literal `/tmp`. Inside the container this resolves to `/tmp`; natively on Windows it resolves to `%TEMP%`.

---

## 6. Conversion engines

### 6.1 Interface

```python
class Engine(Protocol):
    name: str                          # "markitdown" | "pandoc" | "docling"
    def is_available(self) -> bool: ...
    def supported_extensions(self) -> frozenset[str]: ...
    def convert(self, src: Path, dst: Path) -> EngineResult: ...

@dataclass
class EngineResult:
    engine: str
    title: str | None
    warnings: list[str]
```

`convert` writes UTF-8 Markdown (no BOM, LF line endings) to `dst`. Engines raise `ConversionError` with a user-safe message on failure.

### 6.2 Engines

**MarkItDown** (always present). Call it on the local temp file, never on a URL. Construct it with plugins disabled. Do not enable any LLM or Azure Document Intelligence integrations; those would send content off-machine. Check how the current release handles embedded images (it may emit truncated data URIs or placeholders) and normalize the output so image references are either omitted or replaced with a clear placeholder such as `![image](image-1)`. Image extraction is a later enhancement (section 13). Every image reference, whether Markdown syntax or a raw HTML `<img>` tag (Pandoc emits these for sized images), becomes `![alt](image-N)`, with `alt` defaulting to `image`. A document that yields no text still succeeds, with a "No text was found" warning. MarkItDown does not raise on a PDF with a valid header but a garbage body; it returns the raw text, so magic-byte validation is the main defence against bad PDFs. For `.pdf` it also counts, per page, the characters of real text (`engines/pdf_text.py`, first 20 pages only): when more than half the pages have fewer than 25 non-blank characters, the result carries a warning that the pages may be scans or built from images or shapes and that the full version can read them with OCR. A PDF can have a few words of text (a footer) while its content is drawn as shapes, which a whole-document "no text" check cannot see. The check only warns, never fails a conversion, and returns no opinion if the file cannot be read.

**Pandoc** (optional; present in both images). Invoked as a subprocess: `pandoc -f <fmt> -t gfm --wrap=none <src> -o <dst>`. Available when `shutil.which("pandoc")` finds it. Used automatically for ODT, EPUB, and RTF, and selectable for DOCX and HTML. Runs with `--sandbox` so it cannot read other local files or fetch URLs, and empty anchor spans are stripped from its output.

**Docling** (optional; "full" image only). Available when `import docling` succeeds **and** its model directory exists (`DOCLING_ARTIFACTS_PATH`, default `~/.cache/docling/models`), so a machine with the package but no models never silently downloads anything. Handles PDF, DOCX, PPTX, HTML, and images (PNG, JPEG, TIFF). Layout analysis and table structure are on, and OCR is on (RapidOCR, running on ONNX Runtime, with the default English and Chinese models; other languages are not configured). It runs on the CPU with at most four threads and with remote services and external plugins off. Picture classification, picture description, and code and formula enrichment are off (their defaults), so those models are not shipped. Docling's `<!-- image -->` placeholders are rewritten to the same numbered image placeholders the other engines use. A page that still yields no text produces a warning saying so "even after OCR". Models are baked into the image at build time (layout, TableFormer and OCR only; 397 MB) so no runtime downloads occur, and the engine sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` so a missing model fails instead of reaching for the network. Model licences and attribution are in `licenses/THIRD-PARTY-MODELS.md`. Its Markdown is exported with `escape_html=False`: Docling's default writes `&` as `&amp;` and `<` `>` as `&lt;` `&gt;`, which the other engines do not, so the output would differ between images for the same text.

> **Windows/amd64 note:** `shutil.which("pandoc")` finds `pandoc.exe` on Windows natively, so availability detection works unchanged outside the container. Never shell out through `sh -c`; always pass an argument list to `subprocess` / `asyncio.create_subprocess_exec`.

### 6.3 "Auto" routing

| Extension | Auto engine | Notes |
|---|---|---|
| `.pdf` | `DOCMD_DEFAULT_PDF_ENGINE` | Docling in "full", MarkItDown in "lite". |
| `.docx`, `.pptx`, `.xlsx`, `.csv`, `.html`, `.htm`, `.json`, `.xml`, `.txt` | markitdown | |
| `.odt`, `.epub`, `.rtf` | pandoc | Rejected with a clear message if Pandoc is missing. |
| `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff` | docling | OCR only exists in the "full" image; in "lite" these are rejected with `engine_unavailable` ("needs Docling, which isn't available in this install"). |
| `.doc`, `.ppt`, `.xls` | none | Rejected: "Save as .docx/.pptx/.xlsx and try again." |

If the user explicitly picks an engine that does not support the file's type, return `unsupported_for_engine` rather than silently falling back. The one exception is configuration: if `DOCMD_DEFAULT_PDF_ENGINE` names an engine that isn't installed (for example `docling` in the lite image), "Auto" falls back to MarkItDown for PDFs. Extension validation uses the extensions of every known engine, so a type whose engine is missing returns `engine_unavailable` rather than `unsupported_type`.

---

## 7. Execution model

### 7.1 Request flow (single file)

0. A request id is assigned (or an acceptable incoming `X-Request-Id` is kept) before anything else, so every response and every log line for the request carries it (section 9.5).
1. Stream the upload to a per-request temp dir (`tempfile.mkdtemp(prefix="docmd-")`), enforcing `DOCMD_MAX_UPLOAD_MB` while streaming, not after. The multipart body is parsed directly (`uploads.py`) because FastAPI's `UploadFile` writes the whole body to disk before any check runs. In batch requests an oversized file is recorded as `too_large` in the report and its bytes are discarded; the remaining files are still processed.
2. Validate (section 9.2).
3. Resolve the engine (6.3).
4. Acquire the semaphore. If the wait exceeds 30 s, return `busy` (503).
5. Spawn `python -m docmd.worker --engine E --input SRC --output DST` with `asyncio.create_subprocess_exec`. Wait with `asyncio.wait_for(..., DOCMD_TIMEOUT_S)`.
6. On timeout, kill the worker's whole process group (so a Pandoc child dies with it; plain `kill` on Windows) and wait for it to exit, then return `timeout` (504). The same kill runs if the client disconnects mid-conversion.
7. On non-zero exit, read the worker's structured stderr (one JSON line) and map it to `conversion_failed` (422).
8. On success, return the Markdown with headers (section 8). Always remove the temp dir in a `finally` block or background task.

### 7.2 Worker

The worker imports only the selected engine, so a MarkItDown conversion never pays the import cost of Docling. It writes the result file, prints a one-line JSON summary (`engine`, `title`, `warnings`, `duration_ms`) to stdout, and exits 0. On failure it prints `{"error": "...", "code": "..."}` to stderr and exits non-zero.

There is no per-worker memory cap by default. The guards are the container's memory limit (the kernel OOM-kills the largest process, normally the worker), the per-conversion timeout, the pids limit, and `restart: unless-stopped`. A worker killed by SIGKILL that we did not send (we only send it on timeout or client disconnect, which return their own errors) is reported as "This file needs more memory than is available"; that is a heuristic, since another process could have sent the signal. Setting `DOCMD_WORKER_MEM_MB` above 0 adds a Linux-only cap using `resource.setrlimit(RLIMIT_DATA, ...)`.

> **Why not `RLIMIT_AS` (measured in Phase 4):** it caps *address space*, not memory in use. A trivial conversion uses about 150–170 MB resident but reserves about 1.3 GB of address space (16 threads' stacks plus glibc malloc arenas), and that reservation grows with the CPU count. Below about 1 GB the worker hung until the timeout instead of failing. `RLIMIT_DATA` (writable private memory) passed at 1024 MB and failed cleanly at 512 MB and below, so it is the opt-in mechanism. With the cap on and too low, a C library such as OpenBLAS may print its own error and exit, in which case the user sees the generic "stopped unexpectedly" message. In a container limited to 140 MB the DOCX worker was OOM-killed, the request returned 422 with the memory message, and the server stayed up and served the next request.

> **Windows/amd64 note:** The `resource` module does not exist on Windows. Guard the rlimit call with `if sys.platform.startswith("linux")`. Inside the container this always applies; in a future native Windows build, memory is bounded only by the timeout. Also use `sys.executable` to spawn the worker, never `"python"`, so it works in venvs, containers, and PyInstaller bundles alike.

### 7.3 Performance expectations

Subprocess startup plus MarkItDown import costs roughly 1–2 s per conversion in the original estimate. That is acceptable for 2–3 users. Docling import and model load take considerably longer per subprocess (measured below); if that proves painful, the follow-up is a small persistent worker pool for Docling (section 13).

**Measured (lite, arm64, Docker Desktop on an M4, small fixtures, 7 runs each):** MarkItDown formats 570–670 ms wall-clock per request (worker about 410–500 ms, most of it interpreter start and imports); Pandoc formats about 150 ms. Idle container: about 125 MiB, 21 processes. Large documents will take longer than these fixtures.

**Measured (full image, same machine, 8 CPUs, 3 runs each):** Docling takes about 4.5–5.7 s for a one-page file, almost all of it loading the models in a fresh subprocess (the layout, table and OCR models); scanned pages and images are no slower than text pages. MarkItDown formats in the same image still take 0.6–0.7 s. A 20-page PDF with a table on every page took 33 s with Docling (about 4.5 s fixed plus about 1.4 s per page), against 1.3 s for MarkItDown, and Docling found all 20 tables where MarkItDown found none. So the 300 s timeout covers very roughly 200 pages. Two conversions running at once each take about twice as long, because they share the CPU.

**Memory (full image):** the container peaked at 1.4 GB for one-page files, 2.5 GB for one 20-page PDF, and 4.5 GB for two 20-page PDFs converting at the same time, inside the 6 GB limit with no OOM kill. A third simultaneous request waited 30 s and got a clean 503 `busy`. Memory grows with page count, so very long documents may need a higher `DOCMD_MEM_LIMIT`; an OOM kill is reported as "needs more memory than is available" and the server survives (see 7.2).

---

## 8. HTTP API

All error responses share one shape:

```json
{ "error": { "code": "too_large", "message": "This file is larger than 50 MB." } }
```

| Code | HTTP | When |
|---|---|---|
| `unsupported_type` | 415 | Extension not in allowlist, or magic bytes don't match. |
| `unsupported_for_engine` | 415 | Explicit engine can't handle this type. |
| `engine_unavailable` | 400 | Requested engine isn't installed in this image. |
| `too_large` | 413 | Upload exceeds limit, or zip contents exceed `DOCMD_MAX_UNZIPPED_MB`. |
| `too_many_files` | 413 | Batch exceeds `DOCMD_MAX_BATCH_FILES`. |
| `conversion_failed` | 422 | Engine raised an error. |
| `busy` | 503 | Could not acquire a slot within 30 s. |
| `timeout` | 504 | Conversion exceeded `DOCMD_TIMEOUT_S`. |
| `unauthorized` | 401 | Basic auth enabled and credentials missing/wrong. |
| `bad_request` | 400 | Malformed request: missing file field, invalid multipart or JSON, wrong content type. |

### Endpoints

**`GET /`** serves the UI. Assets under `/static/` are read through `importlib.resources` from an allowlist built at startup, so only packaged files can be served and a path such as `/static/../x` matches nothing.

**`GET /healthz`** returns `{"status": "ok"}`. No auth. Used by the container healthcheck.

**`GET /api/info`** returns version, image variant, available engines, the extension list per engine, and current limits. The UI uses this to populate the engine selector and accepted-types hint.

**`POST /api/convert`** (multipart): fields `file` (required) and `engine` (`auto` default). Returns `200 text/markdown; charset=utf-8` with:
- `Content-Disposition: attachment; filename="report.md"; filename*=UTF-8''<encoded>`
- `X-Docmd-Engine`, `X-Docmd-Duration-Ms`, and `X-Docmd-Warnings` (count)

Every response from every endpoint, including errors and 401s, carries `X-Request-Id`: 12 random hex characters, or the caller's own value if it is 8 to 64 characters of `A-Z a-z 0-9 . _ -` (so a reverse proxy's id can be kept). The id is also the `request_id` field of `_report.json`, and the UI shows it next to an error as "Reference: ..." so a user can quote it.

**`POST /api/convert/batch`** (multipart): fields `files` (repeated) and `engine`. Returns `application/zip` containing one `.md` per input plus `_report.json` listing per-file status, engine, duration, and error. Individual failures do not fail the batch. Intended for scripted use.

**`POST /api/bundle`** (JSON): `{"files": [{"name": "report.md", "content": "..."}]}`. Returns a zip of already-converted Markdown. The UI uses this for "Download all" so nothing is converted twice. Limit total body to 50 MB.

> **Windows/amd64 note (filenames):** `naming.py` must produce output names that are valid on Windows even though the server runs on Linux, because users download them to Windows. Strip `<>:"/\|?*` and control characters, trim trailing dots and spaces, avoid reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), cap length at 150 characters, and de-duplicate within a zip (`report.md`, `report (2).md`). Python's `zipfile` sets the UTF-8 flag for non-ASCII names, which Windows Explorer honors.

---

## 9. Security

The threat model is modest (trusted users, local machine), but the service parses untrusted file formats, so the basics matter.

### 9.1 Network exposure

Compose publishes the port on `127.0.0.1` only. Nothing is reachable from the LAN by default. The app makes no outbound calls at runtime; Docling models are baked into the "full" image at build time.

Every response carries `Content-Security-Policy: default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`. The policy makes the browser enforce "no requests except to this app": a stray CDN link or injected inline script is blocked, so UI code uses no inline scripts, handlers, or style attributes. The UI inserts filenames, server messages and converted Markdown only as plain text (`textContent`), never as HTML.

FastAPI's interactive `/docs` and `/redoc` pages are disabled: they load Swagger UI and ReDoc from a public CDN, which would break the offline guarantee and need a CSP exemption. The machine-readable spec stays at `/openapi.json` (behind auth when auth is enabled), so no route is exempt from the CSP.

### 9.2 Input validation

- Extension allowlist (from the registry).
- Magic-byte check: `%PDF-` for PDF; `PK\x03\x04` for OOXML/ODT/EPUB containers; for OOXML also confirm `[Content_Types].xml` exists in the archive.
- Image checks (PNG, JPEG, TIFF): the signature must match the extension, the header must parse, and the declared size must not exceed 80 megapixels. The header is read without decoding the pixels, so a tiny file that declares enormous dimensions (a decompression bomb) is rejected cheaply with `too_large`. This sits alongside the upload size limit, the timeout and subprocess isolation.
- Zip-bomb guard for zip-based formats: sum `file_size` across the central directory and reject over `DOCMD_MAX_UNZIPPED_MB`; reject more than 10,000 members.
- Size enforced while streaming the upload.
- Never pass user-controlled strings to a shell. Original filenames are used only for the output name, after sanitizing.

### 9.3 Container hardening

Non-root user (UID 10001), `read_only: true` root filesystem, `tmpfs` at `/tmp`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, a `pids_limit`, and a memory limit. Verified in Phase 4 for the lite image: it runs with all of these, `/tmp` is mounted `noexec,nosuid,nodev` by default and nothing needs to execute from it, and caches and `HOME` point at `/tmp`. The container also runs with `init: true`: when a timed-out worker's process group is killed, its Pandoc child is re-parented to PID 1, which must reap it (measured: 2 zombies without an init process, 0 with one). Verified in Phase 6 for the full image: Docling runs with the same hardening (read-only root, `cap_drop: [ALL]`, `no-new-privileges`, non-root, `/tmp` tmpfs) with no relaxations. The Hugging Face and matplotlib caches are pointed at `/tmp` (`HF_HOME`, `MPLCONFIGDIR`), the models are read from `/opt/models` (read-only is fine), and `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` are set. Conversions of PDFs, images, DOCX, PPTX and HTML all succeed with `--network none`.

### 9.4 Optional LAN sharing

If one laptop serves the other users, set `DOCMD_BIND_HOST=0.0.0.0` in `.env` (used by compose for the published port) and set both auth variables. Traffic is plain HTTP on the LAN; acceptable for a trusted office network, otherwise front it with Caddy for TLS.

> **Windows/amd64 note:** Binding on `0.0.0.0` on Windows triggers a Windows Defender Firewall prompt and may need an inbound rule for the port. Corporate-managed laptops may block this entirely.

### 9.5 Logging and privacy

Structured JSON logs to stdout. Two kinds of record, both carrying `request_id`:

- `convert`, one per file: extension, size, engine, duration, outcome (`ok` or the error code).
- `request_failed`, one per request that ends in an error response, including ones that fail before any file is read (a malformed upload, for example): method, path, HTTP status, error code. It never includes the user-facing message.

No document content is ever logged. Filenames are omitted unless `DOCMD_LOG_FILENAMES=true`. Because the id in the response header is the id in the logs, a user's reference leads straight to that request's records.

---

## 10. User interface

### 10.1 Brief

- **Audience:** two or three colleagues who are not comfortable with a command line.
- **Primary job:** drop a document in, take a Markdown file out.
- **Character:** a precise, calm workbench, like a drafting table: quiet surfaces, one clear place to act, unambiguous status.

### 10.2 Layout

Two panes side by side that fill the window. The page itself does not scroll on a normal screen; each pane scrolls on its own, so the actions never move out of reach. Content width is capped at about 1500 px.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ docmd                                                    Engine  [ Auto ▾ ] │
│ ┌───────────────────────────────────┐ ┌───────────────────────────────────┐ │
│ │ [Download all as .zip] Clear list │ │ report.md                         │ │
│ │ ┌┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┐│ │───────────────────────────────────│ │
│ │ ┊ Drop documents here, or choose  ┊│ │ # Quarterly report                ▲│ │
│ │ ┊ PDF, Word, ... · up to 50 MB    ┊│ │                                   █│ │
│ │ └┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┘│ │ Revenue grew steadily ...         █│ │
│ │  notes.doc    .doc isn't supported.│ │ ...                                │ │
│ │  deck.pptx    Converting…         ▲│ │                                   ▼│ │
│ │ ▌report.pdf   Converted in 2.1 s  █│ │───────────────────────────────────│ │
│ │  older.docx   Converted in 1.4 s  ▼│ │ [Copy Markdown] [Preview] [Download]│ │
│ └───────────────────────────────────┘ └───────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────────┘
```

- **Left pane, "Files":** toolbar **Download all as .zip** and **Clear list** at the top, a compact drop zone, then the file list. Only the list scrolls, so the toolbar and drop zone stay in view however many files are loaded. **New files go to the top** (strict newest first: the last file added is the first row; conversion still runs in the order the files were added). Each row is **one button**: choosing a converted file shows its raw Markdown on the right, and the chosen row is highlighted. Rows that are waiting, converting or failed show their status and cannot be chosen. There are no per-row Preview or Download buttons.
- **Right pane, "Preview":** the file name on top, then the content, then three choices in a bar that stays in view under the content: **Copy Markdown**, **Preview** and **Download**. Only the content scrolls. Choosing a file always starts with the **raw** Markdown, the one default, even if the previous file was being shown formatted. **Preview** is a toggle (`aria-pressed`) that switches to a formatted view of the Markdown and back; **Download** saves the chosen file. The formatted view is built by `static/markdown.js`, a parser that returns a plain object tree (headings, paragraphs, bold, italic, code, links, images as a placeholder, nested lists, tables, fenced code, quotes, rules), and `app.js` turns the tree into DOM nodes with `createElement` and `textContent`. Converted text and file names are untrusted and the page's CSP forbids inline script and style, so there is no raw-HTML support (a tag in the source is shown as text), a link is kept only for `http`, `https` and `mailto` addresses and opens with `rel="noopener noreferrer"`, and the parser has no access to the page. Anything it does not recognise stays as text, so nothing is dropped.
- **Always present:** both panes and the toolbar are on screen from the start so nothing jumps when the first file arrives. The buttons are disabled (not hidden) while there is nothing for them to act on, and each pane shows a short hint ("No files yet. Converted files appear here.", "Select a converted file to preview its Markdown here.").
- **Scroll bars are always visible.** macOS hides overlay scroll bars until you scroll, which hides the fact that there is more to see. The scroll areas use a styled WebKit scroll bar, which Chrome and Safari draw permanently. The standard `scrollbar-width` and `scrollbar-color` properties are used only where that is unsupported (Firefox), because setting them in Chrome switches the styled bar off.
- **Bounded heights.** Scrolling inside a pane only works if every box from the window down to the scroller has a bounded height: the app is `100dvh` and a flex column, the panes grid has one row of exactly the remaining space (`minmax(0, 1fr)`), and every flex or grid child that holds a scroller has `min-height: 0`. Without that, the content makes the page taller and the toolbar scrolls away again.
- **Narrow or short windows** (under 800 px wide or 520 px tall): the panes stack, the files pane first with its toolbar at the top, the page scrolls, and each pane keeps its own height limit and scroll bar. It stays usable at 360 px with no horizontal scrolling.

Behavior: files are converted one request per file (sequentially from the client) so each row shows its own status. Results are kept in memory in the page; "Download all as .zip" sends them to `/api/bundle`. The preview shows the raw Markdown by default, with a formatted view one click away (section 10.2).

### 10.3 Visual tokens

Spend the boldness in one place: the drop zone, styled like a drafting sheet with a dashed blueprint-blue border and generous whitespace. Everything else stays quiet.

| Token | Light | Dark |
|---|---|---|
| `--paper` (background) | `#F5F7FA` | `#121A23` |
| `--ink` (text) | `#1B2B3A` | `#E6EDF5` |
| `--graphite` (secondary text) | `#5A6B7B` | `#9AA9B8` |
| `--rule` (borders) | `#D3DCE6` | `#2A3845` |
| `--blueprint` (accent, focus, drop zone) | `#2457C5` | `#7AA2FF` |
| `--ok` | `#1F7A4D` | `#4CC38A` |
| `--error` | `#B42318` | `#F97066` |

All colors are CSS variables on `:root`, with dark values under `@media (prefers-color-scheme: dark)` and `color-scheme: light dark`.

Typography: Atkinson Hyperlegible Next for UI text and Atkinson Hyperlegible Mono for the Markdown preview. One family, chosen for legibility, with the mono variant keeping the preview coherent with the rest of the page. Self-host the `woff2` files (verify the license, SIL OFL, and include it); do not load fonts from a CDN, since the container may run offline.

### 10.4 Copy

Sentence case, plain verbs, and actions that keep their name through the flow: "Download all as .zip", "Copy Markdown" → "Copied". Errors say what happened and how to fix it, without apologizing:

- "This file is larger than 50 MB."
- ".doc isn't supported. Save it as .docx in Word, then try again."
- "Conversion stopped after 120 seconds. Try a smaller file, or switch the engine to Docling for complex PDFs." (The Docling suggestion appears only when Docling is installed and was not the engine that timed out; otherwise: "Try a smaller or simpler file.")
- "This file doesn't look like a real PDF. It may be damaged or renamed."

Empty state: the drop zone itself is the invitation; no extra illustration.

### 10.5 Quality floor

Drop zone is a keyboard-operable control wrapping a hidden `<input type="file" multiple>`; visible focus rings in `--blueprint`; status updates announced through an `aria-live="polite"` region; `prefers-reduced-motion` respected; usable down to 360 px wide.

---

## 11. Containerization

### 11.1 Dockerfile (multi-stage)

```
base     python:3.12-slim-<debian release> (pin by digest)
         + uv copied from the official uv image (pin version)
         + non-root user 10001
         + ARG TARGETARCH  (set automatically by buildx: amd64 | arm64)

deps-lite  uv sync --frozen --no-dev --no-install-project (markitdown extras)
deps-full  uv sync --frozen --extra docling (PyTorch from the CPU-only index)
models     docling-tools models download layout tableformer rapidocr → /opt/models, then prune

pandoc   download pandoc release tarball for linux-${TARGETARCH}; copy binary only

lite     runtime + deps-lite venv  → CMD uvicorn docmd.main:create_app --factory
runtime  base + non-root user 10001 + pandoc + env + healthcheck + CMD (shared)
full     runtime + deps-full venv + /opt/models + /licenses; env: DOCLING_ARTIFACTS_PATH, HF_HUB_OFFLINE=1,
         TRANSFORMERS_OFFLINE=1, HF_HOME/MPLCONFIGDIR under /tmp, DOCMD_DEFAULT_PDF_ENGINE=docling, DOCMD_TIMEOUT_S=300
```

Healthcheck uses Python (`python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')"`) so no `curl` is needed in the slim image.

> **Windows/amd64 note (native binaries):** Anything downloaded in the Dockerfile must select its artifact by `TARGETARCH`. Pandoc publishes `linux-amd64` and `linux-arm64` tarballs, so the URL is templated on `${TARGETARCH}`. Never hard-code `arm64` because the dev machine is an M4.

> **Windows/amd64 note (PyTorch):** On Linux the default PyPI `torch` wheels pull in about 19 NVIDIA/CUDA packages and add gigabytes that a CPU-only container can never use. **This applies to `linux/arm64` as well as `linux/amd64`** (an earlier version of this note wrongly said arm64 was already CPU-only; the lock resolution showed otherwise). `pyproject.toml` therefore takes `torch` and `torchvision` from the CPU-only index (`https://download.pytorch.org/whl/cpu`, an explicit uv index) with a `sys_platform == 'linux'` source marker. Two details matter: `tool.uv.sources` only applies to packages the project depends on directly, so `torch` and `torchvision` are listed in the `docling` extra even though Docling already requires them; and the lock then records `2.15.0+cpu` for Linux and the normal PyPI wheels for macOS and Windows (macOS keeps Apple GPU support when run natively). The lock contains no `nvidia-*`, `triton` or `cuda-*` packages.

> **M4 note (GPU):** Containers on macOS cannot use the Apple GPU (MPS). Docling in the container runs CPU-only. The M4 CPU handles this reasonably; if GPU acceleration is ever needed, run natively outside the container.

> **Image size (full, measured in Phase 6):** 3.58 GB on disk for linux/arm64 and 3.87 GB for linux/amd64 (which passes the smoke test under emulation on the M4). Compared with lite (909 MB) the difference is the PyTorch CPU build and Docling's dependencies (about 2.3 GB) plus 398 MB of models (layout 172 MB, TableFormer 213 MB, OCR 33 MB, after removing the files the pipeline does not use). It contains no `nvidia-*`, `triton` or `cuda-*` packages, and `torch.cuda.is_available()` is false. The build takes about 2 minutes natively on the M4 (more on a first run that downloads everything), and the models are downloaded during that build only.

> **Image size (lite, linux/arm64, measured in Phase 4):** 909 MB on disk, 201 MB compressed. The Pandoc binary is 174 MB of that (about 19%), and the Python environment is 351 MB (pandas 83 MB, onnxruntime 63 MB, numpy 39 MB). Pandoc is pinned to 3.14 with per-architecture SHA-256 values in the Dockerfile. The base image is pinned by digest (Debian 13, Python 3.12.16) and `uv` to 0.13.9; upgrading any pin is deliberate and must be followed by the test and smoke suites.

### 11.2 compose.yaml

```yaml
name: docmd

services:
  docmd:
    image: docmd:${DOCMD_VARIANT:-lite}
    build:
      context: .
      target: ${DOCMD_VARIANT:-lite}
    ports:
      - "${DOCMD_BIND_HOST:-127.0.0.1}:${DOCMD_PORT:-8080}:8080"
    env_file:
      - path: .env
        required: false      # defaults apply if absent
    init: true               # reaps grandchildren left by a killed worker
    read_only: true
    tmpfs:
      - /tmp:size=1g
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    pids_limit: 256
    mem_limit: ${DOCMD_MEM_LIMIT:-2g}   # set 6g for full
    restart: unless-stopped
```

(`env_file` must tolerate a missing `.env`. The long form with `required: false` is used and was verified with Docker Compose v5.7; if a runtime rejects it, ship a default `.env` copied from `.env.example` by the launcher scripts.)

Use only features supported by both Docker Compose v2 and `podman compose`, so Windows users can use Podman Desktop if Docker Desktop licensing is a problem. No volumes and no bind mounts.

### 11.3 Line endings (`.gitattributes`)

```
* text=auto eol=lf
*.bat text eol=crlf
*.ps1 text eol=crlf
*.command text eol=lf
*.png binary
*.woff2 binary
*.pdf binary
*.docx binary
*.pptx binary
*.xlsx binary
```

> **Windows/amd64 note:** Without this, a Windows checkout can convert shell scripts and the Dockerfile to CRLF, which breaks them inside the Linux container (`/bin/sh^M: bad interpreter`). Batch files, in contrast, are most reliable with CRLF.

### 11.4 Container runtimes

| | macOS (M4) | Windows 11 (amd64) |
|---|---|---|
| Runtime options | Docker Desktop, OrbStack, Colima | Docker Desktop (WSL2 backend), Podman Desktop, Rancher Desktop |
| Image platform | `linux/arm64` (native) | `linux/amd64` (native) |
| Install needs | Admin rights for Docker Desktop | Admin rights, virtualization enabled in firmware, WSL2 installed |
| Memory | Set in runtime's VM settings | WSL2 VM memory via `%UserProfile%\.wslconfig`; raise for the full image |
| Licensing | Docker Desktop requires a paid subscription for larger orgs (>250 employees or >$10M revenue); OrbStack has its own commercial terms | Same Docker Desktop terms; Podman Desktop and Rancher Desktop are free |

### 11.5 Getting the image onto Windows

Three supported routes, in order of preference for this user base:

1. **Build on the Windows laptop** from a source checkout: `docker compose build`. Native amd64, no registry, no emulation. Best when the Windows user (or you, remotely) can run one command.
2. **Build on the M4 for amd64 and transfer a tar:** `scripts/export-image.sh linux/amd64 lite` writes `release/docmd-lite-amd64.tar` using `docker buildx build --output type=docker,name=docmd:lite,dest=...`. That form is used instead of `--load` plus `docker save` so the local arm64 `docmd:lite` is never replaced, and the tar carries the tag compose expects. On Windows, the launcher runs `docker load -i` if the image is missing. `scripts/make-release.sh windows` wraps this into a zip. The amd64 build runs under emulation on the M4 (enable "Use Rosetta for x86_64/amd64 emulation" in Docker Desktop to speed it up); the "full" image is slow to build this way.
3. **Publish a multi-arch image to a registry.** Implemented by the CD workflow (section 16), which builds each variant natively on both architectures, tests it, and publishes one multi-architecture tag per variant. A machine then deploys with `DOCMD_IMAGE_REPO` set, `docker compose pull`, and `docker compose up -d --no-build`; a folder containing only `compose.yaml` and a two-line `.env` is enough.

---

## 12. Launchers for non-technical users

Each launcher: checks that the container runtime is running (prints a plain-language message if not), creates `.env` from `.env.example` if missing, loads the image from a bundled tar if present and the image is absent, runs `docker compose up -d --no-build`, polls `/healthz` for up to 60 s, then opens the browser at `http://localhost:<port>` (the port and variant are read from `.env`).

Behavior beyond the basics:
- If the runtime is Docker Desktop and is not running, the launcher starts it and waits (up to about 2 minutes) before giving up with a plain message.
- If docmd is already running, the launcher just opens the browser.
- Image sources, in order: already present; a bundled `docmd-<variant>-*.tar`; build from source if a `Dockerfile` is present; otherwise a plain error. `--no-build` makes a missing image fail clearly instead of attempting a build in a bundle that has no Dockerfile.
- A port conflict is not pre-checked (a check would misfire when docmd's own container holds the port). If `up` fails, the message says another program may be using the port and to change `DOCMD_PORT` in `.env`.
- `DOCMD_NO_BROWSER=1` skips opening the browser, for testing.
- Error paths wait for a key press so a double-clicked window does not vanish before the message can be read.

- `scripts/start-mac.command` / `stop-mac.command`: committed with the executable bit set.
- `scripts/start-windows.bat` / `stop-windows.bat`: plain batch, no PowerShell, which sidesteps execution-policy restrictions on managed laptops.

> **macOS note:** A `.command` file downloaded from the internet or received by email gets quarantined by Gatekeeper; first run needs right-click → Open. Files from a git checkout are not quarantined.

> **Windows/amd64 note:** Batch files must use CRLF (11.3), must `cd /d "%~dp0\.."` so they work when double-clicked from Explorer, and should detect the runtime with `docker info >nul 2>&1`. Use `start "" http://localhost:%PORT%` to open the browser.

A **release bundle** for a non-technical Windows user is a zip containing `compose.yaml`, `.env.example`, the `scripts/` launchers, `docmd-lite-amd64.tar`, a plain-text `README.txt`, and top-level `Start docmd.bat` / `Stop docmd.bat` shortcuts that call the launchers. They install Docker Desktop once, unzip, and double-click `Start docmd`. The macOS bundle is the same with `.command` files and an arm64 tar. `scripts/make-release.sh <windows|macos>` builds them into `release/` (git-ignored); it converts the batch files to CRLF explicitly, because a working tree on macOS or Linux may hold LF.

---

## 13. Future enhancements (not in v1)

- **Image extraction:** write embedded images to an `images/` folder and return a zip with Markdown plus images.
- **Rendered preview:** vendor a Markdown renderer and sanitizer locally (no CDN) for a "Rendered" toggle.
- **Legacy formats:** a third image variant with LibreOffice headless to pre-convert `.doc/.ppt/.xls` to OOXML (adds several hundred MB).
- **Persistent Docling worker pool:** keep models loaded between conversions to remove per-request load time. Measured at about 4.5 s of fixed cost per conversion (section 7.3), which is acceptable for two or three users, so this is only worth doing if that changes.
- **OCR languages:** the full image's OCR uses RapidOCR's default English and Chinese models. Other languages need additional models and a configuration setting.
- **Native desktop launcher (option 2):** PyInstaller bundle that starts uvicorn on `127.0.0.1` and opens the browser. Must be built separately on macOS and Windows (no cross-compilation), and needs code signing to avoid Gatekeeper/SmartScreen friction. Feasible only because of the portability rules in this document.
- **CI:** GitHub Actions on Linux amd64 and arm64 runners to test both architectures. There is no CI yet: the checks are `ruff`, `pytest` (with and without Docling), the container smoke test, and the amd64 image run under emulation, all run by hand.
- **Error shape for 404 and 405:** unknown paths and wrong methods still return Starlette's default body, not the shared error shape, because section 8 defines no code for them.
- **Lifting the `lxml<6.2` cap** once MarkItDown or lxml fixes the DOCX regression (section 3).

---

## 14. Testing strategy

| Layer | What | How |
|---|---|---|
| Unit | `naming`, `validation`, `config`, engine routing | pytest, pure functions |
| Engine | Each engine converts each fixture; assert on content (a heading text, a table cell, a slide title), not exact output | pytest, skip if engine unavailable |
| Runner | Timeout kills the worker; non-zero exit maps to `conversion_failed`; semaphore limits concurrency | pytest with a fake slow engine |
| API | Status codes, headers, error shape, batch report, bundle naming | FastAPI TestClient |
| Docling | OCR on a scanned PDF and PNG, reading order of two columns, table cells, blank-page warning, no network access; plus image validation (signatures, truncated files, decompression bombs) | `tests/test_docling.py`; the real-engine tests are marked `real_docling` and skip unless Docling and its models are installed (`uv sync --extra docling`, then `uv run docling-tools models download layout tableformer rapidocr`). An autouse fixture makes every other test behave like the lite install. |
| Container smoke | Post every fixture to a running container; check 200 and non-empty output. Expectations for the scanned fixtures depend on the variant read from `/api/info` | `scripts/smoke.sh`, `scripts/smoke.ps1` |
| Cross-arch | Run the smoke test against the amd64 image on the M4 (`--platform linux/amd64`, emulated) and natively on a Windows laptop | Manual per release |

Fixtures are small, generated by `tests/make_fixtures.py` (python-docx, python-pptx, openpyxl, fpdf2 as dev dependencies) and committed, so tests don't depend on regeneration. Include one Unicode-heavy file name and content sample, one empty document, one corrupt file, and one renamed file (e.g. `.txt` renamed to `.pdf`).

---

## 15. Versioning

- App version in `pyproject.toml`, exposed via `docmd.__version__` and `/api/info`.
- Image tags: the moving tags `docmd:lite` and `docmd:full` (what compose and the launchers use); `scripts/build-image.sh` also tags `docmd:<variant>-<arch>`. Release bundles are what carry the version: `docmd-<version>-<os>-<arch>[-full].zip`, with the same version as the git tag `v<version>`.
- Pin MarkItDown, Docling, Pandoc, the uv image, and the Python base image. Upgrade deliberately and re-run the full test and smoke suite.

---

## 16. CI/CD

Two GitHub Actions workflows (`.github/workflows/ci.yml`, `cd.yml`) keep the code healthy and publish the images. The setup instructions are in the runbook (`docs/RUNBOOK.md`, section 4); this section records the design.

### 16.1 Pipelines

**CI**, on pull requests and pushes to `main`, with no secrets (safe for forks):

| Job | Checks |
|---|---|
| 1. Lint and format | Runs the git hooks in `.pre-commit-config.yaml` over the whole tree (`pre-commit run --all-files`, once per stage): `ruff check`, `ruff format --check`, `uv lock --check`, `shellcheck`, `gitleaks` on staged changes (commit stage); `hadolint`, `actionlint`, `docker compose config` via `scripts/lint-docker.sh` (push stage); and `gitleaks` over the whole git history (`manual` stage, run by CI with a full checkout, because the commit-stage hook only reads staged changes and would scan nothing in CI). One definition of the rules serves local hooks and CI; hooks are advisory (bypassable), CI is the binding check. |
| 2. Tests (ubuntu-latest) | `pytest`, required, with Pandoc installed so its tests run. Runs in parallel with the next two |
| 3. Tests (windows-latest) | `pytest`, informational until seen green (`continue-on-error: true`), with Pandoc installed through Chocolatey so `pandoc.exe` detection is exercised. Runs in parallel with the other two |
| 2. Image smoke test | Builds the lite image, starts it through `compose.yaml`, and runs `scripts/ci-image-test.sh lite`: healthy, non-root, read-only root, capabilities dropped, no-new-privileges, init, localhost-only port, then `scripts/smoke.sh` |

Lint gates everything else with `needs: lint`, and the three jobs after it (`test-linux`, `test-windows`, `image-smoke`) run in parallel, so a lint failure skips the expensive jobs but a green run finishes as soon as the slowest of the three. The trade-off, chosen deliberately: if the Linux tests fail, the Windows tests and the image build still run (they were first chained behind the Linux tests, which saved those minutes but made every green run slower). The overall run result is unchanged, because it is a success only if every required job passed, so the CD gate still blocks a release when the Linux tests fail. Staging saves minutes on failures only: a new commit always starts a fresh run of every stage, and "Re-run failed jobs" reuses passed jobs only for the same commit and workflow file (it suits flaky runners, not code fixes). Skipping tests that did not change between commits (for example with pytest-testmon) was rejected because it can miss a regression. The job names are unchanged so branch-protection rules keep working.

**CD**, on a version tag `v*.*.*` or by hand (a manual run is a dry run unless "push" is ticked, which is only accepted from `main` or a version tag):

1. `prepare` reads the version from `pyproject.toml`, fails if the tag differs, validates `IMAGE_NAME`, and decides whether to push. When it will push, it also runs `scripts/require-ci-green.sh <sha>`, which asks GitHub (through `gh run list --workflow ci.yml --commit <sha>`) for the CI runs on exactly the tagged commit: one successful run passes the gate, a run still queued or in progress (or none yet, because a tag can arrive seconds after the commit) is waited for up to 25 minutes, and finished runs that all failed or were cancelled stop the release. A manual dry run publishes nothing and skips the gate.
2. `build` is a matrix of variant (`lite`, `full`) by architecture (`amd64`, `arm64`), each on a **native** runner (`ubuntu-latest`, and `ubuntu-24.04-arm` or the `ARM64_RUNNER` variable). Each job builds the image and loads it, runs `scripts/ci-image-test.sh` (for `full` this also converts the OCR samples with `--network none`), and only then pushes it **untagged, by digest**.
3. `merge` runs only if every `build` job passed. It creates the tags with `docker buildx imagetools create` and verifies that each tag holds exactly `linux/amd64` and `linux/arm64`.
4. `release` (version tags only, never a manual run) needs `merge`, builds `docmd-<version>-starter.zip` (lite) and `docmd-<version>-starter-full.zip` (full) with `scripts/make-starter.sh` (they hold no image: each `.env` sets `DOCMD_IMAGE_REPO=<registry>/<image>` and `DOCMD_IMAGE_TAG=<version>-lite` or `-full`, and the launchers pull) and attaches both with one `SHA256SUMS` to a GitHub Release. It is the only job with `contents: write` and uses no registry credentials. Why a starter instead of per-OS bundles: one 20 KB file works on Windows and macOS, `full` is offered as a second starter zip (an image tar of it would exceed GitHub's per-file release limit), and the registry remains the single source of the image.

Published tags (per variant): `<variant>` (moving), `<version>-<variant>` (a specific release), and `latest` (an alias for lite). Each is one multi-architecture manifest. There are no macOS or Windows container images: Apple silicon runs `linux/arm64` natively and Windows runs `linux/amd64` through WSL 2, so one tag serves both (and an Intel Mac or a Windows-on-ARM laptop as well).

### 16.2 Decisions

| Decision | Why |
|---|---|
| Test, then push untagged, then tag only after all legs pass | A broken or architecture-specific image can never become `latest`, `lite` or a version tag. If any variant or architecture fails, no tag moves and users keep the previous release. Untagged digests left behind are unreachable and harmless. |
| Native runners per architecture, merged afterwards | No emulation, so builds and the tests on each architecture are real. Docker's recommended multi-runner pattern. |
| Build, test, then push from the build cache | The pushed image is made from the same cached layers that were tested. It is rebuilt rather than taken from the tested copy, so its manifest digest can differ (a timestamp), but its content is the same. Exporting and re-importing a 4 GB image between steps was rejected as slower and more fragile. |
| `provenance: false`, `sbom: false` | Attestation manifests would be pushed alongside each per-architecture image and complicate merging them into one multi-architecture index. |
| Registry details in GitHub variables and environment secrets, not the repository | Names and hosts (`REGISTRY`, `IMAGE_NAME`, `ARM64_RUNNER`) are not sensitive and are variables. Credentials (`REGISTRY_USERNAME`, `REGISTRY_PASSWORD`) are secrets scoped to a `release` environment, which can restrict which tags may use them and require approval. GitHub has no vault of its own, and an external one is more infrastructure than a two- or three-person tool needs. |
| Docker Hub by default, any registry possible | Set by variable. For `ghcr.io` the credentials fall back to the built-in `GITHUB_TOKEN`, so nothing needs storing. |
| `scripts/ci-image-test.sh` holds the image checks | The same script runs locally, in CI and in CD, so what is tested is what can be reproduced. It uses its own compose project name and port so it does not disturb a running docmd. |
| CD requires a green CI run on the tagged commit | CD tests the images itself, but that does not cover lint, formatting or the unit tests. Without the gate, a tag on a commit that failed CI could still publish. The gate keys on the commit SHA so the decision is about exactly the code being tagged, and it waits instead of failing when CI is merely slow. The logic is a script so it can be tested against a fake `gh` (`tests/test_require_ci.py`: success, failure, running, no run yet, timeouts, mixed results, an unreadable response, an invalid SHA). |
| Windows test leg is informational | The suite has not been run natively on Windows; a leg that cannot be verified here must not block merges. Make it required once it has been seen green. |

### 16.3 Security properties

Least-privilege `permissions` (`contents: read`; `packages: write` only on the jobs that publish; `actions: read` only on `prepare`, so the jobs that hold registry credentials cannot read run results); no `pull_request_target`; secrets are never interpolated into shell commands (only passed to `docker/login-action`); CI uses no secrets at all; the `release` environment is the only place credentials live; every action is pinned to a major version and kept current by Dependabot (`.github/dependabot.yml`); the lint tools run from version-pinned images; the tag must match the package version. `tests/test_workflows.py` checks these properties, and CI runs `actionlint` over the workflows.

### 16.4 Verification and its limits

Verified locally: `actionlint`, `hadolint` and `shellcheck` are clean; the CI test job was replayed in a fresh Ubuntu 24.04 amd64 container (with apt's Pandoc 3.1.3); `scripts/ci-image-test.sh` passes for lite and full; and the CD build, push-by-digest and merge-and-verify commands were replayed against a local registry for both architectures, producing three tags (`lite`, `0.1.0-lite`, `latest`) that each held both architectures, and a folder containing only `compose.yaml` was then deployed from that registry with the smoke test passing.

Not verifiable without GitHub: the first real run, Docker Hub authentication, the arm64 runner's availability to the account, the Actions cache, runner disk space for the full image, and approval behaviour of the `release` environment. The dry-run mode exists so these can be checked before the first publish.

---

## Appendix A: Windows/amd64 portability checklist

- [x] `uv.lock` resolves for macOS arm64, Linux arm64, Linux amd64, and Windows amd64. (A dry-run install of all 53 locked runtime dependencies with `--only-binary` succeeds for Windows amd64, Linux x86-64 and Linux aarch64.)
- [x] No direct `uvloop` import; `uvicorn[standard]` markers handle Windows.
- [x] Temp paths via `tempfile`, all paths via `pathlib`; no literal `/tmp`.
- [x] Worker spawned with `sys.executable`; argument lists only, never a shell.
- [x] `resource.setrlimit` guarded by a Linux platform check (and off by default, see 7.2).
- [x] Pandoc detected via `shutil.which` (works with `pandoc.exe`).
- [x] Output filenames valid on Windows (reserved names, forbidden chars, length).
- [x] Dockerfile downloads keyed on `TARGETARCH`. (The amd64 image contains an x86-64 Pandoc binary.)
- [x] `torch` from the CPU index on Linux (avoids CUDA wheels on both amd64 and arm64). Verified in the lock (no `nvidia-*`, `triton` or `cuda-*` packages) and in the built amd64 and arm64 full images (`torch 2.15.0+cpu`, CUDA unavailable).
- [x] `.gitattributes` enforces LF for scripts/Dockerfile, CRLF for `.bat`/`.ps1`. (`tests/test_scripts.py` checks the resolved attributes.)
- [ ] Batch launchers use `%~dp0`, no PowerShell dependency. Written and statically checked; waiting for a run on Windows.
- [ ] Compose features compatible with Docker Desktop and Podman; no bind mounts. No bind mounts or volumes (verified). Docker Desktop on macOS verified; Docker Desktop on Windows and Podman not yet tried.
- [x] WSL2 memory documented for the full image (runbook troubleshooting).
- [x] Firewall implications documented for LAN mode (runbook and bundle README).
- [ ] amd64 image smoke-tested (emulated on M4 and native on Windows). Emulated on the M4: done, 20 of 20. Native Windows: pending.
