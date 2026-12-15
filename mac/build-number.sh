#!/bin/bash
# The app's build number (CFBundleVersion), which Sparkle compares to decide whether an update is newer
# (docs/releasing.md, “The version and the build number”). It comes from the version in pyproject.toml,
# MAJOR.MINOR.PATCH, and nothing else:
#
#   0.1.0 → 100      0.1.1 → 101      0.2.0 → 200      1.0.0 → 10000      (MAJOR × 10000 + MINOR × 100 + PATCH)
#
# So it rises with every release, as the version does, and is the same in any copy of the source: a shallow clone, a
# branch, history rewritten or started afresh. A build between releases has the last release's number (the version
# is raised in the release's own commit), so it never looks newer than the next release. MINOR and PATCH stay under
# 100, or the numbers would no longer rise in the versions' order: a version that isn't three such numbers is refused.
#
#   mac/build-number.sh                  # this checkout's build number: what mac/build.sh writes into Info.plist
#   mac/build-number.sh check FEED       # for mac/release.sh: refuses (exit 1, saying why) unless that number is
#                                        # higher than every build in FEED, the appcast as published
#   mac/build-number.sh check NUMBER     # the same, against NUMBER, the newest build released (0 before the first)
#
# The feed's builds are its entries' sparkle:version, as an element of the entry or an attribute of its enclosure.
# A feed that can't be read, or an entry without a whole number there, is refused too: nothing is guessed.

set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SPARKLE=http://www.andymatuschak.org/xml-namespaces/sparkle

refuse() { echo "mac/build-number.sh: $*" >&2; exit 1; }

VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")
[[ $VERSION =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)$ ]] ||
  refuse "the version in pyproject.toml is \"$VERSION\": a build number is made only from MAJOR.MINOR.PATCH, MINOR and PATCH under 100"
BUILD=$(( BASH_REMATCH[1] * 10000 + BASH_REMATCH[2] * 100 + BASH_REMATCH[3] ))

case "${1:-}" in
  "")
    [ $# -eq 0 ] || refuse "usage: mac/build-number.sh [check FEED|NUMBER]"
    echo "$BUILD"
    exit
    ;;
  check)
    [ $# -eq 2 ] || refuse "usage: mac/build-number.sh check FEED|NUMBER"
    ;;
  *)
    refuse "usage: mac/build-number.sh [check FEED|NUMBER]"
    ;;
esac

if [[ $2 =~ ^[0-9]+$ ]]; then
  newest=$(( 10#$2 )) from="the newest released"
else
  FEED=$2
  [ -f "$FEED" ] || refuse "there's no feed at $FEED (before the first release, give 0 instead)"
  is_version="namespace-uri()='$SPARKLE' and local-name()='version'"
  items=$(xmllint --nonet --xpath 'count(//channel/item)' "$FEED" 2>/dev/null) || refuse "$FEED can't be read as a feed"
  newest=0 from="the newest in $FEED"
  for (( i = 1; i <= items; i++ )); do
    item="(//channel/item)[$i]"
    got=$(xmllint --nonet --xpath "normalize-space(($item/*[$is_version] | $item/enclosure/@*[$is_version])[1])" "$FEED")
    title=$(xmllint --nonet --xpath "normalize-space($item/title)" "$FEED")
    if [ -z "$got" ]; then
      refuse "$FEED: its entry $i (${title:-untitled}) has no build number (sparkle:version)"
    elif ! [[ $got =~ ^[0-9]+$ ]]; then
      refuse "$FEED: its entry $i (${title:-untitled}) has the build \"$got\", not a whole number"
    fi
    if (( 10#$got > newest )); then newest=$(( 10#$got )); fi
  done
  (( items > 0 )) || from="as $FEED has no entries yet"
fi

if (( BUILD <= newest )); then
  refuse "build $BUILD ($VERSION) isn't higher than $newest, $from: raise the version in pyproject.toml"
fi
echo "Build $BUILD ($VERSION) is higher than $newest, $from."
