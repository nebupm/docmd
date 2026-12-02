#!/usr/bin/env bash
# Build the "starter" download for a non-technical user: one small zip for Windows AND macOS.
#
#   scripts/make-starter.sh <image> [version] [lite|full]
#   scripts/make-starter.sh docker.io/deneasta/docmd 0.1.0   # -> release/docmd-0.1.0-starter.zip
#
# Unlike make-release.sh it holds no image. The launchers download it from the registry the
# first time (compose.yaml reads DOCMD_IMAGE_REPO and DOCMD_IMAGE_TAG from the .env file in
# the zip), so the zip is a few kilobytes, works on every computer Docker supports, and a
# release tag such as 0.1.0-lite pins the exact version the user gets.
#
# Contents: compose.yaml, .env (image and tag set), .env.example, both sets of launchers,
# "Start docmd" / "Stop docmd" shortcuts for each OS, and README.txt.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${1:-}"
if [[ -z "$IMAGE" || ! "$IMAGE" =~ ^[a-z0-9.:_/-]+$ ]]; then
  echo "Usage: scripts/make-starter.sh <image, e.g. docker.io/deneasta/docmd> [version] [lite|full]" >&2
  exit 2
fi
VERSION="${2:-$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -1)}"
VARIANT="${3:-lite}"
case "$VARIANT" in lite | full) ;; *) echo "Variant must be lite or full" >&2; exit 2 ;; esac
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version must look like 0.1.0" >&2; exit 2; }

NAME="docmd-${VERSION}-starter"
[[ "$VARIANT" == lite ]] || NAME="${NAME}-${VARIANT}"
STAGE="release/stage/${NAME}"
MEMORY=2g
[[ "$VARIANT" == full ]] && MEMORY=6g

rm -rf "$STAGE"
mkdir -p "$STAGE/scripts" release
cp compose.yaml "$STAGE/"

# Same adjustments as the offline bundle (see make-release.sh), plus the image to download.
sed -e "s/^DOCMD_VARIANT=.*/DOCMD_VARIANT=${VARIANT}/" \
    -e "s/^DOCMD_MEM_LIMIT=.*/DOCMD_MEM_LIMIT=${MEMORY}/" \
    -e "s/^DOCMD_WORKER_MEM_MB=/# DOCMD_WORKER_MEM_MB=/" \
    .env.example >"$STAGE/.env.example"
{
  cat "$STAGE/.env.example"
  printf '\n# Where the launcher downloads docmd from, and which release (a version stays the same\n'
  printf '# until you choose to change it here).\n'
  printf 'DOCMD_IMAGE_REPO=%s\nDOCMD_IMAGE_TAG=%s-%s\n' "$IMAGE" "$VERSION" "$VARIANT"
} >"$STAGE/.env"

# Windows batch files must be CRLF; normalise explicitly instead of trusting .gitattributes.
to_crlf() { sed -e 's/\r$//' -e 's/$/\r/' "$1" >"$2"; }

for f in start-windows.bat stop-windows.bat; do to_crlf "scripts/$f" "$STAGE/scripts/$f"; done
printf '@echo off\r\ncall "%%~dp0scripts\\start-windows.bat"\r\n' >"$STAGE/Start docmd.bat"
printf '@echo off\r\ncall "%%~dp0scripts\\stop-windows.bat"\r\n' >"$STAGE/Stop docmd.bat"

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

to_crlf scripts/release-readme-starter.txt "$STAGE/README.txt"
if [[ "$VARIANT" == full ]]; then
  {
    printf '\r\nTHE FULL VERSION\r\n----------------\r\n'
    printf 'This download is set up for the full version of docmd. It also reads scanned PDFs\r\n'
    printf 'and images using OCR. The first start downloads about 4 GB, it is slower (seconds\r\n'
    printf 'per page) and it needs about 6 GB of memory, so Docker Desktop must be allowed at\r\n'
    printf 'least that much.\r\n'
  } >>"$STAGE/README.txt"
fi

rm -f "release/${NAME}.zip"
(cd release/stage && zip -q -r -X "../${NAME}.zip" "${NAME}")
echo "Created release/${NAME}.zip ($(du -h "release/${NAME}.zip" | cut -f1))"
