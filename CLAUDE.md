# CLAUDE.md

docmd converts documents (PDF, DOCX, PPTX, XLSX, HTML, CSV, …) to Markdown through a small web UI and HTTP API, run as a local container for 2–3 users.

- Design (authoritative): `docs/DESIGN.md`
- Phased plan with acceptance criteria: `docs/PLAN.md`

Work one phase at a time. Propose your approach before writing code, and tick acceptance criteria in `docs/PLAN.md` when done. If you diverge from the design, update `docs/DESIGN.md` in the same change.

## Environment

- Dev machine: macOS on Apple Silicon (M4). Containers build natively as `linux/arm64`.
- Second target: Windows 11 on x86-64, running `linux/amd64` containers via WSL2.
- Python 3.12, managed with `uv`. Never use bare `pip`; add dependencies with `uv add`.

## Commands

```bash
uv sync                                   # install deps
uv run pytest -q                          # tests
uv run ruff check . && uv run ruff format .
uv run uvicorn docmd.main:create_app --factory --port 8080   # run natively
uv run python tests/make_fixtures.py      # regenerate fixtures

docker compose build && docker compose up -d                  # run lite image
DOCMD_VARIANT=full DOCMD_MEM_LIMIT=6g docker compose up -d     # run full image
./scripts/smoke.sh                        # smoke-test a running instance
docker buildx build --platform linux/amd64 --target lite -t docmd:lite-amd64 --load .
```

## Rules

Portability (see DESIGN Appendix A):
- Use `pathlib` and `tempfile`; never hard-code `/tmp` or `/` separators.
- Spawn subprocesses with `sys.executable` and argument lists; never `shell=True`.
- Guard Linux-only APIs (e.g. `resource`) with a platform check.
- Output filenames must be valid on Windows; go through `docmd.naming`.
- Dockerfile downloads must select artifacts with `${TARGETARCH}`; never hard-code `arm64`.
- Keep `.gitattributes` line-ending rules intact; `.bat`/`.ps1` are CRLF, everything else LF.

Privacy and security:
- No outbound network calls at runtime. Do not enable MarkItDown plugins, LLM, or Azure features.
- Never log document content. Log filenames only when `DOCMD_LOG_FILENAMES=true`.
- No CDN references in the UI; all assets are self-hosted under `src/docmd/static/`.
- Keep the container non-root, read-only root filesystem, no volumes.

Code:
- Type hints throughout; `ruff` must pass.
- Tests assert on content (headings, table cells), not exact engine output.
- Error responses use the shared shape and codes in DESIGN §8.
