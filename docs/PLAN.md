# docmd: Implementation Plan

Companion to `docs/DESIGN.md`. Each phase is sized for one focused Claude Code session, ends in a working, tested state, and gets its own commit (or short-lived branch).

Development happens on macOS (M4). Windows/amd64 work is called out explicitly where it applies and is concentrated in Phase 5.

---

## How to use this plan with Claude Code

1. Put `DESIGN.md` and `PLAN.md` in `docs/`, and `CLAUDE.md` at the repo root. Claude Code reads `CLAUDE.md` automatically at the start of a session.
2. Work one phase per session. Start with a prompt like: *"Read docs/DESIGN.md and docs/PLAN.md. Propose how you'll implement Phase N before writing code."* Review the proposal, then let it implement.
3. At the end of each phase, have Claude run the phase's verification commands and tick the acceptance criteria in this file.
4. If an implementation decision diverges from the design, update `DESIGN.md` in the same commit so the docs stay authoritative.
5. Commit per phase: `git commit -m "phase N: <summary>"`.

---

## Prerequisites (macOS, once)

```bash
brew install uv pandoc git
# Container runtime: pick one
brew install --cask docker      # Docker Desktop
# or: brew install orbstack
# or: brew install colima docker docker-compose docker-buildx && colima start --cpu 4 --memory 8
```

If using Docker Desktop on the M4: Settings → General → enable "Use Rosetta for x86_64/amd64 emulation on Apple Silicon". This speeds up amd64 image builds and runs in Phase 5.

---

## Phase 0: Repository scaffold

**Goal:** an empty but correctly configured project.

Tasks:
- `uv init --package docmd`, Python pinned to 3.12 (`.python-version`).
- `src/docmd/` layout per DESIGN §4 with empty modules.
- Runtime deps: `fastapi`, `uvicorn[standard]`, `python-multipart`, `markitdown[pdf,docx,pptx,xlsx]` (verify extra names in the current MarkItDown README).
- Dev deps (dependency group): `pytest`, `httpx`, `ruff`, `python-docx`, `python-pptx`, `openpyxl`, `fpdf2`.
- `ruff` config in `pyproject.toml` (line length 100, sensible rule set).
- `.gitattributes` exactly as in DESIGN §11.3. **Windows/amd64:** this must exist before any scripts are committed.
- `.gitignore`, `.dockerignore` (exclude `.venv`, `.git`, `tests/`, `docs/`, `*.tar`).
- `.env.example` with every variable from DESIGN §5, commented.
- `src/docmd/__init__.py` with `__version__ = "0.1.0"`.

Verify:
```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run python -c "import docmd, markitdown; print(docmd.__version__)"
```

Acceptance:
- [x] `uv.lock` created (committed with the Phase 0 commit).
- [x] Lint passes on an empty project.
- [x] `.gitattributes` present and correct.

Notes: `ruff` excludes `docs/` (the design doc contains an illustrative Python snippet). `magika` (a MarkItDown dependency) has no dedicated linux-aarch64 wheel and relies on its `py3-none-any` wheel; confirm it works in the Phase 4 arm64 build.

---

## Phase 1: Core library (engines, validation, naming)

**Goal:** convert a file to Markdown from Python, with no web layer.

Tasks:
- `config.py`: frozen settings from env with defaults (DESIGN §5). Use `pathlib` and `tempfile` only.
- `engines/base.py`: `Engine` protocol, `EngineResult`, `ConversionError`.
- `engines/markitdown_engine.py`: local-file conversion, plugins disabled, no LLM/Azure features. Normalize image references to placeholders (DESIGN §6.2). Output UTF-8, LF, no BOM.
- `engines/pandoc_engine.py`: subprocess with an argument list; available via `shutil.which`.
- `engines/registry.py`: availability detection and "auto" routing table (DESIGN §6.3).
- `validation.py`: extension allowlist, magic bytes, OOXML `[Content_Types].xml` check, zip-bomb guard.
- `naming.py`: Windows-safe output names and in-zip de-duplication (DESIGN §8 filename note).
- `errors.py`: error codes and HTTP status mapping.
- `tests/make_fixtures.py` and committed fixtures: docx (headings, list, table), pptx (3 slides), xlsx (2 sheets), pdf (heading + paragraph + simple table), csv, html, odt (via pandoc in the generator if available, otherwise skip), plus corrupt, empty, renamed, and Unicode-named files.
- Tests: `test_naming.py`, `test_validation.py`, `test_engines.py` (content assertions, not golden output).

Verify:
```bash
uv run python tests/make_fixtures.py
uv run pytest -q
```

Acceptance:
- [x] Every fixture converts via its auto engine, or fails with the documented error code.
- [x] `naming.py` tests cover reserved names (`CON.docx` → safe), forbidden characters, trailing dots, length cap, and de-duplication.
- [x] Zip-bomb guard rejects an archive whose declared uncompressed size exceeds the limit.

Notes: `lxml` is capped below 6.2 via `[tool.uv] constraint-dependencies` because 6.2.0 breaks MarkItDown's DOCX pre-processing (see DESIGN §3). MarkItDown does not raise on a PDF that has a valid `%PDF-` header but a garbage body; it returns the raw text. Magic-byte validation catches renamed files but not this case.

---

## Phase 2: Worker, runner, and API

**Goal:** a working HTTP API with process isolation.

Tasks:
- `worker.py`: `python -m docmd.worker --engine E --input SRC --output DST`. Imports only the selected engine. JSON summary on stdout; JSON error on stderr; exit codes per DESIGN §7.2. `resource.setrlimit` behind a Linux check. **Windows/amd64:** the guard is mandatory.
- `runner.py`: asyncio semaphore (`DOCMD_MAX_CONCURRENT`), 30 s acquire timeout → `busy`, `asyncio.create_subprocess_exec(sys.executable, "-m", "docmd.worker", ...)`, `wait_for` timeout → kill and `timeout`.
- `api.py`: `/healthz`, `/api/info`, `/api/convert`, `/api/convert/batch`, `/api/bundle` exactly per DESIGN §8, including headers and `Content-Disposition` with `filename*`.
- Streamed upload with an enforced size limit; per-request temp dir always cleaned up.
- Optional HTTP Basic auth when both auth env vars are set (`/healthz` exempt), using constant-time comparison.
- Structured JSON logging (DESIGN §9.5).
- `main.py`: `create_app()` factory.
- Tests: `test_runner.py` (fake slow engine to prove timeout kill; concurrency limit), `test_api.py` (status codes, error shape, batch `_report.json`, bundle naming, auth on/off).

Verify:
```bash
uv run pytest -q
uv run uvicorn docmd.main:create_app --factory --port 8080
curl -s localhost:8080/api/info | python -m json.tool
curl -s -F file=@tests/fixtures/sample.docx localhost:8080/api/convert -o /tmp/out.md && head /tmp/out.md
```

Acceptance:
- [x] A conversion exceeding the timeout is killed and returns 504; no orphan processes remain (`ps` check).
- [x] An 80 MB upload is rejected with 413 before being fully written to disk.
- [x] Batch with one corrupt file returns 200 with the failure recorded in `_report.json`.
- [x] OpenAPI spec is served at `/openapi.json`. (`/docs` and `/redoc` are disabled; see the Phase 3 notes.)

Notes:
- Upload limits are enforced by a streaming parser (`uploads.py`), not `UploadFile`, which would spool the whole body to disk first. `tests/test_uploads.py` shows an 8 MB body cut off after about 17 of 128 chunks.
- The worker runs in its own process group (POSIX) and the runner kills the whole group, so a Pandoc grandchild cannot outlive a timeout. Tests cover timeout and client-disconnect cancellation.
- The worker memory cap was originally `RLIMIT_AS` at 2048 MB; Phase 4 measured it and replaced it. See the Phase 4 notes and DESIGN §7.2.
- Starlette's test client prints a deprecation warning suggesting `httpx2`. Harmless for now.

---

## Phase 3: Web UI

**Goal:** the single-page UI from DESIGN §10.

Tasks:
- `static/index.html`, `app.css`, `app.js`, served via `importlib.resources`.
- Visual tokens, light/dark via `prefers-color-scheme`, and typography exactly as DESIGN §10.3. Download Atkinson Hyperlegible Next and Atkinson Hyperlegible Mono `woff2` files into `static/fonts/` with their license file. No CDN references anywhere.
- Drop zone as a keyboard-operable control wrapping `<input type="file" multiple>`; accepted types from `/api/info`.
- Engine selector populated from `/api/info` (hide engines that aren't available).
- Per-file rows with status; sequential client-side conversion; per-file Download and Preview; "Download all as .zip" via `/api/bundle`; "Clear list".
- Raw Markdown preview in a monospace pane with "Copy Markdown" → "Copied".
- Error messages from DESIGN §10.4, mapped from API error codes.
- `aria-live` status region, visible focus, reduced-motion support, works at 360 px.

Verify (manual, in browser):
- Drop all fixtures at once; confirm per-row status, errors for corrupt/`.doc` files, and that the zip contains correctly named files.
- Toggle macOS appearance between light and dark.
- Tab through the whole page without a mouse.

Acceptance:
- [x] No network requests other than to the app itself (check the browser dev tools Network tab).
- [x] All error codes produce the documented plain-language message.
- [x] Downloaded filenames match `naming.py` rules.

Progress notes:
- Automated checks in `tests/test_ui.py` cover serving and traversal, security headers (also on 401), auth over `/`, no external URLs or unsafe DOM APIs in any static file, every element id the script uses, a message for every `ErrorCode`, the §10.3 colour tokens, and the font and licence files.
- Manual browser checks (Network tab, error messages, downloaded filenames, light/dark, keyboard tab-through, 360 px) were run by the project owner and passed. Some conversions produced weak Markdown; conversion quality is deferred to a later pass.
- **Layout revised after use (two panes):** the single-column page became two panes that fill the window, files on the left and the Markdown preview on the right, each scrolling on its own with a permanent scroll bar. **Download all as .zip** and **Clear list** moved to the top of the files pane so they never scroll out of view; both panes and the toolbar are always shown, with the buttons disabled when they have nothing to act on. DESIGN §10.2 describes it. Checked in Chrome on macOS (headless, driven over the debugging protocol, real files through the real page): 17 files and a 20-page report at 1440×900 and 1280×720 (the page does not scroll; the list and the preview do; the toolbar stays put when the list is scrolled to the bottom), light and dark, stacked at 700 px, and at 360 px with no horizontal overflow. Windows and other browsers were not part of this change.
- `/docs` and `/redoc` were disabled because they load Swagger UI from a CDN (offline guarantee). `/openapi.json` stays, and no route is exempt from the CSP.

---

## Phase 4: Container (arm64, local on the M4)

**Goal:** `docker compose up` runs the lite image on the Mac.

Tasks:
- Multi-stage `Dockerfile` per DESIGN §11.1 with `lite` target (the `full` target comes in Phase 6). Pin the Python base image and uv image versions.
- Pandoc stage that downloads the release tarball for `linux-${TARGETARCH}`. **Windows/amd64:** never hard-code `arm64`.
- Non-root user 10001, Python-based `HEALTHCHECK`.
- `compose.yaml` per DESIGN §11.2 (localhost-only port, read-only root, tmpfs, cap_drop, no-new-privileges, pids and memory limits). No volumes.
- `scripts/smoke.sh`: waits for `/healthz`, posts every fixture, reports pass/fail per file.

Verify:
```bash
docker compose build
docker compose up -d
docker compose ps            # healthy
./scripts/smoke.sh
docker image ls docmd        # record image size in DESIGN §11
docker compose down
```

Acceptance:
- [x] Container reports healthy and runs as UID 10001 (`docker compose exec docmd id`).
- [x] Smoke test passes for all valid fixtures.
- [x] The port is not reachable from another machine on the LAN by default.
- [x] Image size recorded.

Results (lite, linux/arm64, Docker Desktop on an M4):
- `docker compose ps` shows healthy; `id` gives `uid=10001(docmd)`; root filesystem is read-only; `/tmp` is a 1 GB `noexec` tmpfs; no `.env` file is needed. `scripts/smoke.sh` passes 20 of 20 checks (all 17 fixtures, batch, bundle, info).
- LAN: the port answers on `127.0.0.1` and does not answer on the Mac's LAN address (connection times out).
- No network needed: with `--network none --read-only --cap-drop ALL`, 11 of 11 valid fixtures convert.
- Image: 909 MB on disk, 201 MB compressed (Pandoc 174 MB, Python environment 351 MB). Latency about 0.6 s per MarkItDown conversion and 0.15 s per Pandoc conversion (DESIGN §7.3, §11).
- `init: true` added to compose: killing a timed-out worker's process group left 2 zombie processes with no init process and 0 with one.
- Resolved: `magika` runs fine on arm64 using its generic wheel.

Decided (worker memory cap): `RLIMIT_AS` measures address space, not memory in use. Real usage is about 150–170 MB, but address space is about 1.3 GB and scales with CPU count, and below about 1 GB the worker hangs instead of failing. Per-file results in the container (8 CPUs): `RLIMIT_AS` passes at 1536 MB and above, is flaky at 1024 MB (one hang) and hangs at 768 MB; `RLIMIT_DATA` passes at 1024 MB and fails cleanly at 512 MB and below. Chosen: no per-worker cap by default, with the container memory limit, timeout and pids limit as the guards; `DOCMD_WORKER_MEM_MB` is an opt-in `RLIMIT_DATA` cap; an unexpected SIGKILL maps to a memory message. Verified in the container: smoke test 20/20 with no cap; with the container limited to 140 MB the DOCX worker was OOM-killed, the response was 422 with the memory message, and the server kept serving. To revisit in Phase 5 with a Windows laptop's core count.

---

## Phase 5: Windows/amd64 portability

**Goal:** the same project runs on a Windows 11 x86-64 laptop.

Tasks:
- Build and run the amd64 image on the M4 under emulation:
  ```bash
  docker buildx build --platform linux/amd64 --target lite -t docmd:lite-amd64 --load .
  docker run --rm --platform linux/amd64 -p 127.0.0.1:8081:8080 docmd:lite-amd64
  DOCMD_PORT=8081 ./scripts/smoke.sh
  ```
- `scripts/build-image.sh` (args: platform, variant) and `scripts/export-image.sh` (`docker save` → `docmd-<variant>-<arch>.tar`).
- `scripts/smoke.ps1`: PowerShell equivalent of `smoke.sh` (for you, not end users).
- Launchers per DESIGN §12: `start-mac.command`, `stop-mac.command`, `start-windows.bat`, `stop-windows.bat`. Check executable bits on `.command` files (`git update-index --chmod=+x`).
- Release bundle script: zip of `compose.yaml`, `.env.example`, `scripts/` launchers, and the amd64 tar.
- `README.md` sections for end users: install Docker Desktop (or Podman Desktop), unzip, double-click start; troubleshooting (runtime not running, port in use, WSL2 memory, firewall prompt, Gatekeeper on macOS).
- Confirm `uv.lock` contains wheels for `win_amd64`, `manylinux` x86_64, and `manylinux` aarch64 for every native dependency (onnxruntime, lxml, pandas, etc.).

On a Windows 11 laptop (native amd64):
```bat
git clone <repo> && cd docmd
docker compose build
docker compose up -d
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
```
Then test the release bundle path separately on a clean machine: install Docker Desktop, unzip, double-click `start-windows.bat`.

Acceptance:
- [x] amd64 image passes the smoke test under emulation on the M4.
- [ ] amd64 image passes the smoke test natively on Windows 11.
- [ ] `start-windows.bat` works when double-clicked from Explorer, including when the image must be loaded from the tar.
- [ ] Downloaded `.md` and `.zip` files open correctly on Windows (Unicode names intact, readable in Notepad).
- [ ] Every item in DESIGN Appendix A ticked.

Progress notes:
- Done on the M4: `scripts/build-image.sh`, `export-image.sh`, `make-release.sh`, `smoke.ps1`, the four launchers, the bundle READMEs, and the end-user `README.md`. The amd64 image builds in about 24 s, contains an x86-64 Pandoc binary, imports `onnxruntime` and `magika`, has no `nvidia-*` packages, and passes `smoke.sh` 20 of 20 under emulation.
- Launchers on macOS were run for real: start, start again ("already running"), stop, a port conflict (plain message, exit 1), and the full release-bundle path (local image deleted, then the bundle's `Start docmd.command` loaded the tar, created `.env`, started and reached ready; smoke 20 of 20). The Windows bundle's amd64 tar was also loaded and run under compose on the M4 (smoke 20 of 20).
- Not executable here: the `.bat` files and `smoke.ps1` (no Windows or PowerShell on the Mac). `tests/test_scripts.py` checks them statically (ASCII only, every `goto` target exists, documented patterns, line-ending rules), which is a safety net, not a substitute for the checklist below.
- Changed from the plan: no port-in-use pre-check in the launchers (it would misfire on docmd's own container); the failure path gives a hint instead. Windows bundles also ship top-level `Start docmd.bat` and `Stop docmd.bat` so users do not have to open the `scripts` folder.

Windows 11 verification checklist (for whoever has the laptop; report any step that differs, with the exact message):

*A. From a source checkout (needs git and Docker Desktop)*
1. `git clone <repo>` and `cd docmd`. Check that `scripts\start-windows.bat` still has CRLF line endings (it should after checkout).
2. `docker compose build`, then `docker compose up -d`. `docker compose ps` should show `healthy`.
3. `powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1`. Every line should say PASS. This is the first time `smoke.ps1` runs anywhere, so syntax or quoting problems are possible; send any error text.
4. Open `http://localhost:8080`, drop everything from `tests\fixtures`, download a `.md` and "Download all as .zip". Check that `文書-тест.md` keeps its name, the zip opens in Explorer, and a `.md` is readable in Notepad.
5. `docker compose down`.

*B. Release bundle on a clean setup (Docker Desktop installed; no repo, no docmd image)*
1. Copy `docmd-0.1.0-windows-amd64.zip` over, right-click, Extract All.
2. Double-click `Start docmd` in Explorer. Note whether SmartScreen appears (More info, then Run anyway). Expect "Loading docmd..." once, then the browser opens at `http://localhost:8080`.
3. Double-click `Start docmd` again: it should say docmd is already running and open the browser.
4. Double-click `Stop docmd`: it should stop and the window should close by itself.
5. Quit Docker Desktop completely, then double-click `Start docmd`: it should start Docker Desktop and wait, or show the plain "Docker is not running" message.
6. Open `.env` in Notepad, set `DOCMD_PORT=8081`, start again: the browser should open on port 8081.
7. Check that no Windows Defender Firewall prompt appeared in the default (localhost-only) setup.
8. Record the time of the first conversion and, if possible, the number of CPU cores and the RAM given to WSL 2 (relevant to the memory-cap discussion in Phase 4).

---

## Phase 6: Full image (Docling + OCR)

**Goal:** an optional heavier variant for difficult and scanned PDFs.

Tasks:
- `engines/docling_engine.py`: PDF/DOCX/PPTX/HTML/image support, OCR enabled, no runtime downloads.
- `pyproject.toml`: optional `docling` extra. **Windows/amd64:** configure `torch` from the CPU-only PyTorch index for Linux using an explicit uv index and a `sys_platform == 'linux'` source marker; keep the default wheel on macOS.
- Dockerfile `full` target: install the extra, prefetch Docling models into `/opt/models` at build time (check the current Docling docs for the model prefetch command), set cache env vars to `/tmp`, and set `HF_HUB_OFFLINE=1`.
- Verify the full image works with `read_only: true`; adjust tmpfs size or env vars as needed and record any relaxations in DESIGN §9.3.
- `DOCMD_DEFAULT_PDF_ENGINE=docling` and `DOCMD_TIMEOUT_S=300` defaults in the full image.
- Add a scanned-PDF fixture (an image-only PDF) and a two-column PDF fixture.
- Measure per-conversion latency for both images and record it in DESIGN §7.3.

Verify:
```bash
DOCMD_VARIANT=full DOCMD_MEM_LIMIT=6g docker compose build
DOCMD_VARIANT=full DOCMD_MEM_LIMIT=6g docker compose up -d
./scripts/smoke.sh
docker image ls docmd
```
Then repeat the amd64 build from Phase 5 for the full target, confirming no CUDA libraries are present (`pip list` inside the image shows no `nvidia-*` packages).

Acceptance:
- [x] Scanned PDF produces readable text in the full image and a clear "no text found" warning in the lite image.
- [x] No outbound network traffic at runtime (test by running the container with networking restricted, or by watching the runtime's network stats).
- [x] amd64 full image contains no CUDA wheels.
- [x] Image sizes and latencies recorded.

Results (linux/arm64 on the M4, Docker Desktop, 8 CPUs; amd64 under emulation):
- **Image:** `docmd:full` is 3.58 GB on disk (arm64; 3.87 GB for amd64) against 909 MB for lite: the PyTorch CPU build and Docling's dependencies add about 2.3 GB, plus 398 MB of models. Builds take about 2 to 3 minutes. `torch` is `2.15.0+cpu` on both architectures, `torch.cuda.is_available()` is false, and neither image contains any `nvidia-*`, `triton` or `cuda-*` package. The amd64 image has an x86-64 Pandoc binary.
- **Models:** only layout, TableFormer ("accurate") and OCR are shipped, pruned from 730 MB to 398 MB after checking that all conversions and the 27 real-engine tests still pass. Licences (Apache-2.0, CDLA-Permissive-2.0, Apache-2.0) are recorded in `licenses/THIRD-PARTY-MODELS.md`, with the Apache text, and copied into the image at `/licenses`.
- **Smoke:** `smoke.sh` passes 24 of 24 on the full image (scanned PDF and PNG read by OCR, two-column order correct, table cells kept), 24 of 24 on the amd64 full image under emulation on the M4 (about 67 s for the whole run), and 23 of 23 on lite (scanned PDF gives an empty result with the warning, PNG is rejected as needing Docling). The smoke scripts read the variant from `/api/info`.
- **Hardening and privacy:** the full image runs with the read-only root, dropped capabilities and no-new-privileges unchanged, and all PDF, image, DOCX, PPTX and HTML fixtures convert with `--network none`. After two Docling timeouts there were no leftover worker processes and no zombies.
- **Latency and memory:** about 4.5 to 5.7 s for one page (mostly model loading), about 1.4 s per further page (20 pages: 33 s, all 20 tables found, against 1.3 s and none for MarkItDown). Peak memory was 1.4 GB (one page), 2.5 GB (20 pages) and 4.5 GB (two 20-page PDFs at once), inside the 6 GB limit; a third simultaneous request got a clean 503.
- **Findings along the way:** (1) `tool.uv.sources` ignores transitive dependencies, so `torch` and `torchvision` are listed in the `docling` extra for the CPU-index rule to apply; (2) the earlier assumption that arm64 PyTorch wheels are CPU-only was wrong, and the CPU index is needed on both Linux architectures; (3) the title of `sample.pdf` is tagged as a heading on macOS but not on Linux, so tests assert content only; (4) the optional worker memory cap breaks Docling at 2048 MB (it works at 4096 MB or with no cap), so the stale `DOCMD_WORKER_MEM_MB=2048` line in `.env.example` must be commented out: `make-release.sh` now does this in bundles, but the repository file still needs the fix; (5) an out-of-memory error is now reported as a memory problem, not as a damaged file.
- **Open:** OCR covers English (plus Chinese) only; other languages are not configured. Docling's layout and table models differ slightly between platforms, so exact Markdown is not stable across them. The persistent-worker follow-up (DESIGN section 13) is not needed at these latencies for two or three users.

---

## Phase 7: Hardening and handover

Tasks:
- Review error handling paths for leaked temp dirs (run a batch with failures and confirm `/tmp` is empty afterward).
- Run a concurrency test: three simultaneous batch uploads; confirm `busy` behavior and no crashes.
- Add an `X-Request-Id` header echoed from logs, to make user reports traceable.
- Final pass on `README.md` (end-user guide) and `DESIGN.md` (reflects what was built).
- Tag `v0.1.0`; build and export release bundles for macOS (arm64) and Windows (amd64).

Acceptance:
- [x] No temp files remain after any failure scenario.
- [ ] README lets a non-technical user go from zero to a converted file without help.
- [ ] Tagged release with both bundles.

Progress notes (Phase 7):
- **Request ids:** every response (success, error, 401, 404) carries `X-Request-Id` (12 random hex characters, or a sensible incoming value kept, so a proxy's id survives). It is the `request_id` in every log record, in `_report.json`, and shown in the UI as "Reference: ..." next to an error. A new `request_failed` log record covers requests that fail before any file is read. Tests check that the header id equals the log id and that failure logs hold no message text, filenames or content.
- **Temp files, in the real lite container:** after a batch mixing seven kinds of outcome, after five uploads abandoned mid-transfer, after three simultaneous 20-file batches, and after a 150-request flood, `/tmp` held no `docmd-*` directories, with no leftover worker processes and no zombies. (The two entries `.cache` and `.ses` existed before any request.) Timeout and out-of-memory paths were checked in earlier phases and again in the test suite (`test_no_temp_dirs_survive_success_or_any_failure`, `test_three_simultaneous_batches_with_contention_do_not_crash_or_leak`).
- **Concurrency:** three simultaneous 20-file batches converted all 60 files (about 24 s each). A flood of 150 simultaneous requests against 2 slots gave 80 successes and 70 clean 503 `busy` responses with `Retry-After`, the slowest waiting about 30 s, the server healthy afterwards and memory peaking at 448 MB of the 2 GB limit; one 503's id was found in the logs. In a batch, a file that cannot get a slot is recorded as `busy` in `_report.json` and does not fail the batch.
- **Settings file:** `tests/test_hardening.py` now guards the shipped `.env.example`: no active worker memory cap, every setting the app and compose read is documented, copying it does not change any default, localhost-only bind, and no auth or filename logging by default.
- **Docs:** DESIGN updated for what was built (status, inputs including images and OCR, request ids and the two log records, versioning and tags, future work including the lack of CI). README gained the Reference-code guidance. CLAUDE.md records the status and the gotchas.
- **Bundles built** with `scripts/make-release.sh`: `release/docmd-0.1.0-macos-arm64.zip` (about 190 MB) and `release/docmd-0.1.0-windows-amd64.zip` (about 205 MB). The macOS bundle was unzipped elsewhere, the local image deleted, and its `Start docmd.command` run: it loaded the tar, started, and the smoke test passed 23 of 23. Full-variant bundles are built on demand with `make-release.sh <windows|macos> full`.
- **Still to do:** (1) the README criterion needs someone who has not seen the project to follow it from zero; (2) the tag `v0.1.0` is created after the final commit; (3) the Windows 11 checklist from Phase 5 is still unrun, and the Windows bundle is the one to test with.

---

## Phase 8: CI/CD and deployment documentation

**Goal:** automated checks on every change, automated publishing of tested multi-architecture images to a registry, and step-by-step deployment and operations instructions for Windows and macOS.

Tasks and results:
- `.github/workflows/ci.yml`: lint and format (`ruff check`, `ruff format --check`, `uv lock --check`, `hadolint`, `shellcheck`, `actionlint`, compose validation), tests on Linux (required) and Windows (informational), and an image smoke test of the lite image.
- `.github/workflows/cd.yml`: on version tags or by hand, builds lite and full for amd64 and arm64 on native runners, tests each image, pushes untagged by digest, and creates the multi-architecture tags only after every job passed. Registry details come from repository variables and `release` environment secrets; nothing sensitive is in the repository.
- `scripts/ci-image-test.sh`: the image test used by CI and CD and runnable locally. `compose.yaml` gained `DOCMD_IMAGE_REPO` and `DOCMD_IMAGE_TAG` for running a published image. `.github/dependabot.yml` keeps the pinned actions current.
- `tests/test_workflows.py` guards the properties that matter (tested before pushed, tags only after all legs pass, no literal credentials, pinned actions, least privilege). The README gained a deployment guide, an operations guide and a CI/CD guide; DESIGN gained section 16.
- Fixed along the way: `shellcheck` at its default severity reported nine notes on the existing scripts (an `ls | head`, `A && B || C` patterns, two deliberate single-quoted strings); all are resolved and the tools are clean at their strictest settings.

Verification done locally: the three lint tools are clean; the CI test job passes in a fresh Ubuntu 24.04 amd64 container (321 passed, 10 skipped, with apt's Pandoc 3.1.3); `scripts/ci-image-test.sh` passes for lite and for full (including the offline OCR conversions); and the CD logic was replayed against a local registry for both architectures, producing three multi-architecture tags, followed by a deployment from that registry using only `compose.yaml`.

Acceptance:
- [x] CI covers Python lint, format check and coding-standard linting (plus Dockerfile, shell, workflow and compose checks).
- [x] CI runs the tests and a basic-functionality test of the built image.
- [x] CD builds the container images for both Apple-silicon Macs (`linux/arm64`) and Windows (`linux/amd64`), for both variants, and tests them before publishing.
- [x] Registry details are repository configuration (variables and environment secrets), not committed.
- [x] The workflows pass `actionlint`, and the release logic was replayed against a local registry.
- **First real CI run (GitHub):** (1) `astral-sh/setup-uv@v10` failed to resolve: that action publishes exact releases only, so it is pinned to `v10.4.0`; every action tag in both workflows was then checked against GitHub. (2) The first Windows test run gave 306 passed, 21 skipped and 14 failed, all from assumptions in the tests, none from the app: three tests expected Pandoc, which CI had installed only on Linux (they now skip when it is absent, and the Windows leg installs it with Chocolatey so `pandoc.exe` detection is exercised); three imported the POSIX-only `resource` module (they now use a stand-in module); eight ran `bash -n`, which on Windows is the WSL stub (skipped on Windows, shellcheck covers them on Linux); one concurrency test lost a log line because several processes appended to one shared file (each fake worker now writes one file per event, and the test also asserts that no event is missing). The whole suite also passes on macOS with Pandoc hidden and with `resource` un-importable, which reproduces those conditions. The Windows leg stays informational until it has been seen green.
- **CI staged, CD gated:** CI runs lint first and then the Linux tests, the Windows tests and the lite image test in parallel (all three `needs: lint`; they were briefly chained behind the Linux tests, which made every green run slower), so a lint failure skips the expensive jobs; GitHub's "Re-run failed jobs" covers flaky runners on the same commit. CD's `prepare` job requires a passing CI run on the tagged commit before it publishes (`scripts/require-ci-green.sh`, with `actions: read` on that job only). Checked locally: `actionlint` and `shellcheck` clean, the gate script against a fake `gh` in 17 cases, and tests that pin the job graph, the job names used by branch protection, and the permissions. The live behaviour (job skipping, `gh run list` against GitHub) needs a push to confirm.
- [x] A first real run on GitHub: set the variables and secrets, run CD as a dry run, then publish (docs/RUNBOOK.md section 4). This needs the repository and a Docker Hub token.
- [ ] The Windows 11 run of the deployment guide (Phase 5 checklist plus docs/RUNBOOK.md section 2.2), to be reported back by the maintainer.

**Docs split and starter download (after the first user-facing review):**
- Done: `README.md` is now the short non-technical page; everything technical moved to `docs/RUNBOOK.md`. Docker Hub image: `deneasta/docmd`.
- Done: `scripts/make-starter.sh` builds a ~20 KB starter zip (both OSes); the launchers pull the image when `.env` sets `DOCMD_IMAGE_REPO`; CD's `release` job attaches the zip to a GitHub Release on version tags. Guarded by `tests/test_scripts.py` and `tests/test_workflows.py`.
- [ ] Make the Docker Hub repository `deneasta/docmd` public, publish v0.1.0 (RUNBOOK 4.4, including creating its GitHub Release by hand), then follow the README from a clean Windows PC and a clean Mac as a non-technical user: the starter launchers' pull path is only statically tested until then.

**After the first release (starter zip published, started on a Mac):**
- Done and observed: the first CD run on GitHub finished successfully, publishing `deneasta/docmd` (lite and full, amd64 and arm64), and the starter zip, started from a different folder on the maintainer's Mac, pulled the image and ran. The `release` job's tag-only condition was confirmed (a manual run from `main` skips it).
- Done: `scripts/release-tag.sh` (`prepare <version>` on a branch, `tag` on `main` after the merge; never pushes `main`), covered by `tests/test_release_tag.py` against throwaway git repositories. Fixed on the way: the tests assumed the git default branch is `main` (CI runners use `master`).
- Done in code and tests: a lite-engine warning for PDFs whose pages hold little or no text (`engines/pdf_text.py`, found with a PDF whose text was drawn as shapes and converted to just a footer), and Docling markdown export with `escape_html=False` so `&` is no longer written as `&amp;`. [ ] Not yet seen on the real file: re-convert `commuter-ebike-shortlist.md.pdf` with lite (warning) and full (text read); the Docling tests need the models (`scripts/run-tests.sh docling --download-models`).
- Done in code and tests: UI rework. Newest conversion at the top, rows selectable (raw preview by default), and a right-hand bar with Copy Markdown, Preview (rendered by the self-written `static/markdown.js`, no raw HTML, safe links only) and Download. [ ] Not yet checked by eye in a browser (RUNBOOK 8.10); only source-level tests and the parser tests under Node exist.
- Done: `scripts/run-tests.sh` runs the tests in named stages (`lint`, `hooks`, `unit`, `ui`, `pdf`, `docling`, `image`) and RUNBOOK section 8 explains each step.
- Done: lint moved into git hooks. `.pre-commit-config.yaml` is the one definition of the lint rules: `ruff check`, `ruff format --check`, `uv lock --check` and `shellcheck` on commit; `hadolint`, `actionlint` and `docker compose config` (via `scripts/lint-docker.sh`, pinned images, fails when Docker is not running) on push. CI's lint job runs `pre-commit run --all-files` for both stages, since hooks can be bypassed; `run-tests.sh lint` and `hooks` do the same. Guarded by `tests/test_pre_commit_config.py` and `tests/test_run_tests_script.py`; RUNBOOK section 9 documents it. Run once per clone: `uvx pre-commit install`.
- [ ] Still open: the live CI run of the pre-commit lint job on the pull request, the Windows 11 run, a clean-machine check of the full variant, and the next release (`release-tag.sh`) with these changes.

---

## Effort estimate

| Phase | Rough effort with Claude Code |
|---|---|
| 0: Scaffold | < 1 hour |
| 1: Core library | 2–4 hours |
| 2: Worker, runner, API | 3–5 hours |
| 3: Web UI | 2–4 hours |
| 4: Container (arm64) | 1–2 hours |
| 5: Windows/amd64 | 2–4 hours (plus access to a Windows laptop) |
| 6: Full image | 3–6 hours (build times dominate) |
| 7: Hardening | 1–2 hours |

Phases 0–5 deliver a complete, portable lite service. Phase 6 is optional and can be deferred until someone actually needs scanned-PDF support.
