# leadertape.app

The website and the update feed, on Cloudflare: one Worker on the `leadertape.app` domain.

- `public/`: the home page, served as it is. Its logo (`logo.svg`, also the favicon) and `icon.png` (the Apple
  touch icon and the link preview's picture) are made from the app's icon by `site/icons.py`: run
  `python3 site/icons.py` after changing `mac/icon/Leadertape.icon`, and `site/check.sh` says if `logo.svg` is out of
  date.
- The home page's background is the app's moving dotted paper: `web/src/moving-paper.js` and `moving-paper.css`,
  the same files the app's page uses, copied into `public/` as they are (and git-ignored there) by the build in
  `wrangler.jsonc`, which `wrangler dev` and `wrangler deploy` run first. So a change to the app's moving dots reaches
  the site at its next deploy. Light and dark follow the system; under Reduce motion the dots stay still.
- The same build copies in the app's font (JetBrains Mono, `jetbrains-mono-latin-wght-normal.woff2` from `web/`'s
  packages, which it installs if they aren't) and `docs/readme-window.png`, so the home page and the README show the
  same picture. Both are git-ignored in `public/` too. The page sets the app's colours itself, and `check.sh` holds
  every one it uses to `web/src/index.css`.
- `src/index.js`: `/appcast.xml`, the update feed every copy of Leadertape checks once a day. It's served byte for
  byte from the `FEED` store (it's signed: an edit breaks it), and each check from Leadertape is counted by app
  version and day (UTC) in the `COUNTS` database (`schema.sql`). Only the version and the day are kept, read from
  Sparkle's User-Agent ("Leadertape/0.1.0 Sparkle/2.11.0"): no address, no ID, nothing else. Other requests (a
  browser, a made-up version) get the feed but aren't counted.
- `src/index.js` also answers `/download`, the home page's Download: a redirect to the newest release's disk image,
  whose address `publish-feed.sh` keeps in the `FEED` store as `download` (read from the feed it publishes, and
  refused unless it's that version's `Leadertape-<version>.dmg` on `mac/github-repo`'s releases). Before there's one,
  it goes to the latest release's page. Not counted.
- `wrangler.jsonc`: the Worker, its domain, and the IDs of its store and database.

Cloudflare's free plan covers it: 100,000 requests, 100,000 database writes and 100,000 store reads a day, so about
100,000 copies checking daily. Past a limit, requests fail until midnight UTC; nothing is billed.

```
site/check.sh                                # the Worker on this Mac, with stores of its own: nothing online
site/publish-feed.sh dist/appcast.xml        # a release's feed, after mac/release.sh: checks its signature,
                                             # publishes it and points /download at its disk image, and waits
                                             # until leadertape.app serves both
site/users.sh [DAYS]                         # the checks counted each day, by version: about how many copies are in use
npx wrangler deploy                          # (in site/) the Worker and the home page, after a change to either
                                             # or to what the build copies in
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
