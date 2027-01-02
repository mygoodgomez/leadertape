# The Mac app

How Leadertape's Mac app is put together: what's in it, how its parts talk, what each part of the shell does, and
how it's built and checked. Making and publishing a release, and updates, are in [releasing.md](releasing.md).

The app is a thin native shell around what Leadertape already was: the same page, served by the same Python engine,
in a window of its own, with a Dock icon, a menu bar item while a record plays, and notifications under its own name.
`leadertape serve` in a browser keeps working beside it.

Contents: [what it is](#what-it-is), [why it's built this way](#why-its-built-this-way),
[rules for changing it](#rules-for-changing-it), [the engine, started by the app](#the-engine-started-by-the-app),
[the shell](#the-shell), [the bridge](#the-bridge), [closing, quitting and sleeping](#closing-quitting-and-sleeping),
[notifications](#notifications), [the menu bar item](#the-menu-bar-item),
[files from the Finder, the Dock and the window](#files-from-the-finder-the-dock-and-the-window),
[recordings used where they are](#recordings-used-where-they-are),
[what macOS has to allow](#what-macos-has-to-allow), [the app's switches](#the-apps-switches),
[opened where it can't be updated](#opened-where-it-cant-be-updated), [the icon and About](#the-icon-and-about),
[rips and settings across versions](#rips-and-settings-across-versions), [the bundle](#the-bundle),
[checking it](#checking-it), [not part of it](#not-part-of-it).


## What it is

```
Leadertape.app/Contents
├── MacOS/Leadertape          the shell (Swift): window, menus, menu bar item, Dock, notifications
├── Frameworks/Sparkle.framework   updates (releasing.md)
├── Resources/python/         a whole Python 3.13, with Leadertape and its dependencies installed in it
├── Resources/bin/            ffmpeg and ffprobe
├── Resources/lib/            the libraries the two share: ffmpeg's own
├── Resources/licences/       the licences of everything bundled, with a README.txt
├── Resources/Assets.car, Leadertape.icns   the icon
└── Info.plist
```

Three kinds of process:

```
Leadertape (the shell)
   └── python -m leadertape serve --app           the engine, started and stopped by the shell
          ├── python -m leadertape.capture.record_worker   while recording
          └── ffmpeg, ffprobe                              as needed
```

How they talk:

| From → to | How | For |
|---|---|---|
| shell → engine | HTTP to `127.0.0.1:<port>`, with the engine's token | the meters (`/api/record/events`), Stop, a file opened from the Finder, what's running as the app quits (`/api/activity`) |
| engine → shell | JSON lines on the engine's stdout | `ready` with the port, each notification to show, what's running as it changes, a file to show in the Finder |
| page → shell | `window.leadertapeHost.post(…)`, passed on to `window.webkit.messageHandlers.leadertape` | the app's switches, the title bar, choosing a folder or file, … ([the bridge](#the-bridge)) |
| shell → page | a `leadertape:host` event on `window` | menu commands, a notification clicked, full screen, … ([the bridge](#the-bridge)) |

The shell never reads the page to learn what the engine is doing, and the menu bar item never depends on the window:
macOS slows down a web view that's hidden, and the menu bar item has to work with the window closed.


## Why it's built this way

- **A Swift shell.** What the app adds are AppKit things: a status item with live meters, Dock progress,
  notifications, a title bar with real window buttons. Swift reaches them directly. pywebview reaches them through
  PyObjC with the engine and the window in one process; Tauri adds Rust for less native reach; Electron would ship a
  whole Chromium, and its menus can't easily hold the menu bar item's live meters. The Swift is kept small (about
  3,500 lines with their comments) and knows nothing about rips: it shows, starts, stops and relays.
- **A real Python, not a frozen one.** The recorder starts its worker with `sys.executable -m
  leadertape.capture.record_worker` (`server/recorder.py`). A PyInstaller-style bundle has no such interpreter. A
  relocatable Python from python-build-standalone does, so the engine runs in the app exactly as it runs from a checkout.
- **HTTP on a port, not a custom URL scheme.** A `leadertape://` scheme handler would give the page a fixed address,
  but audio elements and long-lived event streams through a scheme handler are a known source of trouble in
  WKWebView. The server was there already.
- **Swift without a project file.** The shell is a Swift package (`mac/Package.swift`), built with `swift build` and
  made into `Leadertape.app` by `mac/build.sh`. No `.xcodeproj`: they don't merge, and can't be reviewed. The Command
  Line Tools are enough; Xcode 26 or later only adds the icon's Liquid Glass ([the icon](#the-icon-and-about)).

Decisions that shape the rest:

| | |
|---|---|
| Macs | Decision: Apple silicon only |
| The oldest macOS | Decision: 14. numpy and scipy are built on Accelerate from 14, and are about 40 MB bigger for 13; 15 or later saves nothing more. `MACOS` at the top of `mac/build.sh` moves the wheels, ffmpeg's build and `LSMinimumSystemVersion` together |
| Sandbox, Mac App Store | Decision: neither. The app starts Python and ffmpeg and writes where it's told |
| Who it's for | Decision: other people too, so it's signed with a Developer ID and notarised (releasing.md) |
| Where it's built | Decision: on the developer Mac, where releases are signed, so the update key never goes to GitHub. |
| A recording the person already has | Decision: used where it is, never copied, never trashed |
| A recording that has moved | Decision: "Locate…", checked by its checksum; no bookmarks |
| The files made | Decision: not followed after the success screen. File › Show in Finder only there, and the review's "Made" folder; no dragging them out of the window |
| Rips made from a checkout | Decision: not brought over. The app starts empty; a checkout's rips still open with `leadertape serve` |
| Closing the window | Decision: doesn't quit |
| Open at login | Decision: none. It was built, then removed: no need for it, and it can only complicate things. Don't add it back |
| The licence | Decision: GPL-3.0-or-later (`LICENSE`); contributions may be relicensed by the copyright holder (`CONTRIBUTING.md`), for a Mac App Store exception one day |


## Rules for changing it

**The native part**

- **The shell knows nothing about rips.** No rule about a rip's states, words or files is written in Swift. If the
  shell needs to know something, the engine tells it in a form ready to show: a title, a fraction, a sentence. The
  words stay in one place, and the Swift stays small enough to check by hand.
- **`leadertape serve` in a browser keeps working exactly as it does.** Every engine change for the app sits behind
  `--app`, `--fake-host`, or a setting whose default is the browser's behaviour. The command line (`leadertape FILE
  …`) isn't touched.
- **Real Leadertape data is never used for a check.** Everything a script or an agent launches gets
  `LEADERTAPE_HOME`, `LEADERTAPE_CACHE`, `LEADERTAPE_ENV` and its folders pointed at a temporary place.
- **No secrets in the repo.** Signing identities, notarisation credentials and the update key live in the login
  keychain and are named, not written, in scripts.
- **The files made aren't followed.** After the success screen nothing in the app or the engine looks for them,
  checks them or offers them, beyond the review's "Made" line, whose folder shows them in the Finder when it's
  pressed (the engine finds what's still there then). The recording is the only file a rip keeps track of.
- **A change to the shell shows what it did:** `mac/check.sh` ([checking it](#checking-it)), a screenshot of the
  window, and, for what a script can't see (the menu bar, the Dock, a notification, a permission question), a list in
  the pull request of what was looked at by eye and what wasn't.

**The tests**

- **Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass.** The browser tests find things
  by their words and roles, so a change may have to change some: only to follow a change asked for, and the pull
  request says which and why.
- **Choose [local tests](checks.md#choosing-local-tests) by what could break.** Run focused regressions while
  working and the relevant unit tests and type checks before opening a PR. Run the affected tests three times
  for changes to concurrency, playback or the timing of recording, and for fixes to flaky tests. Every PR needs
  **Checks on a Mac** on its latest commit. Run the full suite [before releasing](releasing.md#making-a-release).
- **After changing `server/schemas.py`**, run `.venv/bin/python -m leadertape.server.openapi` and commit
  `web/src/api.gen.ts`.

**The page**

- How it looks is in [design-system.md](design-system.md). Use the page's own parts (`web/src/ui.tsx`) and colours. No
  rounded corners, no new font.
- It's a *recording*, not a take. *Release info* is what you give a rip; "tracklist" is only the list of tracks. *ID
  tracks*, *ID'ing tracks*. A record with no release is *not released*, never "unknown". The *interface* and its
  *inputs*. *Volume* for how loud the files are; "level" only for the input meter. A track's *start* and *end*. *Files*,
  unless they really are all MP3s. *Split* a track in two, *Join* it with the next, *Separate* one that's joined: things
  done to a track, named with it ("Split B2 at 24:35"). Never "a split" or "a track change", which are the engine's.
- A button named in a sentence goes in curly quotation marks: At “Stop”, “ID tracks” starts.
- A folder is written from the home folder down, with " › " between the parts ("Music › Leadertape › Raw
  Recordings"), never as `/Users/…`; the whole path is in its help balloon. `pathText` in `format.ts` does it.
- The path is the control that shows a file in the Finder. "Show in Finder" is only ever a menu item.


## The engine, started by the app

The shell runs `python3 -m leadertape serve --app` (hidden, as `--fake-input` is), in `server/shell.py` and `serve()`
in `cli.py`, with `Resources/bin` first on `PATH`, `PYTHONDONTWRITEBYTECODE=1` and no `PYTHON…` variable from outside
(`Engine.swift`). Under `--app`:

- **Ready, as a line.** One JSON line on stdout once it's listening: `{"t": "ready", "port": 8766, "version": "0.1.0",
  "settings": …}`, `settings` being where System Settings' panes are on this Mac's macOS
  ([what macOS has to allow](#what-macos-has-to-allow)). `--port 0` picks a free port.
- **Answering first, the sound code after.** The engine starts without numpy, scipy and what's built on them
  (`rip/sound_code.py`), most of what it would load, and loads them in a thread of its own a second after its first
  answer (`LoadsSoundLater` in `server/app.py`). A waveform or an ID asked for sooner loads them itself.
- **Only the shell's lines go to stdout.** The engine points its own stdout at stderr as it starts, for every child it
  starts too (a stray `print`, a library, ffmpeg); only the shell's lines are written to the real one. stderr goes to
  `~/Library/Logs/Leadertape/engine.log`, started afresh at 5 MB; the shell's own log is `shell.log` beside it.
- **The lines:** `ready`; `notify` (`{"t": "notify", "kind", "text", "rip"}`: [notifications](#notifications));
  `activity` (`busy`, `recording`, `progress`: what's running, as it changes:
  [closing, quitting and sleeping](#closing-quitting-and-sleeping)); `reveal` (`{"t": "reveal", "paths"}`: a file,
  or several in one folder, to show in the Finder selected together, which the engine doesn't do itself under
  `--app`).
- **It stops when the shell does.** stdin closing stops the server as Ctrl-C does, with status 0, and the record worker
  keeps what's recorded. So an app that crashes leaves nothing running. Anything written on stdin is ignored.
- **The token, every time.** The shell makes a token each launch (`SecRandomCopyBytes`, 32 bytes) and gives it to the
  engine as `LEADERTAPE_TOKEN`; without one, or with one under 16 characters, `--app` refuses to start (exit 2). The
  engine takes it out of its environment once read, so the record worker and ffmpeg aren't given it. It's in no file
  and no log (only a launch by `check.sh` writes it, into its own info file, readable by its user alone). Under
  `--app` the engine asks every request for it, GETs and the page itself included, and leaves it out of the page:
  otherwise anything on the Mac that reaches the port (another account's browser, say) could load the page, read the
  token there, and read and change that person's rips.
  - **Carried** in the `X-Leadertape-Token` header, or in the cookie `leadertape_token`, which the shell puts in the web
    view's cookies before every load (`tokenCookie`, `loadEngine`), so what the page can't add a header to carries it
    too: its scripts, the event streams, a recording on an `<audio>` element, the covers, a download. The page is given
    it as `window.leadertapeHost.token` and sends it in the header with what it sends itself (`host.token`).
  - **The cookie:** host-only for `127.0.0.1`, Path `/`, HttpOnly, SameSite=Strict, not Secure (plain http on the
    loopback), and a session cookie, as the token is new each launch.
  - **A change still needs the header.** The cookie alone opens what changes nothing; a header with the wrong token is
    refused even with the right cookie. Refused: 403, "Leadertape's engine answers only the Leadertape app."
  - `leadertape serve` in a browser, and `--fake-host`, write the token into the page, as before; `guard` in
    `server/app.py` answers only to the hosts `localhost` and `127.0.0.1`, and anything that changes something needs it.
- **Ports.** Each user account's engine listens on 127.0.0.1 on a port of its own: the shell starts from one of its
  own in 8766 to 8775 (the first account made, uid 501, at 8766; the next at 8767, and so on), takes the next free one
  in that range, and only with all of them taken any free port. The page keeps its theme, its sidebar and each rip's
  EQ in `localStorage`, which goes by address, so the port should stay the same from one launch to the next. The shell
  only ever talks to the port its own engine said it's listening on.
- **Other user accounts** can open Leadertape while another has it open: there's no `LSMultipleInstancesProhibited`
  (it would refuse every other account while one has it open, and as closing the window doesn't quit, one usually
  has). Each account has its own of everything: rips, settings, the cache and the Discogs token (`~/Library/Application
  Support`, `~/Library/Caches`), logs, the shell's switches and window, the page's storage, temporary files, and the
  token. Nothing of Leadertape's is in `/tmp`, `/Users/Shared` or a fixed socket or lock. Core Audio lets two
  programs record from one input at once.
- **One copy for each account.** Launch Services sends a second launch in the same account to the Leadertape that's
  running, but not a copy somewhere else (one in Applications and another in Downloads) nor `open -n`, which would
  start a second engine on the same rips. So a launch that finds another Leadertape running for this user
  (`OneCopy.swift`, `NSRunningApplication`) starts no window, engine or Dock icon, hands what it was asked to open to
  that one, and quits.


## The shell

`mac/Sources/Leadertape/`, `main.swift` saying which file is which: `AppDelegate.swift` (launch, the window, the web
view), `Engine.swift`, `Screens.swift` (the launch screen, and the engine that didn't start), `WebView.swift`,
`Bridge.swift`, `Menus.swift`, `Quitting.swift`, `Notifications.swift`, `MenuBar.swift`, `Dock.swift`, `Finder.swift`,
`Switches.swift`, `SystemSettings.swift`, `Applications.swift`, `OneCopy.swift`, `About.swift` and `Updates.swift`.

**Starting.** A launch screen in the page's colours, drawn natively, is there from the first moment, so there's no
blank second while Python starts: the dotted paper, the title bar's mark and name at 2.5 times their size in the
middle under the title bar, and the version. At the page's `ready` it turns into the page in 0.58 s
(`LaunchScreen.handOff`): the version goes, the mark and name shrink up onto the page's own title, at the page's zoom,
and the paper fades. For that the name is in the page's own font, read from the engine's files
(`Palette.pageFontFile`; SF Mono if it isn't there), at the sizes the page has it (`LaunchTitle`: change the title in
`Shell.tsx`, and change them too), and the page says `ready` only once its font has loaded. Under Reduce motion it
fades, over 0.2 s, and nothing moves. Its dots move as the page's do (`web/src/moving-paper.js`: brightness drifting
in soft patches, and single dots flickering into characters), the brightness livelier, and the page starts as lively
and settles to its calm within a couple of seconds, so nothing jumps at the hand-over. The characters are only on Rips
and To review: New rip and a rip's own pages have the drifting brightness alone. Both are still under the system's
Reduce motion. First the shell checks where it's running from ([opened where it can't be
updated](#opened-where-it-cant-be-updated)). Then, while the engine starts, it asks for the microphone
(`AVCaptureDevice.requestAccess`), and the page waits for the answer, so Record can't be pressed while macOS's
question is up: with the question on the screen, the interface doesn't start. Not on the pretend interface
(`LEADERTAPE_FAKE_INPUT`), so `check.sh` never puts the question on the screen.

**An engine that didn't start, or stopped:** "Leadertape couldn't start" or "Leadertape stopped", the reason in a
sentence (stopped before it was ready; stopped; not ready within a minute; couldn't be started at all), the end of what
that start wrote to `engine.log`, "Try again" (the engine again, behind the launch screen) and "Show the log"
(`engine.log`, selected in the Finder). A rip that was recording is kept by the record worker, and shows as
interrupted on the next start.

**The window.** One window. Full-size content, the title hidden, the window buttons in the page's 78px at the left of
its 38px title bar (an empty toolbar in the unified compact style); at least 1100 × 700; its size and place
remembered; its background, its buttons and the shell's own screens follow the page's theme (`themeChanged`), and
start the next launch as the page last had them, so nothing flashes white. Full screen hides the toolbar with the menu bar (`.autoHideToolbar`: shown, macOS would put it over
the page's title bar as an opaque bar), and sends the page `window` as it begins and ends. Dragging the window by the page's title bar is decided by the shell in `mouseDown`, from where the
page says its title bar and the things in it to click are (`titleBar`): a message from the page would come after the
press is over. A double-click there zooms, as the Mac's setting says. Opened hidden (`open -j`, or a login item set to
hide), it stays hidden, its window shown when the app is, from the Dock or the menu bar; otherwise it comes to the front.

**The web view.**
- Sound may play without a click first (`mediaTypesRequiringUserActionForPlayback = []`).
- Tab reaches buttons and links (`tabFocusesLinks`), as in Chrome.
- No swipe back or forward, no pinch zoom. Zoom is the View menu's, remembered.
- "Choose a cover image" opens the Mac's file panel (`runOpenPanel`); a recording is chosen through the bridge
  (`chooseFile`), so it's used where it is.
- `alert`, `confirm` and `prompt` are sheets, so a page that ever uses one doesn't hang.
- Only the engine's own address stays in the window: other links and new windows open in the default browser. A
  download (the report as Markdown), and anything the web view can't show, asks where to save it, starting in
  Downloads.
- The right-click menu loses Reload, Back and Forward in a release build; a debug build has the web inspector.
- Messages are taken only from the engine's page.

**The menus.** Each item is one of AppKit's own or sends the page an event ([the bridge](#the-bridge)); none does
anything to a rip itself. What goes to the page is disabled while the page isn't shown.

| Menu | Items |
|---|---|
| Leadertape | About Leadertape · Check for Updates… · Settings… ⌘, · Hide, Hide Others, Show All · Quit ⌘Q |
| File | New Rip ⌘N · Open Recording… ⌘O · Show in Finder ⇧⌘R (only while the success screen is up) · Close Window ⌘W |
| Edit | Undo ⌘Z (the `undo` event) · Redo ⇧⌘Z · Cut, Copy, Paste, Select All (without these, ⌘C and ⌘V don't work in a web view) |
| View | Toggle Sidebar ⌃⌘S · Rips · To Review · Actual Size ⌘0, Zoom In ⌘+, Zoom Out ⌘− · Enter Full Screen |
| Window | Minimize · Zoom · Leadertape (brings the window back) |
| Help | Keyboard Shortcuts (the page's `?` help) |

The page's other keys (Space, J, K, I, O and the rest on Review) stay the page's. In the app the page leaves ⌘, and
⌃⌘S to the menus, and Review's ⌘Z stays the page's, with `preventDefault`.


## The bridge

`web/src/host.ts` is the page's side, and the contract: everything the page and the shell say to each other goes
through it, and nothing else in the page asks where it's running. `Bridge.swift` is the shell's side.

- **Page → shell:** a message `{name, args, id}` given to `window.leadertapeHost.post`. Those that answer do so by `id`,
  as a `leadertape:host` event `{name: "answer", id, value}`; in the page each is a promise, which in a browser is
  `null` at once. A message the shell doesn't know is noted, and answered with `null` if it asks, so a page newer than
  its shell never waits.
- **Shell → page:** a `leadertape:host` event on `window`, `detail.name` saying which; the page listens with
  `onHost(name, fn)` or `useHostEvent`.
- **What the page needs at once** is in `window.leadertapeHost` as it loads: the app's version, the switches' values,
  `microphone`, and the token. The shell puts that script in the page again whenever a switch changes, so a page loaded
  again has them as they are.
- **`host.native`** is true when `window.leadertapeHost` exists, and is looked at when asked, not when `host.ts` loads.

Page → shell:

| Name | Does | Answer |
|---|---|---|
| `ready` | The page has drawn, its title in its own font; the launch screen hands over to it | |
| `setAppSwitch(name, on)` | One of the app's switches ([the app's switches](#the-apps-switches)) | |
| `titleBar(place)` | Where the title bar is and the things to click in it, `{height, holes: [[x, y, width, height], …]}` in CSS pixels, sent whenever they may have moved (at most once a frame) | |
| `chooseFolder(current)` | The Mac's folder panel, opened at `current`, "New Folder" allowed | the path, or `null` |
| `chooseFile(purpose, folder?)` | The Mac's file panel for a recording: `open` ("Choose a file" on New rip) or `locate` (opened at `folder`, where the recording was) | the path, or `null` |
| `menus(state)` | What the menus can do now: `{showInFinder: true}` only while the success screen is up | |
| `themeChanged(theme)` | `light`, `dark` or `system`: the window's own parts follow | |
| `notifications(ask?)` | Whether macOS lets Leadertape notify; with `"ask"`, macOS asks first if it hasn't yet | `allowed`, `denied` or `unasked` |
| `openNotificationSettings` | System Settings, at Leadertape's notifications | |
| `openFilesAndFoldersSettings` | System Settings, at Privacy & Security › Files and Folders | |
| `dropped` | Where the files just dropped on the window came from | the paths, or `null` |
| `microphone` | Whether macOS lets Leadertape record | `allowed`, `denied`, `unasked`, `restricted` or `reopen` |
| `askForMicrophone` | "Ask for permission again" ([what macOS has to allow](#what-macos-has-to-allow)) | (the `microphone` event) |

Shell → page:

| Name | The page does |
|---|---|
| `navigate`, with a hash | goes there (only the page's own `#/…` addresses), leaving the field being typed in first |
| `toggleSidebar` | what ⌃⌘S does |
| `undo` | in a text field, the field's own undo; on Review, the review's ⌘Z |
| `window`, with `fullscreen` | closes the 78px gap in full screen, reopens it after |
| `showInFinder` | what the success screen's “Show files” does |
| `shortcuts` | what `?` does |
| `microphone`, with `allowed` | Updates the meter, the notice and whether Record is available |
| `appSwitch`, with `switch` and `on` | a switch the shell set itself (Sparkle's question answered): Settings shows it at once |

**The pretend app.** `leadertape serve --fake-host` (hidden) serves the page with `window.leadertapeHost` set to a
stand-in, so everything behind `host.native` can be seen and tested in a browser. The stand-in is
`web/src/fakehost.tsx`, a second script in the page's build (`fakehost.js`, beside `index.html`), served only under the
flag. It keeps the switches in memory, records every call in `window.leadertapeHostCalls`, answers `chooseFolder` and
`chooseFile` with a box to type a path in, sets what it says macOS allows with
`window.leadertapeHost.answers.notifications` and `refuseMicrophone()`, and sends any event with
`window.leadertapeHost.send(name, detail)`. `LEADERTAPE_MACOS=14.6 leadertape serve --fake-host` pretends another
macOS.


## Closing, quitting and sleeping

`Quitting.swift`, and `/api/activity`'s `busy` and `quit` from `server/shell.py`.

- **Closing the window doesn't quit.** The app stays in the Dock and whatever is running carries on; clicking the Dock
  icon brings the window back where it was.
- **Quitting while something runs asks first, in the engine's words.** `/api/activity`'s `quit` is `{heading, text,
  keep, quit}`, or null when quitting loses nothing. Recording: "A record is being recorded." / "Quitting stops the
  recording and keeps what's recorded.", “Keep recording” and “Stop and quit”. ID'ing tracks or making files: that it's
  interrupted and can be started again from the rip, with “Carry on”. A recording that's been stopped and is being
  saved asks nothing: quitting waits for it. The question is asked of `/api/activity` as the app quits, so it's never
  stale; if the engine doesn't answer within 3 s, the app quits without asking (a recording is still kept).
- **The question** is a sheet on the window, brought back if it was closed or minimised (an app-modal alert if a panel
  is already open on it). Return is the button that doesn't quit. ⌘Q, Quit in the Dock, logging out, shutting down and
  SIGTERM all ask, through `applicationShouldTerminate`; SIGTERM's handler asks from the run loop, as the main queue
  isn't served while the app waits for the answer.
- **Stopping the engine:** stdin closed, 8 s, ended, killed; then anything the engine started and left running is
  ended too, as it's all in the engine's process group. After “Stop and quit” during a recording the app is gone in
  under a second.
- **The Mac doesn't fall asleep by itself** while a recording, an ID or a make runs, and macOS doesn't slow the app
  down for being in the background. The engine looks at what's running twice a second (in memory, no rips read) and
  says so as it changes, on an `activity` line: `{"t": "activity", "busy": "Recording", …}`. While `busy` isn't null the
  shell holds one `ProcessInfo` activity (user-initiated, idle system sleep off) named in its words, so `pmset -g
  assertions` lists `PreventUserIdleSystemSleep named: "Recording"`. A line rather than polling: polling would list
  every rip every few seconds for as long as the app runs, and would itself be slowed by App Nap. Closing a laptop's
  lid still sleeps it, and the recording then stops, keeping what's recorded. macOS usually stops the interface first,
  as it gets ready to sleep, seconds before it says it slept (`kern.sleeptime`), so the reason is the interface's,
  whose sentence asks "…was it unplugged or switched off, or did the Mac go to sleep?". When the sleep is seen first
  (the record worker asks `kern.sleeptime` as it asks whether the interface is there), the reason is `slept`: "The Mac
  went to sleep at 1:05, so the recording stopped there."


## Notifications

`Notifications.swift`. Which notifications go out, and their words, are the engine's (`server/notices.py`); under
`--app` `Notifier` writes each as a `notify` line instead of running `osascript`, with its rip's id, its text cut to
200 characters. The test notification's `rip` is null.

- Each is shown with "Leadertape" as its title and the line's text as its body, silently, with the app's icon.
- Clicking one brings the window forward (out of the Dock, or opened again) and sends the page `navigate` to
  `#/rip/<id>`, or `#/rips` when it's about no rip. Clicked before the page is shown, it goes there once the page says
  `ready`.
- **None while Leadertape is in front** (the active app, with its window open, on the screen and not in the Dock),
  where the page shows what happened. Only the test notification shows all the same; for it, the delegate's
  `willPresent` asks macOS to show it, as macOS doesn't otherwise for the app in front.
- **macOS is asked** the first time a notification would be shown, or when the page asks (`notifications("ask")`, sent
  as one, or all of them, is switched on). Never at launch. One question at a time: notifications that come
  while it's up wait for the answer, and are shown if it's yes. Refused, nothing is shown, the shell's log says why,
  and Settings › Notifications says "Notifications are switched off for Leadertape in System Settings." with “Open
  System Settings”.


## The menu bar item

`MenuBar.swift`. While a record is being recorded, and its switch is on: a dot in the page's orange and the time,
`● 07:42` (`1:02:03` past an hour), in the menu bar's own font with fixed-width digits. Clicking it opens a menu: the
status line (greyed), the levels as two bars (L and R, M for one channel; −60 to 0 dBFS, the target −16 to −6 shaded
in the page's orange; redrawn ten times a second as the meters come, even with the menu open), “Stop Recording” and
“Open Leadertape” (the window, at the rip being recorded).

- **The words are the engine's.** The status line is `status_line` in `recorder.py`, on each `status` and `messages`
  of `/api/record/events` (and `/api/record`): "Waiting for the needle", "Lead-in", "Playing", "Between tracks",
  "Run-out", "Needle up", "Starting", "Stopping", "Saving the recording". The Recording page says more (which side and
  track, and what to do next: `web/src/sides.ts`), from the same state, so the two can't disagree. The shell only
  formats the time and draws the bars.
- **When it's there:** the `activity` line's `recording` is true from a recording's start until it's saved. While
  that's true and the switch is on, the shell follows `/api/record/events` (the page's stream) and shows the item from
  its first `snapshot`; otherwise it lets the stream go, so it never keeps a level check listening once the page has
  left it. It stays through "Stopping" and "Saving the recording", with “Stop Recording” disabled then, and goes once
  the recording's saved. The switch takes it away, or brings it back, at once.
- **“Stop Recording”** is `POST /api/record/stop`, the page's call. If it gets there before release info being typed is
  saved (0.6 s after the last key), the text is still kept, and the rip waits for “ID tracks” instead of starting it.


## Files from the Finder, the Dock and the window

`Finder.swift` and `Dock.swift`.

- **Opened from the Finder ("Open With"), dropped on the Dock icon, or chosen with File › Open Recording… ⌘O** (its
  panel takes several): `application(_:open:)` hands each path to `POST /api/inbox/local` with the shell's token, one at
  a time, and sends the page to the last rip ([recordings used where they are](#recordings-used-where-they-are)). A
  file that's a rip already goes to that rip (`open_its_rip`, which only the shell sends), as a document opened again
  goes to its window. What the engine refuses is an alert on the window in its words, with “Open System Settings” when
  the answer says `refused`. Opened before the page is shown, it waits for the page.
- **The document types** (`CFBundleDocumentTypes` in `Info.plist.in`): WAV, AIFF, FLAC and MP3, role Viewer,
  `LSHandlerRank` Alternate. Leadertape is in "Open With" and takes them on its Dock icon, and opens nothing by default.
- **The window's drop: the page takes it, and asks where it came from.** A drop gives the page a file's bytes, not its
  path. The web view lets the whole drop through, as in a browser, and keeps the dropped files' paths as it does
  (`performDragOperation`); the page, given a recording, asks for them (`dropped`) and makes the rip with
  `ripWhereItIs`, the same call as "Choose a file". So a recording is dropped where the page shows it can be, New rip,
  with the release info in the box, and a cover still reaches the cover. If the shell has no path for it, the page
  says "Leadertape couldn't tell where “…” was dropped from. Use “Choose a file” instead."
- **Show in Finder is the shell's.** Under `--app` the engine doesn't run `open -R`: it sends a `reveal` line
  (`create_app`'s `show_in_finder`), and the shell shows the files selected
  (`NSWorkspace.activateFileViewerSelecting`). File › Show in Finder, the success screen's paths, the review's "Made"
  folder (the rip's files, or with a folder for each release, those folders, all selected) and "Show the log" go that
  way. The paths are the engine's: the shell is given them and nothing more. `leadertape serve` in a browser runs
  `open -R`, which selects one: the first.
- **Progress on the Dock icon** while ID'ing tracks or making files, when its switch is on: the page's own
  `ProgressBar` (orange upright ticks in a hairline box, each whole or not at all) drawn across the foot of the icon
  (`DockBar`, its sums in `DockTicks`). It never lights more than one tick at once: when the fraction jumps (a track
  made, a step done), it catches up a tick at a time, spread over the first third of the wait for the next report,
  judged from how far apart they've come (`TickPacer`, the page's own pacing in `web/src/ticks.ts`), and is drawn
  again only when a tick more is lit. No badge. The fraction is the engine's (and is what the bar reports, `finder.dock` in the info file; only the
  drawing is stepped): `/api/activity`'s `progress`, also on the `activity` line, which goes again as it changes by a
  hundredth (`shell.progress`). A make goes by its tracks; an ID by its steps, each an equal part
  (`shell.ANALYSE_STEPS`). A recording has no bar (it has no end to go by; the menu bar item is its).


## Recordings used where they are

The app sets no folders of its own: an installed copy keeps its things in `~/Library/Application Support/Leadertape/`
and `~/Library/Caches/Leadertape/` (`paths.py`), and its two folders default to Music › Leadertape › Raw Recordings and
Processed Rips (`folders.py`). The environment variables still move everything, for `mac/check.sh` and the tests.

- **`POST /api/inbox/local {"path", "tracklist_text"?}`**, answered only under `--app` or `--fake-host` (403
  otherwise): a rip of the file where it is, with `ours` false, so “Delete rip” never trashes it. Refused, saying why: a
  path that isn't whole, a file that isn't WAV, AIFF, FLAC or MP3 by its name, one that isn't there, one `audio.probe`
  can't read, and one a rip uses already ("“side-a.wav” is a rip already: “Artist – Album”."). It takes the release
  info in New rip's box, as an upload does. `ripWhereItIs` in `Home.tsx` calls it.
- **The checksum** (each recording's own, in `job.json`) is read in a thread of its own as the rip is made
  (`recording_cache.recording_checksum`, which ID'ing tracks then waits for rather than reading the file again); the
  plan keeps it too.
- **A recording missing** (`JobManager.missing`: the rip has a recording, isn't recording, and the file isn't there),
  looked at each time the page asks, so a recording moved away or put back shows while the page is open. "ID tracks",
  "Make files", "Try again", playing it and its details all stop at "Can't find “side-a.wav”."; the waveform, kept in
  the cache, still shows. The rip's page says it over everything else, with the folder it was in, and in the app
  "Locate…" (`chooseFile("locate")`, opened at that folder). In a browser the same, without the button.
- **`POST /api/jobs/{id}/locate {"path"}`** reads the file's checksum (off the server's loop) and compares it with the
  rip's or its plan's; if it's another file, it compares the checksum of its samples (`audio.samples_checksum`: the MD5
  a FLAC keeps in its header), so a recording converted from WAV or AIFF to FLAC, or back, is known. The same: the rip and its plans (`plan.json`, `plan-made.json`) read it there, and everything
  that reads the recording starts afresh. Not: "That's a different recording." Refused for a rip whose recording is
  there, and while it's being ID'd or made. A rip from before checksums that wasn't ID'd has nothing to check against,
  and takes the file it's given. A rip of Leadertape's own recording stays `ours` wherever it's been moved.


## What macOS has to allow

**The microphone.** macOS counts recording from an audio interface as using the microphone, and asks in Leadertape's
name (`NSMicrophoneUsageDescription`: "Leadertape records from your audio interface."). Only the app has the
audio-input entitlement; the record worker, two processes down, gets the audio all the same, as does the monitor
(`monitor_worker`, beside it: playing to the Mac's output needs nothing more). With the entitlement on `python3` alone,
the recording is silent (−180 dBFS) and nothing says why. The page listens all the time New rip, Settings › Recording
or a rip waiting for its recording is open, so macOS shows its orange microphone dot then. Decision: that's accepted.
- **Refused:** On New rip and on a rip waiting for a recording, Record is greyed out. A notice replaces the meter
  there and in Settings › Recording. It explains why and offers “Ask for permission again” (`MicrophoneRefused` in
  `RecordParts.tsx`). With `restricted` the administrator decides, so there's no button. With `unasked` the first
  question can still come up.
- **When it changes:** The shell gives the page `window.leadertapeHost.microphone` at load and checks each time the
  window becomes key or the app active. A `microphone` event stops or restarts the level check and updates Record.
  The page also asks when the meter opens and just before starting a recording (`listening.ts`). On the pretend
  interface the shell says `allowed` and asks nothing.
- **“Ask for permission again”:** macOS doesn't ask a second time, but a process can forget its own answer:
  `/usr/bin/tccutil reset Microphone app.leadertape` (an ordinary user can, for a bundle id Launch Services knows). Then
  `AVCaptureDevice.requestAccess` puts the question on the screen again. On macOS 14 the reset works, but a running
  app is still told it's refused, and `requestAccess` answers no at once with no question (issue #52): then New rip
  says "macOS will ask when Leadertape opens again." (`reopen`), with “Open Leadertape again”, which quits as ever
  (asking first if something's running; kept going, it stays open) and opens the app again once this copy's gone.
  Opened again, macOS asks. If the reset fails, it opens System Settings › Privacy & Security › Microphone.

**Folders macOS guards** (Desktop, Documents, a removable drive): macOS asks in Leadertape's name the first time the
engine uses one, which may be when a folder chosen in Settings is checked (that writes a file there). Refused:
- **One sentence, wherever it's met.** A refusal is a `PermissionError` (EPERM from macOS; on Python 3.13 even asking
  whether a file is there raises it), or EACCES from the folder's own permissions; both are said by
  `folders.NotAllowed`: "Leadertape isn't allowed to use Documents › Vinyl." Then, in the app (and `--fake-host`),
  "Allow it in System Settings › Privacy & Security › Files and Folders, or choose another folder." (in Settings ›
  Files), "…, or choose another in Settings › Files." (elsewhere), or only the first part for a folder that isn't one
  of the two. In a browser, without the System Settings part: there it's the terminal macOS asks about.
- **Where it lands:** Settings › Files, under the folder (asked as the pane opens and each time the window comes back,
  so the line goes by itself once allowed); Record; an upload; “Make files”, and a make that meets it on the way (the
  rip fails with the sentence, no traceback); a rip whose recording is in a folder refused (that, not "Can't find");
  a recording used where it is or located there; the cue sheet beside a recording (a warning in the report). Any
  other request that meets one answers with the sentence (an exception handler), not a 500. The engine starts with its
  Recordings folder refused. In the app, “Open System Settings” is beside the sentence, from the API's `refused` (a
  400's body) or the rip's `not_allowed`.
- **A disk that isn't connected isn't a refusal.** Ejected or unplugged, a disk's folder in `/Volumes` goes too, and
  making a folder there is refused (only macOS may), so a folder on it would be said as refused: the disk itself
  chosen, whose folder is in `/Volumes`, which is always there, as much as one inside it. `folders.disk_gone` sees it,
  and `folders.NotConnected` says it: "The Processed files folder is the disk “Records”, which isn't connected now.
  Connect it." That's said in Settings, before Record or “Make files” starts, by a make the disk goes from partway
  (whatever failed), and by any request that meets it, with no `refused` (and no “Open System Settings”).
- Recordings in Downloads, Documents and Desktop, dropped on the window or chosen in the panel, are read by the engine
  (a child process) without macOS asking.

**The Trash and Show in Finder** work from inside the app (`inputs.trash`, the `reveal` line), and macOS asks nothing
for either.

**System Settings, per macOS.** Apple renames System Settings' panes between versions (14's "Files and Folders" is
"Files & Folders" from 15 on), and the `x-apple.systempreferences:` addresses that open them aren't documented. So
each place Leadertape sends the person (`microphone`, `files_and_folders`, `notifications`) has, per macOS, the words
naming it and the address that opens it, in one table: `src/leadertape/system_settings.json`, read by `macos.py`. It's
in the engine's package because all three sides reach it there without a copy: the engine's messages read it; the
page gets the words from the engine (`/api/system`'s `macos`, `web/src/systemSettings.ts`), in a browser too; and the
shell gets the addresses from the ready line's `settings`. The shell gives the engine the Mac's macOS
(`LEADERTAPE_MACOS`); outside the app the engine reads its own (`platform.mac_ver()`), and on anything that isn't a
Mac its messages leave System Settings out. A macOS newer than the table knows gets the newest entries; an entry with
no address has its button open System Settings itself (`SystemSettings.swift`), with the words saying where to go.
Each entry says where it came from (`source`) and whether it's been looked at on that macOS (`checked`).


## The app's switches

`Switches.swift`. Settings › General › The app, shown only in the app (`TheApp` in `Settings.tsx`): "Show the recording
in the menu bar", "Show progress on the Dock icon", and "Check for updates automatically".

- The page sends `setAppSwitch`; the shell keeps them in the app's preferences (`Kept["Switches"]`) by the page's names,
  with their defaults in Swift (`AppSwitch.byDefault`, as `APP_SWITCHES` in the page), and gives the page every value
  as it loads, so in the app the page's defaults never apply.
- `appSwitches[.menuBar]` (`.dockProgress`, `.checkForUpdates`) says whether one is on, and `appSwitches.observe(…)`
  hears it change: the menu bar item, the Dock's bar and updates each obey theirs at once.
- "Check for updates automatically" is on until it's switched off, and isn't kept until it's switched
  (`appSwitches.chosen` is nil until then), so Sparkle can still ask once, early on (releasing.md). The answer sets
  the switch from the shell (`switchedFromHere`), which sends the page the `appSwitch` event: Settings, if it's
  showing, shows the answer at once.
- An `open_at_login` an older build kept is dropped at launch, and never given to the page.


## Opened where it can't be updated

Opened straight from the disk image, or where it was downloaded, macOS runs the app from a hidden, randomised,
read-only copy (App Translocation) on every launch until it's moved in the Finder, and an update can't reach it
there. So at launch, before the engine starts or the microphone is asked for, the shell (`Applications.swift`) looks at
where it runs from: under `/AppTranslocation/`, or on a read-only volume (a disk image). There, a sheet on the launch
screen: **"Move Leadertape into Applications"**, then "It's running from the disk image, where it can't be updated."
or "Opened in Downloads, it's run by macOS from a hidden copy that can't be updated." (the folder where macOS says it
was opened; "Opened where it was downloaded" when it doesn't say), then "Quit, drag Leadertape into Applications and
open it from there." **“Quit and open Applications”** (Return) opens Applications in the Finder, shows the Leadertape
that was opened (not the hidden copy) and quits; **“Not now”** (Escape) carries on, and it asks again at the next
launch.

- **It asks; it doesn't move itself.** A copy macOS stops hiding is one the Finder moved: moved by the app, it keeps its
  quarantine and is hidden again at the next launch. Replacing an older Leadertape in Applications needs macOS's "App
  Management" permission, and an Applications that isn't this user's needs an administrator. The Finder already does
  all of it, and the disk image shows Applications beside Leadertape.
- **Where macOS says it was opened** comes from `SecTranslocateCreateOriginalPathForURL`, which Security.framework has
  but doesn't publish, looked up as the app runs; without it, only the words are less precise. `shell.log` says where
  it ran from.


## The icon and About

**The icon** is an Icon Composer document, `mac/icon/Leadertape.icon` (Apple's format since macOS 26): the page's paper
as its background (`#f2f2f0`, `#161616` in Dark), and three layers, front to back: the label (the orange, with a
shadow of its own colour), the record and its bars (ink), and the dots (no glass). The mark is 0.77 of the plate's
width, as the round marks in the Dock are (most at about 0.80). Open it in Icon Composer (Xcode › Open Developer Tool)
to change the glass; its SVGs and `icon.json` can be edited by hand too. The SVGs are 1024 square: the canvas is the
plate itself, which the system masks to its shape.

`mac/icon/make.sh` makes it on every build (about a second; nothing to commit):
- With Xcode 26 or later, `actool` compiles it into `Assets.car` (what macOS 26 and later draw it from, in each
  appearance; `CFBundleIconName` names it) and `Leadertape.icns` (16 to 256 px, for macOS 14 and 15), and `ictool`
  draws previews of each appearance into `mac/build/icon/previews`.
- With only the Command Line Tools, or `LEADERTAPE_FLAT_ICON=1`, `render.swift` draws the same document flat with
  macOS's own SVG renderer (the background and the layers on the 824 plate, cut to its corners, its shadow), and
  `iconutil` makes the `.icns`, 16 to 1024 px. That renderer draws no SVG filters and no `rgb(… / …)` colours: an SVG
  with either is refused rather than drawn wrong.

**About Leadertape** is AppKit's own panel (`About.swift`): the icon, "Version 0.5.0 (500)" (the version and the build
number), the copyright, then "Rip vinyl into tagged tracks." and "Acknowledgements", a link that opens
`Contents/Resources/licences` (with its `README.txt`) in the Finder. The not-affiliated notice for Discogs is there too.


## What a rip is saved as

A rip's folder has its `job.json` (where it's got to, and what was asked for), and, once its tracks are ID'd, its
`plan.json`; with its files made, `plan-made.json` is the plan they were made from. Its release info is
`tracklist/tracklist.txt`; another picked in the review waits beside it (`next.txt`) until ID tracks. Once that has run
again, `plan-before.json` and `tracklist/before.txt` are what Revert ID changes puts back, until the rip is next changed or
made. (`server/jobs.py`, `rip/plan.py`)

- **A list of recordings**, in both, though every rip is of one for now: each with its path, checksum, length, sample
  rate and where it starts in the rip's one timeline. A track says which it's a stretch of. The cache goes by the
  checksum, and no path into it is saved.
- **The plan's four parts:** `measured`, what ID tracks found (the recordings, the releases, the tracks, the sides with
  their wow and speed, the checks); `decided`, what the person chose (the settings, the starts, ends and track changes
  set by hand, the tracks left out, the tags, the checks dealt with, the clicks marked); `derived`, worked out from those two (where each
  track is, the cleanup's stages); and `made`, what the last make did. An edit changes what was decided, and derives
  again what follows from it.
- **By id, never by place or by words.** A track's id is its release with its position there, or its title, so it's the
  same whenever its tracks are ID'd (`release_info.name_tracks`); correcting a title doesn't change it. What's set by
  hand is on the track's id. A check's id is its kind with what it's about: the track, the release, or for a track
  change, when it is. The page sends a track's place, which the server turns into its id, and a check's id.
- **What the recorder heard of the needle** is kept with its recording in `job.json` (`drops`: each time it was dropped,
  when the music started after it, when there was last music, and whether it got to the run-out). The sides of a record
  that isn't released are told by it, so its files agree with the Recording page; a file brought in has none, and is
  listened to as if it were being recorded.
- **Times set by hand** are in seconds from where the recording was started from (`options.start`), as the tracks' own
  are, to the last digit: turned into the recording's time and back, a cut could move by a sample.


## Rips and settings across versions

A newer Leadertape opens an older one's rips and settings; an older one that meets a newer one's says so and leaves
them as they are, instead of guessing. `rip/migrate.py` does both, for a rip's `job.json` and `plan.json` and for
`settings.json`, each with a version, and `tests/test_migrate.py` holds it to that each way, on a fixture of every
version since the first release's (`tests/fixtures/`). Change a format, and add its version and fixture. An upgrade has
its own copy of the values and words it writes: it takes none from the engine, which changes.

- **A rip a newer Leadertape saved** isn't listed. Under the title bar: "A rip was saved by a newer version of
  Leadertape, so this one leaves it out. Update Leadertape to open it." Opened by its address, or a rip whose plan
  alone is newer, every action on it is refused with those words, and nothing in its folder changes. Deleting another
  rip of the same recording leaves the recording.
- **A rip from before 0.5.0**, the first release, isn't listed either, and is refused and left as it is in the same way.
  Under the title bar: "A rip was saved before Leadertape 0.5.0, the first release, so this version leaves it out.
  Leadertape 1.2.0 can still open it." (1.2.0 was the last with the upgrades for it. Opening a rip there doesn't save
  it as the new version: changing something on its Review does, and for its report, making its files again.)
- **Newer settings** aren't used, nor changed: the defaults are, with a line under the title bar, and a change in
  Settings is refused. The Discogs token, kept apart in `.env`, can still be changed. Settings are written all at once.
- **Settings that can't be read** are kept as they are, and the defaults used, with a line under the title bar.
  Changing a setting starts new ones, with the old file kept as “settings (unreadable).json”.
- **A rip that can't be read** (its `job.json`) is left out of the list and kept as it is, with a line under the title
  bar saying where its recording is, to rip it again. A rip whose tracks (`plan.json`, `plan-made.json`) can't be read
  is listed, and says so on its page; a plan written without being read first keeps the old one beside it, as “plan
  (unreadable).json”.
- **The command line** reads only the two folders from Settings: from newer settings, or ones it can't read, it uses
  the default folders and says so on a "Note:" line.

What lasts beyond any version: **Old rips open in new versions, always**, back to the first release's. What's made is
ordinary tagged files with nothing only Leadertape can read, and nothing Leadertape keeps watch over once they're made.
And no version changes the data in a way an older one can't recognise and refuse, so there's a way back from a bad
release.


## The bundle

`mac/build.sh` makes `dist/Leadertape.app` from the checkout, the same way every time (its header says each step). From
nothing it takes about two and a half minutes (two of them building ffmpeg); after that, about 30 s. Downloads and
ffmpeg's build are kept in `mac/.cache` (clone it into a new worktree with `cp -cR` to skip them), the build's work in
`mac/build`, the app in `dist/`, all git-ignored. The app is about 135 MB, 51 MB zipped: scipy 51 MB, numpy 14,
ffmpeg and ffprobe 17, the rest of Python and its packages about 47.

- **The page** (`npm ci`, `npm run build`) and Leadertape's wheel. `server/webbuild.py` does nothing when there's no
  `web/` beside the package, so there's nothing to switch off in the bundle.
- **Python** from python-build-standalone, pinned and checked against the checksum in the script. The dependencies come
  from `mac/requirements.lock`, which pins each to the very file by its hash; `mac/build.sh lock` writes it, for Apple
  silicon and the oldest macOS, at the versions in `.venv` (the ones the tests run with): run it after changing a
  dependency, and commit the lock. Taken out: pip, Tk and its libraries, IDLE, the headers, the dependencies' tests and
  command line programs (which name the folder the app was built in: `mac/build.sh` refuses if anything in it does),
  sounddevice's PortAudio for Windows, and scipy.odr with the GCC runtime libraries scipy's wheel carries for it
  (libgfortran, libquadmath, libgcc_s), which nothing else links and Leadertape never loads: so no source of GCC's is
  owed beside a release. `mac/build.sh` refuses if anything else in scipy, or another package, comes to link them.
  Everything is compiled, and shipped compiled only: each `.pyc` is where its `.py` was (`compileall -b`: without the
  source, Python loads none from `__pycache__`), and the `.py` is taken out. Leadertape's own `.py` stay, so a
  traceback in `engine.log` shows its lines; for the rest it gives the file, the line's number and the function. No
  `.pyc` is ever checked against a `.py` (`--invalidation-mode unchecked-hash`), and the engine runs with
  `PYTHONDONTWRITEBYTECODE=1`: nothing may be written inside a signed app. A dependency that reads its own source
  can't be shipped so: `mac/check-modules.sh`, which each build runs, fails if it doesn't load
  ([checking it](#checking-it)).
- **ffmpeg** (`mac/build-ffmpeg.sh`): ffmpeg, LAME, soxr (so the better resampler is always there), and dav1d for AVIF
  covers. It has every decoder of sound and every filter ffmpeg has of its own, and opens every kind of file that isn't
  a network's: people drop all kinds of files, and a filter the engine comes to use mustn't be missing only in the app.
  It hasn't what Leadertape never asks for: decoders of video (but for the pictures a cover comes in; a video still
  gives its sound), encoders and muxers but for the few it writes with, devices, the network, and decoding by the
  graphics hardware. An engine that comes to write another format needs it added to `ENCODERS` and `MUXERS` in the
  script: `mac/check-ffmpeg.sh` says so. LGPL (never `--enable-gpl` or `--enable-nonfree`), and `ffmpeg -buildconf`
  doesn't name the folders it was built in. ffmpeg and ffprobe share one copy of ffmpeg's libraries, in `Resources/lib`
  beside `bin`, with LAME, soxr and dav1d inside them. They load macOS's own libraries and the app's own, and nothing
  else: each of the app's is named by where it is from the file that loads it (`@loader_path/../lib/…`), so the two
  folders can go anywhere together, and is there once, with no links. `mac/check-ffmpeg.sh`, which each build runs,
  fails if not ([checking it](#checking-it)). Each source is checked against its pinned hash. The tools that build it
  (cmake, meson, ninja, pkg-config) come from PyPI into `mac/.cache`, each the very file pinned in the script: nothing
  from Homebrew. The engine finds ffmpeg on `PATH` by name, and the shell puts `Resources/bin` first.
- **The shell** (`swift build -c release`), the icon, and `Info.plist` from `Info.plist.in`: the version from
  `pyproject.toml`, the build number made from it (releasing.md), the bundle identifier `app.leadertape`, the
  microphone's sentence, the oldest macOS, the document types, and Sparkle's keys.
- **Sparkle**, fetched pinned by `mac/sparkle.sh` into `mac/.cache/sparkle` (run it once before `swift build` or `swift
  test` by hand; `build.sh` and `check.sh` do), in `Contents/Frameworks` without its XPC services.
- **The Discogs app key**, from `src/leadertape/discogs-app.json` (git-ignored), or the file `LEADERTAPE_DISCOGS_APP`
  names, into the bundled package. Without it, the app asks for a personal token (Settings › Discogs).
- **The licences** in `Contents/Resources/licences`, with a `README.txt` saying what's what: Leadertape's; Python's and
  what it's built with; each package's, as its wheel carries them (and the libraries their wheels carry); PortAudio's,
  from `mac/licences/`, as sounddevice doesn't carry it; ffmpeg's, LAME's, soxr's and dav1d's; the font's; Sparkle's.
  It also gives the address of the source owed under the GPL and the LGPL: the version's GitHub release, where
  `mac/release.sh` puts the archives (releasing.md, "What a release is").
- **Signed** inside out with the hardened runtime: every `.so` and `.dylib`, ffmpeg and ffprobe, `python3`, Sparkle,
  then the app. The app has the audio-input entitlement and nothing else. No entitlement for executable memory is
  needed (sounddevice's cffi callback runs under the hardened runtime as it is). With `LEADERTAPE_SIGN_IDENTITY` (a
  Developer ID), a secure timestamp, and everything shares one team. Without it, ad hoc: a program then has no team,
  so `python3.13`, ffmpeg, ffprobe and the app also get `disable-library-validation`, to load their libraries and
  Sparkle. Signed ad hoc, each build is a new app to macOS, which forgets the microphone permission: build with the
  Developer ID to use it day to day (`mac/install.sh`, releasing.md).


## Checking it

| What | How |
|---|---|
| The engine and the page | `.venv/bin/pytest` (`LEADERTAPE_REQUIRE_E2E=1` so the browser tests can't be skipped). The browser tests run in Safari's engine (`.venv/bin/playwright install webkit` once), as the app's window is WebKit |
| The shell's logic | `swift test` in `mac/` (`mac/Tests/LeadertapeTests`: the lines, the ports, the token, the menu bar item, System Settings, where it's running from, updates) |
| The app itself | `mac/check.sh` |
| Only the app shows it | in a browser: `leadertape serve --fake-host` ([the pretend app](#the-bridge)), with `--fake-input` for a pretend interface |

**`mac/check.sh`** builds the app for checks (`--no-build` checks `dist/Leadertape.app` as it is; `--screenshot` takes
one of the window, which needs Screen Recording for the app the script runs in), first making sure that the screen isn't
locked and no Leadertape is open (`--can-run` says only that), and launches it on a pretend interface
(a made-up side, played in real time), with everything Leadertape keeps and its logs in a temporary folder, never the
person's own. Its header lists everything it sees: the bundle's icon, licences and build number; the launch screen and
the page's `ready`; recording, stopping and the rip; the Mac kept awake; notifications; the switches; the menu bar
item; quitting while recording, with the window closed; the engine crashing; a folder refused; files from the Finder,
the Dock and the window; a second copy handing over to the first; where it's running from; and an update from N to
N+1 (releasing.md).

**`mac/check-modules.sh`** sees that every module the engine imports loads in the app, by the app's own Python: each
of Leadertape's, and everything their source imports, inside a function too, read from the source in the app rather
than from a list. It needs no window, so it can be run by itself with the screen locked; `mac/build.sh` runs it on each
app it makes, and `mac/check.sh` on the one it checks.

**`mac/check-ffmpeg.sh`** sees that ffmpeg and ffprobe, and each library they share, load only macOS's own libraries
and ones that are there in the app, that none is there twice, and that both programs start as they're signed. In an app
it also sees that ffmpeg has every encoder, muxer, demuxer and filter the engine asks for, read out of the engine's
source in the app rather than from a list (what it can't read fails), and has the engine make each of its formats. It
needs no window either; `mac/build-ffmpeg.sh` runs the first part on what it makes, `mac/build.sh` on each app, once
signed, and `mac/check.sh` on the one it checks.

**A launch for a check** is one with `LEADERTAPE_SHELL_INFO` set: the shell writes the port, the token, its pids, what
it would have shown (notifications, the menu bar item, the Dock's bar, what it would show in the Finder) and what it
was asked into that info file, keeps nothing of its own (window place, switches, theme, the page's storage), never asks
for the microphone or for notifications, and with `LEADERTAPE_UNSEEN` shows nothing at all. SIGUSR1 clicks the last
notification; SIGUSR2 runs the JavaScript in `<info file>.do` in the page, or `open`, `drop`, `menu` or `press` for the
shell. Launch arguments answer the quit question (`--answer-quit`), close the window (`--close-window`), and pretend
where it's running from (`--pretend-at`, `--pretend-from`).

**What a check needs isn't in the app released.** All of that, and `LEADERTAPE_UPDATE_FEED`, is compiled into the shell
only with `CHECK_HOOKS`: `mac/build.sh --check-hooks`, as `check.sh` builds, marked in `Info.plist`
(`LeadertapeCheckHooks`). Without it, as `mac/install.sh` and `mac/release.sh` build, none of it is there, so no
program running as the person can launch Leadertape with them and record through its microphone permission.
`check.sh` also launches the app built without them, and sees it ignore a check's environment and arguments;
`install.sh` and `release.sh` refuse an app built with them (`mac/check-hooks.sh`).

**By eye.** What no script sees: the menu bar item, the Dock's bar, notifications as macOS shows them, permission
questions, the About panel, light and dark. A change to one says in its pull request what was looked at. The whole
journey through the installed app, with a real turntable, is a list kept by hand for each release (releasing.md).


## Not part of it

- Beta or early-access update channels; updates that install without asking.
- A phone link, or a layout for phones: nobody uses Leadertape on a phone.
- Moving recordings already made when the Recordings folder changes.
- The Discogs token in the Keychain.
- Intel Macs.
- Bringing rips over from a checkout.
- Bookmarks for recordings: "Locate…" does the job.
- Following the files made after the success screen, or dragging them out of the window.
- The Mac App Store.
- File counts and sizes on the Rips page.
- Sides and the flip as things the app knows about; naming the recording after the release; stopping after the last
  side.
