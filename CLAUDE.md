# CLAUDE.md

docmd converts documents (PDF, DOCX, PPTX, XLSX, HTML, CSV, …) to Markdown through a small web UI and HTTP API, run as a local container for 2–3 users.

- Design (authoritative): `docs/DESIGN.md`
- Phased plan with acceptance criteria: `docs/PLAN.md`

Status: all phases (0-7) are implemented; see `docs/PLAN.md` for what was measured and what is still pending (the Windows 11 run). For changes, propose your approach before writing code, tick acceptance criteria in `docs/PLAN.md` when done, and if you diverge from the design update `docs/DESIGN.md` in the same change.

## Environment

- Dev machine: macOS on Apple Silicon (M4). Containers build natively as `linux/arm64`.
- Second target: Windows 11 on x86-64, running `linux/amd64` containers via WSL2.
- Python 3.12, managed with `uv`. Never use bare `pip`; add dependencies with `uv add`.

## Commands

```bash
uv sync                                   # install deps
uv run pytest -q                          # tests
uvx pre-commit install                    # once per clone: lint hooks on commit (fast) and push (Docker); rules live in .pre-commit-config.yaml, CI runs the same file
scripts/run-tests.sh [stage...]            # staged runner (lint hooks unit ui pdf docling image); no stage lists them; see docs/RUNBOOK.md section 8
uv run ruff check . && uv run ruff format .
uv run uvicorn docmd.main:create_app --factory --port 8080   # run natively
uv run python tests/make_fixtures.py      # regenerate fixtures

docker compose build && docker compose up -d                  # run lite image
DOCMD_VARIANT=full DOCMD_MEM_LIMIT=6g docker compose up -d     # run full image
./scripts/smoke.sh                        # smoke-test a running instance
scripts/build-image.sh linux/amd64 lite  # build for another platform (tagged docmd:lite-amd64)
scripts/make-release.sh windows|macos [full]   # release zip into release/ (git-ignored)
scripts/release-tag.sh prepare 0.1.1     # on a branch: bump version, uv lock, commit, push the branch (never main)
scripts/release-tag.sh tag               # on main after the PR merged: tag it, push the tag (starts CD)

# Docling (the full image's engine) is optional locally; its real-engine tests skip without it:
uv sync --extra docling && uv run docling-tools models download layout tableformer rapidocr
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

CI/CD (DESIGN section 16, docs/RUNBOOK.md section 4): `.github/workflows/ci.yml` runs lint, tests and a lite image smoke test; `cd.yml` builds, tests and publishes lite and full for linux/amd64 and linux/arm64 (there are no macOS or Windows images: Mac = arm64, Windows = amd64 via WSL 2). Before pushing, run what CI runs: `uv run ruff check . && uv run ruff format --check .`, `uv run pytest -q`, `scripts/ci-image-test.sh lite`. `README.md` is the short, non-technical user page (download the starter zip, start, convert); everything technical lives in `docs/RUNBOOK.md`. The `release` job in `cd.yml` attaches `scripts/make-starter.sh`'s zip to a GitHub Release (the only job with `contents: write`). Registry details are GitHub variables and `release`-environment secrets, never in the repo. Do not weaken the guarantees `tests/test_workflows.py` checks (test before push, tags only after every build passed, no literal credentials, actions pinned).

Gotchas learned the hard way (details in DESIGN and PLAN):
- `lxml` is capped below 6.2 in `pyproject.toml`: 6.2.0 breaks MarkItDown's DOCX handling.
- `torch`/`torchvision` come from the CPU-only index on Linux (both arm64 and amd64 default wheels pull CUDA). `tool.uv.sources` only applies to direct dependencies, which is why the `docling` extra lists them.
- The per-worker memory cap (`DOCMD_WORKER_MEM_MB`) is opt-in and must stay off by default and off in `.env.example` (`tests/test_hardening.py` checks this). A 2048 MB cap breaks Docling, and `RLIMIT_AS` was rejected because it hangs.
- The container needs `init: true`: killing a timed-out worker's process group leaves its Pandoc child to PID 1, which must reap it.
- Windows `.bat` files cannot be run on the dev Mac; `tests/test_scripts.py` is only a static safety net, and the checklist in `docs/PLAN.md` is the real test.
- A project hook in `.claude/settings.json` (git-ignored by the user's global rules) runs `ruff format` and `ruff check --fix` after each edit to a Python file.

Code:
- Type hints throughout; `ruff` must pass.
- Tests assert on content (headings, table cells), not exact engine output.
- Error responses use the shared shape and codes in DESIGN §8.
