# leadertape.app

The website and the update feed, on Cloudflare: one Worker on the `leadertape.app` domain.

- `public/`: the home page, served as it is.
- `src/index.js`: `/appcast.xml`, the update feed every copy of Leadertape checks once a day. It's served byte for
  byte from the `FEED` store (it's signed: an edit breaks it), and each check from Leadertape is counted by app
  version and day (UTC) in the `COUNTS` database (`schema.sql`). Only the version and the day are kept, read from
  Sparkle's User-Agent ("Leadertape/0.1.0 Sparkle/2.11.0"): no address, no ID, nothing else. Other requests (a
  browser, a made-up version) get the feed but aren't counted.
- `wrangler.jsonc`: the Worker, its domain, and the IDs of its store and database.

Cloudflare's free plan covers it: 100,000 requests, 100,000 database writes and 100,000 store reads a day, so about
100,000 copies checking daily. Past a limit, requests fail until midnight UTC; nothing is billed.

```
site/check.sh                                # the Worker on this Mac, with stores of its own: nothing online
site/publish-feed.sh dist/release/appcast.xml  # a release's feed, after mac/release.sh: checks its signature,
                                             # publishes it, and waits until leadertape.app serves it
site/users.sh [DAYS]                         # the checks counted each day, by version: about how many copies are in use
npx wrangler deploy                          # (in site/) the Worker and the home page, after a change to either
```

They use `wrangler`, pinned in `package.json` (`npm ci` once, or the scripts do it), logged in once with
`npx wrangler login`.

## Made once (done 15 December 2026)

leadertape.app went live then, with these:

```
npx wrangler kv namespace create leadertape-feed          # its id → wrangler.jsonc, FEED
npx wrangler d1 create leadertape-counts                  # its id → wrangler.jsonc, COUNTS
npx wrangler d1 execute COUNTS --remote --file schema.sql
npx wrangler deploy                                       # also attaches leadertape.app, which must have no DNS records
```
