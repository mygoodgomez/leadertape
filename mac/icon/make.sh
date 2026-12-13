#!/bin/bash
# Makes the app's icon from Leadertape.svg (docs/mac-app-plan.md, B9):
#
#   mac/icon/make.sh             # into mac/build/icon (git-ignored)
#   mac/icon/make.sh FOLDER      # into FOLDER
#
# FOLDER/Leadertape.iconset: the SVG drawn at every size iconutil wants (16 to 1024 px), by render.swift with
# macOS's own SVG renderer; and FOLDER/Leadertape.icns, made from it by iconutil. mac/build.sh runs it on each build
# and puts the .icns in the app. Needs only the Command Line Tools, as the app's build does.
#
# After redrawing the SVG, run this and look at the iconset's PNGs: the 1024 (icon_512x512@2x.png) and the 32
# (icon_32x32.png, what Finder's list shows on a Retina screen).

set -euo pipefail
OUT=$(mkdir -p "${1:-$(dirname "$0")/../build/icon}" && cd "${1:-$(dirname "$0")/../build/icon}" && pwd)
cd "$(dirname "$0")"
swift render.swift Leadertape.svg "$OUT/Leadertape.iconset" 2>&1 | { grep -v "search path .* not found" || true; } >&2
[ -f "$OUT/Leadertape.iconset/icon_512x512@2x.png" ] || exit 1
iconutil -c icns -o "$OUT/Leadertape.icns" "$OUT/Leadertape.iconset"
echo "$OUT/Leadertape.icns"
