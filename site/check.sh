#!/bin/bash
# The Worker on this Mac (wrangler dev, local: nothing online, its stores in a temporary folder): the home page, the
# feed served byte for byte, and only Sparkle's checks counted, by version.
#   site/check.sh
set -euo pipefail
cd "$(dirname "$0")"
[ -d node_modules ] || npm ci --silent --no-fund --no-audit
T=$(mktemp -d "${TMPDIR:-/tmp}/leadertape-site.XXXXXX")
PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
URL=http://127.0.0.1:$PORT
SERVER=
# The Worker stopped. If it had stopped by itself, that is said, with the end of its log, rather than ending the script.
stop() {
  [ -n "$SERVER" ] || return 0
  kill "$SERVER" 2>/dev/null || { echo "  (the Worker had stopped already; its log ends:)"; tail -5 "$T/dev.log"; }
  wait "$SERVER" 2>/dev/null || true
  SERVER=
}
trap 'echo "FAIL: site/check.sh stopped at line $LINENO" >&2' ERR
trap 'stop; rm -rf "$T"' EXIT
fail() { echo "FAIL: $*" >&2; echo "--- the Worker's log:" >&2; tail -20 "$T/dev.log" >&2; exit 1; }
ok() { echo "  ok  $*"; }
wr() { npx wrangler "$@" --local --persist-to "$T/state" >>"$T/wrangler.log" 2>&1 || { cat "$T/wrangler.log" >&2; exit 1; }; }
start() {
  npx wrangler dev --local --ip 127.0.0.1 --port "$PORT" --persist-to "$T/state" >"$T/dev.log" 2>&1 &
  SERVER=$!
  for _ in $(seq 60); do curl -s -o /dev/null "$URL/" && return; sleep 0.5; done
  fail "the Worker didn't start"
}
status() { curl -s -o "$T/body" -w '%{http_code}' "$@"; }
SPARKLE="Leadertape/0.1.0 Sparkle/2.11.0"

wr d1 execute COUNTS --file schema.sql
start
[ "$(status "$URL/")" = 200 ] && grep -q "<h1>Leadertape</h1>" "$T/body" || fail "the home page"
ok "the home page"
[ "$(status -A "$SPARKLE" "$URL/appcast.xml")" = 503 ] || fail "no feed yet should be 503, was $(cat "$T/body")"
ok "no feed yet: 503"
stop

# A feed with bytes outside ASCII, as a signed one may have: served exactly.
printf '<?xml version="1.0" encoding="utf-8"?>\n<rss><channel><title>Leadertape — é</title></channel></rss>\n<!-- sparkle-signatures: x -->\n' > "$T/appcast.xml"
wr kv key put appcast.xml --binding FEED --path "$T/appcast.xml"
start
for _ in 1 2 3; do [ "$(status -A "$SPARKLE" "$URL/appcast.xml")" = 200 ] || fail "the feed"; done
cmp -s "$T/body" "$T/appcast.xml" || fail "the feed served isn't the one put there"
curl -s -D "$T/headers" -o /dev/null -A "$SPARKLE" "$URL/appcast.xml"
grep -qi '^content-type: application/xml' "$T/headers" || fail "the feed's type: $(grep -i content-type "$T/headers")"
ok "the feed, byte for byte, as application/xml"
status -A "Leadertape/0.2.0 Sparkle/2.11.0" "$URL/appcast.xml" >/dev/null
status -A "Leadertape/0.2.0b1 Sparkle/2.11.0" "$URL/appcast.xml" >/dev/null
status -A "Mozilla/5.0 (Macintosh)" "$URL/appcast.xml" >/dev/null
status -A "Leadertape/'); DROP TABLE checks; -- Sparkle/2" "$URL/appcast.xml" >/dev/null
status "$URL/appcast.xml" >/dev/null
[ "$(curl -s -o "$T/body" -w '%{http_code}' -I -A "$SPARKLE" "$URL/appcast.xml")" = 200 ] || fail "HEAD"
[ "$(status -X POST "$URL/appcast.xml")" = 405 ] || fail "POST should be 405"
[ "$(status "$URL/anything")" = 404 ] || fail "elsewhere should be 404"
ok "HEAD 200, POST 405, elsewhere 404"
sleep 1; stop

npx wrangler d1 execute COUNTS --local --persist-to "$T/state" --json \
  --command "SELECT day, version, n FROM checks ORDER BY version" >"$T/counts.json" 2>>"$T/wrangler.log" ||
  { echo "FAIL: the counts couldn't be read:" >&2; cat "$T/wrangler.log" "$T/counts.json" >&2; exit 1; }
COUNTED=$(python3 -c 'import json, sys
rows = json.load(open(sys.argv[1]))[0]["results"]
print(" ".join("%s=%d" % (r["version"], r["n"]) for r in rows), " ".join(sorted({r["day"] for r in rows})))' "$T/counts.json")
TODAY=$(date -u +%Y-%m-%d)
[ "$COUNTED" = "0.1.0=4 0.2.0=1 $TODAY" ] || fail "counted: $COUNTED"
ok "counted today ($TODAY, UTC): 0.1.0 four times, 0.2.0 once; not browsers, HEAD, no User-Agent, a made-up one or 0.2.0b1"
echo "All good"
