# syntax=docker/dockerfile:1
#
# docmd image. Targets: lite (default) and full (adds Docling: better PDF layout and
# tables, plus OCR; much larger).
#
#   docker compose build                     # native architecture
#   docker buildx build --platform linux/amd64 --target lite -t docmd:lite-amd64 --load .
#   DOCMD_VARIANT=full DOCMD_MEM_LIMIT=6g docker compose build
#
# Everything downloaded here is pinned, and architecture-specific artifacts are
# selected with TARGETARCH (set automatically by BuildKit: amd64 | arm64).
# Never hard-code an architecture: the dev machine is arm64, a Windows target is amd64.
#
# Upgrading a pin is deliberate: change it, rebuild, re-run `uv run pytest` and
# scripts/smoke.sh. Pins do not pick up security patches on their own.

ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.9

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS base

# ---------------------------------------------------------------------------
# Python dependencies, installed from the committed lockfile into /opt/venv.
FROM base AS deps-lite
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
WORKDIR /app

# Dependencies first, so editing source does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Then the project itself, non-editable so the image does not need /app at runtime.
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------------------
# Pandoc: the release binary for this image's architecture, checksum-verified.
FROM base AS pandoc
ARG TARGETARCH
ARG PANDOC_VERSION=3.14
ARG PANDOC_SHA256_AMD64=c5f4720cdefb3f7bdc5d07202ef579feef0d1370773c873804dd8fdaa8c4f1b8
ARG PANDOC_SHA256_ARM64=c692f3d78a415741bbbac4cdbbbe26fa7edca1f43d2301b982fbf4009cc8cf7f
RUN python - <<'PY'
import hashlib, io, os, tarfile, urllib.request

arch = os.environ["TARGETARCH"]
version = os.environ["PANDOC_VERSION"]
expected = {
    "amd64": os.environ["PANDOC_SHA256_AMD64"],
    "arm64": os.environ["PANDOC_SHA256_ARM64"],
}[arch]
url = f"https://github.com/jgm/pandoc/releases/download/{version}/pandoc-{version}-linux-{arch}.tar.gz"
data = urllib.request.urlopen(url, timeout=120).read()
digest = hashlib.sha256(data).hexdigest()
if digest != expected:
    raise SystemExit(f"pandoc {version} linux-{arch}: checksum mismatch ({digest})")
with tarfile.open(fileobj=io.BytesIO(data)) as tar:
    member = tar.getmember(f"pandoc-{version}/bin/pandoc")
    member.name = "pandoc"
    tar.extract(member, "/out", filter="data")
PY

# ---------------------------------------------------------------------------
# Full image only: the lite dependencies plus Docling. PyTorch comes from the CPU-only
# index (pyproject.toml), so no CUDA libraries are installed on either architecture.
FROM base AS deps-full
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra docling --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra docling --no-editable

# ---------------------------------------------------------------------------
# Full image only: models are fetched once, here, so nothing downloads at runtime.
# Only the layout, table and OCR models are needed; the rest of what the downloader
# fetches is removed (an ONNX copy of the layout model, the "fast" table model, PyTorch
# copies of the OCR models, and Hugging Face cache metadata). See licenses/.
FROM deps-full AS models
ENV HOME=/tmp
RUN /opt/venv/bin/docling-tools models download layout tableformer rapidocr \
        --output-dir /opt/models \
 && find /opt/models -name .cache -type d -prune -exec rm -rf {} + \
 && find /opt/models -type f \( -name '*.pth' -o -name '*.png' -o -name 'README.md' \
        -o -name '.git*' \) -delete \
 && rm -rf /opt/models/docling-project--docling-layout-heron-onnx \
           /opt/models/docling-project--docling-models/model_artifacts/tableformer/fast

# ---------------------------------------------------------------------------
# Everything the two variants share: the non-root user, Pandoc, environment, healthcheck.
FROM base AS runtime
RUN groupadd --system --gid 10001 docmd \
 && useradd --system --uid 10001 --gid 10001 --no-create-home \
            --home-dir /nonexistent --shell /usr/sbin/nologin docmd

COPY --from=pandoc /out/pandoc /usr/local/bin/pandoc

# The root filesystem is read-only at runtime (compose.yaml), so everything that
# writes goes to /tmp (a tmpfs) and bytecode was compiled at build time.
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    TMPDIR=/tmp \
    DOCMD_HOST=0.0.0.0

USER 10001:10001
EXPOSE 8080

# Python instead of curl, which the slim image does not ship.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"]

CMD ["uvicorn", "docmd.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]

# ---------------------------------------------------------------------------
FROM runtime AS lite
COPY --from=deps-lite /opt/venv /opt/venv

# ---------------------------------------------------------------------------
FROM runtime AS full
COPY --from=deps-full /opt/venv /opt/venv
COPY --from=models /opt/models /opt/models
COPY licenses /licenses

# Docling reads its models from DOCLING_ARTIFACTS_PATH. The offline flags make a missing
# model fail loudly instead of reaching for the network. Library caches go to /tmp
# because the root filesystem is read-only. The full image converts PDFs with Docling by
# default and allows longer, since each conversion loads the models.
ENV DOCLING_ARTIFACTS_PATH=/opt/models \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HOME=/tmp/huggingface \
    MPLCONFIGDIR=/tmp/matplotlib \
    DOCMD_DEFAULT_PDF_ENGINE=docling \
    DOCMD_TIMEOUT_S=300
