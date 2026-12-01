#!/usr/bin/env bash
# Smoke-test a running docmd instance by posting every fixture in tests/fixtures/.
#
#   ./scripts/smoke.sh                       # http://127.0.0.1:8080
#   DOCMD_PORT=8081 ./scripts/smoke.sh       # another port
#   DOCMD_AUTH_USER=u DOCMD_AUTH_PASSWORD=p ./scripts/smoke.sh
#
# Valid fixtures must return 200 with non-empty Markdown. The deliberately bad
# ones (corrupt, renamed, legacy) must be rejected with 415 unsupported_type.
# The expected result for the scanned fixtures depends on the image variant, which
# is read from /api/info: "lite" has no OCR (empty result with a warning; images are
# rejected with engine_unavailable), "full" reads the text.
# Works with the stock macOS bash 3.2.
set -u
cd "$(dirname "$0")/.." || exit 1

HOST="${DOCMD_SMOKE_HOST:-127.0.0.1}"
PORT="${DOCMD_PORT:-8080}"
BASE="http://${HOST}:${PORT}"

AUTH=()
if [[ -n "${DOCMD_AUTH_USER:-}" && -n "${DOCMD_AUTH_PASSWORD:-}" ]]; then
  AUTH=(-u "${DOCMD_AUTH_USER}:${DOCMD_AUTH_PASSWORD}")
fi
# Expanding an empty array under `set -u` fails on bash 3.2, hence this form.
curl_auth() { curl -s ${AUTH[@]+"${AUTH[@]}"} "$@"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
FAILED=0
PASSED=0

pass() { printf '  PASS  %s\n' "$1"; PASSED=$((PASSED + 1)); }
fail() { printf '  FAIL  %s\n' "$1"; FAILED=$((FAILED + 1)); }

VARIANT=lite
expected_status() {
  case "$1" in
    corrupt.docx | renamed.pdf | legacy.doc) echo 415 ;;
    scanned.png) if [[ "$VARIANT" == full ]]; then echo 200; else echo 400; fi ;;
    *) echo 200 ;;
  esac
}
may_be_empty() {
  case "$1" in
    empty.*) return 0 ;;
    scanned.pdf) [[ "$VARIANT" != full ]] ;;
    *) return 1 ;;
  esac
}
# Content checks beyond the status code. Return 0 when satisfied.
extra_check() {
  case "$1" in
    scanned.pdf)
      if [[ "$VARIANT" == full ]]; then
        grep -qi 'invoice' "$TMP/out"
      else
        [[ ! -s "$TMP/out" ]] && grep -qi '^x-docmd-warnings: 1' "$TMP/headers"
      fi
      ;;
    scanned.png) [[ "$VARIANT" != full ]] || grep -qi 'invoice' "$TMP/out" ;;
    twocolumn.pdf) grep -q 'Left column' "$TMP/out" ;;
    *) return 0 ;;
  esac
}

printf 'Waiting for %s/healthz ' "$BASE"
for _ in $(seq 1 60); do
  if curl -sf -o /dev/null "$BASE/healthz"; then
    printf 'ok\n'
    break
  fi
  printf '.'
  sleep 1
done
if ! curl -sf -o /dev/null "$BASE/healthz"; then
  printf '\nNo response from %s after 60 s.\n' "$BASE"
  exit 1
fi

printf '\nInfo\n'
INFO="$(curl_auth "$BASE/api/info")"
if printf '%s' "$INFO" | grep -q '"markitdown"'; then
  pass "/api/info lists the markitdown engine"
else
  fail "/api/info"
fi
if printf '%s' "$INFO" | grep -q '"variant":"full"'; then VARIANT=full; fi
printf '  image variant: %s\n' "$VARIANT"
if [[ "$VARIANT" == full ]]; then
  if printf '%s' "$INFO" | grep -q '"docling"'; then
    pass "full image lists the docling engine"
  else
    fail "full image does not list the docling engine"
  fi
fi

printf '\nConverting fixtures\n'
for path in tests/fixtures/*; do
  [[ -f "$path" ]] || continue
  name="$(basename "$path")"
  want="$(expected_status "$name")"
  got="$(curl_auth -o "$TMP/out" -D "$TMP/headers" -w '%{http_code}' -F "file=@${path}" "$BASE/api/convert")"
  if [[ "$got" != "$want" ]]; then
    fail "$name: expected HTTP $want, got $got"
  elif [[ "$want" == 415 ]] && ! grep -q '"unsupported_type"' "$TMP/out"; then
    fail "$name: 415 without the unsupported_type error code"
  elif [[ "$want" == 400 ]] && ! grep -q '"engine_unavailable"' "$TMP/out"; then
    fail "$name: 400 without the engine_unavailable error code"
  elif [[ "$want" == 200 ]] && ! may_be_empty "$name" && [[ ! -s "$TMP/out" ]]; then
    fail "$name: 200 but the Markdown is empty"
  elif ! extra_check "$name"; then
    fail "$name: HTTP $got but the content is not what the $VARIANT image should produce"
  else
    pass "$name -> HTTP $got, $(wc -c <"$TMP/out" | tr -d ' ') bytes"
  fi
done

printf '\nBatch and bundle\n'
got="$(curl_auth -o "$TMP/batch.zip" -w '%{http_code}' \
  -F "files=@tests/fixtures/sample.csv" -F "files=@tests/fixtures/corrupt.docx" \
  "$BASE/api/convert/batch")"
if [[ "$got" == 200 ]] && unzip -p "$TMP/batch.zip" _report.json | grep -q '"failed": 1'; then
  pass "batch with one corrupt file -> 200, failure recorded in _report.json"
else
  fail "batch (HTTP $got)"
fi
got="$(curl_auth -o "$TMP/bundle.zip" -w '%{http_code}' -H 'Content-Type: application/json' \
  -d '{"files":[{"name":"a.md","content":"# a"}]}' "$BASE/api/bundle")"
if [[ "$got" == 200 ]] && unzip -l "$TMP/bundle.zip" | grep -q 'a.md'; then
  pass "bundle -> 200, zip contains a.md"
else
  fail "bundle (HTTP $got)"
fi

printf '\n%d passed, %d failed\n' "$PASSED" "$FAILED"
[[ "$FAILED" -eq 0 ]]
