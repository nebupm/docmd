#!/usr/bin/env bash
# Build the docmd image for one platform and load it into the local image store.
#
#   scripts/build-image.sh                      # native platform, lite
#   scripts/build-image.sh linux/amd64 lite     # for a Windows (x86-64) machine
#   scripts/build-image.sh linux/arm64 full
#
# The image is tagged docmd:<variant>-<arch> (for example docmd:lite-amd64) so an
# image for another architecture never replaces the one compose uses (docmd:lite).
set -euo pipefail
cd "$(dirname "$0")/.."

PLATFORM="${1:-}"
VARIANT="${2:-lite}"

if [[ -z "$PLATFORM" ]]; then
  case "$(uname -m)" in
    arm64 | aarch64) PLATFORM=linux/arm64 ;;
    *) PLATFORM=linux/amd64 ;;
  esac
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
TAG="docmd:${VARIANT}-${ARCH}"

docker buildx build --platform "$PLATFORM" --target "$VARIANT" -t "$TAG" --load .
echo "Built $TAG"
