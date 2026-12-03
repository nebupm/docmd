#!/usr/bin/env bash
# Run the project's tests in named stages. Every command is printed before it runs ("+ ..."), so
# you can see exactly what happens and type the same thing yourself. The guide is in
# docs/RUNBOOK.md, section 8.
#
#   scripts/run-tests.sh                    # shows the stages and runs nothing
#   scripts/run-tests.sh --list             # the stages with the commands each one runs
#   scripts/run-tests.sh lint               # one stage
#   scripts/run-tests.sh lint unit ui       # several, in the order given
#   scripts/run-tests.sh all                # lint, unit, ui, pdf and docling, then a summary
#   scripts/run-tests.sh unit -- -k release_tag -x     # extra pytest arguments after "--"
#   scripts/run-tests.sh unit --dry-run     # print the commands without running them
#   scripts/run-tests.sh docling --download-models     # fetch the Docling models (~400 MB) first
#
# Stages: lint, unit, ui, pdf, docling, image. `all` does not include `image` (needs Docker and
# takes minutes): ask for it by name.
#
# A stage that cannot run (Node, Docker or the Docling models are missing) is reported as NOT RUN
# with the reason and makes the whole run fail: a stage you asked for never "passes" by doing
# nothing. Nothing is downloaded unless you pass --download-models.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

ALL_STAGES=(lint unit ui pdf docling)
KNOWN_STAGES=(lint unit ui pdf docling image)
DRY=false
DOWNLOAD=false
LIST=false
SELECTED=()
PYTEST_ARGS=()
NOTES=()
REASON=""

describe() {
  case "$1" in
    lint) echo "Code style and consistency: ruff, the lockfile, shell scripts" ;;
    unit) echo "The whole pytest suite (tests that need Docling or its models skip themselves)" ;;
    ui) echo "The web page's checks and the Markdown parser (the parser tests run under Node)" ;;
    pdf) echo "The warning for PDFs whose pages hold no text" ;;
    docling) echo "The real Docling engine: OCR, tables, escaping (needs the docling extra and models)" ;;
    image) echo "Builds the lite image and tests it the way CI does (needs Docker)" ;;
  esac
}

usage() {
  echo "Usage: scripts/run-tests.sh <stage>... [--dry-run] [--download-models] [-- <pytest arguments>]"
  echo "       scripts/run-tests.sh --list"
  echo
  echo "Stages:"
  local stage
  for stage in "${KNOWN_STAGES[@]}"; do
    printf '  %-8s %s\n' "$stage" "$(describe "$stage")"
  done
  printf '  %-8s %s\n' all "lint, unit, ui, pdf and docling, then a summary (not image)"
  echo
  echo "Nothing was run. The guide is in docs/RUNBOOK.md, section 8."
}

# Print a command, then run it (unless this is a dry run).
run() {
  printf '+ %s\n' "$*"
  if [[ "$DRY" == true ]]; then return 0; fi
  "$@"
}

# need <command> <why>: succeed if the command exists. In a dry run only say what is needed.
need() {
  if [[ "$DRY" == true ]]; then
    echo "  (needs $1: $2)"
    return 0
  fi
  command -v "$1" >/dev/null 2>&1 && return 0
  REASON="$1 is not installed. $2"
  return 1
}

pytest_run() {
  run uv run pytest -q -rs "$@" ${PYTEST_ARGS[@]+"${PYTEST_ARGS[@]}"}
}

# Each stage returns 0 (passed), 1 (failed) or 3 (could not run; REASON says why).

stage_lint() {
  local rc=0
  run uv run ruff check . || rc=1
  run uv run ruff format --check . || rc=1
  run uv lock --check || rc=1
  if [[ "$DRY" == true ]] || command -v shellcheck >/dev/null 2>&1; then
    run shellcheck -x scripts/*.sh scripts/*.command || rc=1
  else
    NOTES+=("lint: shellcheck is not installed, so the shell scripts were not checked (brew install shellcheck)")
    echo "  note: shellcheck is not installed, skipping it (brew install shellcheck)"
  fi
  return "$rc"
}

stage_unit() {
  pytest_run || return 1
}

stage_ui() {
  need node "The Markdown parser tests run under Node; without it pytest would skip them and report a pass." || return 3
  pytest_run tests/test_ui.py tests/test_markdown_js.py || return 1
}

stage_pdf() {
  pytest_run tests/test_pdf_text.py || return 1
}

stage_docling() {
  local models="${DOCLING_ARTIFACTS_PATH:-$HOME/.cache/docling/models}"
  local download=(uv run --extra docling docling-tools models download layout tableformer rapidocr)
  if [[ "$DRY" == true ]]; then
    echo "  (first, only if the models are missing and --download-models is given:)"
    run "${download[@]}"
  elif [[ -z "$(ls -A "$models" 2>/dev/null)" ]]; then
    if [[ "$DOWNLOAD" == true ]]; then
      run "${download[@]}" || return 1
    else
      REASON="The Docling models are not in $models. Download them (about 400 MB) with: scripts/run-tests.sh docling --download-models"
      return 3
    fi
  fi
  # --extra docling installs Docling and PyTorch into the environment the first time.
  run uv run --extra docling pytest -q -rs tests/test_docling.py ${PYTEST_ARGS[@]+"${PYTEST_ARGS[@]}"} || return 1
}

stage_image() {
  need docker "The image test builds and starts a container." || return 3
  if [[ "$DRY" != true ]] && ! docker info >/dev/null 2>&1; then
    REASON="Docker is installed but not running. Start Docker Desktop and try again."
    return 3
  fi
  run docker compose build || return 1
  run scripts/ci-image-test.sh lite || return 1
}

# Explicit dispatch (rather than building a function name) so every stage is visibly used.
run_stage() {
  case "$1" in
    lint) stage_lint ;;
    unit) stage_unit ;;
    ui) stage_ui ;;
    pdf) stage_pdf ;;
    docling) stage_docling ;;
    image) stage_image ;;
  esac
}

# --- arguments -----------------------------------------------------------------------------------

add_stage() { SELECTED+=("$1"); }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --list) LIST=true ;;
    --dry-run) DRY=true ;;
    --download-models) DOWNLOAD=true ;;
    -h | --help)
      usage
      exit 0
      ;;
    --)
      shift
      PYTEST_ARGS=("$@")
      break
      ;;
    all)
      for stage in "${ALL_STAGES[@]}"; do add_stage "$stage"; done
      ;;
    lint | unit | ui | pdf | docling | image) add_stage "$1" ;;
    *)
      echo "Unknown stage or option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

if [[ "$LIST" == true ]]; then
  DRY=true
  for stage in "${KNOWN_STAGES[@]}"; do
    printf '\n== %s: %s\n' "$stage" "$(describe "$stage")"
    run_stage "$stage"
  done
  exit 0
fi

if [[ ${#SELECTED[@]} -eq 0 ]]; then
  usage >&2
  exit 2
fi

if [[ ${#PYTEST_ARGS[@]} -gt 0 ]]; then
  case "${SELECTED[*]}" in
    unit | ui | pdf | docling) ;;
    *)
      echo "Arguments after -- go to pytest, so they need exactly one pytest stage (unit, ui, pdf or docling)." >&2
      exit 2
      ;;
  esac
fi

# --- run ----------------------------------------------------------------------------------------------

RESULTS=()
FAILED=0
for stage in "${SELECTED[@]}"; do
  printf '\n== %s: %s\n' "$stage" "$(describe "$stage")"
  REASON=""
  run_stage "$stage"
  code=$?
  case "$code" in
    0) RESULTS+=("$(printf '  %-8s passed' "$stage")") ;;
    3)
      RESULTS+=("$(printf '  %-8s NOT RUN: %s' "$stage" "$REASON")")
      FAILED=1
      ;;
    *)
      RESULTS+=("$(printf '  %-8s FAILED' "$stage")")
      FAILED=1
      ;;
  esac
done

if [[ "$DRY" == true ]]; then
  echo
  echo "Dry run: nothing was executed."
  exit 0
fi

printf '\n== summary\n'
printf '%s\n' "${RESULTS[@]}"
if [[ ${#NOTES[@]} -gt 0 ]]; then
  printf '\nnotes:\n'
  printf '  %s\n' "${NOTES[@]}"
fi
echo
echo "A pass can include skipped tests: read the SKIPPED lines above (-rs shows the reasons)."
exit "$FAILED"
