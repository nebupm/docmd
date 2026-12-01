#!/usr/bin/env bash
# docmd launcher for macOS: double-click to stop docmd.
set -u
cd "$(dirname "$0")/.." || exit 1
PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin"

if command -v docker >/dev/null 2>&1; then
  ENGINE=docker
elif command -v podman >/dev/null 2>&1; then
  ENGINE=podman
else
  echo "Docker isn't installed, so docmd isn't running."
  exit 0
fi

if ! $ENGINE info >/dev/null 2>&1; then
  echo "$ENGINE isn't running, so docmd isn't running either."
  exit 0
fi

if $ENGINE compose down; then
  echo
  echo "docmd has stopped. You can close this window."
else
  echo
  echo "docmd couldn't be stopped. The messages above say why."
  read -r -p "Press Return to close this window. " _ || true
  exit 1
fi
