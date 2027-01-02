# Working on Leadertape

For coding agents, and anyone else changing Leadertape. What Leadertape does is in the
[README](README.md), in detail in [docs/guide.md](docs/guide.md); running it from source is in
[docs/from-source.md](docs/from-source.md); how the Mac app is put together is in [docs/mac-app.md](docs/mac-app.md); releases and updates
are in [docs/releasing.md](docs/releasing.md); the website and update feed are in [site/README.md](site/README.md).
This file is the rest: setting up, checking a change, how work reaches `main`, and the rules the app keeps to.


## The parts

| Where | What |
|---|---|
| `src/leadertape/` | The engine, in Python: the command line (`cli.py`), and a package for each part of the rest. What they all share is beside them |
| `src/leadertape/rip/` | A rip, from its recording to its files: the plan, ID'ing tracks, making files, what's saved |
| `src/leadertape/sound/` | The sound itself: measuring it, finding tracks in it, correcting its speed, ffmpeg; and in `cleanup/`, the cleanup and the limiter. It imports nothing from the other packages (`tests/test_packages.py`) |
| `src/leadertape/catalogs/` | Finding what a record is: the catalogs, links, and the tracklist |
| `src/leadertape/capture/` | Recording from the audio interface |
| `src/leadertape/server/` | The server the page talks to |
| `web/` | The page: React, TypeScript, Vite, Tailwind. Built into `src/leadertape/server/static/` (git-ignored) |
| `mac/` | The Mac app: a Swift shell (`mac/Sources/Leadertape/`) around the engine and the page, and the scripts that build, check, install and release it |
| `site/` | leadertape.app: a Cloudflare Worker serving the home page and the update feed |
| `tests/` | The engine's tests, and the page's browser tests (Playwright), in pytest. The engine's tests of the audio itself are in `tests/sound/`. The page's own are beside its files, `web/src/*.test.ts` |
| `docs/` | How the Mac app and its releases are set up |


## Setting up

- **Checks on Linux or Mac.** `./checks.sh --setup` prepares this checkout. See [docs/checks.md](docs/checks.md)
  for Linux dependencies, including setup without administrator access, and for the hosted Mac workflow.
- **Python 3.13 by name.** `"$(brew --prefix)/bin/python3.13" -m venv .venv`, then `.venv/bin/pip install -e '.[dev]'`
  (installing builds the page too, with Node.js). Homebrew's plain `python3` may be newer than Leadertape is tested
  on.
- **The browser for the tests:** `.venv/bin/playwright install webkit` (Safari's engine), once, and again whenever
  Playwright is updated (every browser test then fails with "Executable doesn't exist").
- **`site/`'s tools** come from `npm ci` in `site/`; its scripts run it if needed.
- **The Mac app's build cache** is `mac/.cache` (Python, ffmpeg, Sparkle and the build tools, several hundred MB,
  git-ignored). In a new worktree, clone it from the main checkout first, so the first build doesn't start from
  nothing: `cp -cR <main checkout>/mac/.cache mac/.cache` (an APFS clone: instant, no extra space).
- **Discogs.** Run from source, Leadertape has no Discogs key, so Discogs links need a personal token (docs/from-source.md,
  "Discogs token"); nothing else does, and the tests never ask Discogs. The Mac app's key is
  `src/leadertape/discogs-app.json`, git-ignored and never committed; only a build that's handed out needs it.
- **Never use real Leadertape data for a check.** Anything a script or an agent starts gets `LEADERTAPE_HOME`,
  `LEADERTAPE_CACHE`, `LEADERTAPE_ENV` and its folders pointed at a temporary place. The tests and `mac/check.sh` do
  this themselves.


## Checking a change

Choose local tests by what could break. See [docs/checks.md](docs/checks.md#choosing-local-tests) for examples.

- **While working**, run focused regression tests. For a bug, reproduce it first where possible, then verify the fix.
  Use `LEADERTAPE_REQUIRE_E2E=1` for browser tests so WebKit can't be skipped. If a failure may predate the change,
  compare it on the unchanged base. Reserve a full baseline for cases where that comparison needs the whole suite.
- **Before opening a pull request**, run the relevant unit tests and type checks. Count tests already run on the
  finished change. For documentation alone, check the instructions, links and examples.
- **Run the affected tests three times** when changing concurrency, playback or the timing of recording, or when
  fixing a flaky test. A wait for a button or a page doesn't by itself call for repeats. Report all three results,
  including intermittent failures.
- **Before merging**, get a passing "Checks on a Mac" status on the current PR head. The script selects the checks
  for the changed files. There's no routine full local run before or after a change.
- **Before releasing**, run the whole suite on the release commit on `main`, including all visual, audio and
  release tests, and run the full GitHub checks. See [docs/releasing.md](docs/releasing.md#making-a-release).

| A change to | Local checks and preparation |
|---|---|
| the engine or its tests | Run the [nearest tests](docs/from-source.md#tests) with `.venv/bin/pytest` |
| the page (`web/`) | Run `npm run typecheck` and `npm test` in `web/`, plus the affected WebKit tests |
| `server/schemas.py` | Run `.venv/bin/python -m leadertape.server.openapi`, commit `web/src/api.gen.ts` and check the page's types |
| the Mac app (`mac/`), or what it shows of the engine | Run `swift test` in `mac/` (run `mac/sparkle.sh` once first). Use `mac/check.sh` on the pretend interface for app behaviour the PR check won't cover |
| `site/` | Run `site/check.sh` (the Worker on this Mac, nothing online) |

- **For a local run**, `./checks.sh --local origin/main` selects checks against the local copy of `origin/main`,
  including uncommitted changes. Omit the base to run everything locally. `./checks.sh --plan <number>`
  shows what the pull request needs here. On Linux, `./checks.sh <number>` posts the advisory "Checks on Linux"
  status. Include skipped native coverage and unresolved failures in the pull request.
- **For "Checks on a Mac"**, run `./checks.sh <number>` on a
  Mac, or manually run **Check a PR on a Mac** from `main` for an open branch here targeting `main`. The hosted run
  uses the script from `main` and links to the run log. The local PR command checks out that commit in a temporary
  worktree with its own venv, runs what the pull request's changes need, side by side, and puts the counts in the
  status, or first what failed, by name. Run it again after every push: a status belongs to one commit. Run again on
  the same commit, it repeats only what didn't pass (`--all`: everything).
- **What it leaves out, for a change that can't matter to it:** the release tests, unless something a release is made
  from changes; the page's own tests, unless `web/` does; the engine's tests of the audio (`tests/sound/`), when only
  the page does; the browser tests, when only `mac/`, the engine's tests or `src/leadertape/sound/cleanup/` do; and the
  browser tests marked `looks` (how something looks or moves, or that playback never stands still), unless one of the
  files they name does, or they do. `./checks.sh --what FILE...` says what a change to those files runs. A change to
  `.github/`, `checks.sh`, `scripts/checks/`, `pyproject.toml` or `tests/conftest.py` runs every applicable part.
  A new test of how something looks is marked with the files in `web/src` it's of. A new test file of the audio
  goes in `tests/sound/`, under a name no other test file has, and is listed nowhere (it has `tests/conftest.py`,
  and no other). What the page shows or says goes outside `sound/cleanup/`.
- **`mac/check.sh` needs the screen unlocked and no Leadertape open.** `checks.sh` asks first, and stops at once if not.
- **`checks.sh` signs the app it builds ad hoc,** even where `LEADERTAPE_SIGN_IDENTITY` is set. `mac/build.sh` and
  `mac/check.sh` run by hand use that identity if it's there: unset it first, unless you're the maintainer.
- **On GitHub, the checks run by hand only** (`.github/workflows/checks.yml`: Actions, Checks, Run workflow), on a clean
  machine with the ffmpeg the app ships, side by side on several runners: the engine with the page's types, its own
  tests and `swift test`, the browser tests, the release tests and `site/check.sh`. Run them on `main` before a release
  (docs/releasing.md), and on a pull request that isn't to be run on a Mac (one from a fork), its commits pushed to a
  branch here. Not on every push: a free repo's macOS runners are few, so runs failed with no test failing. One whose
  jobs were only cancelled, "not acquired by Runner", found no Mac free at GitHub: run those jobs again. On a runner two
  tests are skipped: writing AVIF (the app's ffmpeg has no AV1 encoder), and a made file playing on (the note above it
  says why).
- **A test of the page or its API goes in its screen's file,** `tests/test_e2e_<screen>.py` or
  `tests/test_server_<screen>.py`. A new file is found by its name, and needs listing nowhere. What two of them
  share, fixtures too, is in `tests/e2e.py` or `tests/api_client.py`.
- **Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass.** The browser tests find things
  by their words and roles, so a change of words may have to change some: only to follow the change asked for, and the
  pull request says which and why.
- **A new rule on the page is a function with a test beside it, where it can be:** what a value reads as, what may go
  where, what follows from an edit. A plain function in `web/src`, tested in the `.test.ts` file beside its own
  (`ticks.ts`, `ticks.test.ts`) in milliseconds, so the browser tests are for what needs a browser.
- **What no script sees** (the menu bar, the Dock, notifications, macOS's questions, light and dark): the pull request
  lists what was looked at by eye, and what wasn't. docs/mac-app.md, "Checking it", says what each check covers.
- `mac/build.sh` alone makes `dist/Leadertape.app` (about a minute from its cache; ffmpeg's first build adds one or two). `mac/install.sh` puts a signed build in
  Applications, and needs the maintainer's signing identity.


## Branches, commits and pull requests

- **A branch for each piece of work**, from `main`, named for what it's for, with a prefix for its kind: `feature/`,
  `bugfix/`, `docs/`, `tests/`, `chore/` (`docs/how-the-mac-app-is-set-up`, `bugfix/run-out-missed-on-quiet-music`).
  Never named after the tool or agent that made it.
- **Commit on the branch that's checked out**, and commit, push or open a pull request only when asked. Don't switch to
  `main` or make another branch unless asked.
- **Never merge a pull request, or take one out of draft.** The maintainer merges to `main`. Get the branch ready (the
  checks above, up to date with `main`), say what's done, and stop.
- **A pull request says** what changed and why, what was run (with the counts), what was looked at by eye, and what
  wasn't done. `Closes #N` for the issue it finishes.
- **Issues from before this repo** are in `mygoodgomez/vinylrip`, which this repo's history was made from: write them
  `vinylrip#N`, and this repo's `#N`.


## Writing

- **No people's names** in docs, comments, the changelog, commit messages or pull requests, and no "X decided": state
  the decision itself, "Decision: …". The copyright and licence lines name the copyright holder, as they must.
  Sponsors who asked to be are named in two places only: the README's Sponsors section, and a thank-you in a GitHub
  release's notes. Never in `CHANGELOG.md`, which the update window shows.
- **Don't name commercial audio-restoration or mastering products, or compare Leadertape with them,** anywhere in the
  repo, in commits or in pull requests. Describe Leadertape's own declick, decrackle, dehiss and limiter on their own
  terms. ffmpeg's filters can be named.
- **The words the page uses** (a *recording*, *release info*, *ID tracks*, a track's *start* and *end*, folders written
  "Music › Leadertape › …") are in docs/mac-app.md, "Rules for changing it".
- **How the page looks** is in [docs/design-system.md](docs/design-system.md): what each part is for, and every
  colour and size. Use the page's own parts (`web/src/ui.tsx`, and the files its first lines name) and those colours: no
  rounded corners, no new font. If a page needs something that isn't there, change the system first.
- **`CHANGELOG.md`** is what the update window shows as what's new: its header says how an entry is written. Each
  release's entry is drafted from the pull requests merged since the last, and edited by the maintainer before release.


## How Leadertape behaves

Rules a change keeps to, beyond what the docs say about the Mac app:

- **No confirmation dialogs.** Make a destructive action recoverable instead: a rip goes to the Trash, where the
  Finder's Put Back restores it. The one exception is deleting a rip, which asks first in its "Delete rip" modal: keep
  it, and don't add others. If something can't be made recoverable, say so and ask.
- **A track is its start and end, and Split and Join are things done to a track.** On Review the person sets each
  track's in and out points, splits a track in two, and joins it with the next (**Separate** undoes it). Where one
  track changes to the next is the engine's own business: the page never talks of adding, removing or moving "a split"
  or "a track change". A check is worded in terms of a track's start or end, and setting one deals with it.
- **Splitting or joining one track changes no other.** No other's number, title or file name: a track the release
  doesn't have goes by its place on the record (B3), with no track number.
- **Leadertape never sets the interface's sample rate.** It records at the rate the interface is set to, shows it, and
  says to change it in Audio MIDI Setup or the interface's own app: the rate is shared with every other app using the
  device. No rate setting; a feature that needs another rate converts the file afterwards.
- **Checks never switch a real interface's sample rate** (some click their relays on every change): use the pretend
  interface (`--fake-input`). If a real one is needed, ask first.
- **A Mac app, used on the Mac it runs on.** Nobody uses it from a phone or another computer: the server listens on
  127.0.0.1 only, and nothing is traded away for those cases.
- **Discogs works without asking.** The app carries Leadertape's own key; a personal token is asked for only when that
  key can't be used, and Settings has no Discogs pane otherwise.
- **The Mac shell knows nothing about rips**, and `leadertape serve` in a browser keeps working as it does:
  docs/mac-app.md, "Rules for changing it".


## Ask first

- **What only the maintainer does:** signing and notarising, the update signing key, releasing (`mac/release.sh`, the
  GitHub release, `site/publish-feed.sh`), and deploying `site/` (`npx wrangler deploy` changes leadertape.app for
  everyone). Never read, export or change anything in the keychain.
- **An outside service**, or a new way of counting or sending anything: Leadertape sends nothing about its users but
  the update check (docs/guide.md, "Updates").
