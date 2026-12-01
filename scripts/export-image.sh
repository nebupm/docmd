#!/usr/bin/env bash
# Export the docmd image as a tar file, for machines that cannot build it.
#
#   scripts/export-image.sh linux/amd64 lite     # -> release/docmd-lite-amd64.tar
#
# On the target machine the launcher runs `docker load -i <tar>`.
#
# This writes the tar straight from the builder (--output type=docker) instead of
# `--load` followed by `docker save`. The tar carries the tag compose expects
# (docmd:<variant>), and nothing is loaded locally, so the image already on this
# machine (for example the arm64 docmd:lite) is never replaced.
set -euo pipefail
cd "$(dirname "$0")/.."

PLATFORM="${1:-}"
VARIANT="${2:-lite}"
if [[ -z "$PLATFORM" ]]; then
  echo "Usage: scripts/export-image.sh <linux/amd64|linux/arm64> [lite|full]" >&2
  exit 2
fi
case "$PLATFORM" in
  linux/amd64 | linux/arm64) ;;
  *) echo "Platform must be linux/amd64 or linux/arm64, got: $PLATFORM" >&2; exit 2 ;;
esac
case "$VARIANT" in
  lite | full) ;;
  *) echo "Variant must be lite or full, got: $VARIANT" >&2; exit 2 ;;
esac

ARCH="${PLATFORM##*/}"
OUT="release/docmd-${VARIANT}-${ARCH}.tar"
mkdir -p release

docker buildx build --platform "$PLATFORM" --target "$VARIANT" \
  --output "type=docker,name=docmd:${VARIANT},dest=${OUT}" .

echo "Exported $OUT ($(du -h "$OUT" | cut -f1))"
