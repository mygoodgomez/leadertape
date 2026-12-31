#!/bin/bash
# The check for the Mac app (docs/mac-app.md, “Checking it”), on the app mac/build.sh makes:
#
#   mac/check.sh                 # builds the app for checks, then checks it
#   mac/check.sh --no-build      # checks dist/Leadertape.app as it is (built for checks)
#   mac/check.sh --screenshot    # and takes a screenshot of the window (with --no-build too)
#   mac/check.sh --can-run       # only says whether it can run now (below), and why not
#
# It can't run with the screen locked (the page draws nothing while its window can't be seen, so it never says it's
# ready) or with a Leadertape open, so it looks for both before it builds anything, and stops with the reason.
#
# First, what the bundle holds for the Dock and About: the icon Info.plist names, with its sizes (and with Liquid
# Glass, in Assets.car), the licences About's "Acknowledgements" opens, and the build number mac/build-number.sh makes;
# and that Info.plist doesn't set LSMultipleInstancesProhibited, so another user account can open Leadertape while this
# one has it open. And that every module the engine imports loads in the app, whose Python is compiled only: that's
# mac/check-modules.sh, which needs no window, so it can be run by itself with the screen locked. So can
# mac/check-ffmpeg.sh: that ffmpeg and ffprobe load only macOS's own libraries and the app's own, and start, and that
# ffmpeg has all the engine asks for.
#
# It launches the app on a pretend interface (a made-up side, played in real time), with everything Leadertape keeps
# (rips, settings, cache, token, both folders) and the app's logs in a temporary folder, never the person's own.
# It sees the launch screen come first, and go once the page says it has drawn (which it says through the bridge,
# with its theme and its title bar, where "Leadertape" is in none of the places to click, so the window moves by it),
# and the microphone not asked for (on the pretend interface, nothing would be recorded from it, and the question
# would be on the screen), and New rip asking through the bridge whether it may
# record (allowed, on the pretend interface, so it says nothing). Then, through the engine the app started and with
# the token it made, as the page would: it records ten seconds, stops, and sees the rip with its recording. While it
# records, the app holds a power assertion that keeps the Mac from falling asleep by itself (`pmset -g assertions`, only
# read), and lets it go once the recording's saved. It sends the test notification, and records again to the end of the
# side, which stops by itself and notifies; it sees each become a notification with the engine's words, about the right
# rip (written into the shell's info file: a launch for a check never shows one, nor has macOS ask whether it may), and
# a click on the last open that rip. It ends the engine, as if it had crashed, and sees the window say so. It quits the
# app (SIGTERM, as logging out does), and checks that it asked nothing, that nothing of the app's is left running, and
# that the rip is still there.
#
# The engine goes by this Mac's macOS, as the shell gives it, for System Settings' words (issue vinylrip#148), and "Open
# System Settings" for a refused folder would open the address the engine's table has for it (a check opens nothing).
#
# Without the token the app made, the engine refuses everything, the page itself, an event stream and the audio
# included, and the page isn't written with it (issue vinylrip#141): the shell gives the page it, and puts it in the web view's
# cookies, with which the page fetches, streams, and plays the recording on an <audio> element (muted).
#
# It switches the app's switches in the page, as a person would in Settings, and sees the shell keep them, tell
# what obeys them, and give them to the page again as it loads again. To do this, a launch for a check runs what
# check.sh asks in its page (Switches.swift). The next launch begins with the defaults.
#
# The menu bar item, written into the shell's info file (a launch for a check puts nothing in the menu bar): none
# while nothing records, nor while the first recording records with "Show the recording in the menu bar" switched off;
# there at once when it's switched on, and gone and back as it's switched off and on; its time, status line and levels
# those of the engine's recording; "Open Leadertape" taking the page to the rip; "Stop Recording" stopping it, and the
# item gone once it's saved. And there, with the window closed, while the last launch records. Before any of it,
# `swift test` checks what the item works out from the engine's lines.
#
# Then it quits while a record is being recorded, with the window closed: the app is launched with launch
# arguments that close its window once the page has drawn, and press the buttons named on the questions it asks
# before quitting. The recording carries on with the window closed, the Mac kept awake. SIGTERM: the window comes
# back with the engine's question, answered “Keep recording”, and the app carries on recording; SIGTERM again,
# answered “Stop and quit”: nothing of the app's is left running, the rip is kept with what was recorded, and the
# assertion is gone.
#
# Then files from the Finder, the Dock and the window, each a recording in a folder of the person's own: one opened
# as the Finder and the Dock open it (asked of a launch for a check on SIGUSR2, then again from outside the app with
# `open -a`, an Apple event to the app already running), a rip of it where it is, and its rip again the second time; a
# file the engine can't read, refused in its words; the first again in a second Leadertape (`open -n`), which hands
# it to the one running and quits (one for each person: issue vinylrip#140); and one dropped on New rip, where the page asks the shell where it
# came from. Nothing is copied. Then the bar on the Dock icon (written into the info file: a launch for a check has no
# Dock icon) while those tracks are ID'd, as its switch says, at once, and while the files are made, gone after. While
# they're ID'd, the app pretends to be in front (the `.do` file's `front`): the test notification shows all the same,
# the ID's is held back, and once it isn't in front, making the files notifies. And File › Show in Finder, only once
# the success screen is up, noting the file it would show (a check opens no Finder window). The engine reaches no catalog on the network in any launch: its proxy is a port nothing listens on.
#
# Then it launches the app with an engine that can't start (its pretend side isn't there), sees the window say so,
# with the engine's own words in its log, and quits it again, with nothing left running.
#
# Last, opened where it can't be updated (issue vinylrip#135): from the disk image, and from Downloads, where macOS runs it
# from a hidden copy (App Translocation). Run from dist/, none of the launches above asked. These two pretend to be
# there (`--pretend-at`, `--pretend-from`: Applications.swift); the disk image is a real one, made here and mounted
# read-only where the Finder doesn't show it. Each time the sheet asking for Leadertape to be moved into Applications
# comes before the engine starts, in the shell's words. “Not now” carries on: the engine starts and the page is
# shown. “Quit and open Applications” quits, the engine never started, noting what it would have shown in the Finder
# (Applications, and the Leadertape that was opened: a check opens no Finder window). Nothing is moved anywhere.
#
# Then updates, by Sparkle: a copy of this app as version N, in a temporary folder, updated to N+1 from a feed and
# disk image served on 127.0.0.1, made as a release's are and signed with a throwaway key. A download whose signature
# isn't the key's is refused, and a feed changed after it was signed. While a record is being recorded, a check by
# itself finds N+1 and shows nothing; Install Update meanwhile downloads it and says why it waits, in the engine's
# words; once the recording's saved, N+1 is installed and opened by Sparkle, with N's rip as it was. And N again, the
# update waiting while it records: ⌘Q asks as ever, and so does SIGTERM; quit, N+1 is installed in its place but not
# opened, with what was recorded kept.
#
# Nothing of the app is seen while it's checked (LEADERTAPE_UNSEEN, in main.swift): it takes no focus, and its window,
# though on the screen as the page needs, is transparent and lets clicks through. With --screenshot it's seen.
# The screenshot is asked for, as it needs Screen Recording for the app this runs in (Terminal, say): without it,
# macOS puts a question about it on the screen.
#
# What a script can't see is for the eyes: the menus, the Dock, a notification, a permission prompt.
#
# What it checks is a build for checks (`mac/build.sh --check-hooks`, issue vinylrip#181): the shell compiled with what only a
# check needs (CHECK_HOOKS: the info file, SIGUSR1 and SIGUSR2, the launch arguments, LEADERTAPE_UNSEEN's driver for
# Sparkle), which mac/install.sh and mac/release.sh leave out. So it checks a build that differs from the one
# released by that alone, not the very same one. It sees that it has them, and that a build without them has none.

set -euo pipefail
cd "$(dirname "$0")"
APP=$(cd .. && pwd)/dist/Leadertape.app
build=1 shot= only_whether=
for arg in "$@"; do
  case $arg in
    --no-build) build= ;;
    --screenshot) shot=1 ;;
    --can-run) only_whether=1 ;;
    *) echo "mac/check.sh [--no-build] [--screenshot] | --can-run"; exit 2 ;;
  esac
done
# Any Leadertape of this user's, found by its process's name: a command line that only names the app's path (a script
# waiting for it to quit, say) isn't one. Another user account's doesn't count: each account runs its own (issue vinylrip#140).
can_run() {
  if ioreg -n Root -d1 | grep '"CGSSessionScreenIsLocked" *= *Yes' >/dev/null; then      # (not -q: with pipefail, ioreg cut off would be a no)
    echo "The screen is locked: unlock it and run this again."
    return 1
  fi
  local running
  running=$(for pid in $(pgrep -x -U "$(id -u)" Leadertape); do ps -o pid=,command= -p "$pid"; done)
  [ -z "$running" ] || { echo "A Leadertape app is running already, and only one may be: quit it first. ($running)"; return 1; }
}
can_run || exit 1
[ -z "$only_whether" ] || exit 0
[ -z "$build" ] || ./build.sh --check-hooks
[ -d "$APP" ] || { echo "There's no app at $APP: mac/build.sh --check-hooks makes it."; exit 1; }
./check-hooks.sh "$APP" >/dev/null || {
  echo "$APP was built without mac/check.sh's hooks, so it can't be checked: mac/build.sh --check-hooks makes one."
  exit 1
}

ok() { printf '  ok  %s\n' "$*"; }
fail() { printf 'FAILED  %s\n' "$*"; quit; detach; [ -n "${T:-}" ] && { echo "--- engine.log"; tail -20 "$T/logs/engine.log" 2>/dev/null; echo "--- shell.log"; tail -20 "$T/logs/shell.log" 2>/dev/null; echo "(all in $T)"; }; exit 1; }

# The processes running a program from inside this app: the shell, its Python (the engine, the recorder) and
# ffmpeg, which is started by name and so is found by the file it runs. lsof names files by their real path, so the
# app's is too: a copy in the temporary folder is in /private/var, which $TMPDIR calls /var.
ours() {
  local app
  app=$(cd "$(dirname "$APP")" 2>/dev/null && pwd -P)/$(basename "$APP")
  lsof -d txt -Fpn 2>/dev/null | awk -v app="$app/" '/^p/ { pid = substr($0, 2) } /^n/ { if (index(substr($0, 2), app) == 1) print pid }' | sort -u
}
# On the way out, however it ends: the app this launched, quit; and if it's still there 10 s later (asking whether
# to quit, say), killed, which stops its engine too.
quit() {
  [ -n "${SHELL_PID:-}" ] && kill -TERM "$SHELL_PID" 2>/dev/null || return 0
  for _ in $(seq 100); do kill -0 "$SHELL_PID" 2>/dev/null || return 0; sleep 0.1; done
  kill -KILL "$SHELL_PID" 2>/dev/null || true
}
# The disk image check.sh mounts (below), let go of.
detach() {
  [ -n "${VOLUME:-}" ] || return 0
  hdiutil detach -quiet "$VOLUME" 2>/dev/null || hdiutil detach -quiet -force "$VOLUME" 2>/dev/null || true
  VOLUME=
}
# And an end with nothing wrong that isn't the end (`finished`) is a failure: macOS's bash (3.2), stopped by `set -u`
# on a variable that isn't set, exits with 0 when there's a trap.
on_exit() {
  local status=$?
  quit
  detach
  [ -z "${SERVER_PID:-}" ] || kill "$SERVER_PID" 2>/dev/null || true
  [ -z "${UDOMAIN:-}" ] || { defaults delete "$UDOMAIN" >/dev/null 2>&1 || true; rm -f "$HOME/Library/Preferences/$UDOMAIN.plist"; }
  [ -z "${U:-}" ] || for copy in "$U/Apps/Leadertape.app" "$U/next/Leadertape.app"; do
    [ ! -d "$copy" ] || "$LSREGISTER" -u "$copy" 2>/dev/null || true       # forgotten by Launch Services
  done
  forget_plain
  [ -n "${finished:-}" ] || [ "$status" -ne 0 ] || { echo "FAILED  check.sh stopped before its end (see above)"; exit 1; }
}
# The copy without the hooks (at the end), forgotten by Launch Services, and what it kept taken away.
forget_plain() {
  [ -n "${PLAIN_ID:-}" ] || return 0
  "$LSREGISTER" -u "$T/plain/Leadertape.app" 2>/dev/null || true
  defaults delete "$PLAIN_ID" >/dev/null 2>&1 || true
  local lib=$HOME/Library
  rm -rf "$lib/Preferences/$PLAIN_ID.plist" "$lib/WebKit/$PLAIN_ID" "$lib/Caches/$PLAIN_ID" "$lib/HTTPStorages/$PLAIN_ID" \
         "$lib/HTTPStorages/$PLAIN_ID.binarycookies" "$lib/Saved Application State/$PLAIN_ID.savedState"
  PLAIN_ID=
}
LSREGISTER=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
trap on_exit EXIT
can_run || exit 1                            # (again: the build took a minute)

# A field of a JSON file: field FILE a.b.0.c (empty for null, or when there's no such field).
field() {
  /usr/bin/python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    try:
        d = d[int(k)] if isinstance(d, list) else d[k]
    except (IndexError, KeyError, TypeError):       # not there (yet): as null
        d = None
        break
print("" if d is None else ",".join(map(str, d)) if isinstance(d, list) else d)' "$1" "$2"
}

T=$(mktemp -d "${TMPDIR%/}/leadertape-check.XXXXXX")
echo "The app: $APP"
echo "Its data and logs: $T"

# What the shell works out by itself from what the engine sends (the menu bar item's time and levels): `swift test`.
./sparkle.sh >/dev/null                      # (Sparkle, the shell's binary target, as build.sh fetches it)
swift test > "$T/swift-test.log" 2>&1 || fail "swift test: $(grep -E 'error|✘|failed' "$T/swift-test.log" | tail -20)"
ok "swift test: $(grep -Eo 'Test run with [0-9]+ tests?' "$T/swift-test.log" | tail -1 | sed 's/Test run with //'), passed"

# The icon Info.plist names (CFBundleIconFile, ".icns" or not), there. Made flat (without Xcode), with every size
# iconutil makes one of. With Liquid Glass, also in Assets.car (CFBundleIconName), as the icon macOS 26 and later
# draw in each appearance, with the pictures actool drew of it for the macOS before; the .icns is then Xcode's
# drawing of it, which goes up to 256 px.
ICON=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconFile' "$APP/Contents/Info.plist" 2>/dev/null) ||
  fail "Info.plist names no icon (CFBundleIconFile)"
ICON=$APP/Contents/Resources/${ICON%.icns}.icns
[ -s "$ICON" ] || fail "Info.plist names the icon $(basename "$ICON"), and it isn't in Contents/Resources"
iconutil -c iconset -o "$T/icon.iconset" "$ICON" || fail "iconutil can't read $(basename "$ICON")"
CAR=$APP/Contents/Resources/Assets.car
sizes="16 32 128 256 512" glass=
if [ -f "$CAR" ]; then
  NAME=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconName' "$APP/Contents/Info.plist" 2>/dev/null) ||
    fail "there's an Assets.car, and Info.plist names no icon in it (CFBundleIconName)"
  assetutil --info "$CAR" > "$T/assets.json" 2>/dev/null || fail "assetutil can't read Assets.car"
  /usr/bin/python3 - "$T/assets.json" "$NAME" <<'PY' || fail "Assets.car has no icon $NAME with Liquid Glass and pictures"
import json, sys
assets, name = json.load(open(sys.argv[1]))[1:], sys.argv[2]
# The layered icon (its groups are named NAME/Group) and the pictures drawn of it for the macOS before.
kinds = {a.get("AssetType") for a in assets if a.get("Name") == name}
sys.exit(0 if {"IconImageStack", "Icon Image"} <= kinds else 1)
PY
  sizes="16 128" glass=", and in Assets.car ($NAME) with Liquid Glass"
fi
for size in $sizes; do
  for name in "icon_${size}x$size.png:$size" "icon_${size}x$size@2x.png:$((size * 2))"; do
    got=$(sips -g pixelWidth "$T/icon.iconset/${name%:*}" 2>/dev/null | awk '/pixelWidth/ { print $2 }')
    [ "$got" = "${name#*:}" ] || fail "the icon has no ${name%:*} of ${name#*:} px"
  done
done
ok "the icon: $(basename "$ICON"), named by Info.plist, $(set -- $sizes; echo "$1") to $(( ${sizes##* } * 2 )) px$glass"
[ -s "$APP/Contents/Resources/licences/README.txt" ] || fail "no licences, with their README.txt, for About's Acknowledgements"
ok "the licences, for About's Acknowledgements: $(ls "$APP/Contents/Resources/licences" | wc -l | tr -d ' ') in Contents/Resources/licences"
# Every module the engine imports, in the app's own Python, which ships compiled only (issue #153).
modules=$(./check-modules.sh "$APP" 2>&1) || fail "the engine's modules in the app: $modules"
ok "the engine's modules: $modules"
ffmpeg=$(./check-ffmpeg.sh "$APP" 2>&1) || fail "the app's ffmpeg: $ffmpeg"
while IFS= read -r line; do ok "$line"; done <<<"$ffmpeg"
# The version, and the build number Sparkle compares: the one build-number.sh makes from it, never one from git.
VERSION=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")
BUILD=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist")
[ "$BUILD" = "$(./build-number.sh)" ] || fail "Info.plist's build number is $BUILD, not $(./build-number.sh) (mac/build-number.sh)"
ok "the version: $VERSION, build $BUILD, as About shows them"
# No LSMultipleInstancesProhibited (issue vinylrip#140): it would keep another user account on this Mac from opening
# Leadertape while it's open in this one. One for each account is the shell's, checked below.
! /usr/libexec/PlistBuddy -c 'Print :LSMultipleInstancesProhibited' "$APP/Contents/Info.plist" >/dev/null 2>&1 ||
  fail "Info.plist sets LSMultipleInstancesProhibited, which keeps other user accounts from opening Leadertape"
ok "Info.plist doesn't set LSMultipleInstancesProhibited: another user account can open Leadertape meanwhile"

mkdir -p "$T/home"
printf '{"recordings_folder": "%s", "files_folder": "%s"}\n' "$T/Recordings" "$T/Processed Rips" > "$T/home/settings.json"
# The side: 20 s at 48 kHz, 24-bit, slightly different in each channel. Made with the app's own ffmpeg.
"$APP/Contents/Resources/bin/ffmpeg" -v error -f lavfi \
  -i "aevalsrc=0.3*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*0.5*t))|0.3*sin(2*PI*277*t):s=48000:d=20" -c:a pcm_s24le "$T/side.wav"

# check_env INFO SIDE: in $ENV, the environment of a launch for the check: everything in $T, its pretend interface
# playing SIDE, INFO where it says what it shows. And no catalog on the network is reached: the engine's proxy is a
# port nothing listens on, so a lookup fails at once, as offline.
check_env() {
  ENV=(--env LEADERTAPE_UNSEEN="$([ -n "$shot" ] || echo 1)"
       --env LEADERTAPE_HOME="$T/home" --env LEADERTAPE_CACHE="$T/cache" --env LEADERTAPE_ENV="$T/home/.env"
       --env LEADERTAPE_LOGS="$T/logs" --env LEADERTAPE_SHELL_INFO="$1" --env LEADERTAPE_FAKE_INPUT="$2"
       --env HTTPS_PROXY=http://127.0.0.1:9 --env HTTP_PROXY=http://127.0.0.1:9 --env NO_PROXY=127.0.0.1,localhost)
}
# launch INFO SIDE [ARG…]: the app, launched for the check (check_env), and ARGs as launch arguments. Its pid in
# $SHELL_PID once it has said.
launch() {
  local info=$1 side=$2
  shift 2
  check_env "$info" "$side"
  open -n $([ -n "$shot" ] || echo -g) "${ENV[@]}" "$APP" ${1+--args "$@"}
  for _ in $(seq 100); do [ -s "$info" ] && break; sleep 0.1; done
  [ -s "$info" ] || fail "the app didn't start within 10 s"
  SHELL_PID=$(field "$info" shell_pid)
}
# until INFO FIELD VALUE SECONDS: waits until the app says FIELD is VALUE; fails if it doesn't in time.
until_said() {
  for _ in $(seq $(( $4 * 10 ))); do
    [ "$(field "$1" "$2")" = "$3" ] && return
    sleep 0.1
  done
  fail "the app's $2 is $(field "$1" "$2"), not $3, after $4 s"
}
# all_gone: checks that nothing of the app's is left running 20 s after it was asked to quit.
all_gone() {
  for _ in $(seq 200); do
    [ -z "$(ours)" ] && break
    sleep 0.1
  done
  left=$(ours)
  [ -z "$left" ] || fail "still running 20 s after quitting: $(ps -o pid=,command= -p "$(echo $left | tr ' ' ',')")"
  SHELL_PID=
}
# all_quit: quits the app (SIGTERM), and checks that nothing of the app's is left running 20 s later.
all_quit() {
  kill -TERM "$SHELL_PID"
  all_gone
}
# assertion: the power assertion the app (pid $SHELL_PID) holds to keep the Mac from falling asleep by itself, as
# `pmset -g assertions` lists it, or nothing.
assertion() {
  pmset -g assertions | grep -E "pid $SHELL_PID\(Leadertape\).*PreventUserIdleSystemSleep" || true
}
# held SECONDS / let_go SECONDS: waits until the app holds the assertion, or doesn't any more; fails if it doesn't.
held() {
  for _ in $(seq $(( $1 * 10 ))); do [ -n "$(assertion)" ] && return; sleep 0.1; done
  fail "pmset -g assertions shows no PreventUserIdleSystemSleep of the app's after $1 s"
}
let_go() {
  for _ in $(seq $(( $1 * 10 ))); do [ -z "$(assertion)" ] && return; sleep 0.1; done
  fail "the app still holds its assertion $1 s after: $(assertion)"
}
# in_page INFO JS: has the app (a launch for a check only) run JS in its page, on SIGUSR2 (Switches.swift), and puts
# the string it gives back in $SAID.
DONE=0
in_page() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; print(json.dumps({"n": int(sys.argv[1]), "eval": sys.argv[2]}))' \
    "$DONE" "$2" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
  SAID=$(field "$info" switches.in_page.said)
}
# until_page INFO JS SAYS SECONDS: runs JS in the app's page until it gives back SAYS; fails if it doesn't in time.
until_page() {
  for _ in $(seq $(( $4 * 4 ))); do
    in_page "$1" "$2"
    [ "$SAID" = "$3" ] && return
    sleep 0.25
  done
  fail "in the page, $2 gave “${SAID}”, not “$3”, after $4 s"
}
# for_check INFO WHAT VALUE…: has the app (a launch for a check only) do WHAT, on SIGUSR2 (Finder.swift): `open` the
# files named as if from the Finder or the Dock, keep them as if just dropped on the window (`drop`), or choose the
# `menu` item named.
for_check() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; n, what, *v = sys.argv[1:]
print(json.dumps({"n": int(n), what: v[0] if what == "menu" else v}))' "$DONE" "${@:2}" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
}
# until_set INFO FIELD SECONDS: waits until the app says FIELD is anything at all; fails if it doesn't in time.
until_set() {
  for _ in $(seq $(( $3 * 10 ))); do
    [ -n "$(field "$1" "$2")" ] && return
    sleep 0.1
  done
  fail "the app's $2 is still nothing after $3 s"
}
# What Settings › General › The app's three switches show, in the page: on (true) or off (false), in order.
SWITCHES='["Show the recording in the menu bar", "Show progress on the Dock icon", "Check for updates automatically"]
  .map((n) => document.querySelector(`[role=switch][aria-label="${n}"]`)
  ?.getAttribute("aria-checked") ?? "-").join(" ")'
# click INFO LABEL: clicks the switch with that name in the app's page.
click() {
  in_page "$1" "((e) => e ? (e.click(), '') : 'no switch called $2')(
    document.querySelector('[role=switch][aria-label=\"$2\"]'))"
  [ -z "$SAID" ] || fail "in the page: $SAID"
}
# press INFO TITLE: has the app (a launch for a check only) press that item of the menu bar item's menu.
press() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; print(json.dumps({"n": int(sys.argv[1]), "press": sys.argv[2]}))' \
    "$DONE" "$2" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
  [ -z "$(field "$info" switches.in_page.said)" ] || fail "the menu bar item: $(field "$info" switches.in_page.said)"
}
# front INFO true|false: has the app (a launch for a check only) pretend it is, or isn't, the active app with its
# window on the screen (Switches.swift), where it holds notifications back. A launch for a check is never really it.
front() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; print(json.dumps({"n": int(sys.argv[1]), "front": sys.argv[2] == "true"}))' \
    "$DONE" "$2" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
}
# answer INFO BUTTON: has the app (a launch for a check only) press that button on the sheet asking for it to be moved
# into Applications (Applications.swift).
answer() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; print(json.dumps({"n": int(sys.argv[1]), "answer": sys.argv[2]}))' \
    "$DONE" "$2" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
  [ -z "$(field "$info" switches.in_page.said)" ] || fail "the sheet: $(field "$info" switches.in_page.said)"
}
# about A B MOST: whether the numbers A and B are at most MOST apart.
about() { awk "BEGIN { d = $1 - ($2); exit !(d <= $3 && -d <= $3) }"; }

started=$(date +%s)
launch "$T/shell.json" "$T/side.wav"
until_said "$T/shell.json" screen page 60
[ "$(field "$T/shell.json" loaded)" = True ] || fail "the page said it was ready before it had loaded"
PORT=$(field "$T/shell.json" port)
TOKEN=$(field "$T/shell.json" token)
ok "launched: the engine ready on port $PORT and the page drawn, $(( $(date +%s) - started )) s after open"
[ "$(field "$T/shell.json" screens)" = launch,page ] || fail "the window showed $(field "$T/shell.json" screens)"
until_said "$T/shell.json" covered False 5
ok "the launch screen first, handed over to the page once it said it was ready, and gone"
[ "$(field "$T/shell.json" launch_font)" = JetBrainsMonoRoman-Bold ] ||
  fail "the launch screen's name is in $(field "$T/shell.json" launch_font), not the page's own font"
ok "its name in the page's own font, from the engine's files: JetBrains Mono, bold"
[ "$(field "$T/shell.json" placement.is)|$(field "$T/shell.json" placement.heading)" = "fine|" ] ||
  fail "run from dist/, it's $(field "$T/shell.json" placement.is): “$(field "$T/shell.json" placement.heading)”"
ok "run from dist/: not asked to be moved into Applications"
[ "$(field "$T/shell.json" microphone)" = "not asked (the pretend interface)" ] ||
  fail "the microphone: $(field "$T/shell.json" microphone)"
ok "the microphone not asked for, on the pretend interface"
until_said "$T/shell.json" microphone_told allowed 10
ok "New rip asked the shell whether it may record: allowed (the pretend interface)"
until_said "$T/shell.json" title_bar 38 10
[ "$(field "$T/shell.json" theme)" = system ] || fail "the page's theme came as $(field "$T/shell.json" theme)"
ok "the page told the shell its theme (system) and its title bar (38 px)"
# "Leadertape", in the middle of the title bar, is the window's title: in none of the places to click the page told
# the shell of (the sidebar toggle is one), so a press on it moves the window and a double-click zooms it, as on the
# rest of the bar (WebView.swift). The drag itself is for the eyes.
in_page "$T/shell.json" 'JSON.stringify(((r) => r && [r.x, r.y, r.width, r.height])(
  document.querySelector("header [data-window-title]")?.getBoundingClientRect()))'
/usr/bin/python3 - "$T/shell.json" "$SAID" <<'PY' || fail "the title in the title bar: $SAID, the places to click $(field "$T/shell.json" title_bar_holes)"
import json, sys
holes, title = json.load(open(sys.argv[1]))["title_bar_holes"], json.loads(sys.argv[2])
x, y, w, h = title
inside = lambda px, py: any(a <= px <= a + c and b <= py <= b + d for a, b, c, d in holes)
sys.exit(0 if holes and not any(inside(px, y + h / 2) for px in (x + 1, x + w / 2, x + w - 1)) else 1)
PY
ok "“Leadertape” in the title bar is in none of the places to click the page told the shell of: the window moves by it"

# The app's switches, switched in the page, as a person would in Settings › General › The app.
I=$T/shell.json
DEFAULTS='{"check_for_updates":true,"dock_progress":true,"menu_bar":true}'
in_page "$I" 'JSON.stringify(window.leadertapeHost.switches)'
[ "$SAID" = "$DEFAULTS" ] || fail "the page was given the switches $SAID"
in_page "$I" 'location.hash = "#/settings"; ""'
until_page "$I" "$SWITCHES" "true true true" 10
ok "the switches given to the page as it loaded, and shown in Settings: all three on"
click "$I" "Show the recording in the menu bar"
click "$I" "Check for updates automatically"
until_page "$I" "$SWITCHES" "false true false" 5
until_said "$I" switches.heard "menu_bar off,check_for_updates off" 5
[ "$(field "$I" switches.values.menu_bar)|$(field "$I" switches.values.check_for_updates)" = "False|False" ] ||
  fail "the shell has the switches as $(field "$I" switches.values)"
ok "the menu bar and updates switched off: kept by the shell, and heard by what obeys them (the menu bar item, updates)"
in_page "$I" 'location.reload(); ""'
until_page "$I" 'JSON.stringify(window.leadertapeHost.switches) + " " + '"$SWITCHES" \
  '{"check_for_updates":false,"dock_progress":true,"menu_bar":false} false true false' 15
ok "the page loaded again: the switches as they were left, given to it by the shell and shown in Settings"

# api METHOD PATH [BODY]: the answer in $T/answer.json; fails unless it's 200.
api() {
  local status
  status=$(curl -s -o "$T/answer.json" -w '%{http_code}' -X "$1" -H "X-Leadertape-Token: $TOKEN" \
                -H 'Content-Type: application/json' ${3:+--data "$3"} "http://127.0.0.1:$PORT$2")
  [ "$status" = 200 ] || fail "$1 $2 answered $status: $(cat "$T/answer.json")"
}
api GET /api/system
# System Settings, in the words of this Mac's macOS (issue vinylrip#148): the engine goes by the one the shell gave it.
MACOS=$(field "$T/answer.json" macos.version)
[ "${MACOS%.0}" = "$(sw_vers -productVersion)" ] || fail "the engine goes by macOS $MACOS, not $(sw_vers -productVersion)"
FILES_AND_FOLDERS=$(field "$T/answer.json" macos.files_and_folders.words)
ok "System Settings as macOS $MACOS has it: “${FILES_AND_FOLDERS}”"
api GET /api/record/inputs
DEVICE=$(field "$T/answer.json" devices.0.name)
[ -n "$DEVICE" ] || fail "no pretend interface"
ok "the interface: $DEVICE"

[ "$(field "$I" menu_bar.shown)" = False ] || fail "with nothing recording, the menu bar item is there: $(field "$I" menu_bar)"
ok "nothing recording: no menu bar item"

api POST /api/record "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}"
RIP=$(field "$T/answer.json" job)

# The menu bar item, with the switch off (above) while the recording starts, then on.
until_said "$I" menu_bar.recording True 5
sleep 1
[ "$(field "$I" menu_bar.shown)|$(field "$I" menu_bar.meters)" = "False|0" ] ||
  fail "recording with the switch off, the menu bar item is there: $(field "$I" menu_bar)"
ok "recording, with “Show the recording in the menu bar” off: no menu bar item, and the recording not followed"
click "$I" "Show the recording in the menu bar"
until_said "$I" menu_bar.shown True 2
ok "switched on: the menu bar item there at once, $(field "$I" menu_bar.title)"
api GET /api/record
ENGINE_S=$(field "$T/answer.json" seconds)
cp "$I" "$T/item.json"                  # (both from one look at it: the time goes on between two)
ITEM_S=$(field "$T/item.json" menu_bar.seconds)
TITLE=$(field "$T/item.json" menu_bar.title)
about "$ITEM_S" "$ENGINE_S" 1 || fail "the menu bar item has $ITEM_S s, the engine $ENGINE_S s"
S=$(printf '%.0f' "$ITEM_S")
[ "$TITLE" = "$(printf '● %02d:%02d' $(( S / 60 )) $(( S % 60 )))" ] || fail "the menu bar item shows “${TITLE}” for $ITEM_S s"
ok "its time is the engine's: “${TITLE}”, for $ITEM_S s ($ENGINE_S s by /api/record)"
for _ in $(seq 20); do
  api GET /api/record
  LINE=$(field "$T/answer.json" status_line)
  [ -n "$LINE" ] && [ "$(field "$I" menu_bar.status_line)" = "$LINE" ] && break
  sleep 0.25
done
[ "$(field "$I" menu_bar.status_line)" = "$LINE" ] || fail "the menu bar item says “$(field "$I" menu_bar.status_line)”, the engine “${LINE}”"
[ "$(field "$I" menu_bar.menu)" = "$LINE,Stop Recording,Open Leadertape" ] || fail "its menu: $(field "$I" menu_bar.menu)"
ok "its menu: “${LINE}” (the engine's status line), the levels, “Stop Recording” and “Open Leadertape”"
# The levels: the pretend side's right channel is steady at 0.3 of full scale (−10.5 dBFS); its left swells between
# −24.4 and −10.5 dBFS every two seconds, so it moves.
METERS=$(field "$I" menu_bar.meters)
LEFT=$(field "$I" menu_bar.levels.0)
moved=
for _ in $(seq 30); do
  sleep 0.1
  [ "$(field "$I" menu_bar.levels.0)" != "$LEFT" ] && moved=1 && break
done
[ -n "$moved" ] || fail "the menu bar item's left level stayed at $LEFT dBFS for 3 s"
about "$(field "$I" menu_bar.levels.1)" -10.5 1 || fail "the menu bar item's right level is $(field "$I" menu_bar.levels.1) dBFS, not about −10.5"
about "$(field "$I" menu_bar.levels.0)" -17.5 7.5 || fail "the menu bar item's left level is $(field "$I" menu_bar.levels.0) dBFS"
[ "$(field "$I" menu_bar.labels)" = L,R ] || fail "the menu bar item's meters are $(field "$I" menu_bar.labels)"
sleep 1
NOW=$(field "$I" menu_bar.meters)
[ "$NOW" -ge $(( METERS + 5 )) ] || fail "the menu bar item had the meters $(( NOW - METERS )) times in a second or so"
ok "its levels the engine's meters, moving: L $(field "$I" menu_bar.levels.0), R $(field "$I" menu_bar.levels.1) dBFS (bars $(field "$I" menu_bar.bars)), $(( NOW - METERS )) times in about a second"
click "$I" "Show the recording in the menu bar"
until_said "$I" menu_bar.shown False 2
ok "switched off while recording: the menu bar item gone at once"
click "$I" "Show the recording in the menu bar"
until_said "$I" menu_bar.shown True 2
ok "and on again: back at once, $(field "$I" menu_bar.title)"
press "$I" "Open Leadertape"
until_page "$I" 'location.hash' "#/rip/$RIP" 5
ok "“Open Leadertape”: the window, at the rip being recorded"

for _ in $(seq 300); do
  api GET /api/record
  [ -z "$(field "$T/answer.json" error)" ] || fail "the recording: $(field "$T/answer.json" error)"
  awk "BEGIN { exit !($(field "$T/answer.json" seconds) >= 10) }" && break
  sleep 0.1
done
SECONDS_IN=$(field "$T/answer.json" seconds)
awk "BEGIN { exit !($SECONDS_IN >= 10) }" || fail "10 s weren't recorded within 30 s ($SECONDS_IN s)"
[ "$(field "$T/shell.json" awake)" = Recording ] || fail "the app isn't keeping the Mac awake: $(field "$T/shell.json" awake)"
held 3
ok "while recording, the Mac kept awake: $(assertion | sed -E 's/^ *//; s/\[0x[0-9a-f]+\] //')"
press "$I" "Stop Recording"             # the menu bar item's: as the page's “Stop”, POST /api/record/stop
until_said "$I" menu_bar.stopped.0 stopped 10
for _ in $(seq 300); do
  api GET /api/record
  [ "$(field "$T/answer.json" phase)" = idle ] && break
  sleep 0.1
done
[ "$(field "$T/answer.json" phase)" = idle ] || fail "the recording didn't stop within 30 s"
api GET "/api/jobs/$RIP"
[ "$(field "$T/answer.json" status)" = recorded ] || fail "the rip is $(field "$T/answer.json" status), not recorded"
RECORDING=$(field "$T/answer.json" recording)
case $RECORDING in "$T/Recordings/"*) ;; *) fail "the recording is at $RECORDING, not in the Recordings folder set" ;; esac
LENGTH=$("$APP/Contents/Resources/bin/ffprobe" -v error -show_entries format=duration -of csv=p=0 "$RECORDING")
awk "BEGIN { exit !($LENGTH >= 9.5) }" || fail "the recording is $LENGTH s long"
ok "recorded, and stopped by the menu bar item's “Stop Recording”: rip $RIP, $(basename "$RECORDING"), $LENGTH s"
until_said "$I" menu_bar.shown False 5
ok "the recording saved: the menu bar item gone"
until_said "$T/shell.json" awake "" 5
let_go 3
ok "the recording saved: the assertion let go"

# The engine's token (issue vinylrip#141): anything else on the Mac that reaches the engine is refused, the page and all, and
# the page isn't written with it. The page is given it by the shell, and the web view carries it as a cookie, with
# what the page can't add a header to: a sound on an <audio> element (played muted here), an event stream, a fetch.
REFUSED="Leadertape's engine answers only the Leadertape app."
for path in / /api/system "/api/jobs/$RIP" /api/record/events "/api/jobs/$RIP/audio?start=0&end=3"; do
  for given in "" "Cookie: leadertape_token=TEST-wrong" "X-Leadertape-Token: TEST-wrong"; do
    STATUS=$(curl -s -m 5 -o "$T/answer.txt" -w '%{http_code}' ${given:+-H "$given"} "http://127.0.0.1:$PORT$path" || true)
    [ "$STATUS|$(cat "$T/answer.txt")" = "403|$REFUSED" ] || fail "GET $path${given:+, with “${given}”,} answered $STATUS: $(cat "$T/answer.txt")"
  done
done
STATUS=$(curl -s -o "$T/answer.txt" -w '%{http_code}' -H "Cookie: leadertape_token=$TOKEN" "http://127.0.0.1:$PORT/")
[ "$STATUS" = 200 ] || fail "the page, with the cookie, answered $STATUS"
grep -qF "$TOKEN" "$T/answer.txt" && fail "the page is written with the token"
ok "without the token, the engine refuses the page, the API, an event stream and the audio: “${REFUSED}”; the page isn't written with it"
in_page "$I" 'String(document.cookie === "" && window.leadertapeHost.token === "'"$TOKEN"'" && !document.documentElement.outerHTML.includes("'"$TOKEN"'"))'
[ "$SAID" = true ] || fail "the page has the token other than from the shell, or not at all"
in_page "$I" '(() => {
  const c = window.checked = {fetch: "none", stream: "none", played: "yes"};
  fetch("/api/system").then((r) => { c.fetch = r.status; });
  const es = new EventSource("/api/record/events");
  es.addEventListener("snapshot", () => { c.stream = "snapshot"; es.close(); });
  es.onerror = () => { if (c.stream === "none") c.stream = "error"; es.close(); };
  const a = c.audio = new Audio();
  a.muted = true;
  a.volume = 0;
  a.src = "/api/jobs/'"$RIP"'/audio?start=0&end=5";
  a.play().catch((e) => { c.played = String(e); });
  return "";
})()'
until_page "$I" '((c) => [c.fetch, c.stream, c.audio.muted, c.audio.currentTime > 0.5, c.played,
  c.audio.error ? c.audio.error.code : "no error"].join(", "))(window.checked)' "200, snapshot, true, true, yes, no error" 15
in_page "$I" 'window.checked.audio.pause(); ""'
ok "in the window, by the cookie: a fetch, the recorder's event stream, and $(basename "$RECORDING") played on an <audio> element, muted"

# A Recordings folder Leadertape isn't allowed to use: its permissions refuse it, as macOS refuses a folder it
# guards once the person has said no (a check mustn't put macOS's question on the screen). Settings › Files & Output
# and Record say so in the engine's sentence, with where macOS allows it, and nothing is recorded.
chmod 500 "$T/Recordings"
NOT_ALLOWED="Leadertape isn't allowed to use $(printf '%s' "${T#/}/Recordings" | sed 's|/| › |g'). Allow it in $FILES_AND_FOLDERS, or choose another"
api GET /api/settings/folders
[ "$(field "$T/answer.json" recordings_folder.problem)|$(field "$T/answer.json" recordings_folder.refused)" = \
  "$NOT_ALLOWED folder.|True" ] || { chmod 755 "$T/Recordings"; fail "Settings › Files & Output: $(cat "$T/answer.json")"; }
STATUS=$(curl -s -o "$T/answer.json" -w '%{http_code}' -X POST -H "X-Leadertape-Token: $TOKEN" \
              -H 'Content-Type: application/json' --data "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}" \
              "http://127.0.0.1:$PORT/api/record")
chmod 755 "$T/Recordings"
[ "$STATUS|$(field "$T/answer.json" detail)|$(field "$T/answer.json" refused)" = \
  "400|$NOT_ALLOWED in Settings › Files & Output.|True" ] || fail "Record answered $STATUS: $(cat "$T/answer.json")"
api GET /api/record
[ "$(field "$T/answer.json" phase)" = idle ] || fail "the recorder is $(field "$T/answer.json" phase)"
ok "the Recordings folder refused: “${NOT_ALLOWED%%. Allow*}. Allow it in System Settings › …”, in Settings and from Record"
# Its "Open System Settings": the shell opens the address the engine's table has for this macOS (a check opens
# nothing: it says what it would have).
WANT=$("$APP/Contents/Resources/python/bin/python3" -I -B -c 'import sys
from leadertape import macos
print(macos.place("files_and_folders", sys.argv[1]).address)' "$MACOS")
in_page "$I" 'window.leadertapeHost.post({name: "openFilesAndFoldersSettings", args: []}); ""'
until_said "$I" settings_opened.0 "$WANT" 5
ok "“Open System Settings” for a folder: $WANT"

# Notifications: what the shell would have shown, written into its info file. The test notification first, about
# no rip, so clicking it goes to Rips.
api POST /api/notify/test
until_said "$T/shell.json" notified.0.kind test 10
[ "$(field "$T/shell.json" notified.0.title)|$(field "$T/shell.json" notified.0.body)" = \
  "Leadertape|Leadertape notifications are working" ] ||
  fail "the test notification: $(field "$T/shell.json" notified.0)"
[ -z "$(field "$T/shell.json" notified.0.rip)" ] && [ "$(field "$T/shell.json" notified.0.hash)" = "#/rips" ] ||
  fail "the test notification goes to $(field "$T/shell.json" notified.0.hash)"
ok "the test notification: “Leadertape notifications are working”, going to Rips"
# A recording that runs to the end of the side stops by itself, and says so.
api POST /api/record "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}"
ENDED=$(field "$T/answer.json" job)
until_said "$T/shell.json" notified.1.kind take_end 40
BODY=$(field "$T/shell.json" notified.1.body)
case $BODY in "Needle's up: Today, "*", 0:20 recorded"|"Needle's up: Yesterday, "*", 0:20 recorded") ;; *) fail "the notification said: $BODY" ;; esac
[ "$(field "$T/shell.json" notified.1.rip)|$(field "$T/shell.json" notified.1.hash)" = "$ENDED|#/rip/$ENDED" ] ||
  fail "the notification is about $(field "$T/shell.json" notified.1.rip), going to $(field "$T/shell.json" notified.1.hash)"
ok "a recording to the end of the side: “${BODY}”, going to rip $ENDED"
# Clicked (SIGUSR1, in a launch for a check): the window back, at that rip.
kill -USR1 "$SHELL_PID"
until_said "$T/shell.json" clicked.page "#/rip/$ENDED" 10
ok "clicked: the page went to #/rip/$ENDED"
[ "$(field "$T/shell.json" notified.2.kind)" = "" ] || fail "more notifications: $(field "$T/shell.json" notified)"
grep -q "asking macOS" "$T/logs/shell.log" && fail "the shell asked macOS whether it may notify"
[ "$(grep -c "notification not shown (a check)" "$T/logs/shell.log")" = 2 ] || fail "the shell's log: $(grep -i notif "$T/logs/shell.log")"
ok "none shown, and macOS not asked whether Leadertape may notify"

WINDOW=$(field "$T/shell.json" window)
if [ -z "$shot" ]; then
  :
elif screencapture -x -o -l "$WINDOW" "$T/window.png" 2>/dev/null && [ -s "$T/window.png" ]; then
  ok "a screenshot of the window: $T/window.png"
else
  echo "  --  no screenshot (screencapture needs Screen Recording for the app this runs in)"
fi

# The engine ended as if it had crashed: the window says it stopped.
ENGINE_PID=$(field "$T/shell.json" engine_pid)
kill -KILL "$ENGINE_PID"
until_said "$T/shell.json" screen stopped 10
[ "$(field "$T/shell.json" failure)" = "Leadertape's engine stopped." ] || fail "it said: $(field "$T/shell.json" failure)"
ok "the engine ended: the window says “Leadertape's engine stopped.”, with “Try again” and “Show the log”"

all_quit
[ -z "$(field "$T/shell.json" asked)" ] || fail "with nothing running, quitting asked: $(field "$T/shell.json" asked.0.heading)"
ok "quit, without a question as nothing was running: nothing of the app's left running"
grep -q '"status": *"recorded"' "$T/home/jobs/$RIP/job.json" || fail "the rip wasn't kept as recorded"
ok "the rip kept"
grep -q Traceback "$T/logs/engine.log" && fail "the engine's log has a traceback"
ok "no traceback in the engine's log"

# Quitting while a record is being recorded, with the window closed: asked first, in the engine's words.
I=$T/shell-quit.json
launch "$I" "$T/side.wav" --close-window --answer-quit "Keep recording" --answer-quit "Stop and quit"
until_said "$I" screen page 60
in_page "$I" 'JSON.stringify(window.leadertapeHost.switches)'
[ "$SAID" = "$DEFAULTS" ] || fail "the next launch began with the switches $SAID"
ok "the next launch began with the switches as they are by default: a launch for a check keeps none"
until_said "$I" window_open False 10
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
api POST /api/record "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}"
RIP=$(field "$T/answer.json" job)
for _ in $(seq 300); do
  api GET /api/record
  [ -z "$(field "$T/answer.json" error)" ] || fail "the recording: $(field "$T/answer.json" error)"
  awk "BEGIN { exit !($(field "$T/answer.json" seconds) >= 4) }" && break
  sleep 0.1
done
until_said "$I" awake Recording 5
held 3
ok "the window closed, the app still running, recording and keeping the Mac awake: $(field "$T/answer.json" seconds) s so far"
until_said "$I" menu_bar.shown True 5
[ "$(field "$I" window_open)" = False ] || fail "the window opened"
ok "and the menu bar item there, with the window closed: $(field "$I" menu_bar.title), “$(field "$I" menu_bar.status_line)”"
kill -TERM "$SHELL_PID"
until_said "$I" asked.0.answer "Keep recording" 15
for f in heading:"A record is being recorded." text:"Quitting stops the recording and keeps what's recorded." \
         keep:"Keep recording" quit:"Stop and quit"; do
  [ "$(field "$I" "asked.0.${f%%:*}")" = "${f#*:}" ] || fail "the question's ${f%%:*} is “$(field "$I" "asked.0.${f%%:*}")”"
done
ok "quit while recording: asked “A record is being recorded.” “Quitting stops the recording and keeps what's recorded.”, with “Keep recording” and “Stop and quit”"
[ "$(field "$I" window_open)" = True ] || fail "the window didn't come back for the question"
BEFORE=$(field "$T/answer.json" seconds)
sleep 2
kill -0 "$SHELL_PID" 2>/dev/null || fail "the app quit after “Keep recording”"
api GET /api/record
[ "$(field "$T/answer.json" phase)" = recording ] || fail "after “Keep recording”, the recording is $(field "$T/answer.json" phase)"
awk "BEGIN { exit !($(field "$T/answer.json" seconds) > $BEFORE + 1) }" || fail "the recording didn't carry on"
[ -n "$(assertion)" ] || fail "after “Keep recording”, the Mac isn't kept awake"
ok "“Keep recording”, answered on the window brought back: still running and recording, $(field "$T/answer.json" seconds) s so far"
QUIT_PID=$SHELL_PID
kill -TERM "$SHELL_PID"
until_said "$I" asked.1.answer "Stop and quit" 15
all_gone
ok "“Stop and quit”: nothing of the app's left running"
pmset -g assertions | grep -q "pid $QUIT_PID(" && fail "the app's assertion outlived it"
grep -q '"status": *"recorded"' "$T/home/jobs/$RIP/job.json" || fail "the rip is $(field "$T/home/jobs/$RIP/job.json" status), not recorded"
RECORDING=$(field "$T/home/jobs/$RIP/job.json" recordings.0.path)
LENGTH=$("$APP/Contents/Resources/bin/ffprobe" -v error -show_entries format=duration -of csv=p=0 "$RECORDING")
awk "BEGIN { exit !($LENGTH >= 6) }" || fail "the recording kept is $LENGTH s long"
ok "the rip kept, recorded: $(basename "$RECORDING"), $LENGTH s"
grep -q Traceback "$T/logs/engine.log" && fail "the engine's log has a traceback"
ok "no traceback in the engine's log"

# Files from the Finder, the Dock and the window: recordings of the person's own, in a folder of theirs, each made
# a rip where it is, nothing copied; the bar on the Dock icon while a rip is ID'ing tracks and making files, as its
# switch says (written into the info file, as a launch for a check has no Dock icon); and File › Show in Finder, which a
# launch for a check only notes.
I=$T/shell-finder.json
THEIRS="$T/Their Music"
mkdir -p "$THEIRS"
# Side B: two tracks of 2:30, 3 s apart. Side C: the side recorded from. And a .wav that isn't one.
"$APP/Contents/Resources/bin/ffmpeg" -v error -f lavfi -i \
  "aevalsrc=if(lt(mod(t\\,153)\\,150)\\,0.3*sin(2*PI*(220+110*floor(t/153))*t)\\,0)|if(lt(mod(t\\,153)\\,150)\\,0.3*sin(2*PI*(277+110*floor(t/153))*t)\\,0):s=44100:d=303" \
  -c:a pcm_s16le "$THEIRS/side B.wav"
cp "$T/side.wav" "$THEIRS/side C.wav"
printf 'TEST not audio' > "$THEIRS/broken.wav"
launch "$I" "$T/side.wav"
until_said "$I" screen page 60
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
api GET /api/activity
RIPS=$(field "$T/answer.json" rips)
# Opened as from the Finder ("Open With") or the Dock (a drop on the icon), without LaunchServices.
for_check "$I" open "$THEIRS/side B.wav"
until_set "$I" finder.opened.0.path 15
RIP=$(field "$I" finder.opened.0.rip)
[ -n "$RIP" ] || fail "side B.wav wasn't opened: $(field "$I" finder.opened.0.refused)"
until_page "$I" 'location.hash' "#/rip/$RIP" 10
api GET "/api/jobs/$RIP"
[ "$(field "$T/answer.json" recording)|$(field "$T/answer.json" ours)" = "$THEIRS/side B.wav|False" ] ||
  fail "the rip's recording is $(field "$T/answer.json" recording), ours $(field "$T/answer.json" ours)"
ok "a recording opened from the Finder or the Dock: a rip of it where it is, and the page at it"
# From outside the app, as the Finder's "Open With" does: an Apple event to the app running (`open -a`), with the
# check's own environment, so that what started, if it weren't running, would be a launch for the check too. (As it
# is running, `open` says it can't set that environment.)
kill -0 "$SHELL_PID" 2>/dev/null || fail "the app isn't running, to open a file with"
check_env "$I" "$T/side.wav"
SAID=$(open -g -a "$APP" "${ENV[@]}" "$THEIRS/side B.wav" 2>&1) || fail "open -a: $SAID"
case $SAID in ""|*"was already running"*) ;; *) fail "open -a said: $SAID" ;; esac
until_set "$I" finder.opened.1.path 15
[ "$(field "$I" finder.opened.1.rip)" = "$RIP" ] || fail "opened again: $(field "$I" finder.opened.1)"
api GET /api/activity
[ "$(field "$T/answer.json" rips)" = $(( RIPS + 1 )) ] || fail "there are $(field "$T/answer.json" rips) rips, not $(( RIPS + 1 ))"
[ "$(pgrep -x -U "$(id -u)" Leadertape | wc -l | tr -d ' ')" = 1 ] ||
  fail "more than one Leadertape running: $(pgrep -x -U "$(id -u)" Leadertape)"
ok "opened again from outside the app (open -a, as “Open With” does): its rip, not a second one, in the same app"
for_check "$I" open "$THEIRS/broken.wav"
until_said "$I" finder.opened.2.refused "“broken.wav” can't be read as a recording." 15
ok "a file the engine can't read, in its words: $(field "$I" finder.opened.2.refused) (on the window; a check only notes it)"
# A second Leadertape for the same person, which Launch Services doesn't stop (`open -n`, as for a copy somewhere
# else): it starts nothing of its own, hands its file to the one running, and quits (OneCopy.swift). Launched for a
# check with an info file of its own, which it never writes.
check_env "$T/shell-second.json" "$T/side.wav"
open -n -g "${ENV[@]}" -a "$APP" "$THEIRS/side B.wav" || fail "open -n didn't launch a second Leadertape"
until_set "$I" finder.opened.3.path 15
[ "$(field "$I" finder.opened.3.rip)" = "$RIP" ] || fail "opened in a second Leadertape: $(field "$I" finder.opened.3)"
for _ in $(seq 100); do [ "$(pgrep -x -U "$(id -u)" Leadertape | wc -l | tr -d ' ')" = 1 ] && break; sleep 0.1; done
[ "$(pgrep -x -U "$(id -u)" Leadertape | wc -l | tr -d ' ')" = 1 ] ||
  fail "a second Leadertape is still running after 10 s: $(pgrep -x -U "$(id -u)" Leadertape)"
kill -0 "$SHELL_PID" 2>/dev/null || fail "the Leadertape that was running quit, not the second"
[ ! -e "$T/shell-second.json" ] || fail "the second Leadertape wrote its info file: $(cat "$T/shell-second.json")"
grep -q "Leadertape is running already (pid $SHELL_PID, .*), so this one hands it .*/Their Music/side B.wav and quits" \
  "$T/logs/shell.log" || fail "shell.log doesn't say the second Leadertape handed its file over"
grep -q "handed over to pid $SHELL_PID" "$T/logs/shell.log" || fail "shell.log doesn't say it was handed over"
api GET /api/activity
[ "$(field "$T/answer.json" rips)" = $(( RIPS + 1 )) ] || fail "there are $(field "$T/answer.json" rips) rips, not $(( RIPS + 1 ))"
ok "a second Leadertape for the same person (open -n): its file handed to the one running, its rip, and it quit"
# Dropped on New rip: the page takes the drop, and asks the shell where the file came from (here, kept for it as if
# just dropped on the window: the drag itself is for the eyes).
in_page "$I" 'location.hash = "#/"; ""'
until_page "$I" 'document.querySelector("[aria-label=\"Release info\"]") ? "New rip" : location.hash' "New rip" 10
for_check "$I" drop "$THEIRS/side C.wav"
in_page "$I" '((dt) => { dt.items.add(new File(["TEST"], "side C.wav", { type: "audio/wav" }));
  for (const type of ["dragover", "drop"])
    window.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
  return ""; })(new DataTransfer())'
[ -z "$SAID" ] || fail "dropping in the page: $SAID"
until_said "$I" finder.dropped.0 "$THEIRS/side C.wav" 10
until_page "$I" 'location.hash.startsWith("#/rip/") ? "a rip" : location.hash' "a rip" 10
in_page "$I" 'location.hash.slice(6)'
api GET "/api/jobs/$SAID"
[ "$(field "$T/answer.json" recording)|$(field "$T/answer.json" ours)" = "$THEIRS/side C.wav|False" ] ||
  fail "the dropped rip's recording is $(field "$T/answer.json" recording), ours $(field "$T/answer.json" ours)"
ok "a recording dropped on New rip: the page asked the shell where it was dropped from, and made a rip of it there"
ls "$T/Recordings" | grep -q "side [BC]" && fail "a recording was copied into the Recordings folder: $(ls "$T/Recordings")"
ok "nothing copied: $(ls "$THEIRS" | wc -l | tr -d ' ') files in “Their Music”, as they were"

# The Dock icon's bar while ID'ing tracks: not while its switch is off, there at once as it's switched on, gone at
# once as it's switched off, and gone once the ID is done. ID'ing side B takes a few seconds: looking it up fails, and
# is tried again.
in_page "$I" 'location.hash = "#/settings"; ""'
until_page "$I" "$SWITCHES" "true true true" 10
click "$I" "Show progress on the Dock icon"
until_said "$I" finder.dock.switch False 5
api PUT "/api/jobs/$RIP/tracklist" '{"text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First  2:30\nA2  Second  2:30\n"}'
# While the tracks are ID'd, Leadertape is in front (pretended): the window shows it's done, so there's no notification
# then (below). The test notification shows all the same.
front "$I" true
api POST /api/notify/test
until_said "$I" notified.0.kind test 10
[ -z "$(field "$I" held)" ] || fail "the test notification was held back: $(field "$I" held)"
ok "Leadertape in front (pretended): the test notification shown all the same"
api POST "/api/jobs/$RIP/find"
until_said "$I" awake "ID'ing tracks" 10
[ -z "$(field "$I" finder.dock.bar)" ] && [ "$(field "$I" finder.dock.came)" = 0 ] ||
  fail "a bar on the Dock icon with its switch off: $(field "$I" finder.dock)"
ok "ID'ing tracks, with “Show progress on the Dock icon” off: no bar"
click "$I" "Show progress on the Dock icon"
until_set "$I" finder.dock.bar 3
BAR=$(field "$I" finder.dock.bar)
[ "$(field "$I" awake)" = "ID'ing tracks" ] || fail "the ID was over before the bar could be seen"
ok "switched on: the bar at once, at $BAR"
click "$I" "Show progress on the Dock icon"
until_said "$I" finder.dock.bar "" 3
[ "$(field "$I" awake)" = "ID'ing tracks" ] || fail "the ID was over before the bar could be switched off"
ok "switched off while ID'ing: the bar gone at once"
click "$I" "Show progress on the Dock icon"
until_set "$I" finder.dock.bar 3
until_said "$I" awake "" 60
until_said "$I" finder.dock.bar "" 5
api GET "/api/jobs/$RIP"
[ "$(field "$T/answer.json" status)" = review ] || fail "the rip is $(field "$T/answer.json" status): $(field "$T/answer.json" error)"
ok "the tracks ID'd: the bar gone (shown at $(field "$I" finder.dock.values))"
until_said "$I" held.0.kind review 10
[ "$(field "$I" held.0.rip)|$(field "$I" held.0.why)" = "$RIP|Leadertape is in front (a check pretending it is)" ] ||
  fail "held back: $(field "$I" held.0)"
[ -z "$(field "$I" notified.1.kind)" ] || fail "a notification while Leadertape was in front: $(field "$I" notified.1)"
ok "ID'd while Leadertape was in front: no notification, “$(field "$I" held.0.body)” held back as $(field "$I" held.0.why)"
front "$I" false
# Making the files, on the rip's page: the bar again, gone once they're made. File › Show in Finder only once the
# success screen is up.
in_page "$I" "location.hash = \"#/rip/$RIP\"; \"\""
for_check "$I" menu "Show in Finder"
[ "$(field "$I" finder.menu.chosen)" = False ] || fail "File › Show in Finder could be chosen before anything was made"
CAME=$(field "$I" finder.dock.came)
api POST "/api/jobs/$RIP/render" '{}'
for _ in $(seq 600); do
  api GET "/api/jobs/$RIP"
  case $(field "$T/answer.json" status) in done|failed) break ;; esac
  sleep 0.1
done
[ "$(field "$T/answer.json" status)" = done ] || fail "the rip is $(field "$T/answer.json" status): $(field "$T/answer.json" error)"
until_said "$I" awake "" 10
until_said "$I" finder.dock.bar "" 5
[ "$(field "$I" finder.dock.came)" -gt "$CAME" ] || fail "no bar on the Dock icon while making files"
ok "making files: the bar came, and went once they were made"
until_said "$I" notified.1.kind made 10
[ "$(field "$I" notified.1.rip)|$(field "$I" held.1.kind)" = "$RIP|" ] || fail "the files made: $(field "$I" notified.1), held $(field "$I" held)"
ok "made while Leadertape wasn't in front: notified, “$(field "$I" notified.1.body)”"
for _ in $(seq 40); do
  for_check "$I" menu "Show in Finder"
  [ "$(field "$I" finder.menu.chosen)" = True ] && break
  sleep 0.25
done
[ "$(field "$I" finder.menu.chosen)" = True ] || fail "File › Show in Finder couldn't be chosen on the success screen"
until_set "$I" finder.revealed.0 10
SHOWN=$(field "$I" finder.revealed.0)
case $SHOWN in "$T/Processed Rips/TEST Artist - TEST EP/"*.mp3) ;; *) fail "Show in Finder showed $SHOWN" ;; esac
grep -q "not shown in the Finder (a check): $SHOWN" "$T/logs/shell.log" || fail "the shell's log doesn't say it showed nothing"
ok "File › Show in Finder, on the success screen: “$(basename "$SHOWN")” noted, not shown (a check opens no Finder window)"
# The review's "Made" folder: the rip's files, given to the shell together, to select in one Finder window.
api POST "/api/jobs/$RIP/reveal" '{"all": true}'
until_set "$I" finder.revealed.2 10
ALL="$(field "$I" finder.revealed.1), $(field "$I" finder.revealed.2)"
[ "$ALL" = "$T/Processed Rips/TEST Artist - TEST EP/TEST Artist - First.mp3, $T/Processed Rips/TEST Artist - TEST EP/TEST Artist - Second.mp3" ] ||
  fail "the “Made” folder showed $ALL"
grep -qF "not shown in the Finder (a check): $ALL" "$T/logs/shell.log" || fail "the shell's log doesn't say it showed the two together"
ok "the review's “Made” folder: both files given to the shell at once, noted, not shown"
all_quit
[ -z "$(field "$I" asked)" ] || fail "with nothing running, quitting asked: $(field "$I" asked.0.heading)"
ok "quit: nothing of the app's left running"
grep -q Traceback "$T/logs/engine.log" && fail "the engine's log has a traceback"
ok "no traceback in the engine's log"

# An engine that can't start: its pretend side isn't there, so it stops at once, saying why.
launch "$T/shell-failed.json" "$T/no such side.wav"
until_said "$T/shell-failed.json" screen failed 60
[ "$(field "$T/shell-failed.json" failure)" = "Leadertape's engine stopped before it was ready." ] ||
  fail "it said: $(field "$T/shell-failed.json" failure)"
grep -q "no such side.wav isn't a recording that can be read" "$T/logs/engine.log" || fail "the engine's log doesn't say why"
ok "an engine that can't start: the window says “Leadertape's engine stopped before it was ready.”, with its log"
all_quit
ok "quit: nothing of the app's left running"

# Opened from the disk image: a real one, read-only, with a stand-in for Leadertape on it (the launch pretends to be
# that), mounted where the Finder doesn't show it.
mkdir -p "$T/image/Leadertape.app"
hdiutil create -quiet -fs HFS+ -volname Leadertape -srcfolder "$T/image" "$T/Leadertape.dmg" || fail "hdiutil couldn't make the disk image"
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$T/volume" "$T/Leadertape.dmg" || fail "hdiutil couldn't mount the disk image"
VOLUME=$T/volume
D=$T/shell-disk-image.json
MOVE="Quit, drag Leadertape into Applications and open it from there."
launch "$D" "$T/side.wav" --pretend-at "$VOLUME/Leadertape.app"
until_said "$D" placement.heading "Move Leadertape into Applications" 10
[ "$(field "$D" placement.is)" = "disk image" ] || fail "on the disk image, it's $(field "$D" placement.is)"
[ "$(field "$D" placement.text)" = "It's running from the disk image, where it can't be updated. $MOVE" ] ||
  fail "the sheet says “$(field "$D" placement.text)”"
[ "$(field "$D" placement.buttons)" = "Quit and open Applications,Not now" ] || fail "the sheet's buttons: $(field "$D" placement.buttons)"
sleep 2
[ -z "$(field "$D" engine_pid)" ] && [ "$(field "$D" screen)" = launch ] && [ "$(field "$D" microphone)" = "not asked" ] ||
  fail "while the sheet's up: the engine $(field "$D" engine_pid), the window $(field "$D" screen), the microphone $(field "$D" microphone)"
ok "opened from the disk image: “Move Leadertape into Applications”, “$(field "$D" placement.text)”, before the engine starts"
answer "$D" "Not now"
until_said "$D" screen page 60
[ "$(field "$D" placement.answer)" = "Not now" ] && [ -z "$(field "$D" placement.shown)" ] ||
  fail "“Not now”: $(field "$D" placement)"
ok "“Not now”: carried on from there, the engine started and the page drawn"
all_quit
ok "quit: nothing of the app's left running"
detach

# Unzipped and opened in Downloads: macOS runs a hidden copy of it, from under /AppTranslocation/.
mkdir -p "$T/Downloads/Leadertape.app"
H=$T/shell-hidden-copy.json
launch "$H" "$T/side.wav" --pretend-at "$T/AppTranslocation/5E2B4C1A-0F3D-4E7B-9A61-2C8D7F0B1E44/d/Leadertape.app" \
  --pretend-from "$T/Downloads/Leadertape.app"
until_said "$H" placement.heading "Move Leadertape into Applications" 10
# The folder, written from the top as the page writes one outside the home folder: "var › folders › … › Downloads".
WHERE=$(/usr/bin/python3 -c 'import sys; print(" › ".join(p for p in sys.argv[1].split("/") if p))' "$T/Downloads")
[ "$(field "$H" placement.is)" = "hidden copy" ] || fail "in Downloads, it's $(field "$H" placement.is)"
[ "$(field "$H" placement.text)" = "Opened in $WHERE, it's run by macOS from a hidden copy that can't be updated. $MOVE" ] ||
  fail "the sheet says “$(field "$H" placement.text)”"
ok "opened in Downloads, a hidden copy: “Opened in … › Downloads, it's run by macOS from a hidden copy that can't be updated. ${MOVE}”"
answer "$H" "Quit and open Applications"
all_gone
[ "$(field "$H" placement.answer)" = "Quit and open Applications" ] || fail "the sheet's answer: $(field "$H" placement.answer)"
[ "$(field "$H" placement.shown)" = "/Applications,$T/Downloads/Leadertape.app" ] || fail "it showed $(field "$H" placement.shown)"
grep -q "not shown in the Finder (a check): /Applications, $T/Downloads/Leadertape.app" "$T/logs/shell.log" ||
  fail "the shell's log doesn't say it showed nothing"
[ -z "$(field "$H" engine_pid)" ] && [ "$(field "$H" screens)" = launch ] || fail "the engine started: $(field "$H" engine_pid)"
ok "“Quit and open Applications”: quit before the engine started, nothing left running, Applications and the Leadertape in Downloads noted, not shown"
# Updates, by Sparkle: version N, a copy of this app, updated to N+1, a copy of it with the next version and
# build, served with its feed from a folder here, on 127.0.0.1. Both copies are in a temporary folder, never
# Applications. Each is changed only in its Info.plist and signed again (ad hoc): the throwaway key for updates
# (mac/sparkle.sh); Sparkle's settings in a defaults domain of their own (SUDefaultsDomain), never the person's
# app.leadertape; marked as a check's copy (LeadertapeCheckCopy), which quits at once if it's opened other than for a
# check; and the check's environment in LSEnvironment, so the N+1 Sparkle opens after installing is a launch for
# the check too, in the same temporary folder. The feed is made as mac/release.sh makes one (mac/appcast.py), signed
# with the throwaway key, from a CHANGELOG.md entry for N+1. Under LEADERTAPE_UNSEEN, Sparkle shows nothing: what it
# would have shown is written into the info file (`updates`, Updates.swift's CheckDriver), which says yes to
# installing. Sparkle downloads into its own folder (~/Library/Caches/app.leadertape/org.sparkle-project.Sparkle),
# which it empties after.
# - A feed entry whose download's EdDSA signature isn't the key's is refused, and so is a feed changed after it was
#   signed: N stays N.
# - While a record is being recorded, a check by itself finds N+1 and shows nothing. Asked to install meanwhile
#   (Check for Updates… brings it forward, and the CheckDriver presses Install), it downloads it, then says why it
#   waits, in the engine's words. Once the recording's stopped and saved, N+1 is installed and opened again by
#   Sparkle, with N's rip, and its recording, as they were.
# - Quitting while that update waits (N in the temporary folder again): asked as ever, and once Leadertape has quit,
#   Sparkle installs N+1 without opening it. What was recorded is kept, and N+1 opened next has it.
# open passes on checks.sh's folders ahead of LSEnvironment. Use the same folders as Sparkle's relaunch.
export LEADERTAPE_HOME="$T/home" LEADERTAPE_CACHE="$T/cache" LEADERTAPE_ENV="$T/home/.env"
U=$T/update
UAPP=$U/Apps/Leadertape.app
SPARKLE_DIR=$(./sparkle.sh)
KEY=$(./sparkle.sh test-key)
PUB=$(./sparkle.sh public-key "$KEY")
UDOMAIN=app.leadertape.check
IFS=. read -r MAJOR MINOR PATCH <<<"$VERSION"
NEXT=$MAJOR.$MINOR.$(( PATCH + 1 ))
NEXT_BUILD=$(( BUILD + 1 ))
mkdir -p "$U/Apps" "$U/next" "$U/feed"
defaults delete "$UDOMAIN" >/dev/null 2>&1 || true
"$APP/Contents/Resources/bin/ffmpeg" -v error -f lavfi \
  -i "aevalsrc=0.3*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*0.5*t))|0.3*sin(2*PI*277*t):s=48000:d=120" -c:a pcm_s24le "$U/long side.wav"
FEED_PORT=$(/usr/bin/python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
FEED=http://127.0.0.1:$FEED_PORT
codesign -d --entitlements - --xml "$APP" > "$U/app.entitlements" 2>/dev/null
# Each copy is signed again as the app was built: with the identity in LEADERTAPE_SIGN_IDENTITY, or ad hoc. Not ad hoc
# over a Developer ID build: Sparkle, signed with the Developer ID inside it, then refuses to run its installer for an
# app that isn't ("An error occurred while running the updater").
COPY_IDENTITY=${LEADERTAPE_SIGN_IDENTITY:--}
if [ "$COPY_IDENTITY" = - ]; then
  # (Signed ad hoc again, the app loads Sparkle, signed as it was, only without library validation.)
  /usr/libexec/PlistBuddy -c 'Add :com.apple.security.cs.disable-library-validation bool true' "$U/app.entitlements" 2>/dev/null ||
    /usr/libexec/PlistBuddy -c 'Set :com.apple.security.cs.disable-library-validation true' "$U/app.entitlements"
fi
# for_update COPY VERSION BUILD: the copy's Info.plist changed as said above, and the copy signed again.
for_update() {
  local plist=$1/Contents/Info.plist b=/usr/libexec/PlistBuddy
  $b -c "Set :CFBundleShortVersionString $2" -c "Set :CFBundleVersion $3" -c "Set :SUPublicEDKey $PUB" \
     -c "Add :SUDefaultsDomain string $UDOMAIN" -c "Add :LeadertapeCheckCopy bool true" -c "Add :LSEnvironment dict" "$plist"
  for kv in LEADERTAPE_UNSEEN=1 LEADERTAPE_HOME="$T/home" LEADERTAPE_CACHE="$T/cache" LEADERTAPE_ENV="$T/home/.env" \
            LEADERTAPE_LOGS="$T/logs" LEADERTAPE_SHELL_INFO="$U/shell.json" LEADERTAPE_FAKE_INPUT="$U/long side.wav" \
            LEADERTAPE_UPDATE_FEED="$FEED/appcast.xml" HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 \
            NO_PROXY=127.0.0.1,localhost; do
    $b -c "Add :LSEnvironment:${kv%%=*} string ${kv#*=}" "$plist"
  done
  codesign --force --sign "$COPY_IDENTITY" --options runtime --timestamp=none --entitlements "$U/app.entitlements" "$1" 2>/dev/null
  codesign --verify --deep --strict "$1" || fail "the copy for updates, $2, doesn't verify"
}
ditto "$APP" "$U/next/Leadertape.app"
for_update "$U/next/Leadertape.app" "$NEXT" "$NEXT_BUILD"
hdiutil create -quiet -fs HFS+ -format ULFO -volname Leadertape -srcfolder "$U/next" "$U/feed/Leadertape-$NEXT.dmg" ||
  fail "hdiutil couldn't make N+1's disk image"
printf '# What'"'"'s new\n\n## %s\n\nThe check'"'"'s update: only its version and build are new.\n' "$NEXT" > "$U/CHANGELOG.md"
/usr/bin/python3 -I appcast.py --dmg "$U/feed/Leadertape-$NEXT.dmg" --version "$NEXT" --build "$NEXT_BUILD" \
  --url "$FEED/Leadertape-$NEXT.dmg" --public-key "$PUB" --key-file "$KEY" --changelog "$U/CHANGELOG.md" \
  --out "$U/good.xml" > /dev/null || fail "mac/appcast.py couldn't make the feed"
# The same entry, its download's signature another file's (the feed signed again, so only that's wrong); and the
# feed changed after it was signed.
printf 'TEST not the update' > "$U/other"
OTHER=$("$SPARKLE_DIR/bin/sign_update" --ed-key-file "$KEY" -p "$U/other")
GOOD=$(sed -n 's/.*sparkle:edSignature="\([^"]*\)".*/\1/p' "$U/good.xml")
sed "s|$GOOD|$OTHER|" "$U/good.xml" > "$U/bad-download.xml"
"$SPARKLE_DIR/bin/sign_update" --ed-key-file "$KEY" "$U/bad-download.xml" >/dev/null
sed "s|only its version and build are new|TEST changed after it was signed|" "$U/good.xml" > "$U/changed.xml"
ditto "$APP" "$UAPP"
for_update "$UAPP" "$VERSION" "$BUILD"
ok "N and N+1 for updates: $VERSION (build $BUILD) and $NEXT (build $NEXT_BUILD), its disk image $(du -h "$U/feed/Leadertape-$NEXT.dmg" | cut -f1 | tr -d ' ') and feed served at $FEED"
/usr/bin/python3 -m http.server --bind 127.0.0.1 --directory "$U/feed" "$FEED_PORT" > "$U/server.log" 2>&1 &
SERVER_PID=$!
# The app's processes are found by the copy's path from here on.
APP_BUILT=$APP
APP=$UAPP
I=$U/shell.json
# update INFO check|background: has the app check for updates, as Check for Updates… or as a check by itself.
update() {
  local info=$1
  DONE=$(( DONE + 1 ))
  /usr/bin/python3 -c 'import json, sys; print(json.dumps({"n": int(sys.argv[1]), "update": sys.argv[2]}))' \
    "$DONE" "$2" > "$info.do"
  kill -USR2 "$SHELL_PID"
  until_said "$info" switches.in_page.n "$DONE" 10
}
# said_by_sparkle INFO: what Sparkle did, as the app says it (`updates.said`), a line each.
said_by_sparkle() {
  /usr/bin/python3 -c 'import json, sys; print("\n".join(json.load(open(sys.argv[1]))["updates"]["said"]))' "$1"
}
# until_update INFO TEXT SECONDS: waits until what Sparkle did, as the app says it (`updates.said`), has TEXT.
until_update() {
  for _ in $(seq $(( $3 * 10 ))); do
    grep -qF -- "$2" <<<"$(said_by_sparkle "$1")" && return
    sleep 0.1
  done
  fail "Sparkle didn't say “$2” in $3 s: $(field "$1" updates.said)"
}
open -n -g "$UAPP" || fail "open couldn't launch N"
for _ in $(seq 100); do [ -s "$I" ] && break; sleep 0.1; done
[ -s "$I" ] || fail "N didn't start within 10 s"
SHELL_PID=$(field "$I" shell_pid)
until_said "$I" screen page 60
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
[ "$(field "$I" version)|$(field "$I" build)|$(field "$I" updates.started)" = "$VERSION|$BUILD|True" ] ||
  fail "N is $(field "$I" version) ($(field "$I" build)), its updates $(field "$I" updates)"
ok "N launched from its temporary folder, with the check's environment from its Info.plist, and Sparkle started"

cp "$U/bad-download.xml" "$U/feed/appcast.xml"
update "$I" check
until_update "$I" "error: " 60
REFUSED=$(said_by_sparkle "$I" | grep -m1 "^error: " | sed 's/^error: //')
case $REFUSED in *"improperly signed"*) ;; *) fail "a download with a bad signature: “${REFUSED}”" ;; esac
said_by_sparkle "$I" | grep -qx "found $NEXT ($NEXT_BUILD), shown: Install Update" || fail "N+1 wasn't found: $(said_by_sparkle "$I")"
ok "a feed entry whose download has a bad EdDSA signature: found, downloaded and refused, “${REFUSED}”"
cp "$U/changed.xml" "$U/feed/appcast.xml"
SAID_BEFORE=$(said_by_sparkle "$I" | wc -l)
update "$I" check
for _ in $(seq 300); do
  said_by_sparkle "$I" | tail -n +$(( SAID_BEFORE + 1 )) | grep -q "^error: " && break
  sleep 0.1
done
CHANGED=$(said_by_sparkle "$I" | tail -n +$(( SAID_BEFORE + 1 )) | grep -m1 "^error: " | sed 's/^error: //')
[ -n "$CHANGED" ] || fail "a feed changed after it was signed: $(said_by_sparkle "$I" | tail -n +$(( SAID_BEFORE + 1 )))"
said_by_sparkle "$I" | tail -n +$(( SAID_BEFORE + 1 )) | grep -q "^found " && fail "a feed changed after it was signed: its update was found"
kill -0 "$SHELL_PID" 2>/dev/null && [ "$(field "$I" version)" = "$VERSION" ] || fail "N didn't stay N"
ok "a feed changed after it was signed: refused, “${CHANGED}”; N is still N"

cp "$U/good.xml" "$U/feed/appcast.xml"
api POST /api/record "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}"
RIP=$(field "$T/answer.json" job)
until_said "$I" updates.busy Recording 10
update "$I" background
until_update "$I" "found $NEXT ($NEXT_BUILD) by itself, while Recording: it waits" 30
HELD_AT=$(said_by_sparkle "$I" | wc -l)
sleep 2
[ "$(said_by_sparkle "$I" | wc -l)" = "$HELD_AT" ] ||
  fail "the update went ahead while recording: $(said_by_sparkle "$I" | tail -n +"$HELD_AT")"
ok "recording, a check by itself found $NEXT and showed nothing: “found $NEXT ($NEXT_BUILD) by itself, while Recording: it waits”"
update "$I" check                             # Check for Updates…: brought forward, and Install Update pressed
until_said "$I" updates.waiting.heading "A record is being recorded." 120
WAITS=$(field "$I" updates.waiting.text)
[ "$WAITS" = "The update to Leadertape $NEXT waits until that's finished. Then it's installed, and Leadertape opens again." ] ||
  fail "it says it waits: “${WAITS}”"
api GET /api/record
[ "$(field "$T/answer.json" phase)" = recording ] && kill -0 "$SHELL_PID" 2>/dev/null ||
  fail "installing stopped the recording: the recorder is $(field "$T/answer.json" phase)"
ok "Install Update, while recording: downloaded, then “A record is being recorded.” “${WAITS}”; still recording"
N_PID=$SHELL_PID
api POST /api/record/stop
until_update "$I" "nothing running: installing $NEXT, and opening again" 30
for _ in $(seq 600); do
  [ "$(field "$I" version)" = "$NEXT" ] && [ "$(field "$I" screen)" = page ] && break
  sleep 0.1
done
[ "$(field "$I" version)|$(field "$I" build)|$(field "$I" screen)" = "$NEXT|$NEXT_BUILD|page" ] ||
  fail "after the recording, $(field "$I" version) ($(field "$I" build)) is running, showing $(field "$I" screen)"
SHELL_PID=$(field "$I" shell_pid)
[ "$SHELL_PID" != "$N_PID" ] && ! kill -0 "$N_PID" 2>/dev/null || fail "N is still running (pid $N_PID)"
[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$UAPP/Contents/Info.plist")" = "$NEXT_BUILD" ] ||
  fail "the app in the temporary folder isn't N+1"
codesign --verify --deep --strict "$UAPP" || fail "N+1, installed, doesn't verify"
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
api GET "/api/jobs/$RIP"
RECORDING=$(field "$T/answer.json" recording)
[ "$(field "$T/answer.json" status)" = recorded ] && [ -s "$RECORDING" ] ||
  fail "N's rip, in N+1: $(field "$T/answer.json" status), its recording $RECORDING"
ok "the recording saved: $NEXT installed in N's place and opened again by Sparkle (pid $SHELL_PID), with N's rip $RIP and its recording"
# Its second launch, so Sparkle asks once whether to check by itself (answered "no" by the CheckDriver): the answer
# is the switch's, given to the page; switched on in Settings, Sparkle checks by itself.
until_update "$I" "asked whether to check by itself: no" 10
until_said "$I" switches.values.check_for_updates False 10
until_page "$I" 'String(window.leadertapeHost.switches.check_for_updates)' false 5
in_page "$I" 'location.hash = "#/settings"; ""'
until_page "$I" "$SWITCHES" "true true false" 10
ok "Sparkle's question, asked at the second launch, answered “Don't check”: “Check for updates automatically” off, in Settings too"
click "$I" "Check for updates automatically"
until_said "$I" updates.checks_by_itself True 5
ok "switched on in Settings: Sparkle checks by itself"
# Set by the shell itself, as the answer to Sparkle's question does (issue #16), with Settings showing: the page's
# switch follows at once, without Settings being opened again, and Sparkle with it.
DONE=$(( DONE + 1 ))
printf '{"n": %d, "fromHere": {"check_for_updates": false}}\n' "$DONE" > "$I.do"
kill -USR2 "$SHELL_PID"
until_said "$I" switches.in_page.n "$DONE" 10
until_said "$I" switches.values.check_for_updates False 5
until_page "$I" "$SWITCHES" "true true false" 5
until_said "$I" updates.checks_by_itself False 5
ok "set by the shell with Settings showing, as Sparkle's answer sets it: off in Settings at once, and Sparkle with it"
all_quit
ok "quit: nothing of the app's left running"

# Quitting while an update waits: N in the temporary folder again, launched with the answers to quitting's questions.
# Recording, Check for Updates… finds N+1, and Install Update downloads it and says it waits. ⌘Q (the menu's Quit
# Leadertape) asks as ever, answered “Keep recording”: still recording, the update still waiting. SIGTERM, as logging
# out does, asks again, answered “Stop and quit”: what was recorded is kept, and Sparkle's installer, which waited for
# Leadertape to quit, puts N+1 in N's place without opening it, as the person quit. The installer runs from inside the
# app (Sparkle's Autoupdate), found by its command line: it's gone too. Opened again, it's N+1, with the rip and its
# recording.
rm -rf "$UAPP"
ditto "$APP_BUILT" "$UAPP"
for_update "$UAPP" "$VERSION" "$BUILD"
rm -f "$I"
open -n -g "$UAPP" --args --answer-quit "Keep recording" --answer-quit "Stop and quit" || fail "open couldn't launch N"
for _ in $(seq 100); do [ -s "$I" ] && break; sleep 0.1; done
[ -s "$I" ] || fail "N didn't start again within 10 s"
SHELL_PID=$(field "$I" shell_pid)
until_said "$I" screen page 60
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
[ "$(field "$I" version)|$(field "$I" build)" = "$VERSION|$BUILD" ] ||
  fail "N, launched again, is $(field "$I" version) ($(field "$I" build))"
api POST /api/record "{\"device\": \"$DEVICE\", \"hostapi\": \"Test\", \"rate\": 48000}"
RIP=$(field "$T/answer.json" job)
until_said "$I" updates.busy Recording 10
update "$I" check
until_said "$I" updates.waiting.heading "A record is being recorded." 120
for_check "$I" menu "Quit Leadertape"                # ⌘Q: asked, and answered “Keep recording”
[ "$(field "$I" finder.menu.chosen)" = True ] || fail "Quit Leadertape couldn't be chosen: $(field "$I" finder.menu)"
[ "$(field "$I" asked.0.heading)|$(field "$I" asked.0.answer)" = "A record is being recorded.|Keep recording" ] ||
  fail "⌘Q, while the update waits: asked $(field "$I" asked)"
api GET /api/record
[ "$(field "$T/answer.json" phase)" = recording ] && kill -0 "$SHELL_PID" 2>/dev/null ||
  fail "after “Keep recording”, the recorder is $(field "$T/answer.json" phase)"
[ "$(field "$I" updates.waiting.heading)" = "A record is being recorded." ] &&
  ! grep -q "^nothing running: installing" <<<"$(said_by_sparkle "$I")" ||
  fail "after “Keep recording”, the update didn't wait: $(said_by_sparkle "$I")"
ok "⌘Q while $NEXT waits: asked “A record is being recorded.”, “Keep recording”; still recording, still waiting"
kill -TERM "$SHELL_PID"                             # asked again, and answered “Stop and quit”
all_gone
[ "$(field "$I" asked.1.heading)|$(field "$I" asked.1.answer)" = "A record is being recorded.|Stop and quit" ] ||
  fail "SIGTERM, while the update waits: asked $(field "$I" asked)"
# Sparkle's installer, and anything else started from the app by its path, found by its command line.
installer() { ps -axo pid=,command= | grep -F "$UAPP/" | grep -v grep || true; }
build_there() { /usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$UAPP/Contents/Info.plist" 2>/dev/null || true; }
for _ in $(seq 300); do
  [ "$(build_there)" = "$NEXT_BUILD" ] && [ -z "$(installer)" ] && break
  sleep 0.1
done
[ "$(build_there)" = "$NEXT_BUILD" ] || fail "30 s after quitting, the app in the temporary folder is $(build_there)"
[ -z "$(installer)" ] || fail "30 s after quitting, still running: $(installer)"
codesign --verify --deep --strict "$UAPP" || fail "N+1, installed on quitting, doesn't verify"
rm -f "$I"
sleep 3
[ ! -e "$I" ] && [ -z "$(ours)" ] || fail "N+1 was opened after quitting: $(ours)"
ok "SIGTERM: “Stop and quit”; $NEXT installed by Sparkle once Leadertape had quit, not opened, nothing left running"
open -n -g "$UAPP" || fail "open couldn't launch N+1"
for _ in $(seq 100); do [ -s "$I" ] && break; sleep 0.1; done
[ -s "$I" ] || fail "N+1 didn't start within 10 s"
SHELL_PID=$(field "$I" shell_pid)
until_said "$I" screen page 60
PORT=$(field "$I" port)
TOKEN=$(field "$I" token)
[ "$(field "$I" version)|$(field "$I" build)" = "$NEXT|$NEXT_BUILD" ] ||
  fail "opened after quitting, it's $(field "$I" version) ($(field "$I" build))"
api GET "/api/jobs/$RIP"
RECORDING=$(field "$T/answer.json" recording)
[ "$(field "$T/answer.json" status)" = recorded ] && [ -s "$RECORDING" ] ||
  fail "the rip recorded while the update waited, in N+1: $(field "$T/answer.json" status), its recording $RECORDING"
all_quit
ok "opened again: $NEXT, with the rip $RIP recorded while the update waited, and its recording; quit, nothing left"
grep -q Traceback "$T/logs/engine.log" && fail "the engine's log has a traceback"
{ kill "$SERVER_PID" && wait "$SERVER_PID"; } 2>/dev/null || true; SERVER_PID=
defaults delete "$UDOMAIN" >/dev/null 2>&1 || true
rm -f "$HOME/Library/Preferences/$UDOMAIN.plist"; UDOMAIN=
APP=$APP_BUILT

# Without the hooks (issue vinylrip#181): the shell built again without CHECK_HOOKS, as mac/install.sh and mac/release.sh
# build it, put in a copy of this app (in the temporary folder, and signed again as the copies for updates are). Its
# binary holds none of their names (mac/check-hooks.sh). Launched hidden, with a check's environment, it ignores it:
# its engine gets ready (its log says so), it stays hidden, as an app opened hidden does (so it's never seen, though
# it ignores LEADERTAPE_UNSEEN), and it writes no info file; quit, nothing's left running. It keeps what it
# keeps as an installed Leadertape does, so it has an identifier of its own (PLAIN_ID): its preferences, Sparkle's and
# WebKit's data are never the person's app.leadertape's, and are taken away after.
P=$T/plain
mkdir -p "$P"
swift build -c release --arch arm64 2>&1 | grep -v "search path .* not found" | tail -1
ditto "$APP_BUILT" "$P/Leadertape.app"
cp "$(swift build -c release --arch arm64 --show-bin-path)/Leadertape" "$P/Leadertape.app/Contents/MacOS/Leadertape"
PLAIN_ID=app.leadertape.check-plain
/usr/libexec/PlistBuddy -c 'Delete :LeadertapeCheckHooks' -c "Set :CFBundleIdentifier $PLAIN_ID" \
  "$P/Leadertape.app/Contents/Info.plist"
codesign --force --sign "$COPY_IDENTITY" --options runtime --timestamp=none --entitlements "$U/app.entitlements" \
  "$P/Leadertape.app" 2>/dev/null
codesign --verify --deep --strict "$P/Leadertape.app" || fail "the copy without the hooks doesn't verify"
! said=$(./check-hooks.sh "$P/Leadertape.app") || fail "the shell built without CHECK_HOOKS: $said"
ok "the shell built without CHECK_HOOKS has none of their names: $said"
APP=$P/Leadertape.app
ready_before=$(grep -c "engine ready on port" "$T/logs/shell.log" || true)
asked_before=$(grep -c "asked to be moved" "$T/logs/shell.log" || true)
check_env "$P/shell.json" "$T/side.wav"
# (The path right after --pretend-at: after --close-window, AppKit would take --pretend-at as that's value and the
# path, left alone, as a file to open, and opening a file brings the app forward.)
open -n -g -j "${ENV[@]}" "$APP" --args --pretend-at /Volumes/Leadertape/Leadertape.app --close-window ||
  fail "open couldn't launch the copy without the hooks"
for _ in $(seq 600); do
  [ "$(grep -c "engine ready on port" "$T/logs/shell.log" || true)" -gt "$ready_before" ] && break
  sleep 0.1
done
[ "$(grep -c "engine ready on port" "$T/logs/shell.log" || true)" -gt "$ready_before" ] ||
  fail "the copy without the hooks: its engine wasn't ready within 60 s"
SHELL_PID=$(pgrep -n -x -U "$(id -u)" Leadertape || true)
[ -n "$SHELL_PID" ] || fail "the copy without the hooks isn't running"
sleep 2
lsappinfo info "$(lsappinfo find pid="$SHELL_PID")" | head -1 | grep -q '(hidden)' ||
  fail "the copy without the hooks, opened hidden, showed itself"
[ ! -e "$P/shell.json" ] || fail "the copy without the hooks wrote the info file: $(cat "$P/shell.json")"
[ "$(grep -c "asked to be moved" "$T/logs/shell.log" || true)" = "$asked_before" ] ||
  fail "the copy without the hooks obeyed --pretend-at: it asked to be moved"
all_quit
SHELL_PID=
ok "a check's environment and launch arguments ignored by the copy without the hooks: its engine ready, still hidden, no info file written; quit, nothing left"
forget_plain
APP=$APP_BUILT

finished=1
echo "All good, in $(( $(date +%s) - started )) s."
