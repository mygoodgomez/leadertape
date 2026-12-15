#!/bin/bash
# How many copies of Leadertape checked for updates, each day, by version: about how many are in use, since each
# copy checks once a day (copies with "Check for updates automatically" off aren't counted). Days are UTC.
#
#   site/users.sh            # the last 14 days
#   site/users.sh 60         # the last 60
set -euo pipefail
cd "$(dirname "$0")"
DAYS=${1:-14}
[[ $DAYS =~ ^[1-9][0-9]{0,3}$ ]] || { echo "usage: site/users.sh [DAYS]" >&2; exit 1; }
[ -d node_modules ] || npm ci --silent --no-fund --no-audit
T=$(mktemp -d "${TMPDIR:-/tmp}/leadertape-users.XXXXXX"); trap 'rm -rf "$T"' EXIT
npx wrangler d1 execute COUNTS --remote --json \
  --command "SELECT day, version, n FROM checks WHERE day >= date('now', '-$((DAYS - 1)) day') ORDER BY day, version" \
  >"$T/rows.json" 2>"$T/err" || { cat "$T/err" >&2; exit 1; }
/usr/bin/python3 -I -c '
import json, sys
rows = json.load(open(sys.argv[1]))[0]["results"]
if not rows:
    sys.exit("No checks counted in that time.")
key = lambda v: tuple(int(x) for x in v.split("."))
versions = sorted({r["version"] for r in rows}, key=key, reverse=True)
days = sorted({r["day"] for r in rows})
n = {(r["day"], r["version"]): r["n"] for r in rows}
print("day".ljust(12) + "".join(v.rjust(10) for v in versions) + "total".rjust(10))
for d in days:
    counts = [n.get((d, v), 0) for v in versions]
    print(d.ljust(12) + "".join(str(c).rjust(10) for c in counts) + str(sum(counts)).rjust(10))
' "$T/rows.json"
