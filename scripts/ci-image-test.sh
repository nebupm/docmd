#!/usr/bin/env bash
# Test a built docmd image the way CI/CD does, and the way you can on your own machine.
#
#   scripts/ci-image-test.sh lite      # needs the image docmd:lite (e.g. docker compose build)
#   scripts/ci-image-test.sh full      # needs docmd:full
#
# It starts the image through compose.yaml (so the real hardening settings are exercised),
# waits for it to be healthy, checks the container is locked down, runs the smoke test
# against it, and always tears everything down. For the full image it also converts the
# OCR fixtures with networking switched off, to prove nothing is fetched at run time.
#
# It uses its own compose project name and port, so a docmd you already have running on
# the default port is left alone. Exit status 0 means every check passed.
set -euo pipefail
cd "$(dirname "$0")/.."

VARIANT="${1:-}"
case "$VARIANT" in
  lite) MEMORY=2g ;;
  full) MEMORY=6g ;;
  *) echo "Usage: scripts/ci-image-test.sh <lite|full>" >&2; exit 2 ;;
esac

PROJECT="docmd-citest"
export DOCMD_VARIANT="$VARIANT"
export DOCMD_MEM_LIMIT="$MEMORY"
export DOCMD_PORT="${DOCMD_CITEST_PORT:-18080}"
export DOCMD_BIND_HOST=127.0.0.1
compose() { docker compose -p "$PROJECT" "$@"; }

teardown() {
  status=$?
  if [[ "$status" -ne 0 ]]; then
    echo
    echo "---- container logs (last 100 lines) ----"
    compose logs --no-color --tail 100 || true
  fi
  compose down --remove-orphans >/dev/null 2>&1 || true
  exit "$status"
}
trap teardown EXIT

step() { printf '\n== %s\n' "$1"; }
ok() { printf '  ok  %s\n' "$1"; }
bad() { printf '  FAIL  %s\n' "$1"; exit 1; }
# check <description> <actual> <expected-glob>: passes when actual matches the pattern.
check() {
  # shellcheck disable=SC2254  # the pattern is meant to be a glob
  case "$2" in
    $3) ok "$1" ;;
    *) bad "$1 (got: $2)" ;;
  esac
}

step "image docmd:${VARIANT} is present"
docker image inspect "docmd:${VARIANT}" >/dev/null 2>&1 || bad "docmd:${VARIANT} not found: build or load it first"
ok "docmd:${VARIANT} ($(docker image inspect "docmd:${VARIANT}" --format '{{.Os}}/{{.Architecture}}'))"

step "start through compose.yaml and wait for healthy"
compose up -d --no-build
for _ in $(seq 1 60); do
  [[ "$(compose ps --format '{{.Health}}' 2>/dev/null)" == healthy ]] && break
  sleep 2
done
[[ "$(compose ps --format '{{.Health}}' 2>/dev/null)" == healthy ]] || bad "container did not become healthy within 2 minutes"
ok "healthy"

step "container is locked down"
CID="$(compose ps -q docmd)"
check "runs as UID 10001" "$(compose exec -T docmd id -u)" 10001
check "read-only root filesystem" "$(docker inspect "$CID" --format '{{.HostConfig.ReadonlyRootfs}}')" true
check "all capabilities dropped" "$(docker inspect "$CID" --format '{{.HostConfig.CapDrop}}')" '*ALL*'
check "no-new-privileges" "$(docker inspect "$CID" --format '{{.HostConfig.SecurityOpt}}')" '*no-new-privileges*'
check "init process (reaps killed workers' children)" "$(docker inspect "$CID" --format '{{.HostConfig.Init}}')" true
check "port published on localhost only" "$(docker inspect "$CID" --format '{{json .NetworkSettings.Ports}}')" '*"HostIp":"127.0.0.1"*'

step "smoke test"
./scripts/smoke.sh

if [[ "$VARIANT" == full ]]; then
  step "OCR conversions with networking disabled"
  docker run --rm --network none --read-only --tmpfs /tmp:size=1g --cap-drop ALL \
    --security-opt no-new-privileges:true --user 10001:10001 --memory 6g \
    -v "$PWD/tests/fixtures:/fx:ro" "docmd:full" sh -c '
      failed=0
      for spec in scanned.pdf:invoice scanned.png:invoice twocolumn.pdf:"Right column" sample.pdf:Widget; do
        f=${spec%%:*}; want=${spec#*:}
        if python -m docmd.worker --engine docling --input "/fx/$f" --output /tmp/out.md >/dev/null 2>&1 \
            && grep -qi "$want" /tmp/out.md; then
          echo "  ok  $f read offline"
        else
          echo "  FAIL  $f"; failed=1
        fi
      done
      exit $failed'
fi

printf '\nAll image checks passed for docmd:%s\n' "$VARIANT"
