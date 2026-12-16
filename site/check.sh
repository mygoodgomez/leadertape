#!/bin/bash
# The Worker on this Mac (wrangler dev, local: nothing online, its stores in a temporary folder): the home page with
# its logo and links and the app's moving dots, the feed served byte for byte, only Sparkle's checks counted, by
# version, and /download.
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
fail() { echo "FAIL: $*" >&2; [ -f "$T/dev.log" ] && { echo "--- the Worker's log:" >&2; tail -20 "$T/dev.log" >&2; }; exit 1; }
ok() { echo "  ok  $*"; }
wr() { npx wrangler "$@" --local --persist-to "$T/state" >>"$T/wrangler.log" 2>&1 || { cat "$T/wrangler.log" >&2; exit 1; }; }
start() {
  npx wrangler dev --local --ip 127.0.0.1 --port "$PORT" --persist-to "$T/state" >"$T/dev.log" 2>&1 &
  SERVER=$!
  for _ in $(seq 60); do curl -s -o /dev/null "$URL/" && return; sleep 0.5; done
  fail "the Worker didn't start"
}
status() { curl -s -o "$T/body" -w '%{http_code}' "$@"; }
redirect() { curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "$@"; }
SPARKLE="Leadertape/0.1.0 Sparkle/2.11.0"
REPO=$(cat ../mac/github-repo)
LATEST=https://github.com/$REPO/releases/latest
DMG=https://github.com/$REPO/releases/download/v0.5.0/Leadertape-0.5.0.dmg

python3 icons.py --check || fail "the logo"
ok "public/logo.svg is the icon as it is (site/icons.py)"
grep -q "^const REPO = \"$REPO\";" src/index.js || fail "src/index.js's REPO isn't mac/github-repo's ($REPO)"
# The paper's colours, light and dark, the app's (web/src/index.css): the moving dots are drawn from them.
python3 - ../web/src/index.css public/index.html <<'PY' || fail "the paper's colours aren't the app's"
import re, sys
app, site = (open(f).read() for f in sys.argv[1:])
def block(text, *starts):                       # the rule after each of these in turn, to its first }
    at = 0
    for start in starts: at = text.index(start, at)
    return text[at:text.index("}", at)]
def colours(rule):
    return {k: " ".join(v.split()) for k, v in re.findall(r"(--paper|--dot|--dot-loud):([^;]+);", rule)}
bad = False
for scheme, a, s in [("light", block(app, ":root {"), block(site, ":root {")),
                     ("dark", block(app, ':root[data-theme="dark"] {'), block(site, "(prefers-color-scheme: dark)", ":root {"))]:
    a, s = colours(a), colours(s)
    if a != s or len(a) != 3:
        print(f"  {scheme}: the app's {a}, the site's {s}", file=sys.stderr)
        bad = True
sys.exit(bad)
PY
ok "the paper's colours, light and dark, are the app's (web/src/index.css)"

wr d1 execute COUNTS --file schema.sql
start
[ "$(status "$URL/")" = 200 ] && grep -q "<h1>Leadertape</h1>" "$T/body" || fail "the home page"
for want in '<img src="/logo.svg"' '<link rel="icon" href="/logo.svg"' '<link rel="apple-touch-icon" href="/icon.png">' \
    '<meta property="og:image" content="https://leadertape.app/icon.png">' '<a class="download" href="/download">' \
    "<a href=\"https://github.com/$REPO\">GitHub</a>" '<a href="https://github.com/sponsors/mygoodgomez">Donate</a>'; do
  grep -qF "$want" "$T/body" || fail "the home page has no $want"
done
ok "the home page: the logo, the touch icon, the link preview's picture, Download, GitHub and Donate"
for f in moving-paper.js moving-paper.css; do
  curl -s -o "$T/$f" "$URL/$f"
  cmp -s "$T/$f" "../web/src/$f" || fail "/$f isn't web/src/$f as it is"
done
for want in '<link rel="stylesheet" href="/moving-paper.css">' 'import { movingPaper } from "/moving-paper.js";' \
    '<canvas class="paper" aria-hidden="true"></canvas>' '<div class="paper-static" aria-hidden="true"></div>'; do
  grep -qF "$want" "$T/body" || fail "the home page has no $want"
done
ok "the app's moving dots: /moving-paper.js and .css are web/src's as they are, and the page uses them"
curl -s -D "$T/headers" -o "$T/logo.svg" "$URL/logo.svg"
grep -qi '^content-type: image/svg+xml' "$T/headers" && cmp -s "$T/logo.svg" public/logo.svg || fail "/logo.svg"
[ "$(status "$URL/icon.png")" = 200 ] || fail "/icon.png"
SIZE=$(python3 -c 'import struct, sys
d = open(sys.argv[1], "rb").read(24)
print("%dx%d" % struct.unpack(">II", d[16:24]) if d[:8] == b"\x89PNG\r\n\x1a\n" else "not a PNG")' "$T/body")
[ "$SIZE" = 512x512 ] || fail "/icon.png is $SIZE, not 512x512"
ok "/logo.svg, and /icon.png (512x512)"
[ "$(redirect "$URL/download")" = "302 $LATEST" ] || fail "/download with none yet should go to $LATEST"
ok "/download with none yet: the latest release's page"
[ "$(status -A "$SPARKLE" "$URL/appcast.xml")" = 503 ] || fail "no feed yet should be 503, was $(cat "$T/body")"
ok "no feed yet: 503"
stop

# A feed with bytes outside ASCII, as a signed one may have: served exactly.
printf '<?xml version="1.0" encoding="utf-8"?>\n<rss><channel><title>Leadertape — é</title></channel></rss>\n<!-- sparkle-signatures: x -->\n' > "$T/appcast.xml"
wr kv key put appcast.xml --binding FEED --path "$T/appcast.xml"
wr kv key put download "https://github.com/someone/else/releases/download/v0.5.0/Leadertape-0.5.0.dmg" --binding FEED
start
[ "$(redirect "$URL/download")" = "302 $LATEST" ] || fail "/download to a disk image elsewhere should go to $LATEST"
ok "/download to a disk image that isn't this repo's: the latest release's page"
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

# The download, as publish-feed.sh puts it.
wr kv key put download "$DMG" --binding FEED
start
for _ in 1 2; do [ "$(redirect -A "$SPARKLE" "$URL/download")" = "302 $DMG" ] || fail "/download should go to $DMG"; done
[ "$(redirect -I "$URL/download")" = "302 $DMG" ] || fail "HEAD /download"
curl -s -D "$T/headers" -o /dev/null "$URL/download"
grep -qi '^cache-control: no-store' "$T/headers" || fail "/download is cached: $(grep -i cache-control "$T/headers")"
[ "$(status -X POST "$URL/download")" = 405 ] || fail "POST /download should be 405"
ok "/download: the disk image, not cached (GET and HEAD); POST 405"
sleep 1; stop
npx wrangler d1 execute COUNTS --local --persist-to "$T/state" --json \
  --command "SELECT day, version, n FROM checks ORDER BY version" >"$T/counts.json" 2>>"$T/wrangler.log"
[ "$(python3 -c 'import json, sys; print(sum(r["n"] for r in json.load(open(sys.argv[1]))[0]["results"]))' "$T/counts.json")" = 5 ] \
  || fail "/download was counted: $(cat "$T/counts.json")"
ok "/download isn't counted, even from Leadertape's User-Agent"
echo "All good"
