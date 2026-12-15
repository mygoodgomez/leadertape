#!/bin/bash
# Builds Leadertape from this checkout, signed with your own certificate, and puts it in Applications: the copy to
# use day to day while Leadertape is being worked on (docs/releasing.md, “While developing”).
#
#   mac/install.sh             # then: open /Applications/Leadertape.app
#   mac/install.sh --ad-hoc    # signed ad hoc all the same (see below)
#
# Named in the environment, never written in the repo:
#
#   LEADERTAPE_SIGN_IDENTITY   the certificate to sign with, as `security find-identity -v -p codesigning` names it:
#                              the Developer ID Application one, as mac/release.sh uses
#   LEADERTAPE_INSTALL_DIR     where it goes: /Applications by itself (the tests give it a temporary folder)
#
# Not ad hoc: an ad-hoc signature is new with every build, so macOS takes each build for a new app, and asks for the
# microphone again. Signed with the same certificate each time, it's the same app to macOS, which keeps what it was
# allowed. So without an identity this refuses, unless told `--ad-hoc`.
#
# The Leadertape already there is replaced, unless it's running: quit it first. The build is mac/build.sh's, in
# dist/Leadertape.app, which stays there too: without mac/check.sh's hooks, and refused if it has them
# (mac/check-hooks.sh, issue vinylrip#181).

set -euo pipefail
cd "$(dirname "$0")"
MAC=$PWD
ROOT=$(cd .. && pwd)
APP=$ROOT/dist/Leadertape.app

refuse() { printf '\nRefused: %s\n' "$*" >&2; exit 1; }

ad_hoc=
case ${1:-} in
  "") ;;
  --ad-hoc) ad_hoc=1 ;;
  *) refuse "mac/install.sh takes nothing but --ad-hoc." ;;
esac

IDENTITY=${LEADERTAPE_SIGN_IDENTITY:-}
DEST=${LEADERTAPE_INSTALL_DIR:-/Applications}
DEST=${DEST%/}
TARGET=$DEST/Leadertape.app

if [ -n "$IDENTITY" ]; then
  [ -z "$ad_hoc" ] || refuse "--ad-hoc, and LEADERTAPE_SIGN_IDENTITY is set: which is it?"
  security find-identity -v -p codesigning | grep -qF "$IDENTITY" ||
    refuse "no signing identity “${IDENTITY}” in the keychain. \`security find-identity -v -p codesigning\` lists them."
elif [ -z "$ad_hoc" ]; then
  refuse "LEADERTAPE_SIGN_IDENTITY is unset. Signed ad hoc, each build is a new app to macOS, which then asks for the
microphone again. Set it to your certificate (docs/releasing.md, “What the Mac needs, once”), or say
\`mac/install.sh --ad-hoc\` to install one signed ad hoc all the same."
fi
[ -d "$DEST" ] || refuse "there's no folder $DEST to install into."
# The Leadertape being replaced mustn't be running (another one, from elsewhere, may be).
for pid in $(pgrep -x Leadertape || true); do
  case $(ps -o comm= -p "$pid" 2>/dev/null) in
    "$TARGET"/*) refuse "Leadertape is running from $TARGET: quit it first." ;;
  esac
done

LEADERTAPE_SIGN_IDENTITY=$IDENTITY "$MAC/build.sh"
if hooks=$("$MAC/check-hooks.sh" "$APP"); then
  refuse "$hooks: a build for mac/check.sh, which isn't to be installed."
fi

printf '\n== Into %s\n' "$DEST"
codesign --verify --deep --strict "$APP"
# Copied beside the old one first, then swapped in, so a copy cut short leaves the old one as it was.
new=$DEST/.Leadertape.app.installing
rm -rf "$new"
if ! ditto "$APP" "$new" || { [ -e "$TARGET" ] && ! rm -rf "$TARGET"; } || ! mv "$new" "$TARGET"; then
  rm -rf "$new" 2>/dev/null || true
  refuse "it couldn't be put in $DEST. If macOS said the Terminal was prevented from modifying apps, allow it in
System Settings › Privacy & Security › App Management, and run this again."
fi
codesign --verify --deep --strict "$TARGET"
if [ -n "$IDENTITY" ]; then
  echo "Installed $TARGET, signed as $(codesign -d -vv "$TARGET" 2>&1 | sed -n 's/^Authority=//p' | head -1)"
else
  echo "Installed $TARGET, signed AD HOC: macOS will ask for the microphone again, as it will after each install."
fi
echo "open \"$TARGET\""
