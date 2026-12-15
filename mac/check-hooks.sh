#!/bin/bash
# Whether an app was built with mac/check.sh's hooks (`mac/build.sh --check-hooks`: the compilation condition
# CHECK_HOOKS, main.swift), which a copy anyone installs must never have (issue vinylrip#181):
#
#   mac/check-hooks.sh APP     # exits 0 saying what it found if APP has them, 1 if it hasn't; 2 if there's no app
#
# Built with them, Info.plist says so (LeadertapeCheckHooks), and the shell's binary holds the names of what only a
# check sets: LEADERTAPE_SHELL_INFO, LEADERTAPE_UNSEEN and LEADERTAPE_UPDATE_FEED. Without them, the code that reads
# those isn't compiled in, so their names aren't in it: a binary without them can't read them. Either sign is enough.
# (The launch arguments' names are too short for this: Swift keeps a string of up to 15 bytes inside the code, not
# as text in the binary.)

set -euo pipefail
APP=${1:?mac/check-hooks.sh APP}
BIN=$APP/Contents/MacOS/Leadertape
[ -f "$BIN" ] && [ -f "$APP/Contents/Info.plist" ] || { echo "There's no app at $APP." >&2; exit 2; }

found=()
if [ "$(/usr/libexec/PlistBuddy -c 'Print :LeadertapeCheckHooks' "$APP/Contents/Info.plist" 2>/dev/null)" = true ]; then
  found+=("Info.plist's LeadertapeCheckHooks")
fi
# (Every byte of it, not `strings`, which reads only what's in the binary's segments.)
names=$(LC_ALL=C grep -a -o -E 'LEADERTAPE_(SHELL_INFO|UNSEEN|UPDATE_FEED)' "$BIN" | sort -u | tr '\n' ' ' || true)
[ -z "$names" ] || found+=("${names% } in its binary")
if [ ${#found[@]} = 0 ]; then
  echo "$APP: without mac/check.sh's hooks"
  exit 1
fi
printf '%s: built with mac/check.sh'"'"'s hooks (' "$APP"
printf '%s' "${found[0]}"
[ ${#found[@]} = 1 ] || printf '; %s' "${found[@]:1}"
echo ")"
