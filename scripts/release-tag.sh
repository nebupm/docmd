#!/usr/bin/env bash
# Cut a release in two steps, with the pull request in between. main is never pushed to.
#
#   scripts/release-tag.sh prepare 0.1.1   # on a branch (not main): bump, lock, commit, push the branch
#   ... open a pull request and merge it, then switch to main and pull ...
#   scripts/release-tag.sh tag             # on main: tag the merged commit and push the tag
#
# Why two steps: a merge creates a commit on main that is not the commit you made on the branch.
# CI runs on the commit on main and CD checks the tag against it, so the tag has to be created
# on main after the merge.
#
# prepare <version>   (version like 0.1.1 or v0.1.1)
#   Refuses to run on main. Shows the version being replaced and asks before it changes
#   anything. Then sets `version` in pyproject.toml, runs `uv lock`, commits both files as
#   "Release 0.1.1" and pushes the BRANCH. It prints what to do next; it does not open the PR.
#
# tag [--skip-ci-check]
#   Must run on main, in step with the remote, with a clean tree. Takes the version from
#   pyproject.toml, shows it next to the last release tag, checks that CI passed on this commit
#   (scripts/require-ci-green.sh, needs the gh CLI; --skip-ci-check leaves it to CD's own gate),
#   asks, then creates the annotated tag vX.Y.Z on this commit and pushes ONLY the tag.
#   Pushing the tag starts CD, which publishes the images and the GitHub Release.
#
# Both steps refuse to start unless every check passes, and nothing is changed before the
# prompt. If a push fails part-way they say exactly what is left to do; they never delete or
# reset anything by themselves.
#
# Settings (environment, used by the tests): RELEASE_REMOTE (origin), RELEASE_BRANCH (main),
# UV_BIN (uv), REQUIRE_CI_BIN (scripts/require-ci-green.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

REMOTE="${RELEASE_REMOTE:-origin}"
BRANCH="${RELEASE_BRANCH:-main}"
UV="${UV_BIN:-uv}"
REQUIRE_CI="${REQUIRE_CI_BIN:-scripts/require-ci-green.sh}"

usage() {
  echo "Usage: scripts/release-tag.sh prepare <version, e.g. 0.1.1>   (on a branch, not $BRANCH)" >&2
  echo "       scripts/release-tag.sh tag [--skip-ci-check]            (on $BRANCH, after the merge)" >&2
  exit 2
}
die() {
  echo "Error: $*" >&2
  exit 1
}

current_version() { sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -1; }
newer() { [[ "$1" != "$2" && "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" == "$2" ]]; } # is $2 > $1
last_release_tag() { git tag --list 'v[0-9]*' --sort=-v:refname | head -1; }

# Checks shared by both steps; nothing is changed by any of them.
common_checks() {
  git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "not inside a git repository"
  [[ -z "$(git status --porcelain)" ]] ||
    die "the working tree has uncommitted changes; commit or stash them first:
$(git status --short)"
  git fetch --quiet --tags "$REMOTE" || die "could not reach the remote '$REMOTE'"
}
tag_must_not_exist() {
  git rev-parse --verify --quiet "refs/tags/$1" >/dev/null && die "tag $1 already exists here"
  if git ls-remote --exit-code --tags "$REMOTE" "refs/tags/$1" >/dev/null 2>&1; then
    die "tag $1 already exists on $REMOTE"
  fi
  return 0
}
confirm() {
  printf 'Proceed? [y/N] '
  local answer=""
  read -r answer || true
  if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
    echo "Cancelled. Nothing was changed."
    exit 1
  fi
}

# --------------------------------------------------------------------------------------------
prepare() {
  local version="${1:-}"
  version="${version#v}"
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage
  [[ $# -eq 1 ]] || usage
  local tag="v${version}" old here
  old="$(current_version)"
  [[ -n "$old" ]] || die "could not read the current version from pyproject.toml"

  common_checks
  here="$(git rev-parse --abbrev-ref HEAD)"
  [[ "$here" != HEAD ]] || die "you are on a detached HEAD; switch to a branch first"
  [[ "$here" != "$BRANCH" ]] ||
    die "you are on $BRANCH. Release changes go through a pull request: create a branch first, e.g.
  git switch -c release/$version"
  [[ "$version" != "$old" ]] || die "pyproject.toml is already at $old"
  newer "$old" "$version" || die "$version is not higher than the current version $old"
  tag_must_not_exist "$tag"
  git merge-base --is-ancestor "$REMOTE/$BRANCH" HEAD ||
    die "this branch does not include the latest $REMOTE/$BRANCH; merge or rebase it first"

  cat <<EOT

  Current version : $old
  New version     : $version   (tag $tag, created later, on $BRANCH)
  Branch          : $here

This will:
  - set version = "$version" in pyproject.toml and run: uv lock
  - commit pyproject.toml and uv.lock as "Release $version"
  - push the branch $here to $REMOTE   ($BRANCH is not touched)

EOT
  confirm

  awk -v new="$version" '!done && /^version = "/ { print "version = \"" new "\""; done = 1; next } { print }' \
    pyproject.toml >pyproject.toml.tmp && mv pyproject.toml.tmp pyproject.toml
  if ! "$UV" lock; then
    git checkout -- pyproject.toml uv.lock 2>/dev/null || true # undo only our own edit
    die "uv lock failed; pyproject.toml was put back and nothing was committed"
  fi
  [[ "$(current_version)" == "$version" ]] || die "pyproject.toml does not say $version after the edit"
  git add pyproject.toml uv.lock
  git commit --quiet -m "Release $version"
  echo "Committed \"Release $version\" on $here."

  if ! git push -u "$REMOTE" "$here"; then
    cat >&2 <<EOT

The push of $here failed. The release commit exists only on this computer.
  To try again :  git push -u $REMOTE $here
  To back out  :  git reset --hard HEAD~1
EOT
    exit 1
  fi
  cat <<EOT

Pushed $here. Next:
  1. Open a pull request from $here into $BRANCH and merge it
       (with the GitHub CLI:  gh pr create --fill)
  2. Wait for CI to pass on $BRANCH, then:
       git switch $BRANCH && git pull
       scripts/release-tag.sh tag
EOT
}

# --------------------------------------------------------------------------------------------
tag() {
  local skip_ci=false
  for arg in "$@"; do
    case "$arg" in
      --skip-ci-check) skip_ci=true ;;
      *) usage ;;
    esac
  done
  local version last sha here
  version="$(current_version)"
  [[ -n "$version" ]] || die "could not read the version from pyproject.toml"
  local tag="v${version}"

  common_checks
  here="$(git rev-parse --abbrev-ref HEAD)"
  [[ "$here" == "$BRANCH" ]] ||
    die "tag $BRANCH after the pull request is merged (you are on $here): git switch $BRANCH && git pull"
  [[ "$(git rev-parse HEAD)" == "$(git rev-parse "$REMOTE/$BRANCH")" ]] ||
    die "$BRANCH is not in step with $REMOTE/$BRANCH; run: git pull (and push nothing from here)"
  tag_must_not_exist "$tag"
  last="$(last_release_tag)"
  if [[ -n "$last" ]] && ! newer "${last#v}" "$version"; then
    die "pyproject.toml says $version, which is not higher than the last release $last. Was the release pull request merged?"
  fi
  sha="$(git rev-parse HEAD)"

  if [[ "$skip_ci" == true ]]; then
    echo "Skipping the CI check (CD will still check it before publishing)."
  else
    echo "Checking that CI passed on ${sha:0:9}..."
    "$REQUIRE_CI" "$sha" ||
      die "CI has not passed on this commit. Fix that first, or use --skip-ci-check to leave it to CD's own gate."
  fi

  cat <<EOT

  Last release    : ${last:-none}
  New release     : $tag   (version $version, from pyproject.toml)
  Commit to tag   : ${sha:0:9}  $(git log -1 --format=%s)

This will create the tag $tag on that commit and push the tag to $REMOTE
($BRANCH is not pushed). Pushing the tag starts CD, which publishes the images and the release.

EOT
  confirm

  git tag -a "$tag" -m "docmd $version"
  if ! git push "$REMOTE" "$tag"; then
    cat >&2 <<EOT

Pushing the tag $tag failed, so CD has not started. The tag exists only on this computer.
  To try again :  git push $REMOTE $tag
  To back out  :  git tag -d $tag
EOT
    exit 1
  fi
  echo
  echo "Pushed $tag. CD is now building the images; watch it under Actions > CD."
  echo "When it finishes, the release appears at the repository's Releases page."
}

case "${1:-}" in
  prepare) shift; prepare "$@" ;;
  tag) shift; tag "$@" ;;
  *) usage ;;
esac
