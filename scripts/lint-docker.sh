#!/usr/bin/env bash
# Lint checks that run in Docker, with the tool images pinned here in one place.
#
#   scripts/lint-docker.sh hadolint     # the Dockerfile
#   scripts/lint-docker.sh actionlint   # the GitHub Actions workflows
#   scripts/lint-docker.sh compose      # compose.yaml is valid
#
# Used by the push-stage hooks in .pre-commit-config.yaml (and so by CI). It needs Docker to be
# running: if it is not, the check FAILS with a message instead of passing by doing nothing. To
# push anyway, skip that one hook, e.g.  SKIP=hadolint git push  (CI still runs it).
set -euo pipefail
cd "$(dirname "$0")/.."

HADOLINT_IMAGE="hadolint/hadolint:v2.15.1"
ACTIONLINT_IMAGE="rhysd/actionlint:1.7.12"

CHECK="${1:-}"
case "$CHECK" in
  hadolint | actionlint | compose) ;;
  *)
    echo "Usage: scripts/lint-docker.sh <hadolint|actionlint|compose>" >&2
    exit 2
    ;;
esac

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed, so the $CHECK check cannot run." >&2
  echo "Install Docker Desktop, or skip this hook once with: SKIP=$CHECK git push" >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running, so the $CHECK check cannot run." >&2
  echo "Start Docker Desktop, or skip this hook once with: SKIP=$CHECK git push" >&2
  exit 1
fi

case "$CHECK" in
  hadolint) docker run --rm -i "$HADOLINT_IMAGE" hadolint - <Dockerfile ;;
  actionlint) docker run --rm -v "$PWD:/repo" -w /repo "$ACTIONLINT_IMAGE" -color ;;
  compose) docker compose config -q ;;
esac
