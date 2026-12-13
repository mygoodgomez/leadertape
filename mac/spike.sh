#!/bin/bash
# B0's spike (docs/mac-app-plan.md): makes mac/build/Leadertape.app from this checkout. A whole Python from
# python-build-standalone with Leadertape installed in it, Homebrew's ffmpeg and ffprobe with their libraries, and
# the Swift shell, all signed ad hoc with the hardened runtime on.
#
#   mac/spike.sh                 # then: open mac/build/Leadertape.app
#   mac/spike.sh shell           # only the shell built again, into the app there is
#   mac/spike.sh feed            # a second build of the app there is, offered as an update at 127.0.0.1:8790
#                                  (serve it: python3 -m http.server -d mac/build/feed 8790)
#
# Updates are signed with a throwaway key made here (.cache/spike-ed25519.pem): for the spike only, never a release.
#
# What python3 is signed with comes from $SPIKE_PYTHON_ENTITLEMENTS (keys, space-separated), to find the least that
# works (question 3): default `com.apple.security.device.audio-input`.
#
# Signed ad hoc, a program has no team, so the hardened runtime won't let it load any library (each has a signature
# of its own): every program here is also given `disable-library-validation`. Signed with a Developer ID (C1), they
# all share one team, and that goes.

set -euo pipefail
cd "$(dirname "$0")"
MAC=$PWD
ROOT=$(cd .. && pwd)
PBS_TAG=20261211
PBS_FILE=cpython-3.13.18+$PBS_TAG-aarch64-apple-darwin-install_only_stripped.tar.gz
APP=$MAC/build/Leadertape.app
RES=$APP/Contents/Resources
PYTHON_ENTITLEMENTS=${SPIKE_PYTHON_ENTITLEMENTS:-com.apple.security.device.audio-input}
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")

say() { printf '\n== %s\n' "$*"; }

SPARKLE=2.10.1
OPENSSL=/opt/homebrew/bin/openssl                # (macOS's own LibreSSL can't make an Ed25519 key)
KEY=.cache/spike-ed25519.pem
mkdir -p .cache
[ -f $KEY ] || $OPENSSL genpkey -algorithm ED25519 -out $KEY
PUBLIC_KEY=$($OPENSSL pkey -in $KEY -pubout -outform DER | tail -c 32 | base64)

if [ "${1:-}" = feed ]; then
  # Sparkle's own signing tool, from its release.
  if [ ! -x .cache/sparkle/bin/sign_update ]; then
    mkdir -p .cache/sparkle
    curl -fsSL https://github.com/sparkle-project/Sparkle/releases/download/$SPARKLE/Sparkle-$SPARKLE.tar.xz | tar -xJ -C .cache/sparkle
  fi
  $OPENSSL pkey -in $KEY -outform DER | tail -c 32 | base64 > .cache/spike-ed25519.private
  rm -rf build/feed build/v2 && mkdir -p build/feed build/v2
  ditto "$APP" build/v2/Leadertape.app
  plutil -replace CFBundleVersion -string 2 build/v2/Leadertape.app/Contents/Info.plist
  plutil -replace CFBundleShortVersionString -string "$VERSION (spike 2)" build/v2/Leadertape.app/Contents/Info.plist
  codesign --force --sign - --options runtime --timestamp=none --entitlements .cache/app.entitlements build/v2/Leadertape.app
  ditto -c -k --keepParent build/v2/Leadertape.app build/feed/Leadertape-2.zip
  signed=$(.cache/sparkle/bin/sign_update --ed-key-file .cache/spike-ed25519.private build/feed/Leadertape-2.zip)
  cat > build/feed/appcast.xml <<FEED
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>Leadertape</title>
    <item>
      <title>Leadertape $VERSION (spike 2)</title>
      <sparkle:version>2</sparkle:version>
      <sparkle:shortVersionString>$VERSION (spike 2)</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>13.0</sparkle:minimumSystemVersion>
      <description><![CDATA[<p>The spike's second build: Info.plist's version, and nothing else, changed.</p>]]></description>
      <enclosure url="http://127.0.0.1:8790/Leadertape-2.zip" $signed type="application/octet-stream"/>
    </item>
  </channel>
</rss>
FEED
  echo "build 2 offered: $(du -sh build/feed/Leadertape-2.zip | cut -f1), $signed"
  exit
fi

if [ "${1:-}" = shell ]; then
  swift build -c release 2>&1 | grep -v "search path .* not found" | tail -1
  cp .build/release/Leadertape "$APP/Contents/MacOS/Leadertape"
  codesign --force --sign - --options runtime --timestamp=none --entitlements .cache/app.entitlements "$APP"
  codesign --verify --deep --strict "$APP" && echo "the shell is new"
  exit
fi
started=$(date +%s)

say "The Python, $PBS_FILE"
mkdir -p .cache
if [ ! -f ".cache/$PBS_FILE" ]; then
  base=https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG
  curl -fsSL -o ".cache/$PBS_FILE.part" "$base/$PBS_FILE"
  curl -fsSL -o .cache/SHA256SUMS-$PBS_TAG "$base/SHA256SUMS"
  want=$(grep " $PBS_FILE\$" .cache/SHA256SUMS-$PBS_TAG | cut -d' ' -f1)
  got=$(shasum -a 256 ".cache/$PBS_FILE.part" | cut -d' ' -f1)
  [ -n "$want" ] && [ "$want" = "$got" ] || { echo "checksum doesn't match: $got, not $want"; exit 1; }
  mv ".cache/$PBS_FILE.part" ".cache/$PBS_FILE"
fi
rm -rf "$MAC/build"
mkdir -p "$APP/Contents/MacOS" "$RES"
tar -xzf ".cache/$PBS_FILE" -C "$RES"           # makes python/

say "Leadertape, in it"
rm -rf .cache/wheel
"$ROOT/.venv/bin/python3.13" -m pip wheel -q --no-deps -w .cache/wheel "$ROOT"
# The versions the tests ran with, so the app has what was tested.
"$ROOT/.venv/bin/python3.13" -m pip freeze --exclude-editable > .cache/constraints.txt
PIP_DISABLE_PIP_VERSION_CHECK=1 "$RES/python/bin/python3" -m pip install -q --no-cache-dir \
  -c .cache/constraints.txt .cache/wheel/leadertape-*.whl
"$RES/python/bin/python3" -c "import leadertape.server.app, sounddevice, scipy.signal; print('imports fine')"

say "ffmpeg and ffprobe, with their libraries"
python3 bundle_dylibs.py "$RES/bin" "$RES/lib" /opt/homebrew/bin/ffmpeg /opt/homebrew/bin/ffprobe

say "The shell"
swift build -c release 2>&1 | grep -v "search path .* not found" | tail -1
cp .build/release/Leadertape "$APP/Contents/MacOS/Leadertape"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>app.leadertape</string>
  <key>CFBundleName</key><string>Leadertape</string>
  <key>CFBundleDisplayName</key><string>Leadertape</string>
  <key>CFBundleExecutable</key><string>Leadertape</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSMultipleInstancesProhibited</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Leadertape records from your audio interface.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>SUFeedURL</key><string>http://127.0.0.1:8790/appcast.xml</string>
  <key>SUPublicEDKey</key><string>$PUBLIC_KEY</string>
  <key>SUEnableAutomaticChecks</key><false/>
</dict></plist>
PLIST

say "Signed ad hoc, hardened runtime on (python3: $PYTHON_ENTITLEMENTS)"
entitlements() {
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>\n'
  for k in "$@"; do printf '  <key>%s</key><true/>\n' "$k"; done
  printf '</dict></plist>\n'
}
ADHOC=com.apple.security.cs.disable-library-validation
entitlements $PYTHON_ENTITLEMENTS $ADHOC > .cache/python.entitlements
entitlements $ADHOC > .cache/program.entitlements
entitlements com.apple.security.device.audio-input $ADHOC > .cache/app.entitlements     # (the app loads Sparkle)
sign() { codesign --force --sign - --options runtime --timestamp=none "$@" >/dev/null 2>&1 || codesign --force --sign - --options runtime --timestamp=none "$@"; }
pythons=$(cd "$RES/python/bin" && for f in python3*; do [ -L "$f" ] || echo "$RES/python/bin/$f"; done)
n=0
while IFS= read -r -d '' f; do
  case " $pythons " in *" $f "*) continue ;; esac
  case $(file -b "$f") in
    *Mach-O*executable*) sign --entitlements .cache/program.entitlements "$f"; n=$((n + 1)) ;;
    *Mach-O*) sign "$f"; n=$((n + 1)) ;;
  esac
done < <(find "$RES" -type f -print0)
for p in $pythons; do sign --entitlements .cache/python.entitlements "$p"; done
# Sparkle's parts, inside out, as its documentation says.
mkdir -p "$APP/Contents/Frameworks"
ditto .build/artifacts/sparkle/Sparkle/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework "$APP/Contents/Frameworks/Sparkle.framework"
SP=$APP/Contents/Frameworks/Sparkle.framework/Versions/B
for part in XPCServices/Installer.xpc XPCServices/Downloader.xpc Autoupdate Updater.app; do sign "$SP/$part"; done
sign "$APP/Contents/Frameworks/Sparkle.framework"
sign --entitlements .cache/app.entitlements "$APP"
codesign --verify --deep --strict "$APP"
echo "$n libraries and programs signed, then python3 and the app"

say "Done in $(( $(date +%s) - started )) s: $(du -sh "$APP" | cut -f1)"
echo "open $APP"
