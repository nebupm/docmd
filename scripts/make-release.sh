#!/usr/bin/env bash
# Build a release bundle for a non-technical user: one zip they unpack and double-click.
#
#   scripts/make-release.sh windows [lite]    # -> release/docmd-<version>-windows-amd64.zip
#   scripts/make-release.sh macos [lite]      # -> release/docmd-<version>-macos-arm64.zip
#   scripts/make-release.sh windows full      # -> release/docmd-<version>-windows-amd64-full.zip
#
# Contents: compose.yaml, .env.example, the launchers, the image tar, README.txt, and
# "Start docmd" / "Stop docmd" shortcuts at the top level.
set -euo pipefail
cd "$(dirname "$0")/.."

TARGET="${1:-}"
VARIANT="${2:-lite}"
case "$TARGET" in
  windows) PLATFORM=linux/amd64; OS=windows ;;
  macos) PLATFORM=linux/arm64; OS=macos ;;
  *) echo "Usage: scripts/make-release.sh <windows|macos> [lite|full]" >&2; exit 2 ;;
esac
ARCH="${PLATFORM##*/}"
VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -1)"
NAME="docmd-${VERSION}-${OS}-${ARCH}"
[[ "$VARIANT" == lite ]] || NAME="${NAME}-${VARIANT}"
STAGE="release/stage/${NAME}"

./scripts/export-image.sh "$PLATFORM" "$VARIANT"

rm -rf "$STAGE"
mkdir -p "$STAGE/scripts"
cp compose.yaml .env.example "$STAGE/"
cp "release/docmd-${VARIANT}-${ARCH}.tar" "$STAGE/"

# Adjust the staged settings file (the repository copy is left alone):
#  - select the variant being shipped, with enough memory for it (DESIGN 7.3);
#  - make sure no stale active worker memory cap is carried over. The cap is opt-in and
#    must stay off by default (DESIGN 7.2); a 2048 MB cap breaks the full image.
MEMORY=2g
[[ "$VARIANT" == full ]] && MEMORY=6g
sed -e "s/^DOCMD_VARIANT=.*/DOCMD_VARIANT=${VARIANT}/" \
    -e "s/^DOCMD_MEM_LIMIT=.*/DOCMD_MEM_LIMIT=${MEMORY}/" \
    -e "s/^DOCMD_WORKER_MEM_MB=/# DOCMD_WORKER_MEM_MB=/" \
    "$STAGE/.env.example" >"$STAGE/.env.example.tmp"
mv "$STAGE/.env.example.tmp" "$STAGE/.env.example"

# Windows batch files must be CRLF (cmd.exe mis-parses labels in LF-only files). The
# working tree may hold LF, so normalise explicitly instead of trusting .gitattributes.
to_crlf() { sed -e 's/\r$//' -e 's/$/\r/' "$1" >"$2"; }

if [[ "$OS" == windows ]]; then
  for f in start-windows.bat stop-windows.bat; do to_crlf "scripts/$f" "$STAGE/scripts/$f"; done
  printf '@echo off\r\ncall "%%~dp0scripts\\start-windows.bat"\r\n' >"$STAGE/Start docmd.bat"
  printf '@echo off\r\ncall "%%~dp0scripts\\stop-windows.bat"\r\n' >"$STAGE/Stop docmd.bat"
  to_crlf scripts/release-readme-windows.txt "$STAGE/README.txt"
else
  for f in start-mac.command stop-mac.command; do
    cp "scripts/$f" "$STAGE/scripts/$f"
    chmod +x "$STAGE/scripts/$f"
  done
  # The single quotes are deliberate: $(dirname "$0") must reach the wrapper unexpanded.
  # shellcheck disable=SC2016
  printf '#!/bin/sh\nexec "$(dirname "$0")/scripts/start-mac.command"\n' >"$STAGE/Start docmd.command"
  # shellcheck disable=SC2016
  printf '#!/bin/sh\nexec "$(dirname "$0")/scripts/stop-mac.command"\n' >"$STAGE/Stop docmd.command"
  chmod +x "$STAGE/Start docmd.command" "$STAGE/Stop docmd.command"
  cp scripts/release-readme-macos.txt "$STAGE/README.txt"
fi

if [[ "$VARIANT" == full ]]; then
  {
    printf '\n\nTHE FULL VERSION\n----------------\n'
    printf 'This bundle contains the full version of docmd. It also reads scanned PDFs and\n'
    printf 'images (PNG, JPEG, TIFF) using OCR, and keeps tables and reading order in complex\n'
    printf 'PDFs. It is slower (seconds per page) and needs about 6 GB of memory, so Docker\n'
    printf 'Desktop must be allowed at least that much. It is already selected in the settings.\n'
  } >>"$STAGE/README.txt"
  if [[ "$OS" == windows ]]; then  # keep the whole file CRLF for Notepad
    to_crlf "$STAGE/README.txt" "$STAGE/README.tmp" && mv "$STAGE/README.tmp" "$STAGE/README.txt"
  fi
fi

rm -f "release/${NAME}.zip"
(cd release/stage && zip -q -r -X "../${NAME}.zip" "${NAME}")
echo "Created release/${NAME}.zip ($(du -h "release/${NAME}.zip" | cut -f1))"
