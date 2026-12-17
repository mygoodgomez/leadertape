#!/bin/bash
# Runs a pull request's checks on this Mac, and posts the result on its head commit as the "Checks on a Mac" commit
# status, which the ruleset on main requires before a pull request merges.
#
#   ./checks.sh [pull request number]      (default: the open pull request of the branch checked out here)
#
# What runs is what AGENTS.md's "Checking a change" asks for, chosen from what the pull request changes (below): the
# whole suite with the browser tests required, the page's types and the browser tests in Safari's engine, the Swift
# tests and mac/check.sh, site/check.sh. Not the waiting tests three times: run those by hand when a test that waits
# on something changes (AGENTS.md says how).
#
# The commit checked is the pull request's branch as it is on GitHub when the run starts. Just after a push, GitHub
# takes a few seconds to move the pull request on to it, so the run waits for that (up to two minutes), or it would
# check, and post on, the commit before. Run from that branch, it stops if what's here isn't what's on GitHub: push
# first. If the pull request moves on while it runs, it says so at the end: the status is the older commit's.
#
# That commit is checked out in a temporary worktree with its own venv, so the page is built and the tests run from
# exactly that commit, whatever is checked out or changed here: the status says that commit passed.
# The status is pending while it runs, then success or failure with the counts; a run stopped early says so. The log
# is kept in ~/Library/Logs/leadertape-checks. The tests point Leadertape's folders at temporary ones themselves.
set -euo pipefail

CONTEXT="Checks on a Mac"
HERE_BRANCH=$(git rev-parse --abbrev-ref HEAD)     # what's checked out where it's run, before going to the main checkout
HERE_SHA=$(git rev-parse HEAD)
HERE=$(cd "$(dirname "$0")" && pwd)                # this checks.sh's own checkout, whose mac/check.sh it asks
if [ $# -gt 0 ]; then
  PR=$1
else
  PR=$(gh pr view --json number --jq .number) \
    || { echo "checks.sh: no pull request for $HERE_BRANCH: give its number" >&2; exit 2; }
fi
MAIN=$(cd "$(git rev-parse --path-format=absolute --git-common-dir)/.." && pwd)   # the main checkout, for its caches
cd "$MAIN"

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
git fetch -q origin main
git fetch -q "$FROM" "refs/heads/$BRANCH"
git cat-file -e "$SHA^{commit}"

LOGS=~/Library/Logs/leadertape-checks
mkdir -p "$LOGS"
LOG="$LOGS/$PR-${SHA:0:12}.log"
WORK=$(cd "$(mktemp -d -t leadertape-checks)" && pwd -P)   # its real path: npm ci --prefix (mac/build.sh) fails through /var → /private/var
TREE="$WORK/leadertape"

status() {   # state, description (GitHub keeps 140 characters of it)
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

posted=""
finish() {
  local code=$?
  if [ -z "$posted" ]; then
    status error "Stopped before the end (exit $code): see $(basename "$LOG") on the Mac" || true
    echo "checks.sh: stopped before the end; the status says so. Log: $LOG" >&2
  fi
  cd "$MAIN"
  stop_ibtoold
  git worktree remove --force "$TREE" 2> /dev/null || true
  rm -rf "$WORK"
}
trap finish EXIT
trap 'exit 130' INT TERM

echo "Pull request #$PR, commit ${SHA:0:12}. Log: $LOG"
status pending "Running on a Mac, from $(date '+%H:%M')"
exec > >(tee "$LOG") 2>&1

if [ "$(git merge-base origin/main "$SHA")" != "$(git rev-parse origin/main)" ]; then
  echo "Note: the branch isn't up to date with main; this checks the branch as it is."
fi

# What changed, and what that needs. A change to .github/ runs everything, as .github/workflows/checks.yml does on
# main.
CHANGED=$(git diff --name-only "$(git merge-base origin/main "$SHA")" "$SHA")
echo "Changed:"; sed 's/^/  /' <<<"$CHANGED"
touched() { grep -qE "$1" <<<"$CHANGED" && echo true || echo false; }      # any of these
other() { grep -qvE "$1" <<<"$CHANGED" && echo true || echo false; }       # anything but these
all=$(touched '^\.github/')
either() { [ "$all" = true ] && echo true || "$@"; }
engine=$(either other '^(docs/|site/|[^/]+\.md$)')
browsers=$(either touched '^(src/|web/|tests/|pyproject\.toml)')
release=$(either touched '^(mac/|pyproject\.toml|CHANGELOG\.md|LICENSE|tests/test_release\.py|tests/conftest\.py)')
swift=$(either touched '^mac/(Sources|Tests|Package)')
app=$(either touched '^mac/')
site=$(either touched '^(site/|web/src/moving-paper\.|web/src/index\.css)')     # the site has the page's moving dots

# What can't pass is said now, not after the rest: mac/check.sh, with the screen locked or a Leadertape open.
if [ "$app" = true ] && ! why=$("$HERE/mac/check.sh" --can-run); then
  echo; echo "== Not run: mac/check.sh can't be, now. $why"
  status error "Not run: $why"
  posted=1
  exit 1
fi

echo; echo "== Setting up, from ${SHA:0:12}"
git worktree add -q --detach "$TREE" "$SHA"
cd "$TREE"
[ -d "$MAIN/mac/.cache" ] && cp -cR "$MAIN/mac/.cache" mac/.cache      # an APFS clone: instant, no extra space
"$(brew --prefix)/bin/python3.13" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e '.[dev]'                                     # builds the page too
test -f src/leadertape/server/static/index.html

results=()
failed=0
counts() {   # what pytest said at the end of a log, such as "747 passed, 2 skipped"; nothing if it isn't pytest's
  grep -Eo '[0-9]+ (passed|failed|skipped|errors?|xfailed|xpassed)' "$1" | tail -4 | paste -sd, - | sed 's/,/, /g' || true
}
run() {   # name, then the command; adds "name: what pytest said, or ok" to the results
  local name=$1; shift
  echo; echo "== $name"
  local out="$WORK/step.log" said
  if "$@" 2>&1 | tee "$out"; then
    said=$(counts "$out")
    results+=("$name: ${said:-ok}")
  else
    said=$(counts "$out")
    results+=("$name: FAILED${said:+ ($said)}")
    failed=1
  fi
}

if [ "$engine" = true ] || [ "$browsers" = true ] || [ "$release" = true ]; then
  .venv/bin/playwright install chromium webkit > /dev/null
  run "suite" env LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest -q
fi
if [ "$engine" = true ]; then
  run "types" bash -c 'cd web && npm run typecheck'
fi
if [ "$browsers" = true ]; then
  run "webkit" env LEADERTAPE_E2E_BROWSER=webkit LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest -q -n 4 tests/test_e2e.py
fi
if [ "$swift" = true ]; then
  run "swift" bash -c 'mac/sparkle.sh && cd mac && swift test'
fi
if [ "$app" = true ]; then
  stop_ibtoold
  run "mac/check.sh" mac/check.sh
fi
if [ "$site" = true ]; then
  run "site" site/check.sh
fi
[ ${#results[@]} -gt 0 ] || results=("nothing to check: docs only")

summary=$(printf '%s; ' "${results[@]}"); summary=${summary%; }
echo; echo "== $summary"
if [ $failed = 0 ]; then
  status success "$summary"
else
  status failure "$summary"
fi
posted=1
echo "Posted \"$CONTEXT\" on ${SHA:0:12}: $([ $failed = 0 ] && echo success || echo failure). Log: $LOG"
now=$(gh pr view "$PR" --json headRefOid --jq .headRefOid || true)
if [ -n "$now" ] && [ "$now" != "$SHA" ]; then
  echo "#$PR has moved on to ${now:0:12} since this run began: this was ${SHA:0:12}'s. Run it again for the new one."
fi
exit $failed
