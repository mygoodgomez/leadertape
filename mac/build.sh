#!/bin/bash
# Makes dist/Leadertape.app from this checkout (docs/mac-app.md, “The bundle”), the same way every time:
#
#   mac/build.sh               # then: open dist/Leadertape.app
#   mac/build.sh --check-hooks # a build for mac/check.sh (see below)
#   mac/build.sh lock          # writes mac/requirements.lock again (see below)
#
# 1. The page (npm ci, npm run build) and Leadertape's wheel.
# 2. A whole Python, from python-build-standalone (pinned, checked), with Leadertape and its dependencies installed in
#    it: each dependency at the version and the very file mac/requirements.lock names, checked by its hash. What
#    isn't needed is taken out (pip, Tk, IDLE, the headers, the dependencies' tests, scipy.odr and the GCC runtime
#    libraries scipy carries for it). It ships compiled only: each .py is replaced by its .pyc, but for Leadertape's
#    own, which stay beside theirs. Then check-modules.sh sees that every module the engine imports loads.
# 3. ffmpeg and ffprobe, and the libraries they share, from mac/build-ffmpeg.sh.
# 4. The shell (`swift build`), its icon (icon/make.sh, from icon/Leadertape.icon), and Info.plist from Info.plist.in:
#    the version from pyproject.toml, and the build number made from it by build-number.sh (0.1.0 is 100). Sparkle
#    (docs/releasing.md, “Updates”), fetched pinned by mac/sparkle.sh, in Contents/Frameworks, and the public half of
#    the key its updates are signed with in Info.plist (SUPublicEDKey): the real one, from mac/sparkle-public-key.txt,
#    or until it's there the throwaway key in mac/.cache (mac/sparkle.sh), which mac/release.sh refuses for a release.
# 5. The licences of everything in the app, in Contents/Resources/licences.
# 6. Everything signed, inside out, with the hardened runtime: with the identity in LEADERTAPE_SIGN_IDENTITY (as
#    `security find-identity -v -p codesigning` names it), or ad hoc when that's unset. Then check-ffmpeg.sh sees that
#    ffmpeg and ffprobe have all they load, start as they're signed, and have all the engine asks for.
#
# --check-hooks builds the shell with what only mac/check.sh needs (the compilation condition CHECK_HOOKS: main.swift
# says what), and marks Info.plist so (LeadertapeCheckHooks). check.sh builds so; mac/install.sh and mac/release.sh
# never do, and refuse an app built so (mac/check-hooks.sh). Its shell is built in .build/check-hooks, apart from the
# other's, so neither is ever taken for the other.
#
# requirements.lock is made by `mac/build.sh lock`: Leadertape's dependencies (pyproject.toml), resolved for Apple
# silicon and the oldest macOS the app runs on, at the versions in .venv when there is one (the ones the tests run
# with). Run it after changing a dependency, and commit the lock.
#
# Needs the Command Line Tools (or Xcode 26 or later, for the icon's Liquid Glass), Node.js (as Leadertape's own setup
# does) and the network the first time; downloads and ffmpeg's build are kept in mac/.cache, the build's work in
# mac/build, and the app in dist/ (all git-ignored).
# Apple silicon only.

set -euo pipefail
cd "$(dirname "$0")"
MAC=$PWD
ROOT=$(cd .. && pwd)

MACOS=14.0                         # the oldest macOS the app runs on: LSMinimumSystemVersion, and the wheels chosen
PBS_TAG=20261211
PBS_URL=https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG
PYTHON=3.13.18
PBS_FILE=cpython-$PYTHON+$PBS_TAG-aarch64-apple-darwin-install_only_stripped.tar.gz
PBS_SHA=20f92cc152f5aa46ea47acace237833feb7c1b2a538e7845cca186aa69f99041
# The same build in full: only its licences are used (those of what it's built with: OpenSSL, SQLite, libffi…).
PBS_FULL=cpython-$PYTHON+$PBS_TAG-aarch64-apple-darwin-pgo+lto-full.tar.zst
PBS_FULL_SHA=7fd2e4d0fee46ba2d4d4d26aae9259fb3934a6da412c6e8bb4978eec3fea486b
WHEELS=(--only-binary=:all: --platform "macosx_${MACOS%%.*}_0_arm64" --python-version 3.13 --implementation cp --abi cp313)

APP=$ROOT/dist/Leadertape.app
RES=$APP/Contents/Resources
WORK=$MAC/build
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")
BUILD=$("$MAC/build-number.sh")      # CFBundleVersion, which Sparkle compares: from the version, never from git

say() { printf '\n== %s\n' "$*"; }

[ "$(uname -m)" = arm64 ] || { echo "Leadertape's app is built on, and for, Apple silicon."; exit 1; }

fetch() {        # fetch FILE SHA256: from the python-build-standalone release into .cache/src, checked
  local file=.cache/src/$1
  mkdir -p .cache/src
  if [ ! -f "$file" ]; then
    curl -fsSL -o "$file.part" "$PBS_URL/$1"
    mv "$file.part" "$file"
  fi
  local got
  got=$(shasum -a 256 "$file" | cut -d' ' -f1)
  if [ "$got" != "$2" ]; then
    echo "$1: checksum $got, not $2" >&2
    rm -f "$file"
    exit 1
  fi
  echo "$MAC/$file"
}

python_in() {    # python_in FOLDER: the pinned Python, unpacked there (as FOLDER/python)
  rm -rf "$1" && mkdir -p "$1"
  tar -xzf "$(fetch "$PBS_FILE" $PBS_SHA)" -C "$1"
}

CHECK_HOOKS=
if [ "${1:-}" = --check-hooks ]; then
  CHECK_HOOKS=1
  shift
fi
[ $# = 0 ] || [ "$1" = lock ] || { echo "mac/build.sh [--check-hooks | lock]"; exit 2; }

if [ "${1:-}" = lock ]; then
  say "Resolving Leadertape's dependencies for macOS $MACOS on Apple silicon"
  python_in "$WORK/lock"
  PY=$WORK/lock/python/bin/python3
  constraints=()
  if [ -x "$ROOT/.venv/bin/python" ]; then
    "$ROOT/.venv/bin/python" -m pip freeze --exclude-editable > "$WORK/lock/constraints.txt"
    constraints=(-c "$WORK/lock/constraints.txt")
    echo "at the versions in .venv, where it has them"
  fi
  "$PY" - "$ROOT/pyproject.toml" > "$WORK/lock/wanted.txt" <<'PY'
import sys, tomllib
print("\n".join(tomllib.load(open(sys.argv[1], "rb"))["project"]["dependencies"]))
PY
  PIP_DISABLE_PIP_VERSION_CHECK=1 "$PY" -m pip install -q --dry-run --ignore-installed --target "$WORK/lock/t" \
    "${WHEELS[@]}" "${constraints[@]}" --report "$WORK/lock/report.json" -r "$WORK/lock/wanted.txt"
  "$PY" - "$WORK/lock/report.json" "$MACOS" > requirements.lock <<'PY'
import json, sys
report, macos = json.load(open(sys.argv[1])), sys.argv[2]
print(f"# Leadertape's dependencies in the app, each the very file to install: made by `mac/build.sh lock`, for")
print(f"# Apple silicon and macOS {macos} on. Don't edit it by hand.")
for item in sorted(report["install"], key=lambda i: i["metadata"]["name"].lower()):
    m, info = item["metadata"], item["download_info"]
    sha = info["archive_info"]["hashes"]["sha256"]
    print(f"{m['name']}=={m['version']} --hash=sha256:{sha}    # {info['url'].rsplit('/', 1)[-1]}")
PY
  rm -rf "$WORK/lock"
  cat requirements.lock
  exit
fi

started=$(date +%s)
rm -rf "$WORK" "$APP"
mkdir -p "$WORK" "$APP/Contents/MacOS" "$RES"

say "The page, and Leadertape's wheel"
npm ci --prefix "$ROOT/web" --no-audit --no-fund --loglevel=error
npm run build --prefix "$ROOT/web" --silent
# A Python with pip, for building: Leadertape's wheel, and ffmpeg's build tools. Kept, as those tools are made with it.
BUILDER=$MAC/.cache/python-$PYTHON-$PBS_TAG
[ -x "$BUILDER/python/bin/python3" ] || python_in "$BUILDER"
PIP_DISABLE_PIP_VERSION_CHECK=1 "$BUILDER/python/bin/python3" -m pip wheel -q --no-deps -w "$WORK/wheel" "$ROOT"
ls "$WORK"/wheel/leadertape-"$VERSION"-*.whl >/dev/null

say "Python, with Leadertape in it"
tar -xzf "$(fetch "$PBS_FILE" $PBS_SHA)" -C "$RES"           # makes python/
PY=$RES/python/bin/python3
export PIP_DISABLE_PIP_VERSION_CHECK=1
"$PY" -m pip download -q --no-deps "${WHEELS[@]}" --require-hashes -r requirements.lock -d "$WORK/wheels"
"$PY" -m pip install -q --no-index --find-links "$WORK/wheels" --no-deps --require-hashes -r requirements.lock
"$PY" -m pip install -q --no-index --no-deps "$WORK"/wheel/leadertape-*.whl
"$PY" -m pip check

say "What the app doesn't need, taken out"
P=$RES/python
SITE=$P/lib/python3.13/site-packages
"$PY" -m pip uninstall -q -y pip
rm -rf "$P"/bin/{idle3*,pip*,pydoc3*,python3*-config} "$P"/include "$P"/share "$P"/lib/pkgconfig \
       "$P"/lib/{tcl,tk,itcl,thread,libtcl}* "$P"/lib/libpython3*.dylib \
       "$P"/lib/python3.13/{config-3.13-darwin,ensurepip,idlelib,tkinter,turtledemo,turtle.py} \
       "$P"/lib/python3.13/lib-dynload/_tkinter.*
# The packages' command line programs (uvicorn, f2py and so on, and Leadertape's own), which only start where they were
# installed, and pip's note of the wheel Leadertape came from: the app runs python3 alone, and each names this folder.
find "$P/bin" -type f -not -name python3.13 -delete
rm -f "$SITE"/leadertape-*.dist-info/direct_url.json
find "$SITE" -type d -name tests -prune -exec rm -rf {} +
# GCC's runtime libraries, which scipy's wheel carries in scipy/.dylibs (libgfortran, libquadmath, libgcc_s), and
# scipy.odr, the only part of scipy that links them (issue #22). Leadertape never imports scipy.odr, so they're never
# loaded, and without them no source of GCC's is owed beside a release. Refused if anything else links them: a scipy
# that needs them for more than scipy.odr has to be looked at again.
gcc_runtime=$(find "$SITE" \( -name '*.so' -o -name '*.dylib' \) -not -path "$SITE/scipy/.dylibs/*" \
                -not -path "$SITE/scipy/odr/*" -print0 | xargs -0 otool -L | awk '/:$/ { lib = $0 }
                /lib(gfortran|quadmath|gcc_s)\./ { print lib }' | sort -u)
if [ -n "$gcc_runtime" ]; then
  echo "GCC's runtime libraries are linked by more than scipy.odr, so they can't be taken out:" >&2
  echo "$gcc_runtime" >&2
  exit 1
fi
rm -rf "$SITE"/scipy/.dylibs "$SITE"/scipy/odr

# Leadertape's own Discogs key and secret (issue vinylrip#83), beside discogs.py, which reads them: never in the repo or the
# wheel, but from src/leadertape/discogs-app.json, which git ignores (or the file LEADERTAPE_DISCOGS_APP names). An app
# built without them works, with Discogs needing a token; mac/release.sh refuses to make a release without them.
DISCOGS_APP=${LEADERTAPE_DISCOGS_APP:-$ROOT/src/leadertape/discogs-app.json}
if [ -f "$DISCOGS_APP" ]; then
  install -m 644 "$DISCOGS_APP" "$SITE/leadertape/discogs-app.json"
else
  echo "   (no Discogs key at $DISCOGS_APP: this app's Discogs needs a token)"
fi
rm -f "$SITE"/_sounddevice_data/portaudio-binaries/*.dll           # PortAudio for Windows
find "$P" -name __pycache__ -type d -prune -exec rm -rf {} +
# Everything compiled, and the source taken out, so the app doesn't hold it all twice (issue #153): each .pyc goes
# where its .py was, the only place Python loads one from without the source. Leadertape's own .py stay (their .pyc in
# __pycache__), so a traceback in engine.log shows its lines. No .pyc is ever checked against a .py or made again
# (unchecked-hash): nothing may be written inside a signed app. A traceback through a module without its source gives
# the file named in its .pyc: Leadertape.app/…, not where it was built (-s).
compiled() { "$PY" -B -m compileall -q -f -j 0 --invalidation-mode unchecked-hash -s "${APP%/*}" "$@" >/dev/null; }
compiled "$SITE/leadertape"
compiled -b -x '/site-packages/leadertape/' "$P/lib/python3.13"
find "$P" -name '*.py' -not -path "$SITE/leadertape/*" \
  -exec bash -c 'for py; do [ ! -f "${py}c" ] || rm "$py"; done' _ {} +
"$MAC/check-modules.sh" "$APP"

say "ffmpeg and ffprobe"
FFMPEG=$(MACOS=$MACOS BUILD_PYTHON="$BUILDER/python/bin/python3" "$MAC/build-ffmpeg.sh")
mkdir -p "$RES/bin" "$RES/lib"
cp "$FFMPEG/bin/ffmpeg" "$FFMPEG/bin/ffprobe" "$RES/bin/"
cp "$FFMPEG"/lib/*.dylib "$RES/lib/"                     # beside bin/, where the two look for them

say "The shell"
SPARKLE_DIR=$("$MAC/sparkle.sh")                 # (before swift build: its binary target)
SPARKLE_KEY=$(sed -e 's/#.*//' "$MAC/sparkle-public-key.txt" 2>/dev/null | tr -d ' \n' || true)
if [ -n "$SPARKLE_KEY" ]; then
  echo "updates signed with the release key (mac/sparkle-public-key.txt)"
else
  SPARKLE_KEY=$("$MAC/sparkle.sh" public-key "$("$MAC/sparkle.sh" test-key)")
  echo "updates signed with the THROWAWAY key in mac/.cache: there's none in mac/sparkle-public-key.txt yet"
fi
SWIFT=(-c release --arch arm64)
if [ -n "$CHECK_HOOKS" ]; then
  SWIFT+=(-Xswiftc -DCHECK_HOOKS --scratch-path "$MAC/.build/check-hooks")
  echo "a build for mac/check.sh, with its hooks (CHECK_HOOKS): never to be installed or released"
fi
swift build "${SWIFT[@]}" 2>&1 | grep -v "search path .* not found" | tail -1
cp "$(swift build "${SWIFT[@]}" --show-bin-path)/Leadertape" "$APP/Contents/MacOS/Leadertape"
strip -S "$APP/Contents/MacOS/Leadertape"        # where each file was built, for a debugger; a crash report's names stay
sed -e "s/@VERSION@/$VERSION/" -e "s/@BUILD@/$BUILD/" -e "s/@MACOS@/$MACOS/" -e "s|@SPARKLE_KEY@|$SPARKLE_KEY|" \
    Info.plist.in > "$APP/Contents/Info.plist"
[ -z "$CHECK_HOOKS" ] || /usr/libexec/PlistBuddy -c "Add :LeadertapeCheckHooks bool true" "$APP/Contents/Info.plist"
plutil -lint -s "$APP/Contents/Info.plist"
# Whether it has them is as asked, whatever was built before.
if [ -n "$CHECK_HOOKS" ]; then
  "$MAC/check-hooks.sh" "$APP" >/dev/null || { echo "The build for checks has no hooks for them."; exit 1; }
else
  "$MAC/check-hooks.sh" "$APP" >/dev/null && { echo "The build has mac/check.sh's hooks: it mustn't."; exit 1; }
fi
# The icon is made from its Icon Composer document on each build (a few seconds), never kept made: the document is
# the one to redraw. With Xcode it has Liquid Glass (Assets.car, CFBundleIconName); without, it's drawn flat.
MACOS=$MACOS "$MAC/icon/make.sh" "$WORK/icon" >/dev/null
cp "$WORK/icon/Leadertape.icns" "$RES/"
if [ -f "$WORK/icon/Assets.car" ]; then
  cp "$WORK/icon/Assets.car" "$RES/"
else
  echo "(The icon is flat, without Liquid Glass: that needs Xcode 26 or later, as xcode-select chooses it.)"
fi
printf 'APPL????' > "$APP/Contents/PkgInfo"
# Sparkle, without its XPC services: they're for sandboxed apps, and Leadertape isn't one (Sparkle's documentation,
# "Removing XPC Services").
mkdir -p "$APP/Contents/Frameworks"
SPARKLE_FW=$APP/Contents/Frameworks/Sparkle.framework
ditto "$SPARKLE_DIR/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework" "$SPARKLE_FW"
rm -rf "$SPARKLE_FW/Versions/B/XPCServices" "$SPARKLE_FW/XPCServices"

say "The licences"
L=$RES/licences
mkdir -p "$L/python" "$L/python-packages" "$L/ffmpeg"
cp "$ROOT/LICENSE" "$L/Leadertape-LICENSE.txt"
# Unpacked by zstd itself, to a file, then taken from by tar. macOS's tar can't read .zst on its own and runs zstd
# for it, and on a GitHub runner that failed with no more said than "Child process exited with status 1".
command -v zstd >/dev/null || { echo "mac/build.sh needs zstd, for Python's licences: brew install zstd" >&2; exit 1; }
FULL=$(fetch "$PBS_FULL" $PBS_FULL_SHA)
zstd -q -d -f "$FULL" -o "$WORK/python-full.tar"
tar -xf "$WORK/python-full.tar" -C "$WORK" python/licenses
rm -f "$WORK/python-full.tar"
# Tk and what it draws with (X11, fonts) were taken out, and their licences with them.
for f in "$WORK"/python/licenses/LICENSE.*.txt; do
  case $(basename "$f") in
    LICENSE.tcl.txt | LICENSE.tix.txt | LICENSE.libX*.txt | LICENSE.libxcb.txt | LICENSE.fontconfig.txt | LICENSE.freetype.txt) ;;
    *) cp "$f" "$L/python/" ;;
  esac
done
cp "$FFMPEG"/licences/* "$L/ffmpeg/"
cp "$ROOT/web/node_modules/@fontsource-variable/jetbrains-mono/LICENSE" "$L/JetBrains-Mono-OFL.txt"
"$PY" -I -B - "$SITE" "$L/python-packages" <<'PY'
# Each package's own licence files, as its wheel carries them (named in its METADATA as License-File, in the
# dist-info folder or its licenses/ folder), and anything else that's a licence beside its code.
import email, pathlib, shutil, sys
site, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
for info in sorted(site.glob("*.dist-info")):
    meta = email.message_from_string((info / "METADATA").read_text())
    name = meta["Name"]
    if name == "leadertape":
        continue
    found = [p for p in info.rglob("*") if p.is_file() and any(w in p.name.upper() for w in ("LICEN", "COPYING", "NOTICE", "AUTHORS"))]
    if not found:
        sys.exit(f"{name} carries no licence file")
    for p in found:
        dest = out / f"{name}-{meta['Version']}" / p.relative_to(info / "licenses" if p.is_relative_to(info / "licenses") else info)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, dest)
PY
cp "$SPARKLE_DIR/LICENSE" "$L/Sparkle-LICENSE.txt"
cp licences/PortAudio-LICENSE.txt "$L/python-packages/sounddevice-"*/      # (sounddevice carries PortAudio, not its licence)
cat > "$L/README.txt" <<EOF
Leadertape $VERSION is free software, under the GNU General Public License, version 3 or (at your option) any later
version: Leadertape-LICENSE.txt. Its source: https://github.com/$(tr -d ' \n' < "$MAC/github-repo")

The source of what's in it under the GPL and the LGPL, as the archives it was built from, is beside the disk image of
this version, as files of its GitHub release:
https://github.com/$(tr -d ' \n' < "$MAC/github-repo")/releases/tag/v$VERSION
- mutagen;
- ffmpeg, with LAME, soxr and dav1d: how ffmpeg is built from them is mac/build-ffmpeg.sh, in Leadertape's source at
  the tag v$VERSION.

It's made with these, each under its own licence, in the folder named:

- python: Python $PYTHON (python-build-standalone $PBS_TAG), and what it's built with.
- python-packages: the Python packages Leadertape uses, each in its own folder, with the libraries their wheels
  carry (numpy's and scipy's licence files name them; sounddevice carries PortAudio). The GCC runtime libraries
  scipy's names, with scipy.odr, which alone uses them, aren't in this app.
- ffmpeg: ffmpeg and ffprobe, and the libraries they share (Contents/Resources/bin and lib), built under the LGPL,
  version 2.1 or later, with LAME (LGPL), soxr (LGPL) and dav1d (BSD) in those libraries.
- JetBrains-Mono-OFL.txt: the page's font, under the SIL Open Font License 1.1.
- Sparkle-LICENSE.txt: Sparkle, which updates the app, under the MIT License (with the licences of what it's made
  with, in the same file).
EOF

# Where it was built is nobody else's business.
if named=$(grep -rlF -- "$ROOT" "$APP"); then
  echo "The app names the folder it was built in, $ROOT, in:" >&2
  echo "$named" >&2
  exit 1
fi

say "Signed, inside out, with the hardened runtime"
IDENTITY=${LEADERTAPE_SIGN_IDENTITY:--}
entitlements() {
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>\n'
  for k in "$@"; do printf '  <key>%s</key><true/>\n' "$k"; done
  printf '</dict></plist>\n'
}
# Only the app asks for the microphone; the Python under it gets the audio all the same (docs/mac-app.md, “What macOS
# has to allow”).
entitlements com.apple.security.device.audio-input > "$WORK/app.entitlements"
if [ "$IDENTITY" = - ]; then
  # Signed ad hoc, a program has no team, and the hardened runtime then lets it load no library that isn't
  # macOS's own: Python's extension modules, and ffmpeg's libraries, need this (docs/mac-app.md, “The bundle”). Not
  # with a Developer ID.
  entitlements com.apple.security.cs.disable-library-validation > "$WORK/program.entitlements"
  # And the app, for Sparkle.framework.
  entitlements com.apple.security.device.audio-input com.apple.security.cs.disable-library-validation > "$WORK/app.entitlements"
  stamp=(--timestamp=none)
  echo "ad hoc (LEADERTAPE_SIGN_IDENTITY is unset)"
else
  entitlements > "$WORK/program.entitlements"
  # The time comes from Apple, asked for each file: most of signing's time. A build for checks is never handed out, so
  # it goes without.
  if [ -n "$CHECK_HOOKS" ]; then stamp=(--timestamp=none); else stamp=(--timestamp); fi
  echo "as $IDENTITY"
fi
sign() { codesign --force --sign "$IDENTITY" --options runtime "${stamp[@]}" "$@" 2>&1 | { grep -v "replacing existing signature" || true; } >&2; }
# The libraries, and then the programs that load them. `file` is asked of every file at once: asked of each on its own,
# over four thousand times, it took most of the build. (A universal one has a line for each architecture too.)
n=0
while IFS= read -r f; do
  sign "$f"
  n=$((n + 1))
done < <(find "$RES" -type f -print0 | xargs -0 file -N | grep -v ' (for architecture ' |
         sed -n -e '/: .*Mach-O.*executable/d' -e 's/: Mach-O.*//p')
[ "$n" -gt 0 ] || { echo "no libraries found to sign" >&2; exit 1; }
sign --entitlements "$WORK/program.entitlements" "$RES/bin/ffmpeg" "$RES/bin/ffprobe" "$P/bin/python3.13"
leftover=$(find "$RES" -type f -perm +111 -print0 | xargs -0 file | grep 'Mach-O.*executable' | cut -d: -f1 |
           grep -v -x -e "$RES/bin/ffmpeg" -e "$RES/bin/ffprobe" -e "$P/bin/python3.13" || true)
[ -z "$leftover" ] || { echo "programs signed by nothing here: $leftover"; exit 1; }
# Sparkle's parts, inside out, as its documentation says (no --deep): its installer, its progress app, the framework.
sign "$SPARKLE_FW/Versions/B/Autoupdate"
sign "$SPARKLE_FW/Versions/B/Updater.app"
sign "$SPARKLE_FW"
sign --entitlements "$WORK/app.entitlements" "$APP"
codesign --verify --deep --strict "$APP"
"$MAC/check-ffmpeg.sh" "$APP"
echo "$n libraries signed, then ffmpeg, ffprobe, python3.13, Sparkle and the app"

say "Built in $(( $(date +%s) - started )) s: $(du -sh "$APP" | cut -f1)"
echo "open $APP"
