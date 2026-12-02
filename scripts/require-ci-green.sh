#!/usr/bin/env bash
# Refuse to continue unless the CI workflow passed for a given commit.
#
#   scripts/require-ci-green.sh <commit-sha>
#
# Used by the CD workflow before it publishes images, so a tag on a commit whose lint or
# tests failed can never publish. It asks GitHub (through the gh CLI) for the CI runs on
# exactly that commit:
#   - a run that succeeded           -> exit 0
#   - a run still queued or running  -> wait and look again
#   - runs that all failed or were cancelled -> exit 1
#   - no run yet                     -> wait: a tag pushed seconds after the commit can
#                                       arrive before CI has even been queued
# and gives up with exit 1 after the time limit. Re-run the CD job once CI is green.
#
# Settings (environment): GH_TOKEN / GITHUB_REPOSITORY are used by gh as usual.
#   CI_WORKFLOW       workflow file to look at      (default ci.yml)
#   CI_WAIT_SECONDS   longest total wait            (default 1500, i.e. 25 minutes)
#   CI_POLL_SECONDS   pause between looks           (default 20)
#   GH_BIN            the gh command                (default gh; tests substitute a fake)
set -euo pipefail

SHA="${1:-}"
if [[ ! "$SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Usage: scripts/require-ci-green.sh <40-character commit sha>" >&2
  exit 2
fi

WORKFLOW="${CI_WORKFLOW:-ci.yml}"
WAIT="${CI_WAIT_SECONDS:-1500}"
POLL="${CI_POLL_SECONDS:-20}"
GH="${GH_BIN:-gh}"

started=$SECONDS
while :; do
  if ! runs="$("$GH" run list --workflow "$WORKFLOW" --commit "$SHA" --limit 20 \
        --json status,conclusion,url,event 2>&1)"; then
    echo "Could not read the CI runs from GitHub:" >&2
    echo "$runs" >&2
    exit 1
  fi

  # Count the runs by state. "completed" runs carry a conclusion; the others are still going.
  passed="$(jq '[.[] | select(.status == "completed" and .conclusion == "success")] | length' <<<"$runs")"
  pending="$(jq '[.[] | select(.status != "completed")] | length' <<<"$runs")"
  failed="$(jq '[.[] | select(.status == "completed" and .conclusion != "success")] | length' <<<"$runs")"
  total="$(jq 'length' <<<"$runs")"

  if [[ "$passed" -gt 0 ]]; then
    echo "CI passed for $SHA:"
    jq -r '.[] | select(.status == "completed" and .conclusion == "success") | "  " + .url' <<<"$runs" | head -3
    exit 0
  fi

  waited=$((SECONDS - started))
  if [[ "$pending" -eq 0 && "$total" -gt 0 ]]; then
    echo "CI did not pass for $SHA ($failed run(s) failed or were cancelled):" >&2
    jq -r '.[] | "  " + .conclusion + "  " + .url' <<<"$runs" >&2
    echo "Fix the problem, push, and tag the new commit (or re-run CI and then this job)." >&2
    exit 1
  fi
  if [[ "$waited" -ge "$WAIT" ]]; then
    if [[ "$total" -eq 0 ]]; then
      echo "No CI run was found for $SHA after $waited s. CI runs on pushes to main and on pull requests: was this commit pushed to main?" >&2
    else
      echo "CI for $SHA was still running after $waited s. Re-run this job when it has finished." >&2
    fi
    exit 1
  fi

  if [[ "$total" -eq 0 ]]; then
    echo "No CI run for $SHA yet; waiting ($waited s so far)..."
  else
    echo "CI is still running for $SHA ($pending run(s)); waiting ($waited s so far)..."
  fi
  sleep "$POLL"
done
