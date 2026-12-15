# The Mac app: implementation plan

Written 11 December 2026, last checked against the code on 12 December, at the merge of vinylrip#102. None of it is built yet. The
layout it builds on is finished: that plan and its mock screens are in the git history
(`docs/mac-layout-plan.md` and `docs/mac-layout/`, up to the commit "Docs: remove the finished plans, and bring the rest up to date").

Leadertape becomes an app you double-click: its own window, its own Dock icon, a menu bar item while a record
plays, notifications under its own name, and nothing to install first. Inside, it is what it is today: the same
page, served by the same Python engine. The app is a thin native shell around the two.

Three things shape the plan:

- **As much as possible is still tried in a browser first.** Everything the engine and the page need for the
  app (stage A) is built and tested with `leadertape serve`, in a browser, before any native code depends on it.
- **It's built on the developer Mac**, one branch at a time (section 3). Stages B and C couldn't be done anywhere else.
- **The risky questions are asked first, cheaply.** A short spike (B0) puts a signed app with the bundled
  Python in front of a real turntable before the rest of stage B is built on the answer.

Contents: [the shape](#1-the-shape), [what's there already](#2-whats-there-already),
[rules for every package](#3-rules-for-every-package), [order](#4-order), [the packages](#5-the-packages),
[decisions](#6-decisions), [still open](#7-still-open), [pros, cons and what lasts](#8-pros-cons-and-what-lasts),
[not part of this](#9-not-part-of-this).


## 1. The shape

```
Leadertape.app/Contents
├── MacOS/Leadertape         the shell (Swift): window, menus, menu bar item, Dock, notifications
├── Resources/python/        a whole Python 3.13, with Leadertape and its dependencies installed in it
├── Resources/bin/           ffmpeg and ffprobe
├── Resources/licences/      the licences of everything bundled
└── Info.plist
```

Three kinds of process, as today plus one:

```
Leadertape (the shell)
   └── python -m leadertape serve --app           the engine, started and stopped by the shell
          ├── python -m leadertape.record_worker    while recording (as today)
          └── ffmpeg, ffprobe                       as needed (as today)
```

How they talk:

| From → to | How | For |
|---|---|---|
| shell → engine | HTTP to `127.0.0.1:<port>`, with the engine's token | what's running (`/api/activity`), the meters (`/api/record/events`), Stop, a file opened from Finder |
| engine → shell | JSON lines on the engine's stdout | "ready" with the port, each notification to show, and what's running as it changes (B3) |
| page → shell | `window.webkit.messageHandlers.leadertape.postMessage(…)` | the app's switches, dragging the window, choosing a folder |
| shell → page | a `leadertape:host` event on `window` | menu commands (Settings, New rip, the sidebar, Undo), a notification clicked, full screen on or off |

The shell never reads the page to learn what the engine is doing, and the menu bar item never depends on the
window: a web view that's hidden is slowed down by macOS, and the menu bar item has to work with the window
closed.

**Why a Swift shell.** The things this app adds are all AppKit things (a status item with live meters, Dock
progress, notifications, a title bar with real window buttons). Swift reaches them directly;
pywebview reaches them through PyObjC with the engine and the window sharing one process, and Tauri adds Rust
and a third language for less native reach. Electron would bring the browser the page is already tested in, at
the cost of shipping a whole browser inside the app. The Swift part is kept small (a guess: 1,200 to 1,800 lines) and holds no knowledge of
rips: it shows, starts, stops and relays. (Decided 12 December, with Electron weighed again: its shell would be
TypeScript and would drop the Safari work, but it adds a whole Chromium and its menus can't easily hold the menu
bar item's live meters.)

**Why a real Python, not a frozen one.** The recorder starts its worker with `sys.executable -m
leadertape.record_worker` (`server/recorder.py`, `server/app.py`). A PyInstaller-style bundle has no such
interpreter. A relocatable Python from python-build-standalone does, so the engine runs in the app exactly as
it runs from a checkout.

**Why HTTP on a port, not a custom URL scheme.** A `leadertape://` scheme handler would give the page a fixed
address, but audio elements and long-lived event streams through a scheme handler are a known source of trouble
in WKWebView. The server is there already, and already refuses other websites (section 2).


## 2. What's there already

| What | Where | What it means for the app |
|---|---|---|
| The seam | `web/src/host.ts`: `host.native` (true when `window.leadertapeHost` exists before the page loads), `local`, `home`, `appSwitch`, `setAppSwitch` | A5 grows it; nothing else in the page asks where it is running |
| Room for the window buttons | `TitleBar` in `Shell.tsx`: 78px at the left when `host.native` | B2 puts the buttons there |
| The app's switches | `TheApp` in `Settings.tsx` (menu bar, Dock), shown when `host.native` | B7 makes them work |
| ⌘, and ⌃⌘S | `useKeys` in `Shell.tsx` | B2's menus take them over inside the app |
| Starting the engine | `serve()` in `cli.py`: uvicorn on `127.0.0.1`, a sentence printed when up, Ctrl-C stops it | A2 adds the app's way of starting it |
| Keeping others out | `guard` in `server/app.py`: only answers to the hosts `localhost` and `127.0.0.1`, and anything that changes something needs the token written into the page. So another website can't use the engine | A2 lets the shell choose the token, so it can make its own calls. Not enough for the app after all: anything on the Mac could load the page and read the token there, so in the app every request needs it, and the page isn't written with it (A2, issue vinylrip#141) |
| Where Leadertape keeps its own things | `paths.py`: a copy that isn't a checkout keeps them in `~/Library/Application Support/Leadertape/` and `~/Library/Caches/Leadertape/`, and the bundled engine isn't a checkout | Nothing for the app to set |
| The two folders: recordings, and the files made | `folders.py`, and Settings › Files, where each is typed as a path and checked. Installed, they're `~/Music/Leadertape/Raw Recordings` and `~/Music/Leadertape/Processed Rips` until changed | A3 and B8 add "Change…" |
| A rip's recording | `Job.recording`, a whole path, and `Job.ours`: whether Leadertape wrote it. "Delete rip" trashes it only if so | A3 makes rips of files where they are |
| The files made | Exports: shown once after a make (`Job.made_seen`), then not followed | File › Show in Finder only while they're shown (B2) |
| Showing a file in Finder | `POST /api/jobs/{id}/reveal` (`open -R`) | The menu's item uses it |
| Notifications | `pipeline.notify` runs `osascript`; `server/notices.py` decides which go out | A2 hands them to the shell; they stop arriving under Script Editor's name |
| The Trash | `inputs.trash` (`osascript`, JavaScript, `NSFileManager`) | Works unchanged from inside an app; checked in B0 |
| ffmpeg | found on `PATH` by name everywhere; `audio.resampler()` uses soxr if the build has it | The shell puts `Resources/bin` first on the engine's `PATH`. No engine change |
| The page's own build | `server/webbuild.py`: does nothing when there's no `web/` folder beside the package | Nothing to switch off in the bundle |
| Fonts | `@fontsource-variable/jetbrains-mono`, built into the page | The page asks nothing of the network for itself |
| What the page keeps in the browser | `localStorage`: the theme, the sidebar full or collapsed, each rip's EQ while it's switched off | Kept per address, so the app's port should stay the same between launches (B2) |
| Data saved by a newer version | `migrate.py`: a rip's `job.json` and `plan.json`, and `settings.json`, each with a version. A newer Leadertape upgrades an older one's; an older one refuses a newer one's (`migrate.Newer`) and leaves it as it is, and the page says so under its title bar (`Activity.left_alone`). Settings that can't be read are kept and said too (`settings.py`), and so is a rip whose `job.json` or plan can't be read (`JobManager.scan`), never written over. Tested both ways, on a fixture of each version (`test_migrate.py`) | Done in C2's first part (13 December): C2 has its updates left |
| Safari | The browser tests run in Chromium, and in WebKit when asked | The app's web view is Safari's engine: A1 |
| Keeping the Mac awake | Nothing | B3 |


## 3. Rules for every package

**How the work is done**

- **On the developer Mac, in this checkout**, one package, one branch and one pull request at a time.
- **Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass.** The browser tests find
  things by their words and roles, so a package may have to change some: only to follow a change this plan asks
  for, and the pull request says which and why.
- **Run the whole suite before and after** (`LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest`) and write down the counts.
  After changing a test that waits on something, run this stress check too, three times:

  ```
  .venv/bin/pytest -q -n 12 tests/test_e2e.py tests/test_record.py tests/test_notifications.py tests/test_live.py tests/test_server.py tests/test_serve.py tests/test_plan.py
  ```

- **After changing `server/schemas.py`**, run `.venv/bin/python -m leadertape.server.openapi` and commit
  `web/src/api.gen.ts`.
- **Use the page's own parts** (`web/src/ui.tsx`) and colours. No rounded corners, no new font.
- **`leadertape serve` in a browser keeps working exactly as it does.** Every engine change in this plan sits
  behind `--app`, `--fake-host` or a setting whose default is today's behaviour. The command line (`Leadertape
  FILE …`) isn't touched.
- **Real Leadertape data is never used for a check.** Everything a script or an agent launches gets
  `LEADERTAPE_HOME`, `LEADERTAPE_CACHE`, `LEADERTAPE_ENV` and its folders pointed at a temporary place.

**The words people read**

- It's a *recording*, not a take. *Release info* is what you give a rip; "tracklist" is only the list of tracks.
  *ID tracks*, *ID'ing tracks*. The *interface* and its *inputs*. *Volume* for how loud the files are; "level" only
  for the input meter. A track's *start* and *end*. *Files*, unless they really are all MP3s.
- A button named in a sentence goes in curly quotation marks: At “Stop”, “ID tracks” starts.
- A folder is written from the home folder down, with " › " between the parts ("Music › Leadertape › Raw
  Recordings"), never as `/Users/…`; the whole path is in its help balloon. `pathText` in `ui.tsx` does it.
- The path is the control that shows a file in Finder. "Show in Finder" is only ever a menu item.

**The native part**

- **The shell knows nothing about rips.** No rule about a rip's states, words or files is written in Swift. If
  the shell needs to know something, the engine tells it in a form ready to show (a title, a fraction, a
  sentence). The words stay in one place, and the Swift stays small enough to check by hand.
- **Swift without a project file.** The shell is a Swift package (`mac/Package.swift`), built with `swift
  build`, and made into `Leadertape.app` by a script. No `.xcodeproj`: they don't merge and agents can't review
  them. (B0 confirms this builds with the tools on the developer Mac.)
- **What a Mac package shows for itself.** The app built and launched by `mac/check.sh` (B1), which starts it
  on a pretend interface with its data in a temporary folder, drives the engine through a recording, quits it,
  and checks no process is left behind; a screenshot of the window (`screencapture`); and, for what a script
  can't see (the menu bar, the Dock, a notification, a permission prompt), a list of what was looked at by eye
  and what wasn't.
- **What `check.sh` checks is a build for checks** (issue vinylrip#181), not the very app released. What only a check
  needs (`LEADERTAPE_SHELL_INFO` and its info file with the engine's token, SIGUSR1 and SIGUSR2's `.do` file, the
  launch arguments, `LEADERTAPE_UNSEEN` and its driver for Sparkle, `LEADERTAPE_UPDATE_FEED`) is compiled into the
  shell only with `CHECK_HOOKS`: `mac/build.sh --check-hooks`, as `check.sh` builds. Without it, as `mac/install.sh`
  and `mac/release.sh` build, none of it is there, so no program running as the person can launch Leadertape with
  them and record through its microphone permission. The build checked differs from the one released by that flag
  alone (and Info.plist's `LeadertapeCheckHooks`). `check.sh` also launches the same app with the shell built
  without it, and sees it ignore a check's environment and launch arguments; `install.sh` and `release.sh` refuse
  an app built with it (`mac/check-hooks.sh`).
- **No secrets in the repo.** Signing identities, notarisation credentials and the like live in the
  login keychain and are named, not written, in scripts.
- **A Mac build on every push, once the repo is public.** GitHub's macOS runners are free for public repos:
  from then on a workflow runs `mac/build.sh` (ad hoc signed) and `mac/check.sh` on each push. Release
  signing (C1, C2) stays on the developer Mac, so the update signing key never goes to GitHub.
- **The files made aren't followed.** After the success screen, nothing in the app or the engine looks for them,
  checks them or offers them. The recording is the only file a rip keeps track of.


## 4. Order

```
A1 Safari ───────────────────────────┐
A2 the engine, started by an app ────┤
A3 files by path, and Locate… ───────┼──► B2 the shell ──┬──► B3 closing and quitting
A4 a pretend app for the browser ─┐  │                   ├──► B4 notifications
                                  └─ A5 the bridge ──────┤    B5 menu bar item
                                                         │    B6 files from Finder, the Dock and the window
B0 the spike ──► B1 the bundle ──────┘                   │    B7 the app's switches
                                                         │    B8 choosing the folders
                                                         └──► B9 icon and About ──► C1 signing ──► C2 updates ──► Q2
```

- **A1 first** (decided 12 December), **then B0.** B0 needs nothing from stage A (it shows today's page from a
  hand-started server), and its answers can change B1 and B2.
- **Stage A in any order**, except A5 after A4.
- **B2 needs A2, A5 and B1.** B3 to B9 need B2 (B6 and B8 need A3 too) and are independent of each other.
- **C1 then C2, last before Q2.** C1 signs whatever B built; C2 publishes what C1 signed.
- **Issue vinylrip#112 before Q2:** a run-out that isn't noticed matters more with the window closed.

Rough sizes: A1 medium, A2 medium, A3 medium, A4 small, A5 small, B0 medium, B1 large, B2 large, B3 small,
B4 small, B5 medium, B6 medium, B7 small, B8 small, B9 small, C1 medium, C2 medium, Q2 small.


## 5. The packages

### A1. The page in Safari

**Why:** the app's window is a WKWebView, Safari's engine. The page has only ever been tested in Chromium.
Finding the differences in a browser is far cheaper than finding them inside the app.

**What:**
- The browser tests can run in WebKit: `tests/test_e2e.py`'s `browser` fixture takes the engine from an
  environment variable (`LEADERTAPE_E2E_BROWSER=webkit`; Chromium stays the default). On the Mac:
  `.venv/bin/playwright install webkit` once.
- Run the whole browser suite in WebKit. Each failure is either a real difference (fix the page) or a test
  that leaned on Chromium (fix the test, and say so).
- Go through Q2's journey by hand in Safari itself, as far as a browser goes, and the help balloons, which have
  never been tried there.

**Look especially at:** playing the recording and switching Original / Cleaned / Removed (`player.ts`, an audio
element fed through an `AudioContext`); the EQ; playing before any click on the page (Safari's autoplay rule;
the app will switch it off in B2, Safari won't); the meters' event stream reconnecting after the Mac sleeps;
dropping a file and a cover; the waveform's drawing speed on a Retina screen; select boxes, number fields,
scrollbars and focus rings, which Safari draws its own way.

**To try:** use Leadertape in Safari at `http://127.0.0.1:8765/` and find nothing that differs from Chrome.

**Tests:** the suite, twice (Chromium, WebKit), counts written down for both.

**Found (12 December),** by the browser tests in WebKit, its screenshots beside Chromium's, and a look at playing,
drawing and reconnecting. By hand in Safari itself, these were found good: playing, switching Original / Cleaned /
Removed, the EQ, the help balloons, and dropping in a recording and a cover. Not tried there yet: the level meter and
playing after the Mac has slept.
- Fixed in the page: a clicked button didn't take the focus, so a closed modal had nothing to give it back to
  (`focus.ts`); a modal opened by a click drew a focus ring on its first button; the mark came out blotted, at 15px
  instead of 16; a play Safari refuses before any click left the button loading; and sound the system had stopped
  ("interrupted", after sleep say) wasn't started again by the next play.
  Found later, on a real rip: a cover dithered the moment it loaded came out black about one time in five, as
  Safari can say an image has loaded before its pixels can be read. Fixed by dithering a bitmap of it.
- Tests that leaned on Chromium: in Safari Tab stops only at fields, unless a setting is on, so there the tests press
  Option-Tab. The app's window will need its own answer (`WKPreferences.tabFocusesLinks`, or the Mac's keyboard
  navigation setting): B1.
- No different: the waveform's speed at Retina size (17 ms a frame), where a play from the middle starts, and the
  page coming back once the server does.
- Run WebKit four tests at a time (`-n 4`). With one for each core the Mac is too busy for the recording tests.


### A2. The engine, started by an app

**What:** `leadertape serve --app` (hidden, like `--fake-input`), which changes five things:

1. **Ready, as a line.** Instead of the sentence, one JSON line on stdout once it's listening:
   `{"t": "ready", "port": 8766, "version": "0.1.0"}`. `--port 0` is allowed and picks a free port.
2. **The shell chooses the token.** It comes from the environment (`LEADERTAPE_TOKEN`; the shell makes a new one
   each launch) and is passed to `create_app`, which already takes one. The shell sends it as `X-Leadertape-Token`
   with its own calls (Stop, a file opened from Finder), as the page does. Nothing else about who may use the
   engine changes: see `guard` in section 2. (This plan first asked for a second key, on the belief that any
   website could post to the engine. It can't.) Since issue vinylrip#141 the engine asks every request for it, and the page
   isn't written with it: "The token, every time", below.
3. **It stops when the shell does.** stdin closing stops the server as Ctrl-C does (the record worker already
   works this way and keeps what's recorded). So an app that crashes leaves nothing running.
4. **Notifications go to the shell.** `Notifier` writes `{"t": "notify", "kind": "review", "text": "…",
   "rip": "<id>"}` to stdout instead of running `osascript`. The test notification too. Which kinds go out is
   decided where it is now.
5. **Nothing else is printed on stdout.** Everything for a person goes to stderr, which the shell writes to a
   log.

`--app` with `--lan` was refused (section 9); `--lan` has since gone altogether.

**Tests:** pytest, started as a subprocess: the ready line; a change with the token from the environment is
accepted, and refused with another; closing stdin stops it within a few seconds, with a recording on the pretend
interface kept as a rip; a notification arrives as a line and `osascript` isn't run.

**To try:** nothing new to see; `leadertape serve` is unchanged.

**Built (12 December),** in `server/shell.py`, with `--app` in `serve()` (`cli.py`). As planned, and also:
- Without a token, or with one under 16 characters, `--app` refuses to start (exit 2, the reason on stderr). The
  shell can't make calls with a token it didn't choose.
- Nothing else reaches stdout because the engine points its own stdout at stderr as it starts, for every child it
  starts too: a stray `print`, a library, ffmpeg. Only the shell's lines are written to the real one.
- A notification carries its rip's id, for clicking it to open that rip (B4): `Notifier` is now told which rip each
  is about. The test notification is `{"t": "notify", "kind": "test", "text": "…", "rip": null}`. The text is cut to
  200 characters, as for `osascript`.
- Stopped by stdin closing, it ends with status 0 (Ctrl-C's is 130). Anything written on stdin is ignored for now.
- `create_app` takes `show_notification`, for a notification to be shown some other way than `osascript`.

**The token, every time (issue vinylrip#141, 13 December).** Under `--app` the engine asks every request for the token, GETs
and the page itself included, and leaves it out of the page: anything on the Mac that reaches the port (another
account's browser, say) could otherwise load the page, read the token there, and then read and change that person's
rips and stream their recordings. `leadertape serve` in a browser is as it was.
- **How it's carried.** In the `X-Leadertape-Token` header, as before, or in a cookie, `leadertape_token`
  (`TOKEN_COOKIE`). The shell puts the cookie in the web view's cookies before it loads the page (`tokenCookie`,
  `loadEngine`), and again before every load, so what the page can't add a header to carries it: the page and its
  scripts, the event streams, the recording and a made file on an `<audio>` element, the covers, a download. The page
  is given the token as `window.leadertapeHost.token`, and sends it in the header with what it sends itself (`host.token`
  in `host.ts`; in a browser, still the one written into the page).
- **The cookie:** host-only for `127.0.0.1` (no Domain), Path `/`, any port (a cookie has none, and the engine's may
  change on "Try again"), HttpOnly (the page's scripts needn't read it), SameSite=Strict (sent only with the page's own
  requests), not Secure (plain http on the loopback), and a session cookie: kept only while the app runs, as the token
  is a new one each launch.
- **A change still needs the header.** The cookie alone opens what changes nothing; a header with the wrong token is
  refused even with the right cookie.
- **Refused:** 403, as plain text: "Leadertape's engine answers only the Leadertape app."
- **Where the token is.** Made by the shell each launch (`SecRandomCopyBytes`, 32 bytes) and handed to the engine in
  its environment, which macOS shows only to the same user (and root). The engine takes it out of its environment once
  read, so the record worker and ffmpeg aren't given it. It's in no file and no log: only a launch by `check.sh` writes
  it, into its own info file, readable by its user alone.
- **`--fake-host` is unchanged**: it's a browser without a shell to give it a cookie, so the token is written into its
  page as in `leadertape serve`. The browser suite has a test that plays the shell instead: the cookie added to the
  browser as the shell adds it, and `window.leadertapeHost.token` set before the page loads.


### A3. Files by path, and Locate…

The app sets no folders: an installed copy's defaults (section 2) are the ones it uses. The environment variables
still move everything, for `mac/check.sh` and the tests.

**Changes:**
- **A file used where it is**: `POST /api/inbox/local {"path": "…"}`, only under `--app` or `--fake-host` (A4). It makes a rip of
  the file at that path, with no copy and `ours` false, so "Delete rip" never trashes it. Same checks as an
  upload (an audio file `audio.probe` can read; "that's already a rip" if a rip uses the same path). Used by the
  window's drop, "Choose a file…", the Dock, File › Open Recording… and "Open With" (A5, B6).
- **A recording that has gone missing**: when a rip's recording isn't at its path, the rip says "Can't find
  “side-a.wav”." and, in the app, offers "Locate…" (decided 12 December: no bookmarks). `POST
  /api/jobs/{id}/locate {"path": "…"}` takes the file only if its sha256 is the recording's (the analysis
  works it out and keeps it in the plan, `Plan.checksum`; a rip not yet ID'd has none, so work it out when the
  rip is made), and says "That's a different recording." if not.
  In a browser the rip says the same, without the button: a browser can't hand over a path.
- **"Change…" beside the Files pane's two folders**, shown only when `host.native`, from `host.chooseFolder()`
  (A5, B8). The typed path stays.

**Tests:** `inbox/local` with a good file (a rip, its path as given, `ours` false), a file that isn't audio, a
path already a rip's, and with neither flag; deleting that rip leaves the file; `locate` with the same recording
moved (the rip plays again), with a different file (refused), and for a rip whose recording is there.

**To try:** with A4's flag, type a file's path into the stand-in's "Choose a file…" and see a rip made of the
file where it is; move the file in Finder; open the rip and "Locate…" it.

**Built (12 December).** `create_app` takes `app_shell` (from `--app`); with it or `fake_host`, the two calls that take
a path are answered, and without either they're refused (403).
- **`POST /api/inbox/local {"path", "tracklist_text"?}`**: a rip of the file where it is (`ours` false, so
  "Delete rip" leaves it). Refused, saying why: a path that isn't whole, a file that isn't WAV, AIFF, FLAC or MP3 by
  its name, one that isn't there, one `audio.probe` can't read, and one a rip uses already ("“side-a.wav” is a rip
  already: “Artist – Album”."). It takes the release info in the box on New rip, as an upload's rip does.
  `ripWhereItIs` in `Home.tsx` calls it, and goes to the rip.
- **The checksum on the rip**: `Job.checksum`, read in a thread of its own as the rip is made (a file taken, or a
  recording at "Stop") with `pipeline.recording_checksum`, which ID'ing tracks then waits for rather than reading the
  file again; the plan's once the tracks are ID'd. The rip's format is version 7 (`migrate.py`; an older rip has
  none, and goes by its plan's). A rip from before that wasn't ID'd, whose recording went before it could be read,
  has nothing to check against: "Locate…" then takes the file it's given.
- **A recording missing** (`JobManager.missing`: the rip has a recording, isn't recording, and the file isn't
  there): the page's rip has `missing`, looked at each time it's asked for, so the activity the page asks for every
  few seconds shows a recording moved away, or put back, while the page is open. "ID tracks", "Make files", "Try
  again", and a rip that reaches its turn, all stop at "Can't find “side-a.wav”."; so does playing it, and the
  recording's details. The waveform, kept in the cache, still shows. The rip's page says it in a box over
  everything else, with the folder it was in, and in the app "Locate…".
- **`POST /api/jobs/{id}/locate {"path"}`**: the file's checksum read (seconds for a big one, off the server's
  loop), compared with the rip's or its plan's, and if it's the same the rip and its plans (`plan.json`, and
  `plan-made.json`, for the report) read it there. "That's a different recording." otherwise; refused for a rip whose
  recording is there, and while it's being ID'd or made. A rip of Leadertape's own recording stays `ours` wherever
  it's been moved: "Delete rip" puts it in the Trash from there.
- Everything that reads the recording (its waveform, what plays) starts afresh once it's found.


### A4. A pretend app for the browser

The same idea as the pretend interface (`--fake-input`).

**What:** `leadertape serve --fake-host` (hidden) serves the page with `window.leadertapeHost` set to a stand-in:
switches kept in memory, every call recorded in `window.leadertapeHostCalls`, `chooseFolder` and `chooseFile`
answered by a small text box (a path typed in), and events the shell would send available as
`window.leadertapeHost.send(name, detail)` from the console.

**Why:** everything behind `host.native` (the 78px gap, "The app" in Settings, the folders' "Change…",
"Locate…") can be seen and tested in a browser, without the app.

**Tests:** the existing test that a plain browser never shows native-only parts stays; new ones show each
part appearing under `--fake-host` and each call being made.

**To try:** `leadertape serve --fake-host`, and see Settings as the app will show it.

**Built (12 December).** `leadertape serve --fake-host` (hidden). The stand-in is `web/src/fakehost.tsx`, a second
script in the page's build (`fakehost.js`, beside `index.html`, not in `assets/`), so it's written in TypeScript with
the page's own parts (`Modal`, `Button`). The server serves it, and puts it before the page's own script, only under
the flag; a plain `leadertape serve` doesn't even have the address. What the plan left open, settled here for A5 to
build on (`host.ts` says each):
- **How the page talks to the app.** `window.leadertapeHost` carries the switches' values and a `post(message)`.
  The page only ever calls `post`; in the app, the script the shell puts in the page passes it on to
  `window.webkit.messageHandlers.leadertape`. So the page needn't know how WebKit carries it, and the stand-in
  needs nothing of WebKit's.
- **Answers** come back as a `leadertape:host` event, `{name: "answer", id, value}`: the same way in as everything
  else the app sends.
- **`host.native` is looked at when asked**, not when `host.ts` loads: the stand-in's script loads `host.ts` itself
  (through `ui.tsx`) before it sets `window.leadertapeHost`.
- **The switches** are the stand-in's, in memory, until the page is loaded again. The page keeps what it set
  itself, so Settings shows them as left after going elsewhere and coming back.
- **Not built yet:** the app's version (A5), and every other call and event in A5's tables. The stand-in already
  answers `chooseFolder` and `chooseFile` (a path typed into a box, `open` or `locate` in its title), and
  `send(name, detail)` sends any event, so A5 adds only the page's side and the stand-in's handling of the rest.


### A5. The bridge

Needs A4.

**What:** `web/src/host.ts` grows from three members to the whole contract, so the page's side and the
shell's side can be built apart. The page's side is built and tested here against A4's stand-in; B2 to B8
build the shell's side.

Page → shell (each a message `{name, args, id}`, given to `window.leadertapeHost.post`; those that answer do so
by `id`, as a `leadertape:host` event `{name: "answer", id, value}`):

| Name | Does | Answer |
|---|---|---|
| `ready` | The page has drawn; the shell takes its launch screen away | |
| `setAppSwitch(name, on)` | Menu bar, Dock progress, check for updates automatically (B7), kept by the shell. (Open at login was one. Decision, 13 December 2026: removed, see B7) | |
| `titleBar(place)` | Where the page's title bar is and the things to click in it, `{height, holes: [[x, y, width, height], …]}` in CSS pixels from the window's top left, sent whenever they may have moved. The shell decides in `mouseDown`: a press in the bar outside every hole drags the window, a double-click there zooms it, as the Mac's setting says (B0's answer 5). This replaces the `dragWindow` and `zoomWindow` messages first planned, which come too late | |
| `chooseFolder(current)` | The Mac's folder panel, opened at `current` | the path, or `null` |
| `chooseFile(purpose, folder?)` | The Mac's file panel, for a recording: `open` ("Choose a file" on New rip) or `locate` (opened at `folder`, the recording's old one) | the path, or `null` |
| `menus(state)` | What the menus can do now: `{showInFinder: true}` only while the success screen is up | |
| `themeChanged(theme)` | `light`, `dark` or `system`: the window's own parts follow | |
| `notifications(ask?)` | Whether macOS lets Leadertape notify. With `"ask"` (B4: Show system notifications switched on), macOS asks the person first if it hasn't yet | `allowed`, `denied` or `unasked` |
| `openNotificationSettings` | System Settings, at Leadertape's notifications (where, for this Mac's macOS: see "System Settings, per macOS" below) | |
| `openFilesAndFoldersSettings` | System Settings, at Files and Folders in Privacy & Security, where a folder macOS refused is allowed. Added in B8 | |
| `dropped` | Where the files just dropped on the window came from: the shell keeps their paths as it lets the drop through to the page. Added in B6 | the paths, or `null` |
| `microphone` | Whether macOS lets Leadertape record (its Microphone permission covers the interface). Added after B2 | `allowed`, `denied`, `unasked` or `restricted` |
| `askForMicrophone` | "Ask for permission again": refused, macOS doesn't ask a second time, so the shell forgets the answer (`tccutil reset Microphone`, its own bundle id) and asks again; where it can't, System Settings at Microphone. Added after B2 | (the `microphone` event) |

Shell → page (a `leadertape:host` event; `detail.name`):

| Name | The page does |
|---|---|
| `navigate`, with a hash | goes there: Settings, New rip, Rips, a rip from a notification or an opened file |
| `toggleSidebar` | what ⌃⌘S does |
| `undo` | in a text field, the field's own undo; anywhere else on Review, what ⌘Z does there today |
| `window`, with `fullscreen` | closes the 78px gap in full screen (the window buttons are gone), reopens it after |
| `showInFinder` | File › Show in Finder: what the success screen's folder line does |
| `shortcuts` | Help › Keyboard Shortcuts: what `?` does (on Review, its shortcuts shown). Added in B2 |
| `microphone`, with `allowed` | what macOS allows changed (the shell checks whenever the window becomes key or the app active): New rip's line comes or goes. Added after B2 |

`window.leadertapeHost` itself carries what the page needs at once: the app's version, the switches' values and
(after B2) `microphone`, whether macOS lets it record.

**In the page:** "Choose a file…" on New rip calls `chooseFile` and then `inbox/local` when `host.native`, and
opens the browser's file box otherwise; the success screen tells the shell with `menus` as it comes and goes;
the title bar tells the shell where it is (only when `host.native`); the theme switch tells it; the key listener in `Shell.tsx` leaves ⌘, and ⌃⌘S to the shell when `host.native` (the menus have them,
and they'd fire twice); Settings › Notifications says "Notifications are switched off for Leadertape in System
Settings" with a button when the answer is `denied`.

A recording dropped on the window isn't the page's to handle in the app: the shell takes it (B6), because a
drop gives the page a file's bytes, not its path. Anything else dropped (a cover image, a text file into the
release info) still reaches the page as now. (B6 built it the other way round: the drop reaches the page as ever, and
the page asks the shell where it came from, with `dropped`.)

**Tests:** in the browser, under `--fake-host`: each call made at the right moment, each event obeyed.

**Built (12 December).** The whole contract above is in `web/src/host.ts`: `host.ready()`, `titleBar`, `chooseFolder`,
`chooseFile`, `menus`, `themeChanged`, `notifications` and `openNotificationSettings` beside A4's switches, and
`onHost(name, fn)` (or `useHostEvent`) for the events. A call that's answered is a promise; in a browser it's `null`
at once. A4's stand-in answers each, and `window.leadertapeHost.answers.notifications` sets what it says macOS
allows. Where each is used:
- **`ready` and `themeChanged`**: `main.tsx`, once the page has drawn, and the theme at once (so `themeChanged`
  comes first) and each time it's chosen.
- **`titleBar`**: `Shell.tsx`, from the header, at most once a frame and only when it's changed: the window
  resized, something running or not, the fonts loaded. A hole is anything to click in it (links, buttons). The
  spike's shell (`main.swift`) worked this out in a script of its own and posted `{name: "titleBar", detail:
  {height, holes}}`; B2 takes the page's message instead, `args[0]` in place of `detail`, and drops that script.
- **`chooseFolder`**: "Change…" beside each of Settings › Files' folders, shown only in the app. A3 listed this
  button, but it needs nothing of A3's, so it's here. The folder chosen is checked and saved as a typed one is.
- **`chooseFile("open")`**: "Choose a file" on New rip, in the app, instead of the browser's file box. The path goes
  to one function, `ripWhereItIs` in `Home.tsx`, which A3 makes send it to `inbox/local`; until then it says the
  file can't be used where it is yet. `locate` waits for A3's "Locate…".
- **`menus`**: the success screen (`FilesBox`) says `{showInFinder: true}` as it comes, `false` as it goes; the
  `showInFinder` event does what its folder line does.
- **`notifications`**: asked when Settings › Notifications opens and each time the window comes back to the front.
  `denied` (with notifications on in Settings) shows "Notifications are switched off for Leadertape in System
  Settings." and "Open System Settings". The test notification's sentence no longer sends people to Script
  Editor in the app.
- **The events**: `navigate` takes only the page's own addresses (`#/…`); `toggleSidebar` is ⌃⌘S's; `undo` is the
  focused field's own undo there, and on Review (outside a field or a modal) the review's ⌘Z; `window` with
  `fullscreen` closes the 78px gap; `showInFinder` as above.
- **Keys:** in the app the page leaves ⌘, and ⌃⌘S alone (the menus have them). Review's ⌘Z stays the page's, with
  `preventDefault`, which should keep it from the menu; B2 checks that Edit › Undo doesn't undo twice there.
- **The app's version** shows in Settings › General › The app.

**System Settings, per macOS (issue vinylrip#148, 14 December 2026).** Apple renames System Settings' panes between versions
(macOS 14's "Files and Folders" is "Files & Folders" from 15 on), and the `x-apple.systempreferences:` addresses that
open them aren't documented. So each place Leadertape sends the person (`microphone`, `files_and_folders`,
`notifications`) has, per macOS, the words naming it and the address that opens it, in one table:
`src/leadertape/system_settings.json`, read by `macos.py` in the engine. It's in the engine's package because all three
sides can reach it there without a copy: the engine's own messages read it; the page gets the words from the engine
(`/api/system`'s `macos`, `web/src/systemSettings.ts`), in a browser too; and the shell gets the addresses from the
engine's ready line (`settings`), which it starts. A copy bundled for the shell, or sent through the page, would be a
second place to keep in step. The shell gives the engine the Mac's macOS (`LEADERTAPE_MACOS`, from
`ProcessInfo.operatingSystemVersion`); outside the app the engine reads its own (`platform.mac_ver()`), and on
anything that isn't a Mac its messages leave System Settings out. The page goes by the engine's version rather than
one of its own in `window.leadertapeHost`: one source, the same in the app, the pretend app and a browser.
`LEADERTAPE_MACOS=14.6 leadertape serve --fake-host` pretends another macOS. A macOS newer than the table knows gets
the newest entries; an entry with no address has its button open System Settings itself (`SystemSettings.swift`),
with the words saying where to go. Paths are written with "›" everywhere. Each entry says where it came from
(`source`) and whether it's been looked at (`checked`): the words for 14, 15 and 26 are from Apple's Mac User Guide
for each, the addresses from common use; only 27.2 has been checked, from the system's own files (the System
Settings extensions' Info.plist and strings), not by eye. Q2 checks each on 14, 15 and the current one, and writes
it in `checked`.


### B0. The spike

Worth a day at most. Its code may be kept as the start of B1 and B2 or thrown away; its answers
are written at the foot of this plan either way.

**What:** the smallest thing that can be put in front of a turntable: a Swift window with a web view; a
Python from python-build-standalone with Leadertape installed in it, inside the bundle; Homebrew's ffmpeg copied
in; the engine started by the app; all of it signed (ad hoc is enough) with the hardened runtime on.

**It answers:**

1. Does `swift build` make an AppKit and WebKit app with the Command Line Tools alone, or is Xcode needed?
2. Recording: does macOS ask for the microphone in Leadertape's name (with `NSMicrophoneUsageDescription` in
   `Info.plist`), and does the record worker, two processes down, then get audio? What exactly must be signed
   with the audio-input entitlement: the shell, the bundled `python3`, or both?
3. sounddevice hands audio to Python through a cffi callback. Does that run under the hardened runtime as it
   is, or does `python3` need a further entitlement (`allow-unsigned-executable-memory` or `allow-jit`)? Find
   the least that works.
4. In the web view: playing and switching Original / Cleaned / Removed, the EQ, the live meters, dropping a
   file, "Choose a file".
5. The title bar: window buttons sitting in the page's 78px, centred on its 38px height (an empty toolbar in
   the unified compact style is the usual way to get that height), and the window dragged from the page.
6. With the window closed and the Mac left alone for a side: does the recording run to its end, without gaps?
7. Trash ("Delete rip") and "Show in Finder" from inside the app, and whether either makes macOS ask anything.
8. A notification from the app when it's only ad-hoc signed.
9. How long from double-click to the page, and how big the bundle is.
10. Sparkle (C2) added as a Swift package and copied into the bundle by a script, with no Xcode project:
    does "Check for Updates…" find, install and relaunch a second build served from a folder on the Mac?
11. A recording in `~/Downloads`, `~/Documents`, `~/Desktop` and on an external drive, dropped on the window and
    chosen with the file panel: can the engine (a child process) read it where it is? Does macOS ask, and in
    whose name? Does choosing it in the panel count as permission for the child?
12. A drop on the web view split by kind: an audio file taken by the shell (its path), an image still reaching
    the page as a file.

**If 2 or 3 can't be made to work** with a child Python, stop and say so before B1: the fallbacks (the shell
opening the input itself, or broader entitlements) change the plan and need a decision. The same for 11: if the
engine can't read a file the person chose, using files where they are needs another way in (the shell reading
it for the engine), and that needs a decision too.

**To try:** double-click it and rip a side.


### B1. The bundle

Needs B0's answers.

**What:** `mac/build.sh` makes `dist/Leadertape.app` from a clean checkout, the same way every time:

1. Build the page (`npm ci`, `npm run build`) and Leadertape's wheel.
2. Fetch a pinned python-build-standalone release (3.13, Apple silicon only: decided 12 December), checked
   against a checksum written in the script; install the wheel into it with its dependencies at pinned
   versions (`mac/requirements.lock`); take out what isn't needed (pip, tests, IDLE, Tk); then compile every
   `.py` to its `.pyc` (`compileall`) and keep them. The engine runs with `PYTHONDONTWRITEBYTECODE=1` (B2):
   nothing may be written inside a signed bundle, and one in `/Applications` usually can't be written to
   anyway.
3. ffmpeg and ffprobe, built from source at a pinned version by `mac/build-ffmpeg.sh` and cached: static, no
   GPL parts, with libmp3lame and libsoxr (so the better resampler is always there; Homebrew's lacks it), no
   ffplay, no docs. Not a cut-down build: people drop all kinds of files. Then prove it's enough: the whole
   test suite with the bundle's `bin` first on `PATH`.
4. Compile the shell (`swift build -c release`) and lay out the bundle of section 1, with `Info.plist` made
   from a template: the version from `pyproject.toml`, the build number made from it (`mac/build-number.sh`,
   below), the bundle identifier, `NSMicrophoneUsageDescription` ("Leadertape records from your audio
   interface."), macOS 14 as the oldest. Not `LSMultipleInstancesProhibited` (taken out on 13 December: below).
5. Gather the licences of everything bundled into `Resources/licences/` (Python, numpy, scipy and what its
   wheel carries, mutagen, FastAPI and its dependencies, sounddevice and PortAudio, ffmpeg, LAME, soxr, the
   font). The app is GPL-3.0-or-later (`LICENSE`, issue vinylrip#104), so whoever has a copy can ask for the exact
   source of what's in it: tag each release, and attach to it the source of the pinned ffmpeg, LAME, soxr and
   mutagen. ffmpeg is never built with `--enable-nonfree`: the app couldn't be given out at all. scipy's wheel
   carries the GCC runtime (GPL with its runtime exception) and an LGPL library: check the macOS wheel's list.
6. Sign everything, inside out (every `.so` and `.dylib`, `python3`, ffmpeg, ffprobe, then the app), with the
   identity named in `LEADERTAPE_SIGN_IDENTITY`, ad hoc if it's unset, with the entitlements B0 found.

And `mac/check.sh`, the check every later package runs (section 3): builds, launches on a pretend interface
(the shell passes `LEADERTAPE_FAKE_INPUT` through as `--fake-input`) with temporary data, reads the port and token
the shell wrote for it, records ten seconds, stops, sees the rip, quits the app, and sees no `python` or
`ffmpeg` of its own left.

**To try:** `mac/build.sh && open dist/Leadertape.app`.

**Built (12 December).** `mac/build.sh` and `mac/check.sh`, as above. From nothing, a build takes about two and a
half minutes (two of them building ffmpeg); after that, about 30 s. The app is 198 MB (the spike's was 310), 80 MB
zipped: scipy 66 MB, numpy 18, ffmpeg and ffprobe 45, the rest of Python and its packages about 70. What it holds, and
what differs from the plan:
- **Python** 3.13.18 from python-build-standalone (20261211), checked against the checksum in the script. The
  dependencies come from `mac/requirements.lock`, which pins each to the very file, by its hash. `mac/build.sh lock`
  writes it, for Apple silicon and macOS 14, at the versions in `.venv` (the ones the tests run with). Taken out: pip,
  Tk and its libraries, IDLE, the headers, the dependencies' tests, sounddevice's PortAudio for Windows. Every `.py`
  is compiled with `--invalidation-mode unchecked-hash`: its `.pyc` is used without looking at the `.py`, so
  nothing is checked or written at run time.
- **macOS 14 and later** (decided 13 December). For 13, numpy and scipy would carry OpenBLAS: about 40 MB more,
  and not the build the tests run with on this Mac. From 14 they're built on Apple's Accelerate, and 15 or later
  would choose the very same files, so 14 is where the saving stops. `MACOS`, at the top of `build.sh`, moves the
  wheels, ffmpeg's build and `LSMinimumSystemVersion` together.
- **ffmpeg** (`mac/build-ffmpeg.sh`): ffmpeg 9.1, LAME 4.1, soxr 0.1.3, and dav1d 1.5.5 for AVIF covers, which ffmpeg
  can't decode by itself. Each source is checked against the checksum Homebrew's formula has for it. Static, LGPL,
  loading nothing but macOS's own libraries, and `ffmpeg -buildconf` doesn't name the folders it was built in. The
  tools that build it (cmake, meson, ninja, pkg-config) come from PyPI into `mac/.cache`, made with the build's own
  Python: nothing from Homebrew. Each is the very file pinned in `build-ffmpeg.sh`, checked by its hash, as
  `requirements.lock` pins Leadertape's own (issue vinylrip#182): a file whose hash isn't that stops the build, naming it. The whole suite with it first on `PATH`: 518 passed, 1 skipped (the AVIF cover
  test makes its AVIF with SVT-AV1, an encoder this build doesn't have; reading one works).
- **The shell, only as far as B1 needs it.** It starts the engine as A2 says: `--app`, a new token, port 8766 or any
  free one, `Resources/bin` first on `PATH`, `PYTHONDONTWRITEBYTECODE`, no `PYTHON…` variable from outside. It
  waits for the ready line, notes the notify lines (B4 shows them), and quits on SIGTERM as on Quit, closing the
  engine's stdin. For `check.sh`: `LEADERTAPE_SHELL_INFO` (where it writes the port, the token, the pids and the
  window) and `LEADERTAPE_LOGS`. Its log is `shell.log`. Kept from the spike for B2: the 38px title bar, dragging
  the window from the page, the open panel. Also, as A1 asked, `tabFocusesLinks`, so Tab reaches buttons and links.
  Taken out: Sparkle (C2 brings it back; `mac/spike.sh`, in the commit "B0: the spike, and its answers", shows how: the framework copied in, signed inside
  out, a feed), the activity held all the time (B3), the drop of an audio file (B6), and the spike's own menu items.
  `spike.sh` and `bundle_dylibs.py` are gone: `build.sh` does their job.
- **Signed** inside out: the app with the audio-input entitlement only; `python3.13` with
  `disable-library-validation` only while ad hoc; ffmpeg and ffprobe with nothing, as they load no library. With
  `LEADERTAPE_SIGN_IDENTITY`, a secure timestamp and no `disable-library-validation`: not tried yet, as there's no
  Developer ID yet.
- **The licences**, in `Contents/Resources/licences`, with a `README.txt` saying what's what: Leadertape's; Python's
  and what it's built with (from the release's full build, less Tk's); each package's, as its wheel carries them
  (numpy's names OpenBLAS, which its macOS 14 build doesn't carry; scipy's the GCC runtime it does); PortAudio's, from `mac/licences/`, as
  sounddevice doesn't carry it; ffmpeg's, LAME's, soxr's and dav1d's; the font's. Not yet: the source that goes with
  each release (C1).
- **`check.sh`**: everything to a temporary folder, a made-up side on the pretend interface, launched with `open
  --env`, ten seconds recorded, Stop, the rip seen with its recording, SIGTERM, then no process running anything from
  inside the app (found by the file it runs, so ffmpeg too) and the rip still there. The screenshot is
  `--screenshot`, as it needs Screen Recording for the app the script runs in, and macOS asks.
- **The build number** (`CFBundleVersion`, issue vinylrip#136, 13 December) is made from the version alone by
  `mac/build-number.sh`: MAJOR × 10000 + MINOR × 100 + PATCH, so 0.1.0 is 100, 0.1.1 is 101, 0.2.0 is 200 and 1.0.0
  is 10000. Sparkle (C2) offers an update only when its number is higher than the copy's, so a number that ever went
  down would leave every copy already out there without updates, and nothing would say so. It was `git rev-list
  --count HEAD`, which goes down when history is rewritten (vinylrip#86), when the public repo starts with fresh history, in
  a shallow clone (GitHub Actions fetches one commit: 1) and on a branch. The version is the one thing a release
  has to raise anyway, so the number can't be forgotten, needs no commit of its own, and is the same in any copy of
  the tagged source. Unique per release, as C1 refuses a version released before. Weighed: a number kept in the
  repo that `release.sh` raises, which would be a second thing to raise and commit, and could be raised on two
  branches at once.
  - **Between releases** a build has the last release's number, since the version is raised in the release's own
    commit, not ahead of it: never newer than the next release. (Raised ahead, a build would have the next
    release's number: still not newer, but a copy of it wouldn't be offered that release.)
  - **The version must be MAJOR.MINOR.PATCH**, with MINOR and PATCH under 100, or the numbers would stop rising in
    the versions' order; anything else (`0.1`, `0.100.0`, `0.2.0b1`) is refused, and the build stops before it
    starts. Apple asks the same of `CFBundleShortVersionString`. A broken release is followed by a new patch
    version, never published again under its own.
  - About shows it: "Version 0.1.0 (100)". Builds before had git's count there (429 at the merge of vinylrip#156), higher, but none
    had Sparkle to compare it.
  - `check.sh` sees the number in `Info.plist` is `build-number.sh`'s; `tests/test_build_number.py` holds the
    script to it, the same in a shallow clone, after history is squashed, on a longer branch and with no git at all,
    and to the check C1 runs.
- **Found on the way:** Leadertape took 20 s to stop after any recording or level check. Stopping one sets a timer
  that would stop a recorder that hung, and Python waited for it on the way out. So the app took 8 s to quit after
  a side, then ended the engine. The timer is a daemon now (`server/recorder.py`), and a test says so.
- **Not checked:** the app recording from a real interface (the microphone question comes with each ad hoc build);
  B0's sixth question, a side with the window closed.
- **Other user accounts can open it too** (decision, 13 December, issue vinylrip#140). `Info.plist` set
  `LSMultipleInstancesProhibited`, read here as "one copy at a time". It's wider than that: Launch Services then
  refuses Leadertape to every other user account on the Mac while one has it open, and as closing the window doesn't
  quit (B3), one usually has. It's taken out, and `check.sh` sees it isn't in the built `Info.plist`. Without it:
  - **One for each account, still.** Launch Services sends a second launch in the same account to the Leadertape
    running (`check.sh`'s `open -a`: "was already running"), but not a copy somewhere else (one in Applications and a
    newer one in Downloads: tried on this Mac with a small test app, and both ran) nor `open -n`. Those would start a second engine on the same
    rips and settings, which the key had stopped. So the shell does it (`OneCopy.swift`): a launch that finds another
    Leadertape running for this user (`NSRunningApplication`, which sees only this user's) starts no window, no
    engine and no Dock icon, hands what it was asked to open to that one, as Launch Services would (it comes forward,
    and the file becomes its rip), and quits. `check.sh` launches a second with `open -n` and a file, and sees the file
    go to the first's rip and the second gone, having written nothing.
  - **Each account has its own of everything.** Rips, settings, the cache and the Discogs token (`~/Library/Application
    Support`, `~/Library/Caches`), the logs (`~/Library/Logs`), the shell's switches and window (its own defaults), the
    page's storage (WebKit's, per user), temporary files (`TMPDIR`, which macOS gives each user), and the token, made
    each launch. Nothing of Leadertape's is in `/tmp`, `/Users/Shared` or a fixed socket or lock, it sends no
    distributed notifications, and the engine has no single-instance check of its own. `check.sh`'s info and `.do`
    files are in its own temporary folder (`mktemp` in `TMPDIR`), and it looks only for this user's Leadertape.
  - **Ports.** Each account's engine listens on 127.0.0.1 on a port of its own: the shell starts from one of its own in
    8766 to 8775 (the first account made, uid 501, at 8766, as before; the next at 8767, and so on), so one account's
    Leadertape being open or not doesn't move another's address (and with it the page's theme and sidebar). A port
    another account's engine is listening on can't be taken: macOS refuses a bind to it, so the shell's check finds it
    busy and goes on to the next, and the shell only ever talks to the port its own engine said it's listening on.
    Only two accounts starting at the very same moment, with every port before theirs taken, could ask for the same
    one: the second's engine then can't listen, and its window says it couldn't start, with "Try again".
  - **The audio interface** can be opened by both: Core Audio lets two programs record from one input at once. Nothing
    to do.
  - **Goes with issue vinylrip#141**, the engine asking for its token on every request: on one Mac, another account's browser
    can reach this one's engine on 127.0.0.1, and until vinylrip#141 it could read its rips. The two go together.


### B2. The shell

Needs A2, A5, B1. The large one.

**Starting.** A window at once, with a launch screen in the page's colours (the dotted paper, the mark), so
there's no blank second while Python starts. The shell makes a token, starts the engine with `--app`,
`Resources/bin` first on `PATH` and `PYTHONDONTWRITEBYTECODE=1`, and waits for "ready". It asks for port 8766
(the page's theme and sidebar are remembered per address) and takes any free one if that's taken. That loses
the theme and sidebar whenever 8766 is busy: keeping those two in the engine's settings instead would make the
port not matter. Say which in the pull request. Then it loads the page. The engine's stderr goes to `~/Library/Logs/Leadertape/engine.log`,
started afresh at 5 MB.

**When the engine doesn't start, or stops:** the window says so in plain words, with the log's last lines,
"Try again" and "Show the log". A rip that was recording is kept by the record worker, as it is today when
the server dies, and shows as interrupted on the next start.

**The window.** Full-size content, the title hidden, the window buttons over the page's 78px; at least
1100 × 700; its size and place remembered; its background the page's, light or dark, so nothing flashes white;
it follows `themeChanged`. Dragging and double-click as A5 says. One window only.

**The web view.**
- Sound may play without a click first (`mediaTypesRequiringUserActionForPlayback = []`).
- No swipe back or forward, no pinch zoom.
- "Choose a cover image" opens the Mac's file panel (`runOpenPanel`): a cover is copied into the rip, as now.
  "Choose a file…" for a recording goes through `chooseFile` instead (A5), so the recording is used where it
  is. `alert` and `confirm` are answered natively (the page doesn't use them today; a page that one day does
  must not hang).
- Only the engine's own address stays in the window. Any other link (a Discogs page, a Bandcamp link) opens in
  the default browser.
- A link that downloads (the report as Markdown) asks where to save it.
- The right-click menu loses "Reload" and "Back" in a release build. In a debug build the web inspector is on.

**The menus.** Each either is a standard AppKit item or sends the page an A5 event; none does anything to a
rip itself.

| Menu | Items |
|---|---|
| Leadertape | About Leadertape · Settings… ⌘, · Hide, Hide Others, Show All · Quit ⌘Q |
| File | New Rip ⌘N · Open Recording… ⌘O (B6) · Show in Finder ⇧⌘R (only while the success screen is up: A5's `menus`) · Close Window ⌘W |
| Edit | Undo ⌘Z (the `undo` event) · Cut, Copy, Paste, Select All (without these, ⌘C and ⌘V don't work in a web view) |
| View | Show / Hide Sidebar ⌃⌘S · Rips · To Review · Actual Size, Zoom In, Zoom Out · Enter Full Screen |
| Window | Minimize · Zoom · Leadertape (brings the window back) |
| Help | Keyboard Shortcuts (the page's own `?` help) |

The page's other keys (Space, J, K, I, O and the rest on Review) stay the page's.

**Tests:** `mac/check.sh`; the browser suite once more, in WebKit, against the engine the app started (the
check script prints its address); by eye, a list in the pull request: each menu item, each web-view
point above, launch with the engine made to fail (a wrong `PATH`).

**To try:** use the app for a whole rip, with the mouse and with the menus.

**Built (13 December).** The shell is seven short files in `mac/Sources/Leadertape/` (about 1,200 lines with their
comments), `main.swift` saying which is which. As planned, and:
- **The port: 8766, and the theme and sidebar stay in the page.** Moving them into the engine's settings would change
  `leadertape serve` in a browser (the theme is about the
  screen: `theme.ts`), or need a second way of keeping them for the app alone; the theme has to be known before the
  first paint, which the engine's settings aren't; and a rip's EQ, kept while it's switched off, is in the page's
  storage too, so the port would still matter. Instead the port changes less: 8766, else the first free one of
  8767 to 8775, and only with all of those taken any free port. Only one Leadertape can run for each person, so 8766 is
  taken only by something else, and then usually by the same thing each time: the next port is then the same each
  launch too. Another user account on the Mac starts at a port of its own instead (8767 for the second account made:
  B1, issue vinylrip#140), so the two don't move each other.
- **Starting.** The launch screen (the dotted paper and the mark, drawn natively in the page's colours) is there from
  the first moment and goes at the page's `ready`. The microphone is asked for (`AVCaptureDevice.requestAccess`) at
  launch, while the engine starts, and the page waits for the answer, so Record can't be pressed while macOS's
  question is up (B0's second answer). Not on the pretend interface (`LEADERTAPE_FAKE_INPUT`), so `check.sh` never
  puts the question on the screen. Refused, the shell only notes it in its log: the recording is silent, and nothing
  says why (see below: New rip says so now, since "The microphone refused").
- **An engine that didn't start, or stopped:** "Leadertape couldn't start" or "Leadertape stopped", the reason in a
  sentence (stopped before it was ready; stopped; not ready within a minute; couldn't be started at all), the end of
  what that start wrote to `engine.log`, "Try again" (the engine again, behind the launch screen) and "Show the log"
  (`engine.log`, selected in the Finder). A wrong `PATH` can't make it fail, as the plan thought: the shell sets the
  engine's `PATH` itself. A pretend side that isn't there does (`check.sh` launches it so).
- **The window** remembers its size and place; its background, its buttons and the shell's own screens follow
  `themeChanged`, and start the next launch as the page last had them. Full screen sends `window` as it begins and
  ends, and again once the page is ready. The page's `titleBar` (in CSS pixels) is scaled by the page's zoom.
- **The web view:** links elsewhere and new windows open in the browser; a download (and anything the web view can't
  show) asks where to save it, starting in Downloads; `alert`, `confirm` and `prompt` are sheets; the right-click
  menu loses Reload, Back and Forward in a release build. Messages are taken only from the engine's page.
- **The bridge:** every message in `host.ts`. `setAppSwitch` keeps the switch in the app's preferences and the
  values go into `window.leadertapeHost` at each load, for B7 to obey. A message the shell doesn't know is noted,
  and answered with null if it asks, so a page newer than its shell never waits.
- **The menus** are as the table says, but: **Show / Hide Sidebar** is "Toggle Sidebar", as the shell doesn't know
  whether the sidebar is full or collapsed; **Open Recording…** waits for B6; **Help › Keyboard Shortcuts** needed an
  event, `shortcuts` (added to A5's table); and View has Actual Size ⌘0, Zoom In ⌘+ (and ⌘=), Zoom Out ⌘−, the zoom
  remembered. Edit has Redo ⇧⌘Z, AppKit's own. What goes to the page is disabled while the page isn't shown.
- **In the page:** `navigate` leaves the field being typed in first, as ⌘, does in a browser (a field that saves as
  it's left was otherwise taken away unsaved). A test says so; another, that `shortcuts` shows Review's.
- **A launch by `check.sh`** (`LEADERTAPE_SHELL_INFO` set) keeps nothing of the shell's own: not the window's place,
  the switches, the theme or the page's storage, so the person's app is left as it was.
- **`check.sh`** also sees the launch screen come first and go at `ready`, the microphone not asked, the page's theme
  and title bar arrive through the bridge, the window say so when the engine is ended as if it crashed, and a launch
  whose engine can't start say so.
- **The browser suite against the app's engine** wasn't run: the suite starts an engine of its own for each test, with
  its own data and stand-ins, so pointed at the app's it would need to be a different suite. The suite ran in WebKit
  as usual, and the page was opened in WebKit (Playwright) on the engine the app started, by hand: it drew, and its
  pages and the pretend interface were there.
- **Not done here:** what the person sees when the microphone is refused (the recording is silent); B3 to B9.

**The microphone refused (13 December, after B2).** New rip says "Leadertape isn't allowed to record from your
interface." on a line of its own where Record is, in the style of Settings' notifications line but at the size of the
text beside it, with "Ask for permission again"; the words are the page's (`MicrophoneRefused` in `Record.tsx`). The
shell only says what macOS allows: in `window.leadertapeHost.microphone` as the page loads, in answer to `microphone`
(New rip asks as it opens), and as the `microphone` event whenever it changes, checked each time the window becomes key
or the app active, so the line goes by itself once it's allowed in System Settings. `restricted` (not the person's to
allow) has the line without the button; `unasked` has nothing. On the pretend interface the shell says `allowed` and
asks nothing.
- **"Ask for permission again" can have macOS ask again.** A process that isn't root can forget its own answer: on 13
  December, on macOS 27.2.1, as an ordinary user, `/usr/bin/tccutil reset Microphone app.leadertape.tcc-probe-4441be17` (a
  throwaway bundle, registered with LaunchServices and never launched) said "Successfully reset Microphone approval
  status for …" and exited 0. A bundle id LaunchServices doesn't know (or one in a temporary folder) is refused: "No
  such bundle identifier … (OSStatus error -10814.)", exit 64. So the button runs that for the app's own bundle id, and
  when the answer is then "not asked", `AVCaptureDevice.requestAccess` puts the question on the screen again. If the
  reset fails, or macOS still says refused, it opens System Settings › Privacy & Security › Microphone instead. What's
  answered comes back as the `microphone` event. Not tried with a real refusal (that needs the question on the screen):
  by eye, below.
- **By eye:** refuse Leadertape in System Settings › Privacy & Security › Microphone, come back to the app (the line is
  there on New rip); "Ask for permission again" (macOS asks); Allow (the line goes); refuse it there again and allow it
  in System Settings instead (the line goes as the window comes to the front). The pretend app (`--fake-host`) has
  `leadertapeHost.refuseMicrophone()` for the browser.


### B3. Closing, quitting, sleeping

Needs B2.

- **Closing the window doesn't quit.** The app stays in the Dock, and whatever is running carries on. Clicking
  the Dock icon brings the window back where it was.
- **Quitting while something runs asks first**, in the engine's words (a new field of `/api/activity`, the
  sentence ready to show): while recording, "A record is being recorded. Quitting stops the recording and
  keeps what's recorded." with "Keep recording" and "Stop and quit"; while ID'ing tracks or making files, that
  it will be interrupted and can be started again from the rip. Logging out and shutting down ask the same.
- **Quitting stops the engine properly**: asked to stop, given the few seconds it gives itself, then ended.
  No process is left.
- **The Mac doesn't fall asleep by itself** while a recording, an ID or a make is running, and macOS doesn't
  slow the app down for being in the background (one `ProcessInfo` activity, begun and ended on what
  `/api/activity` says). Closing a laptop's lid still sleeps it; the recording then stops as it does when an
  interface goes away. Say so in the README.

**Tests:** by `mac/check.sh`: quit during a pretend recording answers through the alert (the script chooses
"Stop and quit" with a launch argument made for it), the rip is kept, nothing is left running. By eye: the
alert's words; `pmset -g assertions` shows the assertion while recording and not after.

**Built (13 December).** `Quitting.swift` in the shell, and two fields of `/api/activity` in the engine. As planned, and:
- **The engine's words.** `/api/activity` has `busy` (what's running, in a few words: "Recording", "ID'ing tracks",
  "Making files"; null when nothing is) and `quit` (`{heading, text, keep, quit}`, null when quitting loses nothing),
  both from `server/shell.py`. A browser ignores them. Recording: "A record is being recorded." / "Quitting stops the
  recording and keeps what's recorded.", "Keep recording" and "Stop and quit". ID'ing: "ID'ing tracks: <the rip's
  name>" / "Quitting interrupts it. It can be started again from the rip, with “Carry on”.", "Keep ID'ing tracks";
  making files the same with "Making files: …" and "Keep making files". A recording that's been stopped and is being
  saved asks nothing: quitting waits for it, as the engine does.
- **Kept awake by a stream, not by asking.** With `--app`, the engine looks at what's running twice a second (in
  memory, no rips read) and, when it changes, says so on the stdout it already writes the shell's lines to: `{"t":
  "activity", "busy": "Recording"}`. The shell holds one `ProcessInfo` activity (user-initiated, idle system sleep off)
  while `busy` isn't null, named in its words, so `pmset -g assertions` lists `PreventUserIdleSystemSleep named:
  "Recording"` for Leadertape. Polling `/api/activity` from the shell would list every rip every few seconds for as
  long as the app runs, window closed or not, and would itself be slowed by App Nap while nothing runs; the line
  comes at once, napped or not. The question itself is still asked of `/api/activity` as the app quits, so it's
  never stale; if the engine doesn't answer within 3 s, the app quits without asking (the recording is still kept).
- **The question** is a sheet on the window, brought back (and out of the Dock) if it was closed or minimised; an
  app-modal alert if a panel is already open on it. Return is the button that doesn't quit; the other is marked
  destructive. ⌘Q, Quit in the Dock, logging out, shutting down and SIGTERM all ask, through
  `applicationShouldTerminate`. SIGTERM's handler now asks from the run loop, not from the main queue, which isn't
  served while the app waits for the answer.
- **Stopping the engine:** as B2's `Engine.stop` (stdin closed, 8 s, ended, killed), then anything the engine
  started and left running (an ffmpeg making a file goes on to the end of its track) is ended: it's all in the
  engine's process group. After "Stop and quit" during a recording the app is gone in under a second.
- **For `check.sh`** (and only a launch with `LEADERTAPE_SHELL_INFO`): `--answer-quit BUTTON`, once for each question,
  presses that button a second after the question is shown; `--close-window` closes the window once the page has
  drawn. Under `LEADERTAPE_UNSEEN` the question, like the window, is on the screen but transparent and takes no
  focus, so only `--answer-quit` answers it. The shell's info file says what was asked and answered, whether the window is open and what the Mac is kept
  awake for. `check.sh` sees the assertion while recording and gone after, quitting with nothing running ask nothing,
  and then, with the window closed: the recording carrying on, SIGTERM bringing the window back with the plan's
  question, “Keep recording” carrying on recording, SIGTERM again and “Stop and quit” leaving nothing running, the rip
  recorded with what was recorded, and the assertion gone with the app.
- **Not checked by script:** the question while ID'ing or making (the engine's tests check its words), ⌘Q and logging
  out (the same `applicationShouldTerminate` as SIGTERM), a side recorded with the window closed and the Mac left
  alone (B0's sixth question), and whether macOS's App Nap reaches the engine at all: it's a child process, not an app.


### B4. Notifications

Needs B2.

**What:** each `notify` line from the engine becomes a notification from leadertape itself, with its icon.
Clicking one brings the window forward at that rip. macOS is asked for permission the first time one would be
sent, or when "Show system notifications" is switched on, not at first launch. Settings › Notifications shows
the `denied` line of A5 when macOS says no.

**Tests:** by eye, each of the five kinds (pretend interface; a rip made to fail), the click, and permission
refused.

**Built (13 December),** in `mac/Sources/Leadertape/Notifications.swift`, with a few lines in `AppDelegate.swift` and
`Bridge.swift`. As planned, and:
- **The words are the engine's.** Each `notify` line is shown with "Leadertape" as its title (as `osascript` showed it)
  and the line's text as its body, silently (as `osascript`'s were), with the app's own icon, so B9's when it's there.
  Clicking it brings the window forward (out of the Dock, or opened again if it was closed) and sends the page
  `navigate` to `#/rip/<id>`, or `#/rips` when it's about no rip (the test notification). Clicked before the page is
  shown (the launch screen, an engine that stopped), it goes there once the page says `ready`.
- **macOS is asked** the first time a notification would be shown, or when the page asks: `notifications` with
  `"ask"`, which Settings › Notifications sends as "Show system notifications" is switched on, and is answered once
  the person has. So the page learns it went on, not the engine: it's the person's click in the window, the question
  comes up at once, and the `denied` line shows as soon as they say no (macOS's question needn't take the focus
  from the window, so asking again on `focus` might not see it). The switch is on to begin with, so nothing is asked at launch
  unless a notification is sent. One question at a time: notifications that come while it's up wait for the answer,
  and are shown if it's yes. Refused, nothing is shown and the shell's log says why.
- **A launch by `check.sh`** (`LEADERTAPE_SHELL_INFO`) never asks and never shows one: what it would have shown (kind,
  title, body, rip, where clicking goes) is written into the info file as `notified`, and SIGUSR1 acts as a click on
  the last of them (`clicked`, with the page's address after). `check.sh` sends the test notification and records to
  the end of its pretend side (`take_end`), sees both with the engine's words and the right rip, clicks the second
  and sees the page at that rip. Its side is 20 s now, not 40.
- **By eye** (not by a script): each of the five kinds as macOS shows it, a click from Notification Centre, and
  permission refused.


### B5. The menu bar item

Needs B2. There is no mock of this; it's looked at on the Mac by hand before it's called done.

**What:** while a record is being recorded, and the "menu bar" switch is on, a status item: a dot and the time,
`● 07:42`, in the menu bar's own font with fixed-width digits so it doesn't jiggle. Clicking it opens a menu:
the L and R levels as two bars moving at the meters' rate; the status line as the Recording page gives it
("Playing", "Needle up", …); "Stop Recording"; "Open Leadertape". It appears when recording starts and goes when
it ends. It takes the time, levels and status from `/api/record/events` and stops with `/api/record/stop`: the
same stream and the same call the page uses, so the two can't disagree.

**Tests:** a pure function from the stream's lines to what the item shows, tested with `swift test` if B0
found the tools for it, else from `mac/check.sh`; by eye: appears, counts, meters move, Stop stops, with the
window closed throughout.

**Built (13 December),** in `mac/Sources/Leadertape/MenuBar.swift`, with a line or two in `AppDelegate.swift`,
`Engine.swift`, `Switches.swift` and `main.swift`. As planned, and:
- **The words are the engine's.** The status line moved from the page (`STATES` in `Record.tsx`) into the engine:
  `status_line` in `recorder.py`, on each `status` and `messages` of the stream (and `/api/record`): "Waiting for the
  needle", "Lead-in", "Playing", "Between tracks", "Run-out", "Needle up", and "Starting", "Stopping", "Saving the
  recording"; null for a level check. The Recording page shows the same field, so the two can't disagree. The shell
  only formats the time (as the page's clock: rounded to the second, `07:42`, `1:02:03` past an hour) and draws the bars.
- **When it's there:** the engine's `activity` line (B3) says `recording` too, true from a recording's start until it's
  saved. While that's true and the switch is on, the shell follows `/api/record/events` and shows the item from its
  first `snapshot`; otherwise it lets the stream go, so it never keeps a level check on New rip listening once the
  page has left it (the recorder stops a check when no one watches). So the item stays through "Stopping" and
  "Saving the recording", with "Stop Recording" disabled then (as the page's “Stop”), and goes once the recording's
  saved. The switch takes it away, or brings it back, at once.
- **Clicking it opens the menu**, as the plan says, not the window: the status line (greyed, as macOS shows a line
  that isn't a command), the levels, then "Stop Recording" and "Open Leadertape". The levels are the page's meters,
  smaller: −60 to 0 dBFS, the target (−12 to −6) shaded in the page's orange, L and R (M for one channel), redrawn ten
  times a second as the meters come, even while the menu is open. No peak hold or clip lights: the plan asks for two
  bars. "Open Leadertape" brings the window forward (out of the Dock, or open again if it was closed) at the rip being
  recorded. The dot is in the page's orange, as its REC light; the time is in the menu bar's own font with
  fixed-width digits.
- **"Stop Recording"** is `POST /api/record/stop`, the page's call. Release info being typed on the rip is saved by
  the page 0.6 s after the last key, as now; if a Stop from the menu bar ever got there first, the text is still
  kept, and the rip waits for “ID tracks” instead of starting it.
- **Tests:** `swift test` (a test target in `mac/Package.swift`, `mac/Tests/LeadertapeTests`; Xcode's tools on the developer
  Mac run it, and `mac/check.sh` does first) checks what's shown from the stream's lines: the time, the status line,
  the bars, mono, a new take, the stream in pieces. In the engine: the words, and the `activity` line's `recording`.
- **A launch by `check.sh`:** under LEADERTAPE_UNSEEN there's no item in the menu bar at all; what it shows (or would)
  goes into the info file as `menu_bar`, and the `.do` file of B7 can say `press` to press an item of its menu.
  `check.sh` sees: no item with nothing recording, nor while recording with the switch off (and the stream not
  followed); the item at once when switched on, gone and back as it's switched off and on; its time the engine's to
  the second, its status line the engine's, its levels the pretend side's (the right channel steady at −10.5 dBFS,
  the left moving) ten times a second; "Open Leadertape" taking the page to the rip; "Stop Recording" stopping the
  first recording (which is then checked as before), and the item gone once it's saved; and, in the launch that
  closes its window, the item there while it records.
- **By eye** (nothing of it can be seen in a check): the item appears as a recording starts, counts, the meters move
  with the menu open, the status line changes as the needle drops and lifts, "Stop Recording" stops it, "Open
  Leadertape" brings the window back; all with the window closed; the switch in Settings taking it away and back;
  light and dark menu bars.


### B6. Files from Finder, the Dock and the window

Needs B2, A3. Builds on B0's answers 11 and 12.

- **Progress on the Dock icon** while ID'ing tracks or making files, when its switch is on: a bar under the
  icon, from the fraction `/api/activity` gives for what's running (extend the activity answer if the
  fraction isn't in it), gone when it's done. No badge.
- **A recording dropped on the window or the Dock icon, chosen with "Choose a file…", opened with File › Open
  Recording…, or opened from Finder with "Open With"** becomes a rip of the file where it is: the shell hands
  its path to `inbox/local` (A3) and sends the page to the new rip. Nothing is copied. The app says it can open
  WAV, AIFF, FLAC and MP3 (`CFBundleDocumentTypes`, as an alternate, so it doesn't take those files over from
  the Music app).
- **The window's drop**: the shell takes a drop of audio files itself (B0's twelfth answer) and lets anything
  else through to the page. While a recording is dragged over the window, the page still shows its drop
  target: the shell tells it, or lets the drag events through and keeps only the drop.
- **"Locate…"** opens the file panel at the folder the recording was in (`chooseFile("locate")`).

**Tests:** `mac/check.sh` opens a file with `open -a` and sees a rip of it at its own path; by eye: the Dock
bar during a make, a drop on the icon, a drop on the window, a cover image still dropped on the cover,
"Locate…" after moving a recording in Finder.

**Built (13 December),** in `mac/Sources/Leadertape/Finder.swift` and `Dock.swift`, with a few lines in the shell's
other files, `CFBundleDocumentTypes` in `Info.plist.in`, and in the engine and the page. As planned, and:
- **The Dock's bar** comes from the engine, as everything about rips: `/api/activity` has `progress` (0 to 1, null while
  no rip is running), and so does the `activity` line the shell already follows (B3), which now also goes as it
  changes by a hundredth (`shell.progress`). A make goes by its tracks (`overall`, as the page's bar); an ID by its
  steps, each an equal part (`shell.ANALYSE_STEPS`) and how far through the one it's on. A recording has no bar: it has
  no end to go by, and the menu bar item is its. The bar is the page's own (`ProgressBar`): orange upright stripes in a
  hairline box, drawn across the foot of the icon. "Show progress on the Dock icon" (B7's switch) takes it away and
  brings it back at once.
- **Opened from the Finder, the Dock, or File › Open Recording… ⌘O** (now in the File menu, its panel taking several):
  `application(_:open:)`, which hands each path to `inbox/local` with the shell's token, one at a time, and sends the
  page to the last rip. Opened before the page is shown (Leadertape started by opening a file), it waits for the page.
  A file that's a rip already goes to that rip, as a document opened again goes to its window: `inbox/local` takes
  `open_its_rip` for it (only the shell sends it; "Choose a file" still says it's a rip already). What the engine
  refuses is an alert on the window in its words, with "Open System Settings" (Files and Folders) when the answer says
  `refused` (B8's folder macOS guards). The document types are WAV, AIFF, FLAC and MP3, role Viewer, `LSHandlerRank`
  Alternate: Leadertape is in "Open With" and takes them on its Dock icon, and opens nothing by default.
- **The window's drop: the page takes it, and asks where it came from.** The plan left this open ("the shell tells it,
  or lets the drag events through and keeps only the drop"). Neither: the web view lets the whole drop through, as in a
  browser, and keeps the dropped files' paths as it does (`performDragOperation`); the page, given a recording, asks
  for them (`dropped`, A5's table) and makes the rip with `ripWhereItIs`, the same call as "Choose a file". So a
  recording is dropped where the page shows it can be, New rip, as in a browser, and the release info in the box goes
  with it, and a cover still reaches the cover. Elsewhere on the window the
  page doesn't take a drop, so neither does the app (the Dock icon takes one anywhere). If the shell has no path for
  it, the page says "Leadertape couldn't tell where “…” was dropped from. Use “Choose a file” instead." In the app New
  rip says "The file stays where it is and opens as a rip.", not that it's copied.
- **Show in Finder is the shell's.** Under `--app` the engine doesn't run `open -R`: it sends `{"t": "reveal", "path"}`
  (`create_app`'s `show_in_finder`), and the shell shows the file selected. So does "Show the log". File › Show in
  Finder (B2) and the success screen's paths go that way, and a launch for a check notes the file instead of opening a
  Finder window. `--fake-host` and a browser are as before.
- **"Locate…"** was A3's and B2's already: `chooseFile("locate")` opens the panel at the folder the recording was in.
- **For `check.sh`**, SIGUSR2's `.do` (B7) also takes `open` (paths, opened as from the Finder, without LaunchServices),
  `drop` (paths kept as if dropped on the window) and `menu` (an item chosen, if it can be now); the info file has
  `finder`: each file opened and its rip or refusal, the Dock's bar (`dock`: what it shows, how often it came, each
  value), what the page was told was dropped, and what would have been shown in the Finder. `check.sh` opens a
  recording of the person's own that way and again with `open -a` (its rip both times, one app running), is refused a
  .wav that isn't one, drops one on New rip, ID's the first one's tracks with the Dock switch off (no bar), on (the bar
  at once), off (gone at once) and on, sees it gone when they're ID'd, makes the files (the bar comes and goes), finds
  File › Show in Finder disabled before and chosen on the success screen, and sees nothing copied. Every launch's
  engine is given a proxy that nothing listens on, so no lookup reaches the network: ID'ing then takes a few seconds,
  which is what lets the switch be seen working while it runs.
- **Tests:** the engine's (`progress`, the activity line, `open_its_rip`, the reveal handed over) and one browser test
  (a drop on New rip in the pretend app: refused when the app can't say where, a rip where it is when it can). Three
  tests' words changed: the activity line and `/api/activity` now carry `progress` (`test_serve.py`, `test_record.py`).
- **By eye only:** the bar on the Dock icon during an ID and a make, light and dark, and the switch; "Open With ›
  Leadertape" on a WAV, AIFF, FLAC and MP3 in the Finder, with Leadertape closed and open; files dropped on the Dock
  icon (several at once: the page at the last); File › Open Recording…; a recording dragged over the window (New rip's
  drop target) and dropped there, with release info in the box; a cover image dropped on a release's cover; a
  recording dropped on another page (refused); File › Show in Finder and the success screen's paths (the Finder comes
  forward, the file selected); a file in a folder macOS refused, opened from the Finder (the alert, "Open System
  Settings").


### B7. The app's switches

Needs B2.

**What:** `setAppSwitch` and the values in `window.leadertapeHost` become real. "Menu bar" and "Dock progress"
are kept in the app's own preferences and obeyed by B5 and B6. A third switch, "Check for updates automatically", is
added to the page's list (`AppSwitch` in `host.ts`) for C2 to obey.

**No "Open Leadertape at login".** It was planned here, and built (registering the app with `SMAppService` and
showing what macOS said), then removed by decision on 13 December 2026: "there is no need for it and can only
complicate things." Don't add it back.

**Tests:** by eye, each switch.

**Built (13 December),** in `mac/Sources/Leadertape/Switches.swift`, with a few lines in `AppDelegate.swift`,
`Bridge.swift` and `WebView.swift`. As planned, and:
- **For B5, B6 and C2:** `appSwitches[.menuBar]` (`.dockProgress`, `.checkForUpdates`) says whether a switch is on,
  and `appSwitches.observe(.menuBar) { on in … }` hears it change; `appSwitches.chosen(.checkForUpdates)` is nil
  until the person has switched it. They're kept in the app's preferences (`Kept["Switches"]`, as before) by the
  page's names, with their defaults in Swift (`AppSwitch.byDefault`) as in `APP_SWITCHES`: the shell gives the page
  every value as it loads, so in the app the page's defaults never apply. Nothing obeys them yet.
- **"Check for updates automatically"** is in Settings › General › The app under "Updates", **on** until it's switched
  off, as C2 plans it: an update carries the fixes, and Mac apps check unless told not to. It isn't kept until it's
  switched, so C2 can still ask once, early on, as Mac apps do (Sparkle's question), only of someone who hasn't chosen.
- **Open at login, removed:** the switch, the `loginItem` and `openLoginItems` messages and the `loginItem` event are
  gone from both sides of the bridge. An `open_at_login` that an earlier build kept in the app's preferences is
  dropped at launch, and never given to the page.
- **The script put in the page is put again whenever a switch changes**, so a page loaded again (a reload, the web
  view's process ended) has them as they are, not as at launch.
- **A launch by `check.sh`:** for the check, SIGUSR2 has the shell run the JavaScript in `<info file>.do` in the page,
  its result into the info file. So `check.sh` switches the switches in the real page, as a person would, and sees:
  the defaults given to the page and shown; the menu bar and updates off, kept, and heard by an observer; the page
  loaded again with the switches as left; and the next launch beginning with the defaults.
- **By eye only:** each switch in Settings › General › The app, light and dark.


### B8. Choosing the folders

Needs B2, A3.

**What:** `chooseFolder` opens the Mac's folder panel at the current folder, with "New Folder" allowed, and
answers with the path. It serves both of the Files pane's folders (recordings, and the files made). If the chosen folder is one macOS guards (Desktop, Documents, a removable drive), the
permission question comes up in Leadertape's name at the first recording or make there; check that it does and
that refusing it gives Settings' plain sentence about the folder, not a stack of errors.

**Tests:** by eye: Music, an external drive, Documents refused.

**Built (13 December).** `chooseFolder` was B2's, and does what's above for both folders ("Change…" beside each in
Settings › Files): the panel at the folder that's set (or the nearest one there is), "New Folder" allowed, answered
with the path, which is checked and saved as a typed one is. What's new is the folder refused:
- **One sentence, wherever it's met.** A refusal is a `PermissionError`: EPERM from macOS, for a folder it guards that
  the person said no to (and on Python 3.13 even asking whether a file is there raises it), or EACCES from the folder's
  own permissions; both are said the same way, by `folders.NotAllowed`: "Leadertape isn't allowed to use Documents ›
  Vinyl." Then, in the app (`--app`, and `--fake-host`), "Allow it in System Settings › Privacy & Security › Files and
  Folders, or choose another folder." (in Settings › Files), "…, or choose another in Settings › Files." (elsewhere), or
  only the first part, for a folder that isn't one of the two (a recording used where it is). In a browser, without
  the System Settings part: there it's the terminal macOS asks about, not Leadertape. A folder given by `--folder` or
  `--out` has no "choose another".
- **Where it lands:** Settings › Files under the folder, for one chosen or typed, and for the one that's set (asked of
  the engine, `GET /api/settings/folders`, as the pane opens and each time the window comes back to the front, so the
  line goes by itself once it's allowed; nothing is made by asking); Record, and the recording's error if the recorder
  meets it; an upload; "Make files", and a make that meets it on the way (the rip fails with the sentence, no
  traceback in its log); a rip whose recording is in a folder refused (the rip says so, not "Can't find", and so do
  ID'ing its tracks, playing it and its details; allowed again, it's read as before); a recording used where it is or
  located there; the cue sheet beside a recording (a warning in the report, as before, in the sentence). Any other
  request that meets one answers with the sentence about the folder (an exception handler), not a 500. A made rip's
  review and success screen still show with the files' folder refused (a file that can't be looked at is as one
  that's gone). And the engine starts with its Recordings folder refused (it didn't: looking for a take left over
  there raised).
- **"Open System Settings"** beside the sentence, in the app only, in Settings › Files and on the rip: the bridge's
  `openFilesAndFoldersSettings` (System Settings at Privacy & Security › Files and Folders), as
  `openNotificationSettings`. The page decides when, from the API's `refused` (a 400's body) or the rip's `not_allowed`.
- **When macOS asks** isn't known without the real thing: checking a folder chosen in Settings writes a file there,
  which is what would have macOS ask, so it may be then rather than at the first recording or make. By eye, below.
- **Tests:** `tests/test_refused.py` (each place above, in the app and in a browser, a folder's permissions standing in
  for macOS: `chmod 000` or `500`, put back after), five browser tests, and `check.sh`: the app's Recordings folder made
  unwritable, Settings › Files and Record give the sentence with System Settings, nothing is recorded, and the log has
  no traceback. One test's words changed with this: the folder that can't be written to in `test_server.py` now
  expects the whole sentence.
- **By eye**, not by a script (it needs macOS's question on the screen): Music (nothing asked); an external drive
  (asked, as a removable volume, at the first check or recording); Documents › Vinyl chosen, refused (Settings, Record
  and Make files say the sentence, "Open System Settings" opens Files and Folders), then allowed there (back in the
  app, the line goes; a rip whose recording is there plays again).


### B9. The icon and About

Needs B2.

**What:** an app icon made from the page's mark by a script (`mac/icon/`: one SVG in, the `.icns` out; since
redone as an Icon Composer document, below), in the shape macOS icons take. The SVG may be redrawn; the script stays. "About Leadertape": the version, one line of
what it is, and "Acknowledgements", which opens the bundled licences.

**To try:** see Leadertape in the Dock, in ⌘-Tab and in Finder under its own face.

**Built (13 December).** As planned, and:
- **The icon** (`mac/icon/Leadertape.svg`) is the mark on a piece of the page's paper (its colour and its dots), on
  Apple's icon grid: the 1024 canvas, the plate 824 square in its middle, with continuous corners of radius 185.4,
  and a soft shadow under it. The mark's 16 units are 32 px each, centred, so its squares fall on whole pixels at
  32 px and up; at 16 px (Finder's list on a screen that isn't Retina) its three bars run together.
- **How it's drawn:** `mac/icon/make.sh` runs `render.swift`, which draws the SVG with macOS's own SVG renderer
  (`NSImage`, the one Finder and Quick Look use: `sips` draws with it too), each of the ten sizes from the SVG
  itself, and then `iconutil`. Nothing from Homebrew or PyPI. Drawn without its shadow, the 1024 is WebKit's to
  within 1/255 (checked with Playwright). That renderer draws no SVG filters and no `rgb(… / …)` colours, so the
  shadow is drawn by `render.swift`, and an SVG with either is refused rather than drawn wrong.
- **Made on each build**, not committed: it takes about a second, and the SVG stays the one thing to redraw, with no
  `.icns` to forget to make again. `build.sh` puts it in `Contents/Resources`; `CFBundleIconFile` names it. The
  PNGs are left in `mac/build/icon/Leadertape.iconset` to look at.
- **About Leadertape** is AppKit's own panel: the icon, "Version 0.1.0 (100)" (the build number, B1), the
  copyright, then "Rip vinyl into tagged tracks." and "Acknowledgements", a link that opens
  `Contents/Resources/licences` (with its `README.txt`) in Finder (`About.swift`).
- **`check.sh`** also sees the icon Info.plist names in the bundle, with all ten sizes, and the licences there.
- **By eye only:** the Dock, ⌘-Tab, Finder, the About panel and its link.

**Redone the same day: bigger, and with Liquid Glass.** In the Dock the mark looked small beside other round marks.
Measured on macOS 27.2, as the Dock draws them (`NSWorkspace`, 1024 px): every icon's plate is the same 824 square,
and the round marks on it (Chrome, Safari, Spotify, Photos, OBS, Mixed In Key) are 0.75 to 0.85 of its width, most
of them 0.80. Leadertape's was 0.54. So:
- **The mark is 0.77 of the plate** (units of 56 on the .icon's 1024, the mark itself 784 wide), with the others.
  Its squares no longer fall on whole pixels: with Liquid Glass, macOS draws the icon from its layers at any size,
  so nothing can be lined up with them.
- **The icon is an Icon Composer document**, `mac/icon/Leadertape.icon` (Apple's format since macOS 26, and what
  the HIG asks for): the paper as its background (`#f2f2f0`, `#161616` in Dark), and three layers, front to back:
  the label (the orange, a group of its own with a shadow of its own colour), the record and its bars (ink), and the
  dots (no glass). Dark has the page's dark colours; clear and tinted have the record white and the label light grey
  (made from black ink, they came out as faint outlines). Open it in Icon Composer (Xcode › Open Developer Tool) to
  change the glass; the SVGs and `icon.json` can be edited by hand too. The SVGs are 1024 square: the .icon's
  canvas is the plate itself, which the system masks to its shape (the shape mustn't be drawn in).
- **How it's made:** with Xcode 26 or later, `make.sh` compiles it with `actool` into `Assets.car` (what macOS 26
  and later draw it from, in each appearance; `CFBundleIconName` names it) and `Leadertape.icns`, Xcode's drawing of
  it for macOS 14 and 15 (16 to 256 px, as Xcode makes it), and draws previews of each appearance with Icon
  Composer's `ictool` into `mac/build/icon/previews`. With only the Command Line Tools, or `LEADERTAPE_FLAT_ICON=1`,
  `render.swift` draws the same document flat, as before (the background and the layers' SVGs on the 824 plate,
  cut to its corners, its shadow), and `iconutil` makes the `.icns`: the build still needs nothing more.
- **`check.sh`**, when there's an `Assets.car`, sees the icon `CFBundleIconName` names in it, with its glass and its
  pictures, and the `.icns` from 16 to 256 px; without, the `.icns` from 16 to 1024 px, as before.


### C1. Signing and handing it over

Needs everything in B. The app is for other people too (decided 11 December), so this is the full
road.

**Needed first:** membership of the Apple Developer Program (99 US dollars a year, and Apple can take a
day or two to approve it), a "Developer ID Application" certificate in the keychain, made from the **G2 Sub-CA**
(issue vinylrip#137), a notarisation profile stored with `notarytool store-credentials`, and the domain (section 7). Applied
for on 13 December; the domain is bought. The scripts work signed ad hoc until then, and with the certificate by
setting two names (step 4).

Once Apple has approved the membership, on this Mac:

1. **Ask for the certificate.** In Keychain Access: Keychain Access › Certificate Assistant › Request a Certificate
   From a Certificate Authority. Your email, a name (say "Leadertape Developer ID"), "Saved to disk". This makes the
   certificate's private key in the login keychain, and a `.certSigningRequest` file.
2. **Make it, from the G2 Sub-CA.** At developer.apple.com › Account › Certificates, IDs & Profiles › Certificates, the
   "+": "Developer ID Application", Continue. The form asks which Developer ID Certificate Authority: choose **G2
   Sub-CA** (Xcode 11.4.1 or later). The other one, the "Previous Sub-CA", expires on 1 February 2027, and may make a
   certificate that expires with it. Give it the `.certSigningRequest`, and download the certificate (a `.cer`).
3. **Put it in the keychain.** Double-click the `.cer`: it joins its private key in the login keychain. If the next
   step doesn't list it, the G2 intermediate is missing: download "Developer ID - G2" from
   apple.com/certificateauthority and double-click it too. Then, in Terminal, `security find-identity -v -p
   codesigning` lists `Developer ID Application: <your name> (<team ID>)`. That's the identity's name.
4. **Name it for the scripts.** In `~/.zshrc` (never in the repo):

   ```
   export LEADERTAPE_SIGN_IDENTITY="Developer ID Application: <your name> (<team ID>)"
   export LEADERTAPE_NOTARY_PROFILE=leadertape-notary
   ```

   These are only names: the certificate and the password stay in the keychain. Open a new Terminal window.
5. **A password for notarising.** At account.apple.com › Sign-In and Security › App-Specific Passwords, make one
   called "notarytool", and copy it. (Changing the Apple Account's own password revokes it: then make a new one and do
   step 6 again.)
6. **Store the notarisation profile.** The team ID is the one in brackets in step 3 (also under Membership details at
   developer.apple.com):

   ```
   xcrun notarytool store-credentials leadertape-notary --apple-id <your Apple Account email> --team-id <team ID>
   ```

   It asks for the app-specific password (typed there, it stays out of the shell's history), checks it with Apple,
   and keeps it in the login keychain as `leadertape-notary`.
7. **Try it.** `mac/check.sh`, which builds signed now, as the identity is set: the first signed build ever (B1's
   "not tried yet"). The first time, macOS asks whether `codesign` may use the key: “Always Allow”, with the Mac's
   password. Then `mac/install.sh` and open `/Applications/Leadertape.app`: macOS asks for the microphone; install
   again, and it shouldn't. Then `mac/release.sh`, from a checkout of `main` with nothing uncommitted.
8. **Keep a copy.** In Keychain Access, the certificate with its key, exported as a `.p12` with a password, kept
   somewhere other than this Mac.

**What:** `mac/release.sh`: build (B1), sign inside out with the Developer ID and the hardened runtime, make a
disk image with the app and a shortcut to Applications, send it to Apple to be notarised, staple the answer
on, and check the result the way a downloaded copy is checked (`spctl`, and opening it on a second user
account, with the first account's Leadertape open and with it quit). The version comes from `pyproject.toml`; the script refuses a version that has been released before.

**The build number** (B1: made from the version, 0.1.0 is 100) must be higher than every one already in the feed,
or Sparkle never offers the update (C2). Before it builds anything, `release.sh` runs

    mac/build-number.sh check appcast.xml    # the feed as published; or a number: mac/build-number.sh check 100

which says "Build 200 (0.2.0) is higher than 100, the newest in appcast.xml." and exits 0, or exits 1 saying why
not ("build 100 (0.1.0) isn't higher than 100, the newest in appcast.xml: raise the version in pyproject.toml"),
and `release.sh` stops. The feed's builds are each entry's `sparkle:version` (an element, as Sparkle 2 writes it, or
an attribute of the enclosure); a feed it can't read, or an entry without a whole number there, is refused too. A
missing file is refused, so a wrong path can't pass: before the first release, there's no feed, and the check is
`mac/build-number.sh check 0`. The same check stands in for "a version released before", as the number is made from
the version.

**While developing:** `mac/install.sh` builds, signs with the same identity and copies to `/Applications`. Not
ad hoc: an ad-hoc signature changes with every build, and macOS then forgets the microphone permission.

**Built (13 December), and done with the Developer ID (14 December, issue vinylrip#162).** Both scripts were made and tried
signed ad hoc first. On 14 December, with the Developer ID certificate (G2) and notarisation profile: builds signed with it keep
the microphone permission from one install to the next; the first `release.sh` was notarised (about 30 minutes, Apple's
first for the account), stapled, and accepted by Gatekeeper as "Notarized Developer ID"; and on a second account the
disk image, downloaded from the web, opened with only macOS's "downloaded from the Internet" question, asked for the
microphone, made a whole rip, showed its "Move Leadertape into Applications" sheet, and ran alongside the first
account's Leadertape. That test's tag was deleted: no release has been published.
- **`mac/release.sh`** takes its names from `LEADERTAPE_SIGN_IDENTITY` and `LEADERTAPE_NOTARY_PROFILE`, and puts the
  disk image in `dist/` (or `LEADERTAPE_RELEASE_DIR`). A release is the tag `v<version>`, made by the script once
  the image is notarised and checked, to be pushed by hand; a version tagged here or on origin is refused before
  anything is built, and so is a release with changes not committed. `mac/build.sh` builds and signs, as B1 does;
  then every program and library in the app is checked for the hardened runtime, and with an identity for a
  secure timestamp and a Developer ID. The build number (vinylrip#136) must be higher than the last release's: the newest in
  the appcast when `LEADERTAPE_APPCAST` names it (C2), and until then the newest tag `v<version>`, here or on origin. Then the disk image, signed as the app is, notarised (`notarytool submit --wait`, and
  Apple's log when it's refused), stapled, and checked as a download: a copy marked as a browser marks one, opened
  by Gatekeeper (`spctl -a -t open --context context:primary-signature`), mounted, and the app on it assessed
  (`spctl -a -vv`) and verified (`codesign --verify --deep --strict`).
- **Without the names** it makes `Leadertape-<version>-ad-hoc.dmg` (or `…-not-notarised.dmg`, with an identity and
  no profile), checked the same way but for Gatekeeper's verdict, which is only said, and not tagged. It ends:
  "NOT FOR HANDING OUT. This disk image is signed ad hoc and not notarised, so macOS on any other Mac refuses to open
  what's in it."
- **The disk image** opens in a plain window, 560 × 360 points (tall enough that a Finder set to show its path bar and status bar doesn't cover the names): Leadertape on the left and Applications on the right,
  large icons (128 points), no background picture (the Finder's own, light or dark), no toolbar, sidebar or status
  bar. Volume name "Leadertape", the disk's usual icon. Compressed with LZMA (`ULMO`, macOS 10.15 on): 54 MB, where
  the usual LZFSE is 71; it's read-only by being compressed. Made by dmgbuild, pinned by hash and kept in
  `mac/.cache`, which writes the window's `.DS_Store` itself: no Finder, no AppleScript. The app's ".app" isn't
  hidden on it: the Finder hides it anyway, and hiding it marks the app in a way `codesign --strict` refuses. The
  window's layout is checked in its `.DS_Store`, not yet by eye.
- **`mac/install.sh`** builds signed with `LEADERTAPE_SIGN_IDENTITY` and replaces `/Applications/Leadertape.app` (or
  the one in `LEADERTAPE_INSTALL_DIR`), copying beside it first so a copy cut short leaves the old one. Without the
  identity it refuses ("Signed ad hoc, each build is a new app to macOS, which then asks for the microphone again."),
  unless told `--ad-hoc`. It refuses too while that Leadertape is running.
- **Tests:** `tests/test_release.py` (slow, about two minutes), in a copy of the checkout in a temporary folder: the
  ad-hoc image mounts read-only with Leadertape and the shortcut, the app verifies, nothing is tagged; a version
  tagged here, then only on origin, is refused before building; `install.sh` refuses without an identity, or with one
  that isn't in the keychain, and with `--ad-hoc` replaces what's in a temporary folder.
- **Found on the way:** check.sh's update test signed its copies ad hoc over a Developer ID build (vinylrip#173), and the
  disk image's window was too short for a Finder showing its path bar and status bar (vinylrip#174).

**Before the first copy leaves:**
- **The repo is public** (decided 12 December: it will be by the time anyone else uses the app). The app
  bundles mutagen, so the app is GPL and its source must be there for whoever has a copy; a public repo does
  that with nothing more. Issue vinylrip#86 (the personal email address in the commit history) is settled first.
- The bundled licences of B1 complete, and the source that goes with each release (B1, step 5).
- `experiments/` removed (issue vinylrip#103).
- The README's setup rewritten around the app, with the command line as the second way in: where the app
  keeps things (A3), what it asks permission for and why, what closing the window and the lid do (B3).

**Tests:** on a second user account on the Mac (a clean one, no Homebrew, no Python): download the disk image
through a browser, install, first launch with no warning from macOS beyond "downloaded from the internet", the
microphone question, one whole rip. Twice: with the first account's Leadertape quit, and with it open (switched to
the second account with fast user switching, the first's window still open; issue vinylrip#140). With it open, the second
account's opens all the same, on a port of its own (`engine ready on port 8767` in its `shell.log`, 8766 in the
first's); recording from the same interface works in both, each rip only in its own account's Rips; quitting one
leaves the other running. And in either account, a second copy (the app dragged to the Desktop as well, and that one
opened with a recording) brings the Leadertape already open forward with the recording as its rip, and leaves no
second Leadertape in the Dock. And, with a real signed copy downloaded through a browser (so it's quarantined),
the two places it can't be updated from (issue vinylrip#135, built before C1: below):
- **Opened straight from the disk image**, without dragging it out: the sheet "Move Leadertape into Applications",
  "It's running from the disk image, where it can't be updated. …", before the microphone's question.
  `shell.log` says where it ran from (`running from /private/var/folders/…/AppTranslocation/…`, and that it was
  opened from `/Volumes/Leadertape/Leadertape.app`: macOS said where, which no script can check). “Quit and open
  Applications” opens Applications and shows Leadertape on the disk image in the Finder, and quits; dragged across and
  opened from Applications, nothing is asked.
- **Unzipped and opened in Downloads** (the app zipped with `ditto -c -k --keepParent`, downloaded through a browser
  and double-clicked where it landed): "Opened in Downloads, it's run by macOS from a hidden copy that can't be
  updated. …". “Quit and open Applications” shows the Leadertape in Downloads, not the hidden copy; dragged into
  Applications in the Finder and opened from there, nothing is asked, then or at the next launch (the Finder's move
  is what stops macOS hiding it).
- **“Not now”** on either: the app carries on as usual, and asks again at the next launch.

**Opened where it can't be updated (issue vinylrip#135, 13 December, before C1).** Opened straight from the disk image, or
where it was downloaded, macOS runs the app from a hidden, randomised, read-only copy (App Translocation), on every
launch until it's moved in the Finder, and an update can't reach it there; so the check is in the first copy, as
Sparkle is. At launch, before the engine starts or the microphone is asked for, the shell (`Applications.swift`)
looks at where it runs from: under `/AppTranslocation/`, or on a read-only volume (a disk image). There, a sheet on
the launch screen, in the shell's words: **"Move Leadertape into Applications"**, then "It's running from the disk
image, where it can't be updated." or "Opened in Downloads, it's run by macOS from a hidden copy that can't be
updated." (the folder where macOS says it was opened, written as the page writes one; "Opened where it was
downloaded" when it doesn't say), then "Quit, drag Leadertape into Applications and open it from there."
**“Quit and open Applications”** (Return) opens Applications in the Finder, shows the Leadertape that was opened
(not the hidden copy) and quits; **“Not now”** (Escape) carries on from there.
- **It asks; it doesn't move itself, as LetsMove did.** A copy macOS stops hiding is one the Finder moved: moved by
  the app, it keeps its quarantine and is hidden again at the next launch, unless the app takes its own quarantine
  off. Replacing an older Leadertape in Applications needs macOS's "App Management" permission, and an Applications
  that isn't this user's to write to needs an administrator. The Finder already does all of it, asking where it has
  to, and the disk image shows Applications beside Leadertape. It would have been the most delicate code in the shell,
  for a drag made once.
- **Where macOS says it was opened** comes from `SecTranslocateCreateOriginalPathForURL`, which Security.framework has
  but doesn't publish, looked up as the app runs; without it, only the words and what's shown are less precise.
- **Tests:** `swift test` feeds the detection paths (a hidden copy, of Downloads or of the disk image; a read-only
  volume; /Applications, ~/Applications, Downloads not hidden, a build in `dist/`, which mustn't ask) and checks the
  words. `check.sh` sees no launch from `dist/` ask, then two launches pretend (`--pretend-at`, `--pretend-from`): on
  a disk image it makes and mounts read-only, the sheet before the engine starts, “Not now” carrying on to the page;
  a hidden copy of a Downloads folder, “Quit and open Applications” quitting with the engine never started, noting
  Applications and that Downloads' Leadertape as what it would show. A real one is by hand, above.


### C2. Updates

Needs C1, and B0's tenth answer.

**Needed first: the key updates are signed with.** Made once, on this Mac, and never again: every copy
handed out trusts only this key's signature, for good.

**Made on 14 December 2026:** the public half is in `mac/sparkle-public-key.txt`, the private half in the login
keychain (account "leadertape"), backed up in Passwords as step 3 says.

1. **Make it.** In Terminal, from the checkout:

   ```
   "$(mac/sparkle.sh)/bin/generate_keys" --account leadertape
   ```

   (`mac/sparkle.sh` fetches Sparkle's tools, pinned by their hash, into `mac/.cache`, and prints where.) It makes an
   EdDSA key, keeps its private half in the login keychain under the name "leadertape" (macOS may ask whether
   `generate_keys` may save it: allow it), and prints the public half, a line of base64 inside an `<string>`. Run
   again, it makes nothing new: it prints the same public half.
2. **Commit the public half.** Put that line of base64, alone, at the end of `mac/sparkle-public-key.txt`, under its
   comments, and commit it. It isn't a secret: every copy carries it, in Info.plist (`SUPublicEDKey`). From then on
   every build has it (`mac/build.sh` says "updates signed with the release key"), and `mac/release.sh` can make a release.
3. **Back up the private half**, today, before anything is released:

   ```
   "$(mac/sparkle.sh)/bin/generate_keys" --account leadertape -x ~/Desktop/leadertape-updates-key.txt
   ```

   That file holds the private key itself (one line of base64). Copy its line into the password manager, as a secure
   note named "Leadertape updates key (Sparkle EdDSA, account leadertape)", then delete the file and empty the Trash.
   On a new Mac, `generate_keys --account leadertape -f <a file with that line>` puts it back in the keychain.
4. **What losing it means:** no copy already handed out could be updated again. Each trusts only an update signed
   with this key, in a feed signed with it too; a new key would only reach people who download Leadertape again by
   hand, and nothing in their copy would tell them to. (Sparkle has a way round for apps signed with a Developer ID,
   "key rotation", but the signed feed Leadertape asks for needs the old key too: don't count on it.) What leaking it
   means: someone who also had the Developer ID, or the feed, could offer an update every copy takes. So it's never
   in the repo, never in a file left on disk, and never on GitHub.

Until it's there, builds use a throwaway key made in `mac/.cache` (as the tests do), and `mac/release.sh` refuses to
make a release: "there's no key for updates in mac/sparkle-public-key.txt yet, …".

**What a person sees:** Leadertape checks once a day and at launch. When there's a newer version: a window with
what's new and "Install Update"; it downloads, checks the download, replaces the app and reopens it. "Check for
Updates…" in the Leadertape menu, and in Settings › General › The app a switch, "Check for updates
automatically" (on). It asks once, early on, whether to check automatically, as Mac apps do.

**How:** Sparkle 2, the library most Mac apps outside the App Store use for this.
- An update is trusted only if it carries two signatures: Apple's (the Developer ID, C1) and Sparkle's own
  (an EdDSA key; the private half lives in the login keychain and is never in the repo, the public half in
  `Info.plist`). Losing the private key means no installed copy can be updated again: back it up.
- `mac/release.sh` grows: after notarising, sign the disk image for Sparkle, add an entry to the feed (the
  "appcast": version, date, the oldest macOS, what's new, the download's address and signature), and publish
  both. Before any of it, it fetches the published feed and refuses a build number that isn't higher than every
  one in it (`mac/build-number.sh check appcast.xml`, C1). Each entry's `sparkle:version` is the app's
  `CFBundleVersion` (`mac/build-number.sh`), and `sparkle:shortVersionString` its version: Sparkle compares the
  first, and shows the second.
- **Where they're published** (decided 12 December; the feed's place on 14 December): the disk images as the
  public repo's GitHub releases; the feed served at `https://leadertape.app/appcast.xml` by a Cloudflare Worker
  (leadertape.app is on Cloudflare), which also counts each day's checks for each version, by the version in
  Sparkle's request (issue vinylrip#166). Only the feed's address is written into every copy (each entry in the feed carries
  its own download address), and it must stay the same for good.
- What's new comes from a `CHANGELOG.md` kept in the repo, the newest entry shown in the update window.

**Never update in the middle of something.** While a record is being recorded, tracks are being ID'd or files
are being made, an update that's ready waits, and "Install Update" says why. The shell asks the engine
(`/api/activity`), as B3 does before quitting. A check that finds one mid-recording shows nothing until the
recording has stopped.

**The engine's data across versions** (done, 13 December). A newer app opens an older version's rips and settings;
an older app that meets newer data says so and stops, instead of guessing. `migrate.py` does both, for a rip's
`job.json` and `plan.json` and for `settings.json`, and `test_migrate.py` holds it to that each way, on a fixture of
every version (`tests/fixtures/`):
- **A rip a newer Leadertape saved** isn't listed. Under the title bar: "A rip was saved by a newer version of
  Leadertape, so this one leaves it out. Update Leadertape to open it." (or "3 rips were…"). Opened by its address,
  or a rip whose plan alone is newer: "This rip was saved by a newer version of Leadertape. Update Leadertape to open
  it." Every action on it is refused with the same words, and nothing in its folder changes, even for one left
  running. Before, the engine didn't start at all with one in its folder. Deleting another rip of the same
  recording leaves the recording, as the newer rip might use it.
- **Settings have a version**: 1, which is also what settings without one are (every file before 13 December): those
  read exactly as they did. A newer Leadertape's settings aren't used, nor changed: the defaults are, and under the
  title bar, "Settings were saved by a newer version of Leadertape, so this one goes by its defaults and leaves them
  as they are. Update Leadertape to use them." A change in Settings is refused ("…so this one can't change them.
  Update Leadertape to change them."), and Record doesn't remember the input in them. The Discogs token, kept apart
  in `.env`, can still be changed. They're written all at once now (a write cut short leaves the old ones).
- **Settings that can't be read** (cut short, not settings, a value that isn't one) were passed over for the
  defaults without a word, and written over at the next change. Now: "Leadertape can't read its settings, so it
  goes by its defaults, and keeps the file (Library › Application Support › Leadertape › settings.json) as it is.
  Changing a setting starts new ones, with the old file kept beside them as “settings (unreadable).json”." A change
  in Settings does just that.
- **A rip that can't be read** (its `job.json` empty, cut short, not JSON, or not a rip's) was passed over without
  a word, though its recording was still on disk. Now it's still left out of the list, and kept as it is, but under
  the title bar: "Leadertape can't read a rip, so it leaves it out, and keeps its file (Library › Application
  Support › Leadertape › jobs › … › job.json) as it is. Its recording, “…”, is in Music › Leadertape › Raw
  Recordings: drop it on New rip to rip it again." (The recording's said when what's left of `job.json`, or the
  rip's plan, names it and it's there.) Opened by its address, "Leadertape can't read this rip, …", and every action
  on it is refused with those words. A folder with no `job.json` (the person's, or a rip just put in the Trash)
  still says nothing. Deleting another rip of a recording Leadertape wrote leaves the recording if a rip that can't
  be read might use it. Recovering one is a new rip of its recording, as said: nothing more is built for it.
- **A rip whose tracks can't be read** (its `plan.json`) is listed, but its page, its review and its make met a
  server error asking for its tracks. Now, under the title bar: "Leadertape can't read the
  tracks of “Artist – Album”, so it can't open them, and keeps their file (… › plan.json) as it is."; on its page,
  and from its review, edits, make and report, "Leadertape can't read this rip's tracks, …". The plan the files were
  made from (`plan-made.json`) is said the same way. Where a plan is written without being read first (ID'ing
  tracks; the made plan, now written all at once, as `job.json` and `plan.json` were), one that can't be read is
  kept beside it first, as “plan (unreadable).json”.
- **The command line** reads only the two folders from Settings: from newer settings, or ones it can't read, it uses
  the default folders and says so on a "Note:" line.

**Tests:** by `mac/check.sh`: build version N and N+1, serve N+1's feed from a folder on the Mac, launch N
with the feed's address overridden, let it update, see N+1 running with N's rips intact. A feed entry with a
bad signature is refused. An update offered during a pretend recording waits. By eye: the update window's
words and looks.

**Built (14 December),** in `mac/Sources/Leadertape/Updates.swift`, with a few lines in `AppDelegate.swift`,
`Menus.swift`, `Quitting.swift`, `Switches.swift` and `main.swift`; `mac/sparkle.sh`, `mac/appcast.py` and
`CHANGELOG.md` are new; `mac/build.sh`, `mac/release.sh` and `mac/check.sh` grew. As planned, and:
- **Sparkle 2.11.0** (13 December: signed feeds, and other fixes to its security, over the spike's 2.10.1), from its
  release archive, pinned by its SHA-256 and fetched by curl into `mac/.cache/sparkle` (`mac/sparkle.sh`, as dmgbuild
  and Python are fetched), never by swift-package: so nothing asks for the keychain, as the spike's GitHub login did
  (section 10, "Also found"). The Swift package's binary target is that folder (`.binaryTarget(path:)`): run
  `mac/sparkle.sh` once before `swift build` or `swift test` by hand (`build.sh` and `check.sh` do). The archive has
  `Sparkle.framework`; `sparkle.sh` writes the `.xcframework` around it, as Sparkle's own SwiftPM package has it.
- **In the bundle:** `Contents/Frameworks/Sparkle.framework`, without its XPC services (they're for sandboxed apps:
  Sparkle's documentation, "Removing XPC Services"), signed inside out with the hardened runtime as its documentation
  says: `Autoupdate`, `Updater.app`, the framework, then the app. Signed ad hoc, the app also has
  `disable-library-validation`, to load it (B0's third answer); with a Developer ID they share a team. Its licence is
  in the bundle's licences (`Sparkle-LICENSE.txt`, MIT).
- **Info.plist:** the feed (`SUFeedURL`), the key (`SUPublicEDKey`: `mac/sparkle-public-key.txt`'s, or the throwaway
  one), a check a day (`SUScheduledCheckInterval` 86400), nothing installed without "Install Update"
  (`SUAllowsAutomaticUpdates` and `SUAutomaticallyUpdate` off, so Sparkle's question offers only "Check
  Automatically"), no system profile (`SUEnableSystemProfiling` off: the only thing sent is the request for the feed,
  whose User-Agent names the version, which is what the Worker counts). And, as Sparkle 2.11 offers: the download's
  signature checked before it's unpacked (`SUVerifyUpdateBeforeExtraction`), the feed itself signed
  (`SURequireSignedFeed`) and naming the app (`SURequireFeedBundleIdentifier`: `<sparkle:bundleIdentifier>`), and no
  installer packages (`SUAllowsPackageUpdates` off).
- **"At launch" is Sparkle's:** a check by itself when a day has gone by since the last, at launch or later, not one
  at every launch. Each copy then asks for the feed about once a day, so the Worker's daily count is close to the
  number of copies in use; a check at every launch would count launches.
- **The switch and Sparkle are one** (`UpdateSwitch`): once "Check for updates automatically" has been switched
  (`appSwitches.chosen`), Sparkle's `automaticallyChecksForUpdates` follows it, from launch and as it's switched, so
  Sparkle never asks. Until then, Sparkle asks once, at the second launch, as its default is ("Check for updates
  automatically?" "Should Leadertape automatically check for updates? You can always check for updates manually from
  the Leadertape menu." “Don’t Check”, “Check Automatically”), and the answer sets the switch, kept and given to the
  page. Before the answer, the switch shows on and Sparkle doesn't check.
- **Never in the middle of something** (`UpdateWait`), from what the engine's `activity` lines say is running (as
  /api/activity's `busy`): an update a check by itself finds meanwhile shows nothing (Sparkle's gentle reminders:
  `standardUserDriverShouldHandleShowingScheduledUpdate`), and its window comes once nothing runs. A check the
  person asks for is shown at once. "Install Update", then "Install and Relaunch", while something runs: it's
  downloaded and checked, then Sparkle's relaunch is postponed (`shouldPostponeRelaunchForUpdate`), its window goes,
  and a sheet on the window says why, the heading the engine's own for quitting (/api/activity's `quit`):
  "A record is being recorded." "The update to Leadertape 0.2.0 waits until that's finished. Then it's installed, and
  Leadertape opens again." (or "ID'ing tracks: Artist – Album", "Making files: …"), with "OK". Check for Updates…
  meanwhile shows it again. Once the engine says nothing runs, it's installed and Leadertape opened again. Quitting
  meanwhile asks as it always does (B3); "Keep recording" leaves the update waiting, and once Leadertape has quit,
  Sparkle's installer, which was waiting for that, installs it without opening Leadertape again (the person quit):
  the next launch is the new version, with what was recorded kept. Tried with ⌘Q and SIGTERM; a real logout isn't,
  where macOS may end the installer with the session, and the update would then be found again at the next check.
  Sparkle's own windows follow the Mac's appearance, light or dark.
- **What's new** is `CHANGELOG.md`'s entry for the version (`## 0.1.0`), put into the feed as Markdown
  (`<description sparkle:format="markdown">`), which Sparkle shows as text, with its bullets, readable light and dark.
  The first entry is a draft, to be read over before release: "First release." and five lines of what Leadertape does.
- **`mac/release.sh`'s step 7, the feed** (`mac/appcast.py`), for a notarised release only: the disk image signed
  for Sparkle (`sign_update`, with the keychain's key, account "leadertape", or `LEADERTAPE_SPARKLE_KEY_FILE`), the
  key checked to be the one the app was built with; the entry (title, date, `sparkle:version` = the build number,
  `sparkle:shortVersionString`, `sparkle:minimumSystemVersion` 14.0, what's new, the download at
  `https://github.com/<repo>/releases/download/v<version>/Leadertape-<version>.dmg` with its length and signature) put
  first in a copy of the feed as published (`LEADERTAPE_APPCAST`, a file or its https address; none before the first
  release); the feed signed (`sign_update` embeds the signature at its end: an edit by hand breaks it) and both
  signatures checked; written as `appcast.xml` beside the disk image. A feed that isn't signed with the key, or an
  entry whose build isn't lower, is refused; the signature is checked first, before any of the feed is read (vinylrip#182). Before anything is built, a release is refused without the key in
  `mac/sparkle-public-key.txt` or without an entry for its version in `CHANGELOG.md`. Nothing is published: it ends
  saying what to upload where (the disk image as the GitHub release, then the feed to the Worker). Ad hoc and
  not-notarised disk images get no entry ("No entry in the update feed: this disk image isn't for handing out"). The
  repo in the download's address (and in the licences' README) comes from one file, `mac/github-repo`, for when it
  becomes `leadertape`.
- **A feed elsewhere, for the tests:** `LEADERTAPE_UPDATE_FEED`, obeyed only in a launch for a check
  (`LEADERTAPE_SHELL_INFO`). It's harmless anyway: an update is installed only with the EdDSA signature of the key in
  Info.plist, from a feed signed with it, and, once signed with a Developer ID, Apple's signature of the same team.
- **A launch for a check has no updater** (so Sparkle never writes into the person's own preferences, and never asks
  the real feed), unless it's one of check.sh's copies to be updated: those keep Sparkle's settings in a domain of
  their own (`SUDefaultsDomain` `app.leadertape.check`, deleted after), and are marked (`LeadertapeCheckCopy`) so they
  quit at once if opened other than for a check. Under `LEADERTAPE_UNSEEN` Sparkle shows nothing: its user driver is
  `CheckDriver`, which writes what would have been shown into the info file (`updates.said`), presses Install, and
  says "no" to Sparkle's question.
- **Tests:** `swift test` holds `UpdateWait` and `UpdateSwitch` to the above. `mac/check.sh`, last: two copies of the
  app in a temporary folder, N and N+1 (the next patch version and build), each changed only in its Info.plist (the
  throwaway key, the defaults domain, the mark, and the check's environment in `LSEnvironment`, so the N+1 Sparkle
  opens after installing is a launch for the check too); N+1's disk image and feed (made by `mac/appcast.py`) served
  on 127.0.0.1. A download whose signature isn't the key's is refused ("The update is improperly signed and could not
  be validated. …"), so is a feed changed after it was signed ("The update feed is improperly signed …"), and N stays
  N. While a record is recorded, a check by itself finds N+1 and nothing happens; Install meanwhile downloads it and
  says why it waits, in the words above, and the recording carries on; once it's stopped and saved, N+1 is installed
  and opened by Sparkle, with N's rip and its recording. N+1's second launch has Sparkle's question, answered "no":
  the switch is off, in Settings too; switched on there, Sparkle checks by itself. Then N again, the update waiting
  while it records: ⌘Q asks, "Keep recording" carries on with the update still waiting; SIGTERM asks again, "Stop and
  quit" quits, and Sparkle installs N+1 in N's place without opening it, nothing left running (its installer
  included); opened, it's N+1, with that rip and its recording. About a minute; nothing seen.
  `tests/test_release.py`: the feed's entry from a CHANGELOG (each field, both signatures, the next release's entry
  first and the one before kept), a build not higher than the feed's newest refused, a feed changed after signing or
  the wrong key refused, a release without the key or without what's new refused before anything; the ad-hoc disk
  image gets no entry.
- **By eye** (screenshots, 14 December): the update window, Sparkle's question, and the sheet while recording, light
  and dark.
- Sparkle downloads into its own folder, `~/Library/Caches/app.leadertape/org.sparkle-project.Sparkle`, and empties it
  after; a check's update goes through there too.

**Not done:**
- **C1's Developer ID and notarisation**: an update has been tried only signed ad hoc. With the certificate, try one
  real update on this Mac: the version before, installed from its disk image, updated to the next.
- **Publishing:** the repo public (vinylrip#86) for its GitHub releases, and the Cloudflare Worker serving the feed at
  `https://leadertape.app/appcast.xml` and counting checks (vinylrip#166). Until the feed is there, a copy's check by itself
  finds nothing and says nothing; Check for Updates… says Sparkle couldn't check.
- The page isn't told at once when Sparkle's question sets the switch: Settings shows it the next time it's opened.


### Q2. The whole journey, in the app

With a real turntable, by hand, with an agent keeping the list.

The whole journey, in the installed app: New rip → Record → release info pasted while recording → Stop → ID →
Review (one edit of each kind) → Make → play a file → the report → Rips → Settings. Then the side roads: a
dropped file, no interface, a question about the release info, check the recording, a second rip waiting, stop
while making, interrupted, failed. Light and dark, at 1320 × 840 and 1100 × 700.

And what only the app has: first launch on a clean
account; the microphone question, allowed and refused (the page must say what to do, not show an empty meter);
both sides of a record with the window closed and only the menu bar item to go by; "Stop" from the menu bar;
a notification clicked; quit while recording, while making; the Mac left to itself for a whole side; the lid
closed mid-side; the interface unplugged mid-side; a file dropped on the Dock, and one from Downloads dropped
on the window; a recording moved in Finder, then "Locate…"; the success screen seen once, then Review with
"Made · View report"; "Make files" over files already there;
the folder changed to an external drive, then the drive unplugged; light and dark, following the system as it
changes; full screen; a second launch while it's running. Each "Open System Settings", and each sentence naming a
place in it, on macOS 14, 15 and the current one, against `src/leadertape/system_settings.json` (issue vinylrip#148): the
words as on the screen, the button landing on its pane; what's seen goes in the entry's `checked`.

Two more, from the review of overlooked issues on 13 December (issue vinylrip#142):
- **macOS 14.** The window uses the Mac's own WebKit, and the tests run on Playwright's newest. On paper the page is
  fine on 14 (the Popover API came in Safari 17.0, Tailwind 4 needs 16.4, `tsconfig` stops at ES2022), but nobody
  has opened the app on 14 or 15, and the icon there is the 16 to 256 px `.icns`. So in a macOS 14 virtual machine
  (Apple's Virtualization framework, through UTM say): launch, record from the pretend interface, review, make, and
  look at the icon in the Dock and Finder. The same VM is the clean account the first launch asks for: no Homebrew,
  no Python.
- **The firewall.** The engine is a `python3.13` listening on 127.0.0.1, and whether macOS's firewall asks about a
  listener on loopback only isn't known. Signed software is let through by default (System Settings › Network ›
  Firewall › Options: "Automatically allow built-in software" and "…downloaded signed software"), so a release
  signed with the Developer ID should be; an ad hoc build isn't remembered from one build to the next. With the
  firewall on, launch a release-signed build. If a question comes up, it must name Leadertape: one naming
  "python3.13" needs fixing. Then once more with "Block all incoming connections" on, which the defaults don't
  cover: the window must still reach the engine.

Each difference is fixed, or written down as intended.


## 6. Decisions

"Decided" means settled on 11 or 12 December 2026, or on the date given. The rest are proposed, and any of them can
still change.

| | | Where |
|---|---|---|
| The name | Decided: Leadertape, one word with a capital (`leadertape` where a computer needs it). Engineers spliced white leader tape between the songs on a master, so each gap could be seen; this finds the gaps and cuts there. As it doesn't say "vinyl", the line that goes with it always does: "Leadertape: rip vinyl into tagged tracks." It was vinylrip until 12 December, and what it wrote then is still known as its own (`archive.OLD_NAME`) | B2, B9, C1, C2 |
| The wrapper | Decided: a small Swift shell with a web view (Tauri and Electron were weighed) | section 1 |
| The oldest macOS | Decided: 14, on Apple silicon. numpy and scipy are built on Accelerate from 14, and are about 40 MB bigger for 13; 15 or later saves nothing more | B1, C1 |
| Where the work is done | Decided: on the developer Mac; a Mac build in GitHub Actions once the repo is public | section 3 |
| A recording the person already has | Decided: used where it is, never copied, never trashed | A3, B6 |
| A recording that has moved | Decided: "Locate…", checked by its checksum; no bookmarks | A3, B6 |
| The files made | Decided: not followed after the success screen; File › Show in Finder only there; no dragging out | B2 |
| Existing rips | Decided: not brought over. The app starts empty; rips made from the checkout stay there and still open with `leadertape serve` | |
| Closing the window | Decided: doesn't quit | B3 |
| Macs | Decided: Apple silicon only | B1 |
| Who it's for | Decided: other people too, so Developer ID and notarised | C1 |
| The repo | Decided: public by the time anyone else uses the app | C1 |
| Updates | Decided: built in (Sparkle 2), checked daily, installed only with "Install Update", never mid-rip, no system profile; published as GitHub releases, the feed served at leadertape.app by a Cloudflare Worker that counts each day's checks per version (14 December, issue vinylrip#166); signed with the release EdDSA key, kept in the login keychain and a password manager | C2 |
| The build number | Made from the version: 0.1.0 is 100, MAJOR × 10000 + MINOR × 100 + PATCH; never from git (issue vinylrip#136) | B1, C1, C2 |
| How Python is bundled | A whole relocatable Python, not a frozen one; `.pyc` compiled at build time, nothing written at run time | section 1, B1 |
| ffmpeg | Built from source, pinned, with LAME and soxr | B1 |
| The engine's address | `127.0.0.1:8766`, with a token made each launch; another user account on the Mac starts at a port of its own (8767 for the second) | A2, B1, B2 |
| Other user accounts | Decided (13 December): each can open Leadertape while another has it open, so no `LSMultipleInstancesProhibited`; one for each account, which the shell sees to. Goes with issue vinylrip#141 | B1 |
| Quitting while busy | Asks first | B3 |
| The menu bar item | Only while recording | B5 |
| Dock | Progress only, no badge | B6 |
| Open at login | Decided: none. Built in B7, then removed (13 December): no need for it, and it can only complicate things | B7 |
| Oldest macOS | 13 (Ventura): the web inspector needs it | B1 |
| Sandbox, Mac App Store | Neither: the app starts Python and ffmpeg and writes where it's told | C1 |
| The licence | Decided: GPL-3.0-or-later (`LICENSE`); contributions may be relicensed by the copyright holder (`CONTRIBUTING.md`), for a Mac App Store exception one day | issue vinylrip#104 |


## 7. Still open

- **The domain, leadertape.app:** bought on 13 December, with auto-renew on. It's written into every copy, as the
  feed's address (`https://leadertape.app/appcast.xml`) and, reversed, the bundle identifier (`app.leadertape`);
  both are hard or impossible to change once the first copy ships. `.app` addresses are HTTPS only. It's on
  Cloudflare: the feed is to be served there by a Cloudflare Worker (decided 14 December, issue vinylrip#166; C2).
- **The rest of the name's checks:** the USPTO's search shows nothing for it (12 December). Not looked at yet: the
  UK's and the EU's trademark registers, and the handles (`leadertape`, `leadertapeapp`). leadertape.com belongs to a
  maker of foam tape. Before selling it, a trademark lawyer's search.
- **The repo's new name:** `mygoodgomez/leadertape`, made from this one's history as issue vinylrip#86 says.
  `mac/github-repo` (the release's address and the licence notice's source link) and the README's clone line name it.
- **The Apple Developer Program:** applied for on 13 December, waiting for Apple to approve it. Until then builds are
  signed ad hoc, and macOS may ask for the microphone again after each one. Once it's approved: the certificate and
  the notarisation profile, as C1's steps say.


## 8. Pros, cons and what lasts

### For this plan

- **The engine and the page don't change.** The app is a shell around what's already tested, so the tests and
  the browser stay useful for good.
- **The browser stays a second way in.** `leadertape serve` keeps working: if the app breaks, records can still
  be ripped and problems looked into.
- **Native where it shows.** The menu bar meters, Dock progress, notifications under Leadertape's name and the
  title bar's buttons are direct AppKit calls.
- **The riskiest question is asked first** (B0), before anything is built on its answer.

### Against it

- **A third language.** Swift joins Python and TypeScript: a guess of 1,200 to 1,800 lines that someone has to
  keep working.
- **It can't be built in the cloud.** Stages B and C need a Mac, and much of their checking is by eye, not by
  test.
- **A big app.** A whole Python with numpy, scipy and ffmpeg: perhaps 200 MB installed (a guess until B0
  measures it).
- **Two browser engines to keep working.** The window is Safari's engine and the tests grew up in Chromium, so
  A1's WebKit run has to be kept up for as long as the app lives.
- **Mac only.** A Windows version would be a new shell and new answers for the Mac-only parts of the engine
  (Core Audio, the Trash, Finder).
- **Three things rest on the spike:** the microphone reaching a child process, the child reading a file the
  person chose from a folder macOS guards, and Sparkle without an Xcode project.

### Permanent once the first copy ships

| | Why it can't change | Proposed |
|---|---|---|
| The address updates come from | Written into every copy | `https://leadertape.app/appcast.xml`, served by a Cloudflare Worker (section 7, issue vinylrip#166) |
| The update signing key | Lost, no installed copy can be updated again | In the login keychain (account "leadertape"), with a copy in a password manager (C2) |
| The bundle identifier | Permissions and settings hang off it | `app.leadertape`: that domain, reversed |
| The build number's scheme | Sparkle offers only a higher number than the copy's: a scheme giving lower numbers would strand every copy out there | From the version, 0.1.0 is 100 (`mac/build-number.sh`, B1); a new scheme can only start above the last number |
| The licence | Hard to change once others hold copies | GPL-3.0-or-later (mutagen; python-multipart): `LICENSE` |

### What comes round every year

- **The Apple Developer Program**, 99 US dollars. If it lapses, copies already notarised keep working, but
  nothing new can be signed or notarised until it's renewed.
- **The Developer ID certificate.** Made from the G2 Sub-CA, it expires a year after it's made, and has to be
  renewed (Apple, "Upcoming expiration of Developer ID Certification Authority"; issue vinylrip#137). Copies already signed
  keep working, as they carry a secure timestamp. Before it expires: make a new one as C1's steps 1 to 3 say (G2
  Sub-CA again), and point `LEADERTAPE_SIGN_IDENTITY` at it. The new one has the old one's name, and with both in the
  keychain `codesign` can't tell which is meant: use the new one's SHA-1, as `security find-identity -v -p
  codesigning` shows it, or delete the old one once it has expired. Then step 8, a copy of the new one. Permissions
  and Sparkle's signature check go by the team ID, which stays the same, so a renewed certificate shouldn't make
  macOS ask for the microphone again: check that at the first renewal (`mac/install.sh`, then open it).
- **The domain**, leadertape.app, renewed by itself (auto-renew is on): keep the card it's charged to up to date.
- **A new macOS each autumn.** Signing, permissions and the web view tighten most years. Try the app on the
  beta in summer; run Q2's list on the release.
- **Safari's engine arrives with macOS, not with the app.** A person's system update can change how the page
  behaves with no release of ours. A1's WebKit run, on the newest macOS, is the early warning.
- **What's inside the bundle ages.** Python 3.13 has security fixes until October 2029; numpy and scipy leave
  old Pythons behind after a few years; ffmpeg has security fixes of its own. Once a year: move the pins in
  `mac/requirements.lock` and `mac/build-ffmpeg.sh`, run everything, release. The pins are what make an old
  version buildable again.

### People's rips

- **Old rips open in new versions**, always, and so do old settings. `test_migrate.py` has a test for each
  direction, on a fixture of every version of each; it's a promise from the first version on.
- **What's made is theirs whatever happens to the app:** ordinary tagged files in their Music folder, with
  nothing only Leadertape can read, and nothing Leadertape keeps watch over once they're made. Keep that true.
- **A way back from a bad release:** earlier downloads stay up, and no version changes the data in a way an
  older one can't recognise and refuse.

### When it breaks in someone else's hands

- **Their errors aren't seen.** There's a log, and "Show the log" on a failed start, and no crash reporting.
  "Send me the log" is probably enough to begin with: people attach it to an issue in the public repo.
- **Interfaces vary.** The first people to use it will have audio interfaces and macOS versions nobody here
  has tried.
- **The lookups can go away.** Discogs, Apple Music and Bandcamp can change their pages or their terms. The
  typed tracklist is the way in that can't break: it stays first-class.


## 9. Not part of this

- Beta or early-access update channels; updates that install without asking.
- The phone link (`--lan`) from the app. Since removed from the command line too: nobody uses Leadertape on a phone.
- Moving recordings already made when the Recordings folder changes.
- The Discogs token in the Keychain.
- Intel Macs (decided 12 December).
- Bringing rips over from a checkout (decided 12 December).
- Bookmarks for recordings; "Locate…" does the job (decided 12 December).
- Following the files made after the success screen, or dragging them out of the window.
- The Mac App Store.
- A layout for phones.
- File counts and sizes on the Rips page.
- Sides and the flip as things the app knows about; naming the recording after the release; stopping after the
  last side.


## 10. B0's answers

Found on 12 December 2026, on the developer Mac (macOS 27.2, Apple silicon), with `mac/spike.sh`: a Swift shell, Python
3.13.18 from python-build-standalone with Leadertape installed in it, Homebrew's ffmpeg 8.0 with its libraries,
Sparkle 2.10.1, all signed ad hoc with the hardened runtime on. What the spike logs goes to
`~/Library/Logs/Leadertape/spike.log`, the engine's output to `engine.log` beside it.

1. **Xcode isn't needed.** The Command Line Tools alone (`swift build`, Swift 6.4) build an AppKit and WebKit app,
   Sparkle included as a Swift package.
2. **The microphone:** macOS asks in Leadertape's name (from `NSMicrophoneUsageDescription`), and the record worker,
   two processes down, gets audio. **Only the app needs the audio-input entitlement**, not the bundled `python3`.
   With it on `python3` alone, the recording is silent (−180 dBFS), and nothing says why. While macOS's question is
   waiting on screen, Record fails with "The audio interface didn't start": the shell should ask for the
   microphone itself (`AVCaptureDevice.requestAccess`) before the page can press Record (B2).
3. **No entitlement for executable memory:** sounddevice's cffi callback runs under the hardened runtime as it
   is. But signed ad hoc, a program has no team, so the hardened runtime lets it load no library: everything
   here was given `disable-library-validation`, the app too (for Sparkle). Signed with a Developer ID (C1), all
   share one team: drop that entitlement there, and check this answer again.
4. **The page works in the window:** "Choose a file" (it needs the shell's open panel, `runOpenPanelWith`), a
   Bandcamp link, playing, Original / Cleaned / Removed, the EQ live.
5. **The title bar:** an empty toolbar in the unified compact style makes it 38px, with the window buttons in the
   page's 78px. Dragging the window from a message the page sends didn't work: by then the press is over. What
   works is the shell deciding in `mouseDown`, from where the page says its title bar and the things in it to
   click are (it sends them whenever they may have moved). A double-click there zooms, as the Mac's setting says.
6. **Not tried yet:** a side recorded with the window closed and the Mac left alone. The spike holds an activity
   (`beginActivity`, user-initiated, idle sleep off) the whole time it runs; turn it off with
   `defaults write app.leadertape SpikeNoActivity -bool YES` to see whether it's needed.
7. **Trash and Show in Finder** work from inside the app, and macOS asks nothing for either.
8. **Notifications** from the app itself work signed ad hoc. macOS asks once. While the app is in front, a
   notification shows only if the app's notification delegate asks for it (`willPresent`): B4 needs that.
9. **2.3 s** from double-click to the page the first time, 1.2 to 1.4 s after. The app is **310 MB** (112 MB
   zipped): scipy 97 MB, ffmpeg's libraries 73 MB, numpy 34 MB, pip 12 MB (which B1 can leave out).
10. **Sparkle works** as a Swift package with no Xcode project: "Check for Updates…" found a second build in a
    feed served from the Mac, checked its EdDSA signature, replaced the app and reopened it, ad hoc signed. The
    spike signs with a throwaway key (`mac/.cache`); the real one (C2) is kept in the keychain.
11. **Files where they are:** the engine (a child process) read recordings in Downloads, Documents and Desktop,
    dropped on the window or chosen with File › Open Recording…, and macOS asked nothing. After a restart, with no
    drop, it read those in Downloads and Desktop again (the one in Documents had been moved). Not tried: an
    external drive. Try these again once the app is Developer ID signed (C1).
12. **A drop can be split by kind:** an audio file is taken by the shell (its path), and an image still reaches the
    page as a file, so a cover can still be dropped.

**Also found:**
- Homebrew's ffmpeg is a GPL build that loads 91 libraries. It works copied in (`mac/bundle_dylibs.py`), but B1's
  own build (LGPL parts, LAME and soxr) is still the plan.
- Building fetches Sparkle from GitHub, and `swift-package` asked for keychain access (a saved GitHub login).
  Denying it is fine: Sparkle is public.
- **Signed ad hoc, macOS asks for the microphone again after every build, an update included**: the permission
  is tied to the signature, and an ad-hoc one is new each time. As section 5 says (C1), develop with one signing
  identity, so it's asked once.
- Nothing in this changes B1 or B2's plan beyond the points above, so B1 can start.
