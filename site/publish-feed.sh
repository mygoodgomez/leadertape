#!/bin/bash
# Publish an update feed: release.sh's appcast.xml, as it is, to the FEED store that https://leadertape.app/appcast.xml
# is served from. From then on, every copy that checks finds the release in it. Its signature is checked first (with
# the key updates are signed with, as appcast.py checks the published feed), and the address is read back until it
# serves exactly these bytes.
#
#   site/publish-feed.sh dist/release/appcast.xml
#
# LEADERTAPE_SPARKLE_KEY_FILE, if set, is the key's file (as for release.sh); otherwise it's the login keychain's.
set -euo pipefail
SITE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$SITE")
refuse() { echo "site/publish-feed.sh: $*" >&2; exit 1; }
[ $# = 1 ] && [ -f "$1" ] || refuse "usage: site/publish-feed.sh APPCAST.xml"
FEED=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
SPARKLE=$ROOT/mac/.cache/sparkle
[ -x "$SPARKLE/bin/sign_update" ] || refuse "no Sparkle tools in mac/.cache/sparkle: mac/build.sh fetches them."
/usr/bin/python3 -I -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import appcast
try:
    appcast.signed_feed(Path(sys.argv[2]), sys.argv[3] or None, Path(sys.argv[4]))
except appcast.Refused as e:
    sys.exit(f"site/publish-feed.sh: {e}")
' "$ROOT/mac" "$SPARKLE" "${LEADERTAPE_SPARKLE_KEY_FILE:-}" "$FEED"
echo "Signed with the key updates are signed with: publishing it."
cd "$SITE"
[ -d node_modules ] || npm ci --silent --no-fund --no-audit
npx wrangler kv key put appcast.xml --binding FEED --remote --path "$FEED"
# The store takes up to a minute to reach everywhere, and the Worker keeps what it read for a minute.
T=$(mktemp -d "${TMPDIR:-/tmp}/leadertape-feed.XXXXXX"); trap 'rm -rf "$T"' EXIT
for _ in $(seq 36); do
  if curl -fsS -A "leadertape publish-feed.sh" -o "$T/served" https://leadertape.app/appcast.xml && cmp -s "$T/served" "$FEED"; then
    echo "Published: https://leadertape.app/appcast.xml serves it."
    exit 0
  fi
  sleep 5
done
refuse "put in the store, but https://leadertape.app/appcast.xml still doesn't serve it after 3 minutes."
