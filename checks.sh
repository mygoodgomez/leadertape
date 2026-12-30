#!/bin/bash
# Check a PR at its exact head commit. Only Darwin can post "Checks on a Mac".
# See docs/checks.md for setup, logs, worker counts and the hosted Mac workflow.
#
#   ./checks.sh [--all] [number]       open PR of this branch by default, --all repeats passed steps too
#   ./checks.sh --plan [number]        show the selection without running checks or posting
#   ./checks.sh --what FILE...         classify paths without Git or GitHub
#   ./checks.sh --setup                prepare .venv and WebKit in this checkout
#   ./checks.sh --local [base]         current checkout, all checks or changes since base, no GitHub
#
# What runs is chosen from what the pull request changes ("What a change runs", below; AGENTS.md's "Checking a change"
# is the same in words): the suite, with the browser tests in Safari's engine; the page's types and its own
# tests; the release tests; the Swift tests and mac/check.sh; site/check.sh. Not the waiting tests three times: run
# those by hand when a test that waits on something changes (AGENTS.md says how). Everything runs before a release
# (docs/releasing.md).
#
# What doesn't get in another's way runs side by side: all but mac/check.sh, which plays a record in real time in the
# app's own window, and so runs last, alone, on the app built beside the rest. Before anything, it's asked whether it
# can run at all: not with the screen locked or a Leadertape open, so then nothing is run, and the status says why.
#
# Run again on the same commit, only what didn't pass runs, and the status says which were from before.
#
# The commit checked is the pull request's branch as it is on GitHub when the run starts. Just after a push, GitHub
# takes a few seconds to move the pull request on to it, so the run waits for that (up to two minutes), or it would
# check, and post on, the commit before. Run from that branch, it stops if what's here isn't what's on GitHub: push
# first. If the pull request moves on while it runs, it says so at the end: the status is the older commit's.
#
# That commit is checked out in a temporary worktree with its own venv, so the page is built and the tests run from
# exactly that commit, whatever is checked out or changed here: the status says that commit passed.
# The status is pending while it runs, then success or failure with the counts, what failed first, by name; a run
# stopped early says so. Each run gets its own log and temporary data folders.
set -euo pipefail

OS=$(uname -s)
case $OS in
  Darwin) CONTEXT="Checks on a Mac"; CHECKS_DIR=${LEADERTAPE_CHECKS_DIR:-$HOME/Library/Logs/leadertape-checks} ;;
  Linux) CONTEXT="Checks on Linux"; CHECKS_DIR=${LEADERTAPE_CHECKS_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/leadertape-checks} ;;
  *) echo "checks.sh: unsupported system $OS" >&2; exit 2 ;;
esac
HERE=$(cd "$(dirname "$0")" && pwd -P)
source "$HERE/scripts/checks/setup.sh"

# The app is built and checked signed ad hoc, whoever runs this and whatever their shell sets: the maintainer's
# Developer ID is for what's released or installed (mac/release.sh, mac/install.sh).
unset LEADERTAPE_SIGN_IDENTITY LEADERTAPE_NOTARY_PROFILE

# ---- What a change runs. In doubt, more: a file this doesn't know runs the engine's tests and the browser tests.
#
# Two folders say what can be left out, with no list to keep. tests/sound/ has the engine's tests of the audio itself, which
# nothing in web/ can change. src/leadertape/sound/cleanup/ has what the page never sees: what's done to the sound, not what's
# said or shown of it.
choose() {   # the files changed, one a line: sets everything, suite, browsers, audio, types, page, release, app and site
  local changed=$1
  touched() { grep -qE "$1" <<<"$changed" && echo true || echo false; }      # any of these
  other() { grep -qvE "$1" <<<"$changed" && echo true || echo false; }       # anything but these
  everything=$(touched '^(\.github/|scripts/checks/|checks\.sh$|pyproject\.toml$|hatch_build\.py$|tests/(conftest|takes)\.py$)')
  either() { [ "$everything" = true ] && echo true || "$@"; }
  local docs='docs/|site/|[^/]+\.md$|LICENSE$' browser_tests='tests/(e2e|test_e2e_[a-z0-9_]+)\.py$'
  suite=$(either other "^($docs)")
  types=$suite
  page=$(either touched '^web/')
  browsers=$(either other "^($docs|mac/|src/leadertape/sound/cleanup/|tests/(sound/)?test_[a-z_]+\.py$)")
  [ "$(touched "^$browser_tests")" = false ] || browsers=true
  audio=$(either other "^($docs|web/|$browser_tests)")
  release=$(either touched '^(mac/|CHANGELOG\.md|LICENSE|tests/test_release\.py)')
  app=$(either touched '^mac/')
  site=$(either touched '^(site/|web/src/moving-paper\.|web/src/index\.css)')   # the site has the page's moving dots
}
what() {     # what `choose` chose, in words
  local w=""
  if [ "$suite" = true ]; then
    w="suite"
    [ "$browsers" = true ] || w="$w without the browser tests"
    [ "$audio" = true ] || w="$w without the audio's"
  fi
  [ "$types" = false ] || w="$w; types"
  [ "$page" = false ] || w="$w; page"
  [ "$release" = false ] || w="$w; release"
  [ "$app" = false ] || w="$w; app and swift; mac/check.sh"
  [ "$site" = false ] || w="$w; site"
  echo "${w:-nothing: docs only}" | sed 's/^; //'
}
# Keep --what independent of the host. The execution plan also says what needs a Mac.
platform_plan() {
  if [ "$OS" = Linux ]; then
    if [ "$suite" = true ]; then echo "Mac only: native integration tests (see pytest skip reasons)."; fi
    if [ "$release" = true ]; then echo "Mac only: app and disk image tests in the release suite."; fi
    if [ "$app" = true ]; then
      echo "Mac only: app and swift; mac/check.sh."
      app=false
    fi
  fi
  echo "$CONTEXT: $(what)"
}

ALL=
mode="pr"
case ${1:-} in
  --what) shift; choose "$(printf '%s\n' "$@")"; what; exit ;;
  --all) ALL=1; shift ;;
  --local|--plan|--setup) mode=${1#--}; shift ;;
esac
if [ "$#" -gt 1 ] || { [ "$mode" = setup ] && [ "$#" != 0 ]; } ||
   { [ "$mode" != local ] && [ "$#" = 1 ] && ! [[ "$1" =~ ^[1-9][0-9]*$ ]]; }; then
  echo "Usage: checks.sh [--all|--plan] [PR] | --local [base] | --setup | --what FILE..." >&2
  exit 2
fi

resolve_pr() {
  if [ $# -gt 0 ]; then
    PR=$1
  else
    PR=$(gh pr view --json number --jq .number) \
      || { echo "checks.sh: no pull request for $HERE_BRANCH: give its number" >&2; exit 2; }
  fi
  IFS=$'\t' read -r STATE BRANCH HEAD_REPO FORK <<<"$(gh pr view "$PR" \
    --json state,headRefName,headRepository,headRepositoryOwner,isCrossRepository \
    --jq '[.state, .headRefName, "\(.headRepositoryOwner.login)/\(.headRepository.name)", .isCrossRepository] | @tsv')"
  [ "$STATE" = OPEN ] || { echo "checks.sh: pull request #$PR is $STATE" >&2; exit 2; }
  if [ "$FORK" = true ]; then FROM="https://github.com/$HEAD_REPO.git"; else FROM=origin; fi

  # The branch as it is on GitHub now: a push changes it at once, the pull request a few seconds later.
  TIP=$(git ls-remote "$FROM" "refs/heads/$BRANCH" | cut -f1)
  [ -n "$TIP" ] || { echo "checks.sh: #$PR's branch, $BRANCH, isn't on GitHub" >&2; exit 2; }
  if [ "$HERE_BRANCH" = "$BRANCH" ] && [ "$HERE_SHA" != "$TIP" ]; then
    echo "checks.sh: $BRANCH is at ${HERE_SHA:0:12} here and ${TIP:0:12} on GitHub: push (or pull), then run it again" >&2
    exit 2
  fi
  waited=""
  for _ in $(seq 60); do
    SHA=$(gh pr view "$PR" --json headRefOid --jq .headRefOid)
    [ "$SHA" = "$TIP" ] && break
    [ -n "$waited" ] || { echo "Waiting for GitHub to move #$PR on to ${TIP:0:12}..."; waited=1; }
    sleep 2
  done
  [ "$SHA" = "$TIP" ] \
    || { echo "checks.sh: after two minutes #$PR is still at ${SHA:0:12} on GitHub, not ${TIP:0:12}: run it again" >&2; exit 2; }
  git fetch -q origin +refs/heads/main:refs/remotes/origin/main
  git fetch -q "$FROM" "refs/heads/$BRANCH"
  git cat-file -e "$SHA^{commit}"
}

cd "$(git rev-parse --show-toplevel)"
MAIN=$(cd "$(git rev-parse --path-format=absolute --git-common-dir)/.." && pwd -P)
HERE_BRANCH=$(git rev-parse --abbrev-ref HEAD)
HERE_SHA=$(git rev-parse HEAD)
BASE=
if [ "$mode" = pr ] || [ "$mode" = plan ]; then
  need gh
  resolve_pr "$@"
  BASE=$(git merge-base origin/main "$SHA")
  CHANGED=$(git diff --name-only --no-renames "$BASE" "$SHA")
  echo "Pull request #$PR, commit ${SHA:0:12}"
  if [ "$BASE" != "$(git rev-parse origin/main)" ]; then
    echo "Note: the branch isn't up to date with main. Checking the branch as it is."
  fi
else
  PR=local SHA=$HERE_SHA ALL=1
  if [ "$#" = 1 ]; then
    BASE=$(git rev-parse --verify --end-of-options "$1^{commit}")
    CHANGED=$(git diff --name-only --no-renames "$BASE")
    untracked=$(git ls-files --others --exclude-standard)
    if [ -n "$untracked" ]; then
      CHANGED=$(printf '%s\n%s' "$CHANGED" "$untracked")
      BASE=  # the looks filter uses git diff, which would miss the new files
    fi
  else
    CHANGED=checks.sh  # full selection, including every looks test
  fi
fi
choose "$CHANGED"
if [ "$mode" = plan ]; then
  echo "Changed:"; sed 's/^/  /' <<<"$CHANGED"
  platform_plan
  exit 0
fi

# A checked-out PR must not inherit another checkout's imports or a partial test selection.
unset PYTHONPATH PYTEST_ADDOPTS LEADERTAPE_SHARD LEADERTAPE_CHANGED_SINCE LEADERTAPE_E2E_ON_A_RUNNER
export LEADERTAPE_E2E_BROWSER=webkit
if [ "$OS" = Linux ]; then
  if [ -n "${LEADERTAPE_CHECKS_DIR:-}" ]; then
    mkdir -p "$CHECKS_DIR"
    CHECKS_DIR=$(cd "$CHECKS_DIR" && pwd -P)
  fi
  linux_setup
fi
if [ "$mode" = setup ]; then prepare true; exit 0; fi
mkdir -p "$CHECKS_DIR"
LOGS=$(cd "$CHECKS_DIR" && pwd -P)
LOG="$LOGS/$PR-${SHA:0:12}-$(date +%Y%m%d-%H%M%S)-$$.log"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/leadertape-checks.XXXXXX")
WORK=$(cd "$WORK" && pwd -P)
TREE=$WORK/leadertape
# A full suite can leave over 14 GB of synthetic audio in pytest's last three sessions.
# Keep Linux check files inside this run, away from other pytest sessions on the host.
if [ "$OS" = Linux ]; then export TMPDIR=$WORK; fi
export LEADERTAPE_HOME=$WORK/home LEADERTAPE_CACHE=$WORK/cache LEADERTAPE_ENV=$WORK/.env
PASSED=$WORK/passed

status() {   # state, description (GitHub keeps 140 characters of it)
  [ "$mode" = pr ] && [ "$publish" = true ] || return 0
  gh api -X POST "repos/{owner}/{repo}/statuses/$SHA" -f state="$1" -f context="$CONTEXT" \
    -f description="${2:0:140}" > /dev/null
}

# Xcode's actool hands its work to ibtoold, which stays running between builds in the folder of the build that
# started it. One started in a run's temporary folder fails every build after the folder's removed, anyone's
# ("currentDirectoryPath is unexpectedly nil"), so it's stopped with the run, as is one left that way before.
stop_ibtoold() {
  local p cwd
  for p in $(pgrep -x ibtoold || true); do
    cwd=$(lsof -a -p "$p" -d cwd -Fn 2> /dev/null | sed -n 's/^n//p' || true)
    if [ -n "$cwd" ] && { [ ! -d "$cwd" ] || [[ "$cwd" == "$WORK"/* ]]; }; then
      kill "$p" 2> /dev/null || true
    fi
  done
}

publish=true
posted=""
STEPS=()                  # the process groups of the steps running side by side
finish() {
  local code=$?
  if [ "$mode" = pr ] && [ "$publish" = true ] && [ -z "$posted" ]; then
    status error "Stopped before the end (exit $code): see $(basename "$LOG") on $OS" || true
    echo "checks.sh: stopped before the end. Log: $LOG" >&2
  fi
  local p
  for p in ${STEPS[@]+"${STEPS[@]}"}; do kill -TERM -- "-$p" 2> /dev/null || true; done     # what still runs beside it
  for p in ${STEPS[@]+"${STEPS[@]}"}; do wait "$p" 2> /dev/null || true; done
  cd "$MAIN"
  if [ "$OS" = Darwin ]; then stop_ibtoold; fi
  if [ "$mode" = pr ]; then
    git worktree remove --force "$TREE" 2> /dev/null || true
    git worktree remove --force "$WORK/app" 2> /dev/null || true
  fi
  rm -rf "$WORK"
}
trap finish EXIT
trap 'exit 130' INT TERM

echo "Log: $LOG"
exec > >(tee "$LOG") 2>&1
if ! status pending "$CONTEXT started at $(date '+%H:%M')"; then
  echo "Could not post the pending status. Running the checks without publishing." >&2
  publish=false
fi
echo "$CONTEXT, $PR, $SHA"
if [ -n "$BASE" ]; then echo "Changed:"; sed 's/^/  /' <<<"$CHANGED"; fi
platform_plan
if [ "$mode" = pr ]; then
  runner=$(cat "$HERE/checks.sh" "$HERE"/scripts/checks/*.{sh,py} | cksum | cut -d' ' -f1)
  PASSED="$LOGS/$OS-$PR-$SHA-$BASE-$runner.passed"
  if [ -n "$ALL" ]; then : > "$PASSED"; fi
fi

# ---- The steps. One that passed on this commit before, with the same command, isn't run again (--all: it is).
results=() failures=()
failed=0
before() {   # name, command...: what it said when it passed before, if it did
  [ -z "$ALL" ] && [ -f "$PASSED" ] && awk -F'\t' -v n="$1" -v c="$(shift; cksum <<<"$*")" \
    '$1 == n && $2 == c { said = $3; found = 1 } END { if (found) print said; exit !found }' "$PASSED"
}
needed() { ! before "$@" > /dev/null; }
counts() {   # what pytest said on its last line, such as "747 passed, 2 skipped", or Vitest on its "Tests" line;
             # nothing if it's neither's
  grep -E '^[0-9].* in [0-9.]+s|^ +Tests  .*\([0-9]+\)$' "$1" | tail -1 |
    grep -Eo '[0-9]+ (passed|failed|skipped|errors?|xfailed|xpassed)' |
    paste -sd, - | sed 's/,/, /g' || true
}
names() {    # what failed, by name, from a log: pytest's, Vitest's (a test, or a file that couldn't be run),
             # mac/check.sh's and site/check.sh's ways of saying it
  sed -nE -e 's/^(FAILED|ERROR) tests\/[^:]*::(test_)?([^ ]*).*/\3/p' -e 's/^(FAILED|FAIL:) +(.*)/\2/p' \
          -e 's/^ FAIL  [^ ]+ > (.*)/\1/p' -e 's/^ FAIL  ([^ ]+) \[.*/\1/p' \
          -e 's/^✘ Test ([^ ]*) .*failed.*/\1/p' "$1" | awk '!seen[$0]++' | head -5 | paste -sd, - | sed 's/,/, /g' || true
}
started_at=$(date +%s)
took() { local s=$(( $(date +%s) - started_at )); printf '%d:%02d' $(( s / 60 )) $(( s % 60 )); }
beside() {   # name, command...: started, to run beside the rest; `gather` waits for it
  local name=$1 n=${#STEPS[@]}
  NAMES[n]=$name
  shift
  COMMANDS[n]="$*"
  rm -f "$WORK/step$n.code"               # an earlier step's of the same number: how this one went is only its own to say
  set -m                                  # a process group of its own, so it can be stopped whole, and gets Ctrl-C
  # (`||`: with set -e, one that fails would end this before it's written.)
  ( code=0; "$@" || code=$?; echo "$code" > "$WORK/step$n.code"; exit $code ) > "$WORK/step$n.log" 2>&1 < /dev/null &
  STEPS[n]=$!
  set +m
  echo "   $(took)  started: $name"
}
gather() {   # waits for every step started, and says how each went, in order
  local n said bad
  for n in ${STEPS[@]+"${!STEPS[@]}"}; do
    wait "${STEPS[n]}" 2> /dev/null || true
    echo; echo "== ${NAMES[n]}"
    cat "$WORK/step$n.log"
    said=$(counts "$WORK/step$n.log")
    if [ "$(cat "$WORK/step$n.code" 2> /dev/null)" = 0 ]; then
      results+=("${NAMES[n]}: ${said:-ok}")
      printf '%s\t%s\t%s\n' "${NAMES[n]}" "$(cksum <<<"${COMMANDS[n]}")" "${said:-ok}" >> "$PASSED"
    else
      bad=$(names "$WORK/step$n.log")
      failures+=("${NAMES[n]}: FAILED${said:+ ($said)}${bad:+: $bad}")
      failed=1
    fi
    echo "   $(took)  done: ${NAMES[n]}"
  done
  STEPS=()
}
NAMES=() COMMANDS=()
step() {     # name, command...: beside the rest, unless it passed before
  local said
  if said=$(before "$@"); then results+=("$1: $said (before)"); echo "   $1 passed on this commit before: $said"
  else beside "$@"; fi
}

export LEADERTAPE_REQUIRE_E2E=1
if [ -n "$BASE" ]; then export LEADERTAPE_CHANGED_SINCE=$BASE; fi
SUITE=(.venv/bin/pytest -q -rfEs --ignore=tests/test_release.py)
if [ "$OS" = Linux ]; then SUITE+=(-o tmp_path_retention_policy=failed); fi
workers=${LEADERTAPE_CHECK_WORKERS:-}
if [ "$OS" = Linux ] && [ -z "$workers" ] && [ "$suite" = true ]; then
  need python3.13
  workers=$(python3.13 "$HERE/scripts/checks/workers.py")
fi
if [ -n "$workers" ]; then
  [[ "$workers" =~ ^[0-9]+$ ]] || { echo "LEADERTAPE_CHECK_WORKERS needs a worker count"; exit 2; }
  SUITE+=(-n "$workers")
  echo "Suite workers: $workers"
fi
[ "$browsers" = true ] || SUITE+=('--ignore-glob=tests/test_e2e_*.py')
[ "$audio" = true ] || SUITE+=(--ignore=tests/sound)
RELEASE=(.venv/bin/pytest -q -rfEs -n 2 tests/test_release.py)
TYPES=(npm --prefix web run typecheck)
PAGE=(npm --prefix web test)
APP=(bash -c 'mac/build.sh --check-hooks && cd mac && swift test')     # one after the other: they share a build folder
CHECK=(mac/check.sh --no-build)
SITE=(site/check.sh)

# What can't pass is said now, not after the rest: mac/check.sh, with the screen locked or a Leadertape open.
[ "$app" = true ] && needed mac/check.sh "${CHECK[@]}" && check_app=true || check_app=false
if [ "$OS" = Darwin ] && [ "$release" = true ]; then
  need swift hdiutil codesign
  [ "$(uname -m)" = arm64 ] || { echo "The release tests require Apple silicon."; exit 1; }
fi
if [ "$check_app" = true ] && ! why=$("$HERE/mac/check.sh" --can-run); then
  echo; echo "== Not run: mac/check.sh can't be, now. $why"
  status error "Not run: $why"
  posted=1
  exit 1
fi

echo; echo "== Setting up, from ${SHA:0:12}"
if [ "$mode" = pr ]; then
  git worktree add -q --detach "$TREE" "$SHA"
  cd "$TREE"
  if [ "$OS" = Darwin ] && [ -d "$MAIN/mac/.cache" ]; then cp -cR "$MAIN/mac/.cache" mac/.cache; fi
  # The app also builds the page. Keep it out of the browser tests' tree.
  if [ "$check_app" = true ]; then
    git worktree add -q --detach "$WORK/app" "$SHA"
    [ -d mac/.cache ] && cp -cR mac/.cache "$WORK/app/mac/.cache"
    cd "$WORK/app"
    beside "app and swift" "${APP[@]}"
    cd "$TREE"
  fi
fi
# The venv, the page and its tools: for the suite, the types, the page's own tests and the release tests, if any
# of them is to run.
if { [ "$suite" = true ] && needed suite "${SUITE[@]}"; } || { [ "$types" = true ] && needed types "${TYPES[@]}"; } ||
   { [ "$page" = true ] && needed page "${PAGE[@]}"; } ||
   { [ "$release" = true ] && needed release "${RELEASE[@]}"; }; then
  prepare "$browsers"
fi
echo "   $(took)  set up"

[ "$suite" = false ] || step "suite" "${SUITE[@]}"
[ "$types" = false ] || step "types" "${TYPES[@]}"
[ "$page" = false ] || step "page" "${PAGE[@]}"
[ "$release" = false ] || step "release" "${RELEASE[@]}"
[ "$site" = false ] || step "site" "${SITE[@]}"
gather
if [ "$mode" = local ] && [ "$check_app" = true ]; then
  # In a local checkout build after the other steps have finished using the page.
  beside "app and swift" "${APP[@]}"
  gather
fi
app_made=$(cat "$WORK/step0.code" 2> /dev/null || echo 1)      # the app's was the first step, if there was one
if [ "$app" = true ]; then
  # Last, and alone. (Not if the app or its Swift tests failed: that has been said.)
  if [ "$check_app" = false ] || [ "$app_made" = 0 ]; then
    if [ "$check_app" = true ] && [ "$mode" = pr ]; then cd "$WORK/app"; fi
    step "mac/check.sh" "${CHECK[@]}"
    gather
    if [ "$mode" = pr ]; then cd "$TREE"; fi
  else
    failures+=("mac/check.sh: not run")
  fi
fi
results=(${failures[@]+"${failures[@]}"} ${results[@]+"${results[@]}"})
[ ${#results[@]} -gt 0 ] || results=("nothing to check: docs only")

summary=$(printf '%s; ' "${results[@]}"); summary=${summary%; }
echo; echo "== $summary"
if [ "$mode" = local ]; then exit "$failed"; fi
now=$(gh pr view "$PR" --json headRefOid --jq .headRefOid || true)
if [ -n "$now" ] && [ "$now" != "$SHA" ]; then
  echo "#$PR has moved on to ${now:0:12} since this run began: this was ${SHA:0:12}'s. Run it again for the new one."
fi
state=success
if [ "$failed" != 0 ]; then state=failure; fi
posted=1
if [ "$publish" = false ] || ! status "$state" "$summary"; then
  echo "$CONTEXT on ${SHA:0:12}: $state. No final status posted. Check gh commit status permissions. Log: $LOG" >&2
  exit 2
fi
echo "Posted \"$CONTEXT\" on ${SHA:0:12}: $state. Log: $LOG"
exit $failed
