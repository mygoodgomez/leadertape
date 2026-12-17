#!/bin/bash
# Makes the app's icon from Leadertape.icon, an Icon Composer document (docs/mac-app.md, “The icon and About”):
#
#   mac/icon/make.sh             # into mac/build/icon (git-ignored)
#   mac/icon/make.sh FOLDER      # into FOLDER
#
# With Xcode (26 or later, as xcode-select chooses it), the icon has Liquid Glass: actool compiles the document into
# FOLDER/Assets.car, what macOS 26 and later draw the icon from in every appearance (default, dark, clear, tinted),
# and FOLDER/Leadertape.icns, Xcode's own drawing of it for the macOS before (14 and 15). Pictures of it, drawn by
# Icon Composer's ictool, go in FOLDER/previews.
#
# With only the Command Line Tools (or LEADERTAPE_FLAT_ICON=1), it's drawn flat: render.swift draws the document's
# background and layers into FOLDER/Leadertape.iconset with macOS's own SVG renderer, and iconutil makes
# FOLDER/Leadertape.icns. No Liquid Glass, no Assets.car. The same icon, as macOS 14 and 15 would draw it.
#
# mac/build.sh runs it on each build and puts what it made in the app. To redraw the icon, open Leadertape.icon in
# Icon Composer (Xcode › Open Developer Tool), or edit its SVGs (Assets/) and icon.json by hand; then run this and
# look at the previews (or, flat, the iconset's PNGs).

set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "${1:-$DIR/../build/icon}" && cd "${1:-$DIR/../build/icon}" && pwd)
MACOS=${MACOS:-14.0}                 # the oldest macOS the app runs on (build.sh's), for actool's drawing for it
# Everything below is started from /, with whole paths, never from this checkout. actool hands its work to ibtoold, which
# can stay running after it, for the next build, anyone's, in the folder it was started in. That folder removed (a
# checkout in a temporary folder, as the release tests and checks.sh build in), every icon build after it failed with
# "currentDirectoryPath is unexpectedly nil", until ibtoold ended (issue #73). / is never removed.
cd /
rm -rf "$OUT/Assets.car" "$OUT/Leadertape.icns" "$OUT/Leadertape.iconset" "$OUT/previews" "$OUT/partial.plist"

if [ -z "${LEADERTAPE_FLAT_ICON:-}" ] && xcrun --find actool >/dev/null 2>&1; then
  # actool says what went wrong on its output, and may still exit 0.
  log=$(xcrun actool "$DIR/Leadertape.icon" --compile "$OUT" --app-icon Leadertape --platform macosx --target-device mac \
          --minimum-deployment-target "$MACOS" --output-partial-info-plist "$OUT/partial.plist" \
          --output-format human-readable-text --errors --warnings 2>&1) || { echo "$log" >&2; exit 1; }
  if grep -q -E '(error|warning):' <<<"$log" || [ ! -s "$OUT/Assets.car" ] || [ ! -s "$OUT/Leadertape.icns" ]; then
    echo "$log" >&2
    echo "actool didn't make the icon: it needs Xcode 26 or later. LEADERTAPE_FLAT_ICON=1 makes it flat, without." >&2
    exit 1
  fi
  ICTOOL="$(xcode-select -p)/../Applications/Icon Composer.app/Contents/Executables/ictool"
  [ -x "$ICTOOL" ] || ICTOOL="/Applications/Icon Composer.app/Contents/Executables/ictool"
  if [ -x "$ICTOOL" ]; then
    mkdir -p "$OUT/previews"
    for r in Default Dark ClearLight ClearDark TintedLight TintedDark; do
      "$ICTOOL" "$DIR/Leadertape.icon" --export-image --output-file "$OUT/previews/$r.png" --platform macOS --rendition $r \
        --width 1024 --height 1024 --scale 1 >/dev/null
    done
  fi
else
  swift "$DIR/render.swift" "$DIR/Leadertape.icon" "$OUT/Leadertape.iconset" 2>&1 | { grep -v "search path .* not found" || true; } >&2
  [ -f "$OUT/Leadertape.iconset/icon_512x512@2x.png" ] || exit 1
  iconutil -c icns -o "$OUT/Leadertape.icns" "$OUT/Leadertape.iconset"
fi
echo "$OUT/Leadertape.icns"
