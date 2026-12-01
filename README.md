# docmd

Turn documents into Markdown. Drop PDF, Word, PowerPoint, Excel, HTML, CSV, JSON, XML or
text files into a web page and get clean Markdown back. It runs on your own computer as a
single container, so documents never leave the machine and nothing is sent to an outside
service.

Built for a very small group (two or three people). It also has a small HTTP API; the
machine-readable spec is served at `/openapi.json`.

## Using docmd (no technical knowledge needed)

You need **Docker Desktop** once: <https://www.docker.com/products/docker-desktop>.

1. Get the release bundle for your computer (a zip file) and unzip it.
2. Double-click **Start docmd** (`Start docmd.bat` on Windows, `Start docmd.command` on a Mac).
3. Your browser opens at <http://localhost:8080>. Drop documents on the page.
4. Double-click **Stop docmd** when you are done.

The first start takes a minute or two while the image loads.

### Troubleshooting

| Problem | What to do |
|---|---|
| "Docker is not running" | Open Docker Desktop and wait until it says the engine is running, then start docmd again. The launchers also try to open Docker for you. |
| The port is already in use | Edit `.env` in the docmd folder and change `DOCMD_PORT=8080` to another number such as `8081`. Open `http://localhost:8081`. If there is no `.env`, copy `.env.example` to `.env`. |
| Windows says "Windows protected your PC" | Click **More info**, then **Run anyway**. Windows does this for downloaded files. |
| macOS says the file is from an unidentified developer | Right-click the file, choose **Open**, then **Open**. This is needed once, for files that arrived by download or email. |
| Windows asks about the firewall | Only happens when docmd is shared with other computers. Allow **Private networks** only. |
| Large documents fail on Windows | Docker Desktop on Windows is limited by WSL 2 memory. Create or edit `%UserProfile%\.wslconfig` with `[wsl2]` and `memory=6GB`, then run `wsl --shutdown` and restart Docker Desktop. The default is enough for the standard ("lite") image. |
| A conversion fails | The row shows what went wrong and, for server errors, a **Reference** code. Send that code to whoever looks after docmd: it finds that request in the logs. To see the logs yourself, open a terminal in the docmd folder and run `docker compose logs`. |

### The full version (scanned documents and complex PDFs)

The standard ("lite") version reads text-based documents. The **full** version adds
[Docling](https://github.com/docling-project/docling): it reads scanned PDFs and images
(PNG, JPEG, TIFF) with OCR, keeps table structure and reading order in complex PDFs, and
uses it automatically for PDFs. It is several times larger and slower: expect seconds
per page rather than a fraction of a second, and it needs about 6 GB of memory.

To use it, set these two lines in `.env`, then start docmd again (it will build the full
image the first time, which takes a while and needs internet access once):

```
DOCMD_VARIANT=full
DOCMD_MEM_LIMIT=6g
```

On Windows, Docker Desktop must be allowed that much memory (see the WSL 2 note above).
OCR works for English text; other languages are not set up. The models are baked into the
image and nothing is downloaded when documents are converted. Their licences are in
`licenses/THIRD-PARTY-MODELS.md`.

### Sharing with other computers

By default docmd answers only on the computer it runs on. To share it on a trusted office
network, set `DOCMD_BIND_HOST=0.0.0.0` in `.env` **and** set both `DOCMD_AUTH_USER` and
`DOCMD_AUTH_PASSWORD`. Traffic is plain HTTP, so use this only on a network you trust.
Windows will ask whether to allow the connection the first time.

## Running from source

Requires Docker with Compose v2 (or Podman).

```bash
docker compose build
docker compose up -d        # open http://localhost:8080
./scripts/smoke.sh          # optional: converts every test fixture
docker compose down
```

`scripts/start-mac.command` and `scripts/start-windows.bat` do the same and open the
browser. Configuration lives in `.env` (copy it from `.env.example`); every setting is
described in `docs/DESIGN.md` section 5.

## Development

Python 3.12 with [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                                     # install dependencies
uv run pytest -q                                            # tests
uv run ruff check . && uv run ruff format .                 # lint and format
uv run uvicorn docmd.main:create_app --factory --port 8080  # run without a container
uv run python tests/make_fixtures.py                        # regenerate the test fixtures
```

The Docling engine is optional. To run its real-engine tests (they skip otherwise):

```bash
uv sync --extra docling                                          # installs Docling and PyTorch
uv run docling-tools models download layout tableformer rapidocr # about 400 MB, once
uv run pytest -q
```

Without the models, Docling reports itself unavailable and never downloads anything on its
own.

Release bundles (for someone without a build environment):

```bash
scripts/make-release.sh windows    # release/docmd-<version>-windows-amd64.zip
scripts/make-release.sh macos      # release/docmd-<version>-macos-arm64.zip
```

Other scripts: `scripts/build-image.sh <platform> <variant>` builds one image,
`scripts/export-image.sh <platform> <variant>` writes it to a tar file, and
`scripts/smoke.ps1` is the PowerShell version of the smoke test.

## Privacy and security

- No outbound network calls at runtime. Fonts and all UI assets are served from the app itself.
- Nothing is stored: each request uses a private temporary folder that is deleted afterwards.
- The container runs as a non-root user with a read-only filesystem and no extra capabilities.
- Document content is never logged. File names are logged only when `DOCMD_LOG_FILENAMES=true`.

## More

- `docs/DESIGN.md`: design, API, security model, decisions.
- `docs/PLAN.md`: phased plan with acceptance criteria and measured results.
- The fonts (Atkinson Hyperlegible Next and Mono) are licensed under the SIL Open Font
  License; the licence text is in `src/docmd/static/fonts/`.
