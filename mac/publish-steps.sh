#!/bin/bash
# What mac/release.sh says to do once a release is made: the three commands that publish it, in order, each a line
# that can be pasted into a shell as it is, from any folder (docs/releasing.md, “Making a release”). Nothing is run.
#
#   mac/publish-steps.sh VERSION REPO DMG NOTES FEED [ARCHIVE…]
#
# VERSION is the release's (its tag is v<VERSION>), REPO the GitHub repo its release goes to, DMG the disk image,
# NOTES what's new (mac/appcast.py --notes), FEED the update feed, and each ARCHIVE a source archive that goes beside
# the disk image. Every path is quoted for the shell as it needs (printf %q), whatever it has in it.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 5 ] || { echo "usage: mac/publish-steps.sh VERSION REPO DMG NOTES FEED [ARCHIVE…]" >&2; exit 1; }
VERSION=$1 REPO=$2 DMG=$3 NOTES=$4 FEED=$5
shift 5
TAG=v$VERSION
q() { printf ' %q' "$@"; }

echo "Nothing is published yet. Each of these lines can be pasted as it is, in this order:"
echo
echo "git$(q -C "$ROOT" push origin "$TAG")"
echo "gh$(q release create "$TAG" "$DMG" "$@" --repo "$REPO" --title "Leadertape $VERSION" --notes-file "$NOTES")"
echo "$(printf '%q' "$ROOT/site/publish-feed.sh")$(q "$FEED")"
echo
echo "1. The tag $TAG, pushed. (Made by mistake? \`git -C $(printf '%q' "$ROOT") tag -d $TAG\` undoes it, before it's pushed.)"
echo "2. The GitHub release $TAG of $REPO: the disk image, named as it is, so it's at"
echo "   https://github.com/$REPO/releases/download/$TAG/$(basename "$DMG"),"
echo "   beside it the source archives, which the licences' README.txt in the app says are there, and what's new from"
echo "   CHANGELOG.md as its notes. Not as a pre-release: the README's download link is the latest release."
echo "3. Then, once the release is there, the feed. Every copy that checks finds $VERSION from then on."
