#!/bin/bash
# Makes the disk image of Leadertape that's handed out (docs/releasing.md, “Making a release”):
#
#   mac/release.sh             # then: dist/Leadertape-<version>.dmg, and the source archives beside it
#
# Named in the environment, never written in the repo (the secrets themselves stay in the keychain):
#
#   LEADERTAPE_SIGN_IDENTITY    the "Developer ID Application" certificate, as `security find-identity -v -p
#                               codesigning` names it (its name, or its SHA-1)
#   LEADERTAPE_NOTARY_PROFILE   the name `xcrun notarytool store-credentials` saved the notarisation profile under
#   LEADERTAPE_RELEASE_DIR      where the disk image goes: dist/ by itself
#   LEADERTAPE_APPCAST          the update feed as published (a file, or its https address, fetched): the build number
#                               is checked against it, and the new entry added to a copy of it. Unset before the
#                               first release, when a new feed is started.
#   LEADERTAPE_SPARKLE_KEY_FILE the key updates are signed with, from a file: for trying the feed step only. By
#                               default it's the one in the keychain (Sparkle's generate_keys, account "leadertape")
#
# 1. The version comes from pyproject.toml. One released before is refused: a release is the tag v<version>, made by
#    this script at its end, here or on origin.
# 1b. The source of what the app bundles under the GPL and the LGPL, before the build: the files pinned here in SOURCE
#    (mutagen's source archive, and the GCC that scipy's runtime libraries come from: for the versions
#    mac/requirements.lock installs), and the archives ffmpeg is built from (mac/build-ffmpeg.sh sources: ffmpeg, LAME,
#    soxr, and dav1d, whose source isn't owed but costs nothing). Each is fetched into mac/.cache/src if it isn't
#    there, and checked against its pinned hash. (Leadertape's own is the tag.)
# 2. mac/build.sh builds the app and signs it inside out, with the identity and the hardened runtime, and a
#    secure timestamp. Every program and library in it is checked for both. Built without mac/check.sh's hooks
#    (issue vinylrip#181), and refused if it has them (mac/check-hooks.sh).
# 3. The build number, made from the version (mac/build-number.sh), checked higher than the last release's.
# 4. The disk image: Leadertape and a shortcut to Applications, side by side in a plain window that opens with the
#    image (no background, no toolbar or sidebar, large icons). Compressed, so it's read-only. Made by dmgbuild (from
#    PyPI, pinned and checked, into mac/.cache), which lays out the window by writing its .DS_Store itself: no Finder
#    and no AppleScript. Then signed with the same identity.
# 5. Sent to Apple to be notarised, and the answer stapled on.
# 6. Checked as a downloaded copy is: a copy, quarantined as a browser does, opened by Gatekeeper (spctl), mounted,
#    and the app in it assessed and verified.
# 7. The source archives (1b), put beside the disk image, each checked again there: they go up with it, as the
#    GitHub release's files (issue #15). The licences' README.txt in the app says they're there.
# 8. The update feed (mac/appcast.py): the disk image signed for Sparkle, with the key in the keychain, which
#    must be the one the app was built with (mac/sparkle-public-key.txt); its entry, with what's new from
#    CHANGELOG.md, put first in a copy of the feed as published; and the feed signed. Written as appcast.xml beside the
#    disk image. Nothing is published: it ends by saying what to upload where.
# 9. Tagged v<version>, to be pushed to origin.
#
# Without an identity it makes an image signed ad hoc (Leadertape-<version>-ad-hoc.dmg); with an identity but no
# notarisation profile, a signed one (…-not-notarised.dmg). Neither is notarised, so neither is for handing out:
# another Mac refuses to open it. Both are made the same way otherwise, and checked as far as they can be. Neither is
# tagged, and neither gets an entry in the update feed.

set -euo pipefail
cd "$(dirname "$0")"
MAC=$PWD
ROOT=$(cd .. && pwd)

# dmgbuild and what it uses, each the very file, checked by its hash (from PyPI, 16 November 2026).
DMG_TOOLS="dmgbuild==2.0.0 --hash=sha256:3d4f33f3a0def7ae2a43701a40aa6ae341f90445433694abd4bc67aab779d2f8
ds_store==1.3.4 --hash=sha256:6d8ae662921846c96b03c244a92aab19a5b4fb3d9cada118fc83cace9250f049
mac_alias==2.2.4 --hash=sha256:c20f95f75d7f966dd8ea2f84c317d4ff4abee0db9cc8a13b454891c15aa04226"
# The source owed for what the app bundles from its Python packages, beside each release (issue #15): each file as it's
# named there, where it's fetched from, and its sha256. They're for the versions mac/requirements.lock installs, named
# in FOR: when the lock moves one on, move its files with it (release.sh refuses until they match).
# - mutagen (GPL): its source archive (sdist), the sha256 as pypi.org gives it.
# - scipy's wheel carries GCC's runtime libraries (scipy/.dylibs): libquadmath (LGPL), libgfortran and libgcc_s (GPL
#   with the GCC Runtime Library Exception). scipy 1.18.1's wheel for macOS 14 on Apple silicon was built with the
#   gfortran 13.4.0 on GitHub's macOS 14 machines (scipy's .github/workflows/wheels.yml at v1.18.1; its
#   scipy/__config__.py), taken to be Homebrew's gcc@13: GNU's gcc-13.4.0, with Homebrew's one patch, the formula and
#   patch as homebrew-core had them when the wheel was built (21 August 2026; bottle rebuild 4, commit cd5d1cfa7c8f).
FOR="mutagen==1.48.1 scipy==1.18.1"
HOMEBREW=https://raw.githubusercontent.com/Homebrew/homebrew-core/cd5d1cfa7c8f16545c3c14e3d7607c960c890be1
SOURCE="mutagen-1.48.1.tar.gz https://files.pythonhosted.org/packages/source/m/mutagen/mutagen-1.48.1.tar.gz 8f95637ab9f6f305cec6bd1294e197debe207998e3e068596563c74f86b0a173
gcc-13.4.0.tar.xz https://ftp.gnu.org/gnu/gcc/gcc-13.4.0/gcc-13.4.0.tar.xz 9c4ce6dbb040568fdc545588ac03c5cbc95a8dbf0c7aa490170843afb59ca8f5
gcc-13.4.0-homebrew.diff $HOMEBREW/Patches/gcc/gcc-13.4.0.diff 60b22ae7f5f78b41e12c51d8c6e99ba933a7e124454fe8cdbff7200505167949
gcc-13-homebrew-formula.rb $HOMEBREW/Formula/g/gcc@13.rb 1c3595ba11bd6b8080e43a8f0d5099c520eb71034ca8f8d0cf987034b1fb7b6b"

VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")
TAG=v$VERSION
REPO=$(tr -d ' \n' < "$MAC/github-repo")        # where the disk images are released: owner/name, in that one file
IDENTITY=${LEADERTAPE_SIGN_IDENTITY:-}
PROFILE=${LEADERTAPE_NOTARY_PROFILE:-}
OUT=${LEADERTAPE_RELEASE_DIR:-$ROOT/dist}
APP=$ROOT/dist/Leadertape.app

say() { printf '\n== %s\n' "$*"; }
refuse() { printf '\nRefused: %s\n' "$*" >&2; exit 1; }

[ -n "$VERSION" ] || refuse "pyproject.toml has no version."
if [ -z "$IDENTITY" ]; then
  [ -z "$PROFILE" ] || refuse "LEADERTAPE_NOTARY_PROFILE is set but LEADERTAPE_SIGN_IDENTITY isn't: Apple notarises only what's signed with a Developer ID."
  KIND=ad-hoc
  DMG=$OUT/Leadertape-$VERSION-ad-hoc.dmg
elif [ -z "$PROFILE" ]; then
  KIND=not-notarised
  DMG=$OUT/Leadertape-$VERSION-not-notarised.dmg
else
  KIND=release
  DMG=$OUT/Leadertape-$VERSION.dmg
fi

T=$(cd "$(mktemp -d -t leadertape-release)" && pwd -P)       # as mount writes it: /private/var/…
VOLUME=
cleanup() {
  [ -z "$VOLUME" ] || hdiutil detach -quiet "$VOLUME" 2>/dev/null || hdiutil detach -quiet -force "$VOLUME" 2>/dev/null || true
  rm -rf "$T"
}
trap cleanup EXIT

started=$(date +%s)
case $KIND in
  release) say "Leadertape $VERSION, for handing out: signed as $IDENTITY, notarised with the profile $PROFILE" ;;
  not-notarised) say "Leadertape $VERSION, signed as $IDENTITY but not notarised (LEADERTAPE_NOTARY_PROFILE is unset): not for handing out" ;;
  ad-hoc) say "Leadertape $VERSION, signed ad hoc (LEADERTAPE_SIGN_IDENTITY is unset): not for handing out" ;;
esac

# A release is offered to every copy by the update feed: with the release key for updates, and what's new in it.
SPARKLE_KEY=$(sed -e 's/#.*//' "$MAC/sparkle-public-key.txt" 2>/dev/null | tr -d ' \n' || true)
if [ $KIND = release ]; then
  [ -n "$SPARKLE_KEY" ] || refuse "there's no key for updates in mac/sparkle-public-key.txt yet, so the app would be built with a
throwaway one, and no update signed with the release key could ever reach it. Make the key first
(docs/releasing.md, “What the Mac needs, once”)."
  [ -f "${LEADERTAPE_DISCOGS_APP:-$ROOT/src/leadertape/discogs-app.json}" ] || refuse "there's no Discogs key in
src/leadertape/discogs-app.json (or the file LEADERTAPE_DISCOGS_APP names), so Discogs links wouldn't work for
anyone without a token of their own (issue vinylrip#83). The key and secret are at discogs.com/settings/developers."
  grep -Eq "^##[[:space:]]+v?${VERSION//./\\.}([[:space:]]|\$)" "$ROOT/CHANGELOG.md" 2>/dev/null ||
    refuse "CHANGELOG.md has no entry for $VERSION (a heading “## ${VERSION}”): write what's new first. It's what the update window shows."
fi
if [[ ${LEADERTAPE_APPCAST:-} == https://* ]]; then
  curl -fsSL -o "$T/published-appcast.xml" "$LEADERTAPE_APPCAST" || refuse "the feed at $LEADERTAPE_APPCAST couldn't be fetched."
  echo "the feed as published: $LEADERTAPE_APPCAST"
  LEADERTAPE_APPCAST=$T/published-appcast.xml
fi

# The source pinned here is for the packages that are bundled.
for pin in $FOR; do
  package=${pin%%==*}
  locked=$(sed -n "s/^$package==\([^ ]*\) .*/\1/p" "$MAC/requirements.lock")
  [ "$locked" = "${pin#*==}" ] || refuse "mac/requirements.lock installs $package ${locked:-(none)}, but release.sh pins the source for
$package ${pin#*==}: move FOR and SOURCE in mac/release.sh to what ${locked:-it} needs."
done

# ---- 1. A version released before is refused.
# A release is the tag v<version>. Asked of origin too, where a release made on another checkout is.
git -C "$ROOT" rev-parse -q --verify "refs/tags/$TAG" >/dev/null &&
  refuse "Leadertape $VERSION was released before (the tag $TAG is here). Raise the version in pyproject.toml."
if git -C "$ROOT" remote get-url origin >/dev/null 2>&1; then
  if remote=$(git -C "$ROOT" ls-remote --tags origin "refs/tags/$TAG" 2>&1); then
    [ -z "$remote" ] || refuse "Leadertape $VERSION was released before (origin has the tag $TAG). Raise the version in pyproject.toml."
    echo "$VERSION: not released before (no tag $TAG here or on origin)"
  elif [ $KIND = release ]; then
    refuse "origin can't be asked whether $VERSION was released before: $remote"
  else
    echo "$VERSION: not released here; origin couldn't be asked ($remote)"
  fi
elif [ $KIND = release ]; then
  refuse "this checkout has no origin to ask whether $VERSION was released before."
else
  echo "$VERSION: not released here (and there's no origin to ask)"
fi
# The build number (issue vinylrip#136): higher than the last release's. Installed copies take an update only when its
# build number (CFBundleVersion) is higher than their own, so a lower one would never reach them. It's made from the
# version by mac/build-number.sh (0.1.0 is 100). The last release's is the newest in the appcast, when it's given
# (LEADERTAPE_APPCAST: the feed as published, a file); until there's one, the newest tag v<version>'s,
# here or on origin (0 before the first release).
build_number_is_higher_than_the_last_release() {
  local last=0 v n a b c
  if [ -n "${LEADERTAPE_APPCAST:-}" ]; then
    "$MAC/build-number.sh" check "$LEADERTAPE_APPCAST" || refuse "the build number isn't higher than the last release's (above)."
    return
  fi
  for v in $( { git -C "$ROOT" tag -l 'v*'
               git -C "$ROOT" ls-remote --tags --refs origin 'refs/tags/v*' 2>/dev/null | sed 's|.*refs/tags/||'; } |
             sed -n 's/^v\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$/\1/p'); do
    IFS=. read -r a b c <<<"$v"
    n=$(( 10#$a * 10000 + 10#$b * 100 + 10#$c ))      # as mac/build-number.sh makes it
    if (( n > last )); then last=$n; fi
  done
  "$MAC/build-number.sh" check "$last" || refuse "the build number isn't higher than the last release's (above)."
}
build_number_is_higher_than_the_last_release
BUILD=$("$MAC/build-number.sh")
# What's tagged must be what's built.
dirty=$(git -C "$ROOT" status --porcelain)
if [ -n "$dirty" ]; then
  [ $KIND != release ] || refuse "there are changes not committed, and a release is built from a commit:
$dirty"
  echo "(Built with changes not committed: fine, as it's not for handing out.)"
fi
# Before the build, so a mistake in a name doesn't wait for it.
if [ -n "$IDENTITY" ]; then
  security find-identity -v -p codesigning | grep -qF "$IDENTITY" ||
    refuse "no signing identity “${IDENTITY}” in the keychain. \`security find-identity -v -p codesigning\` lists them."
fi
if [ $KIND = release ]; then
  xcrun notarytool history --keychain-profile "$PROFILE" >/dev/null 2>"$T/notary.err" ||
    refuse "the notarisation profile “${PROFILE}” doesn't work: $(cat "$T/notary.err")"
fi

# ---- 1b. The source of what's bundled under the GPL and the LGPL: fetched and checked, before the build.
say "The source of what's bundled"
mkdir -p "$MAC/.cache/src"
SOURCES=()
while read -r name url sha; do
  file=$MAC/.cache/src/$name
  if [ ! -f "$file" ]; then
    curl -fsSL -o "$file.part" "$url" || refuse "$name couldn't be fetched from $url."
    mv "$file.part" "$file"
  fi
  got=$(shasum -a 256 "$file" | cut -d' ' -f1)
  if [ "$got" != "$sha" ]; then
    rm -f "$file"
    refuse "$name: checksum $got, not $sha (SOURCE in mac/release.sh)."
  fi
  SOURCES+=("$file")
done <<<"$SOURCE"
ffmpeg_sources=$("$MAC/build-ffmpeg.sh" sources) || refuse "the source ffmpeg is built from isn't what mac/build-ffmpeg.sh pins (above)."
while IFS= read -r f; do SOURCES+=("$f"); done <<<"$ffmpeg_sources"
for f in "${SOURCES[@]}"; do echo "$(basename "$f"): $(shasum -a 256 "$f" | cut -c1-16)…, as pinned"; done

# ---- 2. Built, and signed inside out with the hardened runtime (mac/build.sh).
LEADERTAPE_SIGN_IDENTITY=$IDENTITY "$MAC/build.sh"
if hooks=$("$MAC/check-hooks.sh" "$APP"); then
  refuse "$hooks: a build for mac/check.sh, which no copy anyone downloads may be."
fi
echo "Without mac/check.sh's hooks (mac/check-hooks.sh)"

say "The signatures"
plist() { /usr/libexec/PlistBuddy -c "Print :$1" "$APP/Contents/Info.plist"; }
[ "$(plist CFBundleShortVersionString)" = "$VERSION" ] || refuse "the app built is version $(plist CFBundleShortVersionString), not $VERSION."
codesign --verify --deep --strict "$APP"
# Every program and library: the hardened runtime, and with an identity, that identity and a secure timestamp (Apple
# notarises nothing without them). A Developer ID, for a release.
n=0
while IFS= read -r -d '' f; do
  case $(file -b "$f") in *Mach-O*) ;; *) continue ;; esac
  info=$(codesign -d -vv "$f" 2>&1)
  grep -q '^CodeDirectory .*flags=0x[0-9a-f]*([^)]*runtime' <<<"$info" || refuse "not signed with the hardened runtime: $f"
  if [ -n "$IDENTITY" ]; then
    grep -q '^Timestamp=' <<<"$info" || refuse "signed without a secure timestamp: $f"
    grep -q '^Authority=' <<<"$info" || refuse "signed ad hoc, not as $IDENTITY: $f"
    [ $KIND != release ] || grep -q '^Authority=Developer ID Application: ' <<<"$info" ||
      refuse "not signed with a Developer ID Application certificate, which a release needs: $f ($(grep -m1 '^Authority=' <<<"$info"))"
  fi
  n=$((n + 1))
done < <(find "$APP" -type f \( -name '*.so' -o -name '*.dylib' -o -perm +111 \) -print0)
authority=$(codesign -d -vv "$APP" 2>&1 | sed -n 's/^Authority=//p' | head -1)
echo "$n programs and libraries, each with the hardened runtime: ${authority:-ad hoc}"

# ---- 3. The build number, as built: the one checked above (mac/build-number.sh's).
[ "$(plist CFBundleVersion)" = "$BUILD" ] ||
  refuse "the app was built with the build number $(plist CFBundleVersion), but mac/build-number.sh makes $BUILD from $VERSION."

# ---- 4. The disk image.
say "The disk image"
key=$(printf '%s' "$DMG_TOOLS" | shasum -a 256 | cut -c1-10)
TOOLS=$MAC/.cache/dmg-tools-$key
if [ ! -x "$TOOLS/bin/dmgbuild" ]; then
  # The Python mac/build.sh fetched for building (dmgbuild needs 3.11 or later; the Command Line Tools' is 3.9).
  builder=$(ls -td "$MAC"/.cache/python-*/python/bin/python3 | head -1)
  rm -rf "$TOOLS"
  "$builder" -m venv "$TOOLS"
  printf '%s\n' "$DMG_TOOLS" > "$T/dmg-tools.txt"
  PIP_DISABLE_PIP_VERSION_CHECK=1 "$TOOLS/bin/pip" install -q --only-binary=:all: --require-hashes -r "$T/dmg-tools.txt"
fi
mkdir -p "$OUT"
# The window it opens with, in points, from the top left of the window's inside: Leadertape on the left, Applications
# on the right, so the drag is left to right, with nothing else to look at. No background picture: it's the Finder's
# own, light or dark. No toolbar, sidebar, path bar or status bar, as the image asks; but a Finder set to show the path
# bar and the status bar (View › Show Path Bar, Show Status Bar) shows them anyway, over the window's bottom 56 points,
# so it's tall enough for the icons and their names to clear them. The Finder shows "Leadertape" without ".app", unless
# it's set to show every file's extension; hiding it on the image would mark the app with Finder information, which a
# strict check of its signature refuses. Compressed with LZMA (ULMO, macOS 10.15
# or later): 54 MB where the usual LZFSE (ULFO) is 71, for 3 s more checking it when it's opened.
cat > "$T/dmg-settings.py" <<EOF
files = ["$APP"]
symlinks = {"Applications": "/Applications"}
format = "ULMO"
filesystem = "HFS+"
default_view = "icon-view"
window_rect = ((200, 200), (560, 360))
icon_size = 128
text_size = 13
icon_locations = {"Leadertape.app": (150, 160), "Applications": (410, 160)}
show_status_bar = False
show_pathbar = False
show_toolbar = False
show_sidebar = False
EOF
rm -f "$DMG"
"$TOOLS/bin/dmgbuild" -s "$T/dmg-settings.py" Leadertape "$DMG" >/dev/null
if [ -n "$IDENTITY" ]; then
  codesign --sign "$IDENTITY" --timestamp "$DMG"
else
  codesign --sign - "$DMG"
fi
codesign --verify --strict "$DMG"
echo "$(basename "$DMG"): $(du -h "$DMG" | cut -f1 | tr -d " "), signed ${authority:+as }${authority:-ad hoc}"

# ---- 5. Notarised, and the answer stapled on.
if [ $KIND = release ]; then
  say "Notarising (Apple takes a few minutes)"
  if ! xcrun notarytool submit "$DMG" --keychain-profile "$PROFILE" --wait --output-format json > "$T/notary.json"; then
    cat "$T/notary.json" >&2
    refuse "notarytool couldn't send it."
  fi
  answer() { /usr/bin/plutil -extract "$1" raw -o - "$T/notary.json"; }
  if [ "$(answer status)" != Accepted ]; then
    xcrun notarytool log "$(answer id)" --keychain-profile "$PROFILE" >&2 || true
    refuse "Apple's answer was “$(answer status)”: its log is above."
  fi
  echo "Accepted (submission $(answer id))"
  xcrun stapler staple -q "$DMG"
  xcrun stapler validate -q "$DMG"
  echo "stapled"
else
  say "Not notarised: no LEADERTAPE_NOTARY_PROFILE"
fi

# ---- 6. Checked as a downloaded copy is.
say "As a downloaded copy"
copy=$T/download/$(basename "$DMG")
mkdir -p "$T/download"
cp "$DMG" "$copy"
# What a browser marks a download with, so Gatekeeper treats it as one.
xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;" "$copy"
problems=0
gatekeeper() {   # gatekeeper WHAT spctl-ARGS…: accepted for a release, and for the rest only said
  local verdict ok=0
  verdict=$(spctl "${@:2}" 2>&1) || ok=$?
  verdict=$(sed -E 's#^/.*: (accepted|rejected)#\1#' <<<"$verdict" | tr '\n' ' ')    # without the path
  if [ $ok = 0 ]; then
    echo "Gatekeeper accepts $1: $verdict"
  elif [ $KIND = release ]; then
    echo "Gatekeeper refuses $1: $verdict" >&2
    problems=$((problems + 1))
  else
    echo "Gatekeeper refuses $1, as it does anything not notarised: $verdict"
  fi
}
gatekeeper "the disk image" -a -t open --context context:primary-signature -v "$copy"
hdiutil verify -quiet "$copy"
mkdir -p "$T/volume"
hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "$T/volume" "$copy"
VOLUME=$T/volume
/sbin/mount | grep -F " on $VOLUME (" | grep -q read-only || refuse "the disk image mounts writable."
shown=$(cd "$VOLUME" && ls | tr '\n' ' ')
[ "$shown" = "Applications Leadertape.app " ] || refuse "the disk image shows “${shown}”, not Leadertape and Applications."
[ "$(readlink "$VOLUME/Applications")" = /Applications ] || refuse "its Applications isn't a shortcut to /Applications."
[ -f "$VOLUME/.DS_Store" ] || refuse "the disk image has no window layout (.DS_Store)."
codesign --verify --deep --strict "$VOLUME/Leadertape.app" || refuse "the app on the disk image doesn't verify."
echo "mounts read-only, with Leadertape and a shortcut to Applications; the app verifies"
gatekeeper "the app on it" -a -vv "$VOLUME/Leadertape.app"
hdiutil detach -quiet "$VOLUME"
VOLUME=
[ $problems = 0 ] || refuse "Gatekeeper would refuse this download."

# ---- 7. The source archives, beside the disk image: checked again there, against what was checked before the build.
say "The source, beside it"
BESIDE=()
for f in "${SOURCES[@]}"; do
  copy=$OUT/$(basename "$f")
  want=$(shasum -a 256 "$f" | cut -d' ' -f1)
  rm -f "$copy"
  cp "$f" "$copy"
  [ "$(shasum -a 256 "$copy" | cut -d' ' -f1)" = "$want" ] || refuse "$copy isn't what was checked before the build."
  BESIDE+=("$copy")
  echo "$(basename "$copy"): $(du -h "$copy" | cut -f1 | tr -d " ")"
done

# ---- 8. The update feed.
DOWNLOAD=https://github.com/$REPO/releases/download/$TAG/$(basename "$DMG")
if [ $KIND = release ]; then
  say "The update feed"
  [ "$(plist SUPublicEDKey)" = "$SPARKLE_KEY" ] || refuse "the app was built with the key for updates $(plist SUPublicEDKey), not mac/sparkle-public-key.txt's."
  /usr/bin/python3 -I "$MAC/appcast.py" --dmg "$DMG" --version "$VERSION" --build "$BUILD" --url "$DOWNLOAD" \
    --public-key "$SPARKLE_KEY" --out "$OUT/appcast.xml" ${LEADERTAPE_APPCAST:+--feed "$LEADERTAPE_APPCAST"} \
    ${LEADERTAPE_SPARKLE_KEY_FILE:+--key-file "$LEADERTAPE_SPARKLE_KEY_FILE"} ||
    refuse "the update feed couldn't be made (above)."
else
  say "No entry in the update feed: this disk image isn't for handing out"
fi

# ---- 9. Tagged.
say "Made in $(( $(date +%s) - started )) s"
if [ $KIND = release ]; then
  git -C "$ROOT" tag -a "$TAG" -m "Leadertape $VERSION"
  echo "$DMG"
  echo "sha256 $(shasum -a 256 "$DMG" | cut -d' ' -f1)"
  printf '%s\n' "${BESIDE[@]}"
  echo "$OUT/appcast.xml"
  echo
  echo "Tagged $TAG: push it with \`git push origin $TAG\`. (Made by mistake? \`git tag -d $TAG\` undoes it, before it's pushed.)"
  echo
  echo "Nothing is published yet. In this order, once the tag is pushed:"
  echo "1. The disk image, as the GitHub release $TAG of $REPO, named as it is, so it's at"
  echo "   $DOWNLOAD"
  echo "   and beside it the source archives, which the licences' README.txt in the app says are there:"
  echo "   (gh release create $TAG$(printf ' "%s"' "$DMG" "${BESIDE[@]}") --repo $REPO --title \"Leadertape $VERSION\" --notes-file <what's new>)"
  echo "2. Then the feed: site/publish-feed.sh \"$OUT/appcast.xml\". Every copy that checks finds $VERSION from then on."
else
  echo "$DMG"
  printf '%s\n' "${BESIDE[@]}"
  echo
  echo "NOT FOR HANDING OUT. This disk image is $([ $KIND = ad-hoc ] && echo "signed ad hoc and ")not notarised, so macOS on"
  echo "any other Mac refuses to open what's in it. It's for trying the disk image on this Mac. A release needs"
  echo "LEADERTAPE_SIGN_IDENTITY and LEADERTAPE_NOTARY_PROFILE (docs/releasing.md, “What the Mac needs, once”)."
fi
