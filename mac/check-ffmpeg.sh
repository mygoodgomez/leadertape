#!/bin/bash
# Whether the app's ffmpeg and ffprobe have all they load, and run (issue #154). They share one copy of ffmpeg's
# libraries, kept beside them (bin/ and lib/), so they load macOS's own libraries and the app's own, and nothing else:
#
#   mac/check-ffmpeg.sh [APP | FOLDER]   # APP is dist/Leadertape.app unless given; exits 1 saying what's wrong
#
# FOLDER is one with bin/ and lib/ in it: what mac/build-ffmpeg.sh makes, which runs this on it. mac/build.sh runs it
# on each app it makes, once it's signed, and mac/check.sh on the one it checks. It needs no window. It sees that:
#
# - each library they load, and those load in turn, is macOS's own (/usr/lib, /System), or is there in lib/, named by
#   where it is from the file that loads it (@loader_path/../lib/…), so it's found wherever the app is;
# - no other place is named: not by a library as its own name (its id), nor as one to look in (an rpath);
# - lib/ holds those libraries once each, and nothing else: no copy under another name, no link;
# - both programs start. Signed with the hardened runtime, they do only if macOS lets them load the libraries as
#   they're signed; and neither has a part that isn't under the LGPL.

set -euo pipefail
FFMPEG=${1:-$(cd "$(dirname "$0")/.." && pwd)/dist/Leadertape.app}
[ ! -d "$FFMPEG/Contents/Resources" ] || FFMPEG=$FFMPEG/Contents/Resources
[ -x "$FFMPEG/bin/ffmpeg" ] && [ -x "$FFMPEG/bin/ffprobe" ] || { echo "There's no ffmpeg and ffprobe in $FFMPEG/bin." >&2; exit 2; }
wrong() { echo "$*" >&2; exit 1; }

# names FILE: what a program or library names to be loaded, a line each: "LC_LOAD_DYLIB /usr/lib/libz.1.dylib".
names() {
  otool -l "$1" | awk '$1 == "cmd" { cmd = $2 }
    cmd ~ /DYLIB$|RPATH$/ && ($1 == "name" || $1 == "path") { sub(/^ *(name|path) /, ""); sub(/ \(offset [0-9]+\)$/, ""); print cmd, $0 }'
}

own=() used=
for f in "$FFMPEG"/lib/*; do
  [ -f "$f" ] && [ ! -L "$f" ] || wrong "$f isn't a library: lib/ holds each of ffmpeg's once, and nothing else."
  own+=("$f")
done
for f in "$FFMPEG/bin/ffmpeg" "$FFMPEG/bin/ffprobe" "${own[@]}"; do
  loads=$(names "$f")
  [ -n "$loads" ] || wrong "$f names nothing it loads: it isn't a program or library."
  while read -r cmd name; do
    lib=${name#@loader_path/../lib/}
    case $cmd in
      LC_RPATH) wrong "$f looks for libraries in $name: each is to be named by where it is." ;;
      LC_ID_DYLIB) [ "$name" = "@loader_path/../lib/$(basename "$f")" ] || wrong "$f is named $name, not by where it is in lib/." ;;
      *)
        case $name in
          */../lib/*/*) wrong "$f loads $name, which isn't macOS's own or in lib/." ;;
          /usr/lib/* | /System/*) ;;
          @loader_path/../lib/*)
            [ -f "$FFMPEG/lib/$lib" ] || wrong "$f loads $lib, which isn't in $FFMPEG/lib."
            used="$used $lib " ;;
          *) wrong "$f loads $name, which isn't macOS's own or in lib/." ;;
        esac ;;
    esac
  done <<<"$loads"
done
for f in "${own[@]}"; do
  [[ $used == *" $(basename "$f") "* ]] || wrong "$f is loaded by nothing: a copy too many."
done
for p in ffmpeg ffprobe; do
  about=$("$FFMPEG/bin/$p" -hide_banner -buildconf 2>&1) || wrong "$p doesn't start: $about"
  ! grep -q -e --enable-gpl -e --enable-nonfree <<<"$about" || wrong "$p isn't built under the LGPL: $about"
done
echo "ffmpeg and ffprobe start, and load macOS's own libraries and ${#own[@]} of the app's own: $(cd "$FFMPEG/lib" && echo *)"
