# The Mac app (M1): implementation plan

Written 11 December 2026, against `feature/mac-layout` at 212b628 (since merged to `main`). It is the detail
that `docs/mac-layout-plan.md` promised for its last package, M1.

vinylrip becomes an app you double-click: its own window, its own Dock icon, a menu bar item while a record
plays, notifications under its own name, and nothing to install first. Inside, it is what it is today: the same
page, served by the same Python engine. The app is a thin native shell around the two.

Three things shape the plan:

- **As much as possible is still tried in a browser first.** Everything the engine and the page need for the
  app (stage A) is built and tested with `vinylrip serve`, in a browser, before any native code depends on it.
- **The native part needs a Mac.** Cloud agents run Linux and can't build or run a Mac app. Stage A can be done
  anywhere; stages B and C are done in a Claude Code session on Nik's Mac (section 3).
- **The risky questions are asked first, cheaply.** A short spike (B0) puts a signed app with the bundled
  Python in front of a real turntable before the rest of stage B is built on the answer.

Contents: [the shape](#1-the-shape), [what's there already](#2-whats-there-already),
[rules for every package](#3-rules-for-every-package), [order](#4-order), [the packages](#5-the-packages),
[decisions](#6-decisions), [questions for Nik](#7-questions-for-nik), [pros, cons and what lasts](#8-pros-cons-and-what-lasts),
[not part of this](#9-not-part-of-this).


## 1. The shape

```
vinylrip.app/Contents
├── MacOS/vinylrip           the shell (Swift): window, menus, menu bar item, Dock, notifications
├── Resources/python/        a whole Python 3.13, with vinylrip and its dependencies installed in it
├── Resources/bin/           ffmpeg and ffprobe
├── Resources/licences/      the licences of everything bundled
└── Info.plist
```

Three kinds of process, as today plus one:

```
vinylrip (the shell)
   └── python -m vinylrip serve --app          the engine, started and stopped by the shell
          ├── python -m vinylrip.record_worker    while recording (as today)
          └── ffmpeg, ffprobe                     as needed (as today)
```

How they talk:

| From → to | How | For |
|---|---|---|
| shell → engine | HTTP to `127.0.0.1:<port>`, with a key | what's running (`/api/activity`), the meters (`/api/record/events`), Stop, a file opened from Finder |
| engine → shell | JSON lines on the engine's stdout | "ready" with the port, and each notification to show |
| page → shell | `window.webkit.messageHandlers.vinylrip.postMessage(…)` | the app's switches, dragging the window, choosing a folder |
| shell → page | a `vinylrip:host` event on `window` | menu commands (Settings, New rip, the sidebar, Undo), a notification clicked, full screen on or off |

The shell never reads the page to learn what the engine is doing, and the menu bar item never depends on the
window: a web view that's hidden is slowed down by macOS, and the menu bar item has to work with the window
closed.

**Why a Swift shell.** The things this app adds are all AppKit things (a status item with live meters, Dock
progress, open at login, notifications, a title bar with real window buttons). Swift reaches them directly;
pywebview reaches them through PyObjC with the engine and the window sharing one process, and Tauri adds Rust
and a third language for less native reach. Electron would bring the browser the page is already tested in, at
the cost of shipping a whole browser inside the app. The Swift part is kept small (a guess: 1,200 to 1,800 lines) and holds no knowledge of
rips: it shows, starts, stops and relays.

**Why a real Python, not a frozen one.** The recorder starts its worker with `sys.executable -m
vinylrip.record_worker` (`server/recorder.py`, `server/app.py`). A PyInstaller-style bundle has no such
interpreter. A relocatable Python from python-build-standalone does, so the engine runs in the app exactly as
it runs from a checkout.

**Why HTTP on a port, not a custom URL scheme.** A `vinylrip://` scheme handler would give the page a fixed
address and need no key, but audio elements and long-lived event streams through a scheme handler are a known
source of trouble in WKWebView. The server is there already; the app gives it a key instead (A2).


## 2. What's there already

Read before starting. Line numbers are of 212b628; `main` has moved on since, so find each by its name.

| What | Where | What it means for the app |
|---|---|---|
| The seam | `web/src/host.ts`: `host.native`, `appSwitch`, `setAppSwitch`; set by `window.vinylripHost` existing before the page loads | A5 grows it; nothing else in the page asks where it is running |
| Room for the window buttons | `Shell.tsx:97`: 78px at the title bar's left when `host.native` | B2 puts the buttons there |
| The app's switches | `Settings.tsx`: "The app" box (open at login, menu bar, Dock), shown when `host.native` | B7 makes them work |
| ⌘, and ⌃⌘S | `Shell.tsx:31`: handled by the page's own key listener | B2's menus take them over inside the app |
| Starting the engine | `cli.py` `serve()`: uvicorn on `127.0.0.1`, a sentence printed when up, Ctrl-C stops it | A2 adds the app's way of starting it |
| The LAN key | `server/app.py:158`: a key in `?key=`, kept as a cookie, asked of every request that isn't from this Mac | A2 asks it of this Mac too |
| Where things are kept | `paths.py`: three environment variables and two flags move everything | A3: the app only sets them |
| The folder rips are saved in | a `create_app` argument (`--out`), fixed for the server's life | A3 makes it a setting |
| Notifications | `pipeline.notify` runs `osascript`; `server/notices.py` decides which go out | A2 hands them to the shell; they stop arriving under Script Editor's name |
| Trash and Finder | `inputs.trash` (`osascript`, JavaScript, `NSFileManager`), `inputs.reveal` (`open`) | Work unchanged from inside an app; checked in B0 |
| ffmpeg | found on `PATH` by name everywhere; `audio.resampler()` uses soxr if the build has it | The shell puts `Resources/bin` first on the engine's `PATH`. No engine change |
| The page's own build | `server/webbuild.py`: does nothing when there's no `web/` folder beside the package | Nothing to switch off in the bundle |
| Fonts | `@fontsource-variable/jetbrains-mono`, built into the page | The page asks nothing of the network for itself |
| What the page keeps in the browser | `localStorage`: the theme, the sidebar hidden or shown, each rip's EQ while it's switched off | Kept per address, so the app's port should stay the same between launches (A2) |
| Safari | One comment in `player.ts`. The browser tests run in Chromium only | The app's web view is Safari's engine: A1 |
| Keeping the Mac awake | Nothing | B3 |

The licences that matter for shipping are in `docs/before-launch.md`: mutagen is GPL-2.0-or-later, and the repo
has no LICENSE yet. That only bites when the app is given to someone else (C1).


## 3. Rules for every package

The rules of `docs/mac-layout-plan.md` section 3 still hold: set up as the README says; never delete or skip a
test, weaken an assertion or raise a timeout to get a pass; run the whole suite before and after and write down
the counts; regenerate `web/src/api.gen.ts` after changing `server/schemas.py`; use the page's existing parts;
one package, one branch, one pull request. And the words of its section 2. Added for this plan:

- **Where a package can be done.** Stage A: anywhere, a cloud container included. Stages B and C and Q2: on a
  Mac, in a Claude Code session running in Nik's checkout. Each package below says which. A package that needs
  a Mac is never "done" on the strength of code that wasn't built and run.
- **`vinylrip serve` in a browser keeps working exactly as it does.** Every engine change in this plan sits
  behind `--app`, `--fake-host` or a setting whose default is today's behaviour. The command line (`vinylrip
  FILE …`) isn't touched.
- **The shell knows nothing about rips.** No rule about a rip's states, words or files is written in Swift. If
  the shell needs to know something, the engine tells it in a form ready to show (a title, a fraction, a
  sentence). The words stay in one place, and the Swift stays small enough to check by hand.
- **Swift without a project file.** The shell is a Swift package (`mac/Package.swift`), built with `swift
  build`, and made into `vinylrip.app` by a script. No `.xcodeproj`: they don't merge and agents can't review
  them. (B0 confirms this builds with the tools on Nik's Mac.)
- **What a Mac package shows for itself.** The app built and launched by `mac/check.sh` (B1), which starts it
  on a pretend interface with its data in a temporary folder, drives the engine through a recording, quits it,
  and checks no process is left behind; a screenshot of the window (`screencapture`); and, for what a script
  can't see (the menu bar, the Dock, a notification, a permission prompt), a list of what was looked at by eye
  and what wasn't.
- **Nik's own data is never used for a check.** Everything a script or an agent launches gets
  `VINYLRIP_HOME`, `VINYLRIP_CACHE`, `VINYLRIP_ENV` and its folders pointed at a temporary place.
- **No secrets in the repo.** Signing identities, notarisation credentials and the like live in Nik's
  keychain and are named, not written, in scripts.
- **Don't name the folder recordings are kept in** in anything a person reads. Say "the recording".


## 4. Order

```
A1 Safari ───────────────────────────┐
A2 the engine, started by an app ────┤
A3 where things are kept ────────────┼──► B2 the shell ──┬──► B3 closing and quitting
A4 a pretend app for the browser ─┐  │                   ├──► B4 notifications
                                  └─ A5 the bridge ──────┤    B5 menu bar item
                                                         │    B6 the Dock, and files from Finder
B0 the spike ──► B1 the bundle ──────┘                   │    B7 the app's switches
                                                         │    B8 choosing the folder
                                                         └──► B9 icon and About ──► C1 signing ──► C2 updates ──► Q2
```

- **The layout is on `main`** (merged since this plan was first written). This plan's work lands on `main`
  too, package by package: none of it changes what a browser user sees.
- **B0 first on the Mac, alongside stage A.** It needs nothing from stage A (it shows today's page from a
  hand-started server) and its answers can change B1 and B2.
- **Stage A in any order**, side by side, except A5 after A4.
- **B2 needs A2, A5 and B1.** B3 to B9 need B2 and are independent of each other.
- **C1 then C2, last before Q2.** C1 signs whatever B built; C2 publishes what C1 signed.

Rough sizes: A1 medium, A2 medium, A3 medium, A4 small, A5 small, B0 medium, B1 large, B2 large, B3 small,
B4 small, B5 medium, B6 small, B7 small, B8 small, B9 small, C1 medium, C2 medium, Q2 small.


## 5. The packages

### A1. The page in Safari

Anywhere for the code; the checking needs a Mac (Safari, and Playwright's WebKit).

**Why:** the app's window is a WKWebView, Safari's engine. The page has only ever been tested in Chromium.
Finding the differences in a browser is far cheaper than finding them inside the app.

**What:**
- The browser tests can run in WebKit: `tests/test_e2e.py`'s `browser` fixture takes the engine from an
  environment variable (`VINYLRIP_E2E_BROWSER=webkit`; Chromium stays the default). On the Mac:
  `.venv/bin/playwright install webkit` once.
- Run the whole browser suite in WebKit. Each failure is either a real difference (fix the page) or a test
  that leaned on Chromium (fix the test, and say so).
- Go through the journey of Q1 by hand in Safari itself.

**Look especially at:** playing the recording and switching Original / Cleaned / Removed (`player.ts`, an audio
element fed through an `AudioContext`); the EQ; playing before any click on the page (Safari's autoplay rule;
the app will switch it off in B2, Safari won't); the meters' event stream reconnecting after the Mac sleeps;
dropping a file and a cover; the waveform's drawing speed on a Retina screen; select boxes, number fields,
scrollbars and focus rings, which Safari draws its own way.

**Nik can:** use vinylrip in Safari at `http://127.0.0.1:8765/` and find nothing that differs from Chrome.

**Tests:** the suite, twice (Chromium, WebKit), counts written down for both.


### A2. The engine, started by an app

Anywhere.

**What:** `vinylrip serve --app` (hidden, like `--fake-input`), which changes five things:

1. **Ready, as a line.** Instead of the sentence, one JSON line on stdout once it's listening:
   `{"t": "ready", "port": 8766, "version": "0.1.0"}`. `--port 0` is allowed and picks a free port.
2. **A key, for this Mac too.** The key comes from the environment (`VINYLRIP_APP_KEY`; the shell makes a new
   one each launch). Every request needs it, loopback or not: as the cookie the LAN key already uses, or as
   `Authorization: Bearer …` for the shell's own calls. And the request's `Host` must be `127.0.0.1:<port>` or
   `localhost:<port>`. Why: without this, any web page open in any browser on the Mac can post to the engine
   (start a recording, delete a rip). A browser session of plain `vinylrip serve` is as open as it is today;
   closing that is a separate piece of work (section 8).
3. **It stops when the shell does.** stdin closing stops the server as Ctrl-C does (the record worker already
   works this way and keeps what's recorded). So an app that crashes leaves nothing running.
4. **Notifications go to the shell.** `Notifier` writes `{"t": "notify", "kind": "review", "text": "…",
   "rip": "<id>"}` to stdout instead of running `osascript`. The test notification too. Which kinds go out is
   decided where it is now.
5. **Nothing else is printed on stdout.** Everything for a person goes to stderr, which the shell writes to a
   log.

`--app` with `--lan` is refused for now (section 8).

**Tests:** pytest, started as a subprocess: the ready line; a request without the key is refused from
loopback, with it is served; a wrong `Host` is refused; closing stdin stops it within a few seconds, with a
recording on the pretend interface kept as a rip; a notification arrives as a line and `osascript` isn't run.

**Nik can:** nothing new to see; `vinylrip serve` is unchanged.


### A3. Where things are kept

Anywhere.

**What the app will use** (the shell sets these when it starts the engine; `paths.py` already allows it):

| What | Where | Set with |
|---|---|---|
| Rips and settings | `~/Library/Application Support/vinylrip/` | `VINYLRIP_HOME` |
| The cache | `~/Library/Caches/vinylrip/` | `VINYLRIP_CACHE` |
| The Discogs token | `~/Library/Application Support/vinylrip/.env`, readable by you only | `VINYLRIP_ENV` |
| Recordings | `~/Music/vinylrip/Recordings/` | `--folder` |
| The files made | `~/Music/`, so a rip lands in Music › Vinyl Rips 2026-12-11 as the mocks show | `--out`, then the setting below |

`~/Music` because it's where a person looks, Time Machine backs it up, and macOS doesn't ask permission for it
(it does for Desktop, Documents and Downloads).

**Changes:**
- **The folder rips are saved in becomes a setting**: `out_root` in `Defaults` (`server/schemas.py`), empty
  meaning what the server was started with. A change applies to rips started afterwards; a rip already made
  keeps the folder it has (check what a job stores, and say in the pull request what "Make files again" on an
  older rip does). A folder that isn't there (a drive unplugged) is said plainly at "Make files", not found out
  halfway.
- **In Settings › Output**, above "File name": "Saved in — Music — [ Choose… ]". Shown only when
  `host.native` (a browser can't hand over a folder's path); `host.chooseFolder()` comes with A5 and B8.
- **A file handed over by its path**: `POST /api/inbox/local {"path": "…"}`, only under `--app`. It does what
  an upload does (same checks, same "that's already a rip" answer) but copies the file itself, as a clone where
  the disk allows, so a 700 MB recording opened from Finder isn't pushed through an upload.

**Tests:** settings round-trip; a rip made after the change lands in the new folder and one made before stays;
the missing-folder sentence; `inbox/local` with a good file, a file that isn't audio, and without `--app`.

**Nik can:** with A4's flag, choose a folder in Settings › Output and see the next rip's files land there.


### A3b. Bringing existing rips over (if wanted: question 3)

Anywhere; the last check on Nik's Mac.

**What:** `vinylrip move-to-app [--from CHECKOUT]`, run once from the checkout: copies the rips, settings and
token to the app's places and moves the recordings, rewriting any whole paths the rips' records hold (find
them all first: `jobs.py`, `plan.py`). It refuses if the app already has rips, changes nothing in the checkout
except moving recordings, and says what it did. A dry run (`--dry-run`) lists it all first.

**Tests:** a checkout's worth of made-up rips in each state, moved, then opened through the API: each plays,
shows its files and can be made again.


### A4. A pretend app for the browser

Anywhere. The same idea as D0's pretend interface.

**What:** `vinylrip serve --fake-host` (hidden) serves the page with `window.vinylripHost` set to a stand-in:
switches kept in memory, every call recorded in `window.vinylripHostCalls`, `chooseFolder` answered by a small
text box, and events the shell would send available as `window.vinylripHost.send(name, detail)` from the
console.

**Why:** everything behind `host.native` (the 78px gap, "The app" in Settings, the folder row) can be seen and
tested in a browser, on Linux, without the app.

**Tests:** the existing test that a plain browser never shows native-only parts stays; new ones show each
part appearing under `--fake-host` and each call being made.

**Nik can:** `vinylrip serve --fake-host`, and see Settings as the app will show it.


### A5. The bridge

Anywhere. Needs A4.

**What:** `web/src/host.ts` grows from three members to the whole contract, so the page's side and the
shell's side can be built apart. The page's side is built and tested here against A4's stand-in; B2 to B8
build the shell's side.

Page → shell (each a message `{name, args, id}`; those that answer do so by `id`):

| Name | Does | Answer |
|---|---|---|
| `ready` | The page has drawn; the shell takes its launch screen away | |
| `setAppSwitch(name, on)` | Open at login, menu bar, Dock progress | |
| `dragWindow` | Mouse down on an empty part of the title bar: the window moves with the mouse | |
| `zoomWindow` | Double-click there: zoom, as a title bar does | |
| `chooseFolder(current)` | The Mac's folder panel | the path, or nothing |
| `themeChanged(theme)` | `light`, `dark` or `system`: the window's own parts follow | |
| `notifications` | Whether macOS lets vinylrip notify | `allowed`, `denied` or `unasked` |
| `openNotificationSettings` | System Settings, at vinylrip's notifications | |

Shell → page (a `vinylrip:host` event; `detail.name`):

| Name | The page does |
|---|---|
| `navigate`, with a hash | goes there: Settings, New rip, Rips, a rip from a notification or an opened file |
| `toggleSidebar` | what ⌃⌘S does |
| `undo` | in a text field, the field's own undo; anywhere else on Review, what ⌘Z does there today |
| `window`, with `fullscreen` | closes the 78px gap in full screen (the window buttons are gone), reopens it after |

`window.vinylripHost` itself carries what the page needs at once: the app's version and the switches' values.

**In the page:** the title bar tells the shell about drags (only when `host.native`); the theme switch tells
it; the key listener in `Shell.tsx` leaves ⌘, and ⌃⌘S to the shell when `host.native` (the menus have them,
and they'd fire twice); Settings › Notifications says "Notifications are switched off for vinylrip in System
Settings" with a button when the answer is `denied`.

**Tests:** in the browser, under `--fake-host`: each call made at the right moment, each event obeyed.


### B0. The spike

On the Mac. Worth a day at most. Its code may be kept as the start of B1 and B2 or thrown away; its answers
are written at the foot of this plan either way.

**What:** the smallest thing that can be put in front of a turntable: a Swift window with a web view; a
Python from python-build-standalone with vinylrip installed in it, inside the bundle; Homebrew's ffmpeg copied
in; the engine started by the app; all of it signed (ad hoc is enough) with the hardened runtime on.

**It answers:**

1. Does `swift build` make an AppKit and WebKit app with the Command Line Tools alone, or is Xcode needed?
2. Recording: does macOS ask for the microphone in vinylrip's name (with `NSMicrophoneUsageDescription` in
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

**If 2 or 3 can't be made to work** with a child Python, stop and say so before B1: the fallbacks (the shell
opening the input itself, or broader entitlements) change the plan and are Nik's call.

**Nik can:** double-click it and rip a side.


### B1. The bundle

On the Mac. Needs B0's answers.

**What:** `mac/build.sh` makes `dist/vinylrip.app` from a clean checkout, the same way every time:

1. Build the page (`npm ci`, `npm run build`) and vinylrip's wheel.
2. Fetch a pinned python-build-standalone release (3.13, Apple silicon, "install only"), checked against a
   checksum written in the script; install the wheel into it with its dependencies at pinned versions
   (`mac/requirements.lock`); take out what isn't needed (pip, tests, IDLE, Tk, `__pycache__`).
3. ffmpeg and ffprobe, built from source at a pinned version by `mac/build-ffmpeg.sh` and cached: static, no
   GPL parts, with libmp3lame and libsoxr (so the better resampler is always there; Homebrew's lacks it), no
   ffplay, no docs. Not a cut-down build: people drop all kinds of files. Then prove it's enough: the whole
   test suite with the bundle's `bin` first on `PATH`.
4. Compile the shell (`swift build -c release`) and lay out the bundle of section 1, with `Info.plist` made
   from a template: the version from `pyproject.toml`, the bundle identifier, `NSMicrophoneUsageDescription`
   ("vinylrip records from your audio interface."), `LSMultipleInstancesProhibited`, macOS 13 as the oldest.
5. Gather the licences of everything bundled into `Resources/licences/` (Python, numpy, scipy and what its
   wheel carries, mutagen, FastAPI and its dependencies, sounddevice and PortAudio, ffmpeg, LAME, soxr, the
   font).
6. Sign everything, inside out (every `.so` and `.dylib`, `python3`, ffmpeg, ffprobe, then the app), with the
   identity named in `VINYLRIP_SIGN_IDENTITY`, ad hoc if it's unset, with the entitlements B0 found.

And `mac/check.sh`, the check every later package runs (section 3): builds, launches on a pretend interface
(the shell passes `VINYLRIP_FAKE_INPUT` through as `--fake-input`) with temporary data, reads the port and key
the shell wrote for it, records ten seconds, stops, sees the rip, quits the app, and sees no `python` or
`ffmpeg` of its own left.

**Nik can:** `mac/build.sh && open dist/vinylrip.app`.


### B2. The shell

On the Mac. Needs A2, A5, B1. The large one.

**Starting.** A window at once, with a launch screen in the page's colours (the dotted paper, the mark), so
there's no blank second while Python starts. The shell makes a key, starts the engine with `--app`, the
folders of A3 and `Resources/bin` first on `PATH`, and waits for "ready". It asks for port 8766 (the page's
theme and sidebar are remembered per address) and takes any free one if that's taken. It puts the key in the
web view's cookie store and loads the page. The engine's stderr goes to `~/Library/Logs/vinylrip/engine.log`,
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
- "Choose a file" and "Choose a cover image" open the Mac's file panel (`runOpenPanel`); `alert` and `confirm`
  are answered natively (the page doesn't use them today; a page that one day does must not hang).
- Only the engine's own address stays in the window. Any other link (a Discogs page, a Bandcamp link) opens in
  the default browser.
- A link that downloads (the report as Markdown) asks where to save it.
- The right-click menu loses "Reload" and "Back" in a release build. In a debug build the web inspector is on.

**The menus.** Each either is a standard AppKit item or sends the page an A5 event; none does anything to a
rip itself.

| Menu | Items |
|---|---|
| vinylrip | About vinylrip · Settings… ⌘, · Hide, Hide Others, Show All · Quit ⌘Q |
| File | New Rip ⌘N · Open Recording… ⌘O (B6) · Close Window ⌘W |
| Edit | Undo ⌘Z (the `undo` event) · Cut, Copy, Paste, Select All (without these, ⌘C and ⌘V don't work in a web view) |
| View | Show / Hide Sidebar ⌃⌘S · Rips · To Review · Actual Size, Zoom In, Zoom Out · Enter Full Screen |
| Window | Minimize · Zoom · vinylrip (brings the window back) |
| Help | Keyboard Shortcuts (the page's own `?` help) |

The page's other keys (Space, J, K, I, O and the rest on Review) stay the page's.

**Tests:** `mac/check.sh`; the browser suite once more, in WebKit, against the engine the app started (the
check script prints its address and key); by eye, a list in the pull request: each menu item, each web-view
point above, launch with the engine made to fail (a wrong `PATH`).

**Nik can:** use the app for a whole rip, with the mouse and with the menus.


### B3. Closing, quitting, sleeping

On the Mac. Needs B2.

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


### B4. Notifications

On the Mac. Needs B2.

**What:** each `notify` line from the engine becomes a notification from vinylrip itself, with its icon.
Clicking one brings the window forward at that rip. macOS is asked for permission the first time one would be
sent, or when "Show system notifications" is switched on, not at first launch. Settings › Notifications shows
the `denied` line of A5 when macOS says no.

**Tests:** by eye, each of the five kinds (pretend interface; a rip made to fail), the click, and permission
refused.


### B5. The menu bar item

On the Mac. Needs B2. There is no mock of this; Nik looks at it on the Mac before it's called done.

**What:** while a record is being recorded, and the "menu bar" switch is on, a status item: a dot and the time,
`● 07:42`, in the menu bar's own font with fixed-width digits so it doesn't jiggle. Clicking it opens a menu:
the L and R levels as two bars moving at the meters' rate; the status line as the Recording page gives it
("Playing", "Needle up", …); "Stop Recording"; "Open vinylrip". It appears when recording starts and goes when
it ends. It takes the time, levels and status from `/api/record/events` and stops with `/api/record/stop`: the
same stream and the same call the page uses, so the two can't disagree.

**Tests:** a pure function from the stream's lines to what the item shows, tested with `swift test` if B0
found the tools for it, else from `mac/check.sh`; by eye: appears, counts, meters move, Stop stops, with the
window closed throughout.


### B6. The Dock, and files from Finder

On the Mac. Needs B2, A3.

- **Progress on the Dock icon** while ID'ing tracks or making files, when its switch is on: a bar under the
  icon, from the fraction `/api/activity` gives for what's running (extend the activity answer if the
  fraction isn't in it), gone when it's done. No badge.
- **A recording dropped on the Dock icon, opened with File › Open Recording…, or opened from Finder with
  "Open With"** becomes a rip: the shell hands its path to `inbox/local` (A3) and sends the page to the new
  rip. The app says it can open WAV, AIFF, FLAC and MP3 (`CFBundleDocumentTypes`, as an alternate, so it
  doesn't take those files over from the Music app).

**Tests:** `mac/check.sh` opens a file with `open -a`; by eye: the Dock bar during a make, a drop on the icon.


### B7. The app's switches

On the Mac. Needs B2.

**What:** `setAppSwitch` and the values in `window.vinylripHost` become real. "Menu bar" and "Dock progress"
are kept in the app's own preferences and obeyed by B5 and B6. A fourth switch, "Check for updates automatically", is added to the page's list
(`AppSwitch` in `host.ts`) for C2 to obey. "Open vinylrip at login" registers the app as a
login item (`SMAppService`), and shows what macOS says is so, not what was last clicked: a person can switch
it off in System Settings.

**Tests:** by eye, each switch, and the login item appearing in System Settings › General › Login Items.


### B8. Choosing the folder

On the Mac. Needs B2, A3.

**What:** `chooseFolder` opens the Mac's folder panel at the current folder, with "New Folder" allowed, and
answers with the path. If the chosen folder is one macOS guards (Desktop, Documents, a removable drive), the
permission question comes up in vinylrip's name at the first rip made there; check that it does and that
refusing it gives the plain sentence of A3, not a stack of errors.

**Tests:** by eye: Music, an external drive, Documents refused.


### B9. The icon and About

On the Mac. Needs B2.

**What:** an app icon made from the page's mark by a script (`mac/icon/`: one SVG in, the `.icns` out), in the
shape macOS icons take. Nik may redraw the SVG; the script stays. "About vinylrip": the version, one line of
what it is, and "Acknowledgements", which opens the bundled licences.

**Nik can:** see vinylrip in the Dock, in ⌘-Tab and in Finder under its own face.


### C1. Signing and handing it over

On the Mac. Needs everything in B. The app is for other people too (decided 11 December), so this is the full
road.

**Needs from Nik first:** membership of the Apple Developer Program (99 US dollars a year, and Apple can take a
day or two to approve it), a "Developer ID Application" certificate in the keychain, and a notarisation
profile stored with `notarytool store-credentials`. Start this early: nothing else in the plan waits on it,
but C1 can't finish without it.

**What:** `mac/release.sh`: build (B1), sign inside out with the Developer ID and the hardened runtime, make a
disk image with the app and a shortcut to Applications, send it to Apple to be notarised, staple the answer
on, and check the result the way a downloaded copy is checked (`spctl`, and opening it on a second user
account). The version comes from `pyproject.toml`; the script refuses a version that has been released before.

**While developing:** `mac/install.sh` builds, signs with the same identity and copies to `/Applications`. Not
ad hoc: an ad-hoc signature changes with every build, and macOS then forgets the microphone permission.

**Before the first copy leaves:**
- A LICENSE in the repo (`docs/before-launch.md`: the GPL is the simple choice, given mutagen), and the
  bundled licences of B1 complete.
- `docs/before-launch.md`'s other items.
- The README's setup rewritten around the app, with the command line as the second way in: where the app
  keeps things (A3), what it asks permission for and why, what closing the window and the lid do (B3), how to
  bring rips over (A3b).

**Tests:** on a second user account on the Mac (a clean one, no Homebrew, no Python): download the disk image
through a browser, install, first launch with no warning from macOS beyond "downloaded from the internet", the
microphone question, one whole rip.


### C2. Updates

On the Mac. Needs C1, and B0's tenth answer.

**What a person sees:** vinylrip checks once a day and at launch. When there's a newer version: a window with
what's new and "Install Update"; it downloads, checks the download, replaces the app and reopens it. "Check for
Updates…" in the vinylrip menu, and in Settings › General › The app a switch, "Check for updates
automatically" (on). It asks once, early on, whether to check automatically, as Mac apps do.

**How:** Sparkle 2, the library most Mac apps outside the App Store use for this.
- An update is trusted only if it carries two signatures: Apple's (the Developer ID, C1) and Sparkle's own
  (an EdDSA key; the private half lives in Nik's keychain and is never in the repo, the public half in
  `Info.plist`). Losing the private key means no installed copy can be updated again: back it up.
- `mac/release.sh` grows: after notarising, sign the disk image for Sparkle, add an entry to the feed (the
  "appcast": version, date, the oldest macOS, what's new, the download's address and signature), and publish
  both.
- **Where they're published** is question 1 below. The feed and the downloads must be reachable by anyone,
  without signing in, at an address that stays the same for good: it is written into every copy.
- What's new comes from a `CHANGELOG.md` kept in the repo, the newest entry shown in the update window.

**Never update in the middle of something.** While a record is being recorded, tracks are being ID'd or files
are being made, an update that's ready waits, and "Install Update" says why. The shell asks the engine
(`/api/activity`), as B3 does before quitting. A check that finds one mid-recording shows nothing until the
recording has stopped.

**The engine's data across versions.** A newer app opens an older version's rips and settings (`migrate.py`
is where that's handled today); an older app that meets newer data says so and stops, instead of guessing.
Add a test for each direction.

**Tests:** by `mac/check.sh`: build version N and N+1, serve N+1's feed from a folder on the Mac, launch N
with the feed's address overridden, let it update, see N+1 running with N's rips intact. A feed entry with a
bad signature is refused. An update offered during a pretend recording waits. By eye: the update window's
words and looks.


### Q2. The whole journey, in the app

On the Mac, with a real turntable. Nik, with an agent keeping the list.

Q1's journey and side roads again, in the installed app, and what only the app has: first launch on a clean
account; the microphone question, allowed and refused (the page must say what to do, not show an empty meter);
both sides of a record with the window closed and only the menu bar item to go by; "Stop" from the menu bar;
a notification clicked; quit while recording, while making; the Mac left to itself for a whole side; the lid
closed mid-side; the interface unplugged mid-side; a file dropped on the Dock; open at login across a restart;
the folder changed to an external drive, then the drive unplugged; light and dark, following the system as it
changes; full screen; a second launch while it's running.

Each difference is fixed, or written down as intended.


## 6. Decisions

Proposed here; a word from Nik changes any of them.

| | Proposed | Where |
|---|---|---|
| The wrapper | A small Swift shell with a web view (Tauri weighed on 11 December: its updater and Sparkle do the same job, and the menu bar meters are easier in Swift) | section 1 |
| How Python is bundled | A whole relocatable Python, not a frozen one | section 1, B1 |
| ffmpeg | Built from source, pinned, with LAME and soxr | B1 |
| Where the work is done | Stage A anywhere; B, C and Q2 in Claude Code on Nik's Mac | section 3 |
| Where it lands | `main`, package by package, after the layout is merged | section 4 |
| The engine's address | `127.0.0.1:8766` with a key made each launch | A2, B2 |
| Rips and settings | `~/Library/Application Support/vinylrip/` | A3 |
| Recordings | `~/Music/vinylrip/Recordings/`, not named anywhere, not movable from the page | A3 |
| Files made | `~/Music/` by default; chosen in Settings › Output | A3, B8 |
| Closing the window | Doesn't quit | B3 |
| Quitting while busy | Asks first | B3 |
| The menu bar item | Only while recording | B5 |
| Dock | Progress only, no badge | B6 |
| Oldest macOS | 13 (Ventura): the login item and the web inspector need it | B1 |
| Sandbox, Mac App Store | Neither: the app starts Python and ffmpeg and writes where it's told | C1 |
| Who it's for | Other people too (decided 11 December): Developer ID, notarised, a LICENSE first | C1 |
| Updates | Built in (decided 11 December): checked daily, installed from inside the app, never mid-rip | C2 |


## 7. Questions for Nik

1. **Where are updates published?** The repo is private, so its releases can't be downloaded by other
   people's copies. Either the repo goes public (releases hold the downloads, GitHub Pages holds the feed), or
   a second, public repo or a small site holds just the downloads and the feed. The address can't change later.
2. **Apple silicon only?** One build for M-series Macs is simplest. Intel as well means building and testing
   everything twice.
3. **Should your existing rips come over** from the checkout (A3b), or does the app start empty?
4. **Closing the window keeps the app running** (B3). Right, or should the red button quit when nothing is
   happening?
5. **The bundle identifier**: `com.<something>.vinylrip`. It's hard to change once permissions and settings
   hang off it. A domain you own, reversed, is the custom.
6. **Swift, and agents working on your Mac** for stages B and C: are you happy with both?


## 8. Pros, cons and what lasts

### For this plan

- **The engine and the page don't change.** The app is a shell around what's already tested, so the tests and
  the browser stay useful for good.
- **The browser stays a second way in.** `vinylrip serve` keeps working: if the app breaks, records can still
  be ripped and problems looked into.
- **Native where it shows.** The menu bar meters, Dock progress, notifications under vinylrip's name and the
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
- **Two things rest on the spike:** the microphone reaching a child process, and Sparkle without an Xcode
  project.

### Permanent once the first copy ships

| | Why it can't change | Proposed |
|---|---|---|
| The address updates come from | Written into every copy | A domain Nik owns, not a repo's address |
| The update signing key | Lost, no installed copy can be updated again | In the keychain, with a copy kept somewhere other than this Mac |
| The bundle identifier | Permissions, settings and the login item hang off it | Under that same domain, reversed |
| The licence | Hard to change once others hold copies | The GPL (mutagen) |

### What comes round every year

- **The Apple Developer Program**, 99 US dollars. If it lapses, copies already notarised keep working, but
  nothing new can be signed or notarised until it's renewed.
- **A new macOS each autumn.** Signing, permissions and the web view tighten most years. Try the app on the
  beta in summer; run Q2's list on the release.
- **Safari's engine arrives with macOS, not with the app.** A person's system update can change how the page
  behaves with no release of ours. A1's WebKit run, on the newest macOS, is the early warning.
- **What's inside the bundle ages.** Python 3.13 has security fixes until October 2029; numpy and scipy leave
  old Pythons behind after a few years; ffmpeg has security fixes of its own. Once a year: move the pins in
  `mac/requirements.lock` and `mac/build-ffmpeg.sh`, run everything, release. The pins are what make an old
  version buildable again.

### People's rips

- **Old rips open in new versions**, always. C2 has a test for each direction; it's a promise from the first
  version on.
- **What's made is theirs whatever happens to the app:** ordinary tagged files in their Music folder, with
  nothing only vinylrip can read. Keep that true.
- **A way back from a bad release:** earlier downloads stay up, and no version changes the data in a way an
  older one can't recognise and refuse.

### When it breaks in someone else's hands

- **Their errors aren't seen.** There's a log, and "Show the log" on a failed start, and no crash reporting.
  Decide whether "send me the log" is enough to begin with (it probably is), and where people send it: a
  private repo has no public issues.
- **Interfaces vary.** The first people to use it will have audio interfaces and macOS versions nobody here
  has tried.
- **The lookups can go away.** Discogs, Apple Music and Bandcamp can change their pages or their terms. The
  typed tracklist is the way in that can't break: it stays first-class.


## 9. Not part of this

- Beta or early-access update channels; updates that install without asking.
- The phone link (`--lan`) from the app. The command line keeps it.
- Asking the key of a browser on this Mac for plain `vinylrip serve` (A2 does it for the app only).
- Moving the recordings to another folder or drive from the page.
- The Discogs token in the Keychain.
- Intel Macs, unless question 2 says otherwise.
- The Mac App Store.
- Anything the layout plan's section 8 left out.
