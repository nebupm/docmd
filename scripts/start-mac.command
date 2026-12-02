#!/usr/bin/env bash
# docmd launcher for macOS: double-click to start docmd and open it in the browser.
#
# What it does, in order:
#   1. makes sure Docker (or Podman) is installed, and starts Docker Desktop if it is not running
#   2. creates .env from .env.example if there is no .env yet
#   3. gets the docmd image: downloads it from the registry when .env names one
#      (DOCMD_IMAGE_REPO), else loads the bundled .tar file, else builds it from source
#   4. starts the container, waits until it answers, then opens the browser
#
# Set DOCMD_NO_BROWSER=1 to skip opening the browser (used for testing).
set -u
cd "$(dirname "$0")/.." || exit 1
# A Finder-launched Terminal may not have the usual tool locations on its PATH.
PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin"

pause_and_exit() {
  printf '\n'
  read -r -p "Press Return to close this window. " _ || true
  exit "${1:-1}"
}
fail() {
  printf '\n%s\n' "$1"
  pause_and_exit 1
}

# Read NAME=value from .env, ignoring quotes, spaces and carriage returns.
env_value() {
  local value=""
  if [ -f .env ]; then
    value="$(grep -E "^$1=" .env | tail -1 | cut -d= -f2- | tr -d "\r\"' ")"
  fi
  printf '%s' "${value:-$2}"
}

open_browser() {
  local url="http://localhost:${PORT}"
  printf '\ndocmd is running at %s\n' "$url"
  if [ -z "${DOCMD_NO_BROWSER:-}" ]; then
    open "$url"
  fi
}

# 1. Container runtime ----------------------------------------------------------------
if command -v docker >/dev/null 2>&1; then
  ENGINE=docker
elif command -v podman >/dev/null 2>&1; then
  ENGINE=podman
else
  fail "docmd needs Docker Desktop, and it isn't installed.
Install it from https://www.docker.com/products/docker-desktop, open it once,
then double-click this file again."
fi
COMPOSE="$ENGINE compose"

if ! $ENGINE info >/dev/null 2>&1; then
  if [ "$ENGINE" = docker ] && [ -d /Applications/Docker.app ]; then
    echo "Starting Docker Desktop. This can take a minute..."
    open -a Docker
    for _ in $(seq 1 60); do
      $ENGINE info >/dev/null 2>&1 && break
      sleep 2
    done
  fi
  $ENGINE info >/dev/null 2>&1 || fail "$ENGINE isn't running.
Open Docker Desktop, wait until it says the engine is running,
then double-click this file again."
fi

# 2. Settings ---------------------------------------------------------------------------
if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
fi
PORT="$(env_value DOCMD_PORT 8080)"
VARIANT="$(env_value DOCMD_VARIANT lite)"
REPO="$(env_value DOCMD_IMAGE_REPO "")"
TAG="$(env_value DOCMD_IMAGE_TAG "$VARIANT")"

# Already running: just open the browser.
if [ -n "$($COMPOSE ps --status running -q 2>/dev/null)" ]; then
  echo "docmd is already running."
  open_browser
  exit 0
fi

# 3. Image -------------------------------------------------------------------------------
if [ -n "$REPO" ]; then
  # Starter download: the image comes from the registry (the same name compose.yaml uses).
  if ! $ENGINE image inspect "${REPO}:${TAG}" >/dev/null 2>&1; then
    echo "Downloading docmd (${REPO}:${TAG}). This happens once and can take a few minutes..."
    $COMPOSE pull || fail "docmd couldn't be downloaded. Check that this computer is online,
then double-click this file again. The messages above say more."
  fi
elif ! $ENGINE image inspect "docmd:${VARIANT}" >/dev/null 2>&1; then
  TAR=""
  for candidate in "docmd-${VARIANT}"-*.tar; do
    if [ -f "$candidate" ]; then TAR="$candidate"; break; fi
  done
  if [ -n "$TAR" ]; then
    echo "Loading docmd. This happens once and can take a minute..."
    $ENGINE load -i "$TAR" || fail "The docmd image file couldn't be loaded. Try downloading the bundle again."
  elif [ -f Dockerfile ]; then
    echo "Building docmd from source. This can take several minutes..."
    $COMPOSE build || fail "docmd couldn't be built. The messages above say why."
  else
    fail "The docmd image file (docmd-${VARIANT}-*.tar) is missing.
Unzip the whole bundle and keep its files together, then double-click this file again."
  fi
fi

# 4. Start ----------------------------------------------------------------------------------
echo "Starting docmd..."
$COMPOSE up -d --no-build || fail "docmd couldn't start. If the messages above mention a port,
another program is using it: open the file named .env, change DOCMD_PORT to another
number such as 8081, and double-click this file again."

printf 'Waiting for docmd to be ready '
for _ in $(seq 1 60); do
  if curl -sf -o /dev/null "http://127.0.0.1:${PORT}/healthz"; then
    printf ' ready\n'
    open_browser
    echo "You can close this window. To stop docmd, double-click Stop docmd."
    exit 0
  fi
  printf '.'
  sleep 1
done

fail "docmd started but is not answering on port ${PORT}.
To see why, open Terminal in this folder and run: $COMPOSE logs"
