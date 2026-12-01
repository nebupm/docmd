#!/usr/bin/env bash
# Build a release bundle for a non-technical user: one zip they unpack and double-click.
#
#   scripts/make-release.sh windows [lite]    # -> release/docmd-<version>-windows-amd64.zip
#   scripts/make-release.sh macos [lite]      # -> release/docmd-<version>-macos-arm64.zip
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
STAGE="release/stage/${NAME}"

./scripts/export-image.sh "$PLATFORM" "$VARIANT"

rm -rf "$STAGE"
mkdir -p "$STAGE/scripts"
cp compose.yaml .env.example "$STAGE/"
cp "release/docmd-${VARIANT}-${ARCH}.tar" "$STAGE/"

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
  printf '#!/bin/sh\nexec "$(dirname "$0")/scripts/start-mac.command"\n' >"$STAGE/Start docmd.command"
  printf '#!/bin/sh\nexec "$(dirname "$0")/scripts/stop-mac.command"\n' >"$STAGE/Stop docmd.command"
  chmod +x "$STAGE/Start docmd.command" "$STAGE/Stop docmd.command"
  cp scripts/release-readme-macos.txt "$STAGE/README.txt"
fi

rm -f "release/${NAME}.zip"
(cd release/stage && zip -q -r -X "../${NAME}.zip" "${NAME}")
echo "Created release/${NAME}.zip ($(du -h "release/${NAME}.zip" | cut -f1))"
