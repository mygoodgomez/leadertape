# The Mac layout: implementation plan

Written 11 December 2026, against `main` at 9a5ab40. The packages about files (F1 to F4) were added the same
day, on `feature/mac-layout` at 2ccfabe, after a look at how the app takes in, keeps and makes files. F5 (the
files made are exports) and the update to Q1 and M1 were added on 12 December.

vinylrip is getting the layout of a Mac app: a sidebar on the left, one window-sized page per state of a rip,
an action bar along the foot, an inspector on the right of Review. The design was worked out as 37 mock
screens. This plan turns those screens into work.

Two things shape the order:

- **The app stays a web page served by `vinylrip serve` until the very end.** Every package below ends with
  something Nik can open in a browser at `http://127.0.0.1:8765/` and try. Wrapping the page and the Python
  engine up as a Mac app is the last package (M1), and nothing before it may depend on it.
- **Almost all of it is the page.** The server already does nearly everything the screens show. Five small
  server changes are needed (S1 to S5).
- **Files stay where people put them.** vinylrip shouldn't make copies of recordings people already have, and
  should say plainly where its files go. F1 to F4 change where things are kept and how the page shows it; using
  a file where it is, with no copy at all, needs the Mac app (M1).

Contents: [the screens](#1-the-screens), [words](#2-words), [rules for every package](#3-rules-for-every-package),
[how the page is built](#4-how-the-page-is-built), [order](#5-order), [the packages](#6-the-packages),
[decisions](#7-decisions), [not part of this](#8-not-part-of-this).


## 1. The screens

The mocks are pictures in `docs/mac-layout/screens/`, one per state, 1320 × 840. They are the reference for
layout, spacing and wording. They are drawings with made-up data, not code to copy: the page is built from the
components and tokens it already has (`web/src/ui.tsx`, `web/src/index.css`), which the mocks were drawn from.

Where a mock and this plan disagree, the plan wins. Where a mock leaves out something the app does today (see
"Nothing is removed by omission" in the rules), the app wins.

| Screens | State | Today's code |
|---|---|---|
| 1.1 to 1.3, 1.8 | New rip: ready, no interface, release info given, choosing the interface | `Home.tsx`, `Record.tsx` (`RecordPanel`, `InputPicker`) |
| 1.4 to 1.7 | Recording: without and with release info, the record has ended, saving | `Record.tsx` (`RecordingStage`, `TakeWave`, `Advice`) |
| 2.1 to 2.3 | A rip that needs release info: empty, a question, read cleanly | `RipStages.tsx` (`BeforeTracks`, `WhatWasIt`), `Tracklist.tsx` |
| 2.4 | Check the recording | `RipStages.tsx` |
| 2.5, 2.6 | Waiting its turn, ID'ing tracks | `JobPage.tsx` (`Progress`) |
| 3.1 to 3.7 | Review | `Review.tsx`, `Waveform.tsx`, `Cleanup.tsx`, `Eq.tsx`, `Output.tsx` |
| 4.1 | Making the files | `JobPage.tsx` (`Making`) |
| 4.2, 4.3, 4.7 | Done: the files, the report, a file playing | `JobPage.tsx` (`Made`), `Report.tsx` |
| 4.4 to 4.6 | Failed, interrupted, stopped | `JobPage.tsx` |
| 5.1 to 5.3 | Rips: all, to review, before the first one | `Rips.tsx` |
| 6.1 to 6.6 | Settings: general, recording, cleanup, output, notifications, Discogs | `Settings.tsx` |

Things in the pictures that are **not** to be built:

- The three coloured dots at the top left (the Mac's window buttons). In the browser the title bar starts with
  the sidebar toggle. M1 puts real ones there.
- Striped placeholder squares where covers go. The app shows the real cover, as now.
- Anything saying "Prototype:". None should be left in the pictures; if one is, ignore it.


## 2. Words

These were decided on 10 December 2026 and apply everywhere a person reads: the page, notifications, error
messages from the server, the README. Names in code (`take`, `tracklist`, `find`) may stay as they are; W1
says where the line is.

| Was | Is | Notes |
|---|---|---|
| take | **recording** | "Recording, Today at 21:06" names a rip that has no release yet |
| tracklist (the box, the status) | **release info** | "tracklist" is kept only for the literal list of tracks |
| Needs a tracklist | **Needs release info** | status chip |
| Check the take | **Check the recording** | status chip |
| Find tracks (button) | **ID tracks** | |
| Finding tracks (status) | **ID'ing tracks** | |
| Ready to record | (no chip) | such a rip is the New rip screen with its release info filled in |
| input / audio input | **interface**, and its **inputs** | "USB Audio Interface", "Inputs 1–2" |
| loudness, level (of the files) | **volume** | "Level" is kept for the input meter only |
| in point / out point | **start** / **end** | "A2's start", "End // A1" |
| Making (status) | **Making files** | the button stays "Make AIFFs →" (from `files_word`) |
| MP3s, when meaning the output | **files** | |
| "Show in Finder" (a button) | **Show in Finder**, as a menu item only | the path itself is what opens the folder (F4) |

A button named in a sentence goes in curly quotation marks: At “Stop”, “ID tracks” starts.

Don't name the to-process folder in anything new that a person reads: it is being retired (F2). Say "the
recording", or name the folder the person chose. A folder is always written the same way: from the home folder
down, with " › " between the parts ("Music › vinylrip › Raw Recordings"), never as `/Users/…`; the whole path is
in its help balloon (F3).

The statuses, as chips. Three chips share the server's one `recorded` status, as `StatusChip` in `ui.tsx`
already works out:

| Chip | Server status | Kind |
|---|---|---|
| Recording | `recording` | working |
| Saving | `recording`, while the recorder's phase is `stopping` or `saving` | working |
| Needs release info / Check the recording / Recorded | `recorded` | your turn |
| Waiting | `queued` | waiting |
| ID'ing tracks | `analysing` | working |
| Ready to review | `review` | your turn |
| Making files | `rendering` | working |
| Done | `done` | ended |
| Failed | `failed` | ended |
| Interrupted | `interrupted` | ended |
| Stopped | `cancelled` | ended |


## 3. Rules for every package

- **Set up as the README says.** In a cloud container: `python -m venv .venv`, then
  `.venv/bin/pip install -e ".[dev]" playwright==1.63.0`, then `cd web && npm install && npm run build`. Don't
  run `playwright install` there.
- **The browser is the test bench.** Each package says what Nik should be able to do in the browser when it's
  done. Do it yourself first, in Chromium at 1320 × 840 and at 1100 × 700, light and dark, and attach
  screenshots of each screen the package touched next to its mock.
- **Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass.** The browser tests in
  `tests/test_e2e.py` find things by their words and roles, so most packages change tests. Change a test only
  to follow a change this plan asks for, and say in the pull request which tests changed and why.
- **Before and after:** run the whole suite once (`.venv/bin/python -m pytest -q -p no:cacheprovider`) and
  write down the passed and skipped counts. After changing a test that waits on something, run the stress
  check in `docs/testing-plan.md` ("Rules for every package") three times.
- **After changing `server/schemas.py`:** `.venv/bin/python -m vinylrip.server.openapi`, and commit
  `web/src/api.gen.ts`.
- **Nothing is removed by omission.** If the app does something today that no mock shows (zoom buttons on the
  waveform, ⌘Z, the keyboard shortcuts and their help, several releases on one rip,
  files left over from an earlier make), it stays, placed where it fits the new
  layout. Removing a feature needs a line in this plan or a yes from Nik. The removals this plan does make are
  listed in each package under "Goes".
- **Nothing native yet.** No package before M1 may need anything a browser can't do. Settings that only make
  sense in the Mac app (open at login, menu bar, Dock) are built in L9 but shown only when the page is told it
  is running inside the app (section 4).
- **Use what's there.** `Section`, `Button`, `Brackets`, `Segmented`, `Callout`, `StatusChip`, `Modal`, the
  colour tokens. No new colours, no rounded corners, no new font. If a mock needs a part the kit lacks, add it
  to `ui.tsx` once and use it everywhere.
- **One package, one branch, one pull request** (if asked for one), into the branch section 5 names.


## 4. How the page is built

**Routes stay hash routes** (`web/src/nav.ts`): `#/` New rip, `#/rips`, `#/rip/<id>`, `#/settings`. Added:
`#/rips/review` (the To review list, 5.2) and `#/settings/<pane>` (so a link such as "Auto-stop settings" on
1.6 can open the right pane). The "open rip" tab in today's menu bar goes: the sidebar's Recent list does its
job.

**The frame** (new, in `main.tsx` or a new `Shell.tsx`): the page fills the window and doesn't scroll as a
whole.

```
┌──────────────────────────────────────────────────────────────┐
│ title bar: sidebar toggle · vinylrip · what's running        │  38px
├───────────┬───────────────────────────────────┬──────────────┤
│ sidebar   │ main: scrolls by itself           │ inspector    │
│ 250px     │                                   │ 300px        │
│           │                                   │ (Review only)│
│           ├───────────────────────────────────┤              │
│           │ action bar: 52px, never scrolls   │              │
└───────────┴───────────────────────────────────┴──────────────┘
```

Each page gives the frame three things: its body, its action bar (may be empty), and (Review only) its
inspector. Today's `ActionBar` in `JobPage.tsx` is the start of the second.

**Desktop only** (decided 11 December). The page is laid out for a window 1100px wide or more and isn't
arranged for a phone any longer. Under 1100px the sidebar hides itself (the toggle still opens it, over the
page); nothing else adapts. Today's phone-width classes (`max-sm:`, `sm:`) can go as each page is rebuilt.
`vinylrip serve --lan` and its QR code are left alone: the page still opens on a phone, only it isn't laid out
for one. The README's lines about using a phone are changed to say so (in Q1).

**Running inside the Mac app.** One module, `web/src/host.ts`, exports `host.native` (false in a browser) and
no-op functions for what only the app can do. M1 fills them in. Until then, anything behind `host.native` is
hidden, and a test checks the browser never shows it.

**State.** `useActivity` (`activity.ts`) already asks the server every two seconds what's running. The
sidebar's counts and Recent list need the list of rips too: extend `/api/activity` to carry them (id, name,
cover, status, in the order Rips shows them, the newest eight) and the two counts, so the sidebar costs no
second request. That is a small server change inside L1.


## 5. Order

Work lands on a long-lived branch, `feature/mac-layout`, package by package, and that branch is merged to
`main` once Q1 passes (decided 11 December). Until then `main` keeps the layout it has.

```
W1 words ──┐
           ├─► L1 frame ─┬─► L2 Rips (S5 lands with it)
D0 fake    │             ├─► L3 New rip ──► L4 Recording ──► (S1 auto-stop)
input ─────┘             ├─► L5 before ID (S4 lands with it)
                         ├─► L6 Review
                         ├─► L7 making, done, stopped ──► L8 file player (needs S3)
                         └─► L9 Settings (S2 lands with it)

F1 vinylrip's own folders (any time)
F2 the Recordings folder ──► F3 the Files pane (also needs L9)
F4 the path is the control (needs L7 and L8)
F5 the files made are exports (needs L7 and L8; before F4, or with it)

                 all of the above ──► Q1 the whole journey ──► M1 the Mac app
```

- **W1 first.** It changes words the browser tests look for. Doing it before the layout means each later
  package's test changes are about layout only.
- **D0 any time before L4.** Without it nobody without a turntable can try recording in a browser.
- **L1 before every other L.** After L1 the old pages sit inside the new frame and still work; L2 to L9 then
  replace them one at a time, in any order, and can be done side by side by different people. L4 needs L3 (they
  share a file), L8 needs L7.
- **F1 to F4 came last** (11 December). F1 and F2 are mostly server work and can start any time. F3 needs F2
  (it shows F2's folder) and L9 (it is a Settings pane). F4 needs L7 and L8 (it changes Done). F3 and F4 both
  write paths as section 2 says: whichever comes first adds that to `ui.tsx`.
- **F5 came on 12 December**, and is done (PR 96). It narrowed Done and Review, which F4 also changes, so F4
  starts from `main` as F5 left it.
- **S1 to S5 are small and independent of the layout.** They can be done at any point; each names the L
  package that shows it.

Rough sizes, for planning: W1 medium, D0 small, L1 medium, L2 small, L3 medium, L4 medium, L5 medium,
L6 large, L7 medium, L8 small, L9 medium, S1 medium, S2 small, S3 small, S4 small, S5 small, F1 small,
F2 large, F3 medium, F4 medium, F5 medium, Q1 small, M1 large.


## 6. The packages

### W1. The words

**What:** apply section 2's table everywhere a person reads.

- The page: every `.tsx` in `web/src`. The most are in `Record.tsx`, `RipStages.tsx`, `Tracklist.tsx`,
  `Home.tsx`, `JobPage.tsx`, `ui.tsx` (`statusLook`), `activity.ts` (`doing`).
- The server's sentences: `server/notices.py` (notification titles), `live.py` and `recorded.py` (advice about
  a recording), `server/jobs.py`, `server/recorder.py` and `server/app.py` (errors a person sees), `plan.py`
  and `reporting.py` (things to check, the report).
- `README.md`, and the settings' labels in `server/schemas.py` comments where they're quoted on the page.
- The tests that look for the old words.

**Leave alone:** names in code and in the API (`take_problem`, `tracklist_text`, `/find`), file names, saved
data, the CLI's flags. No migration is needed. The CLI's printed sentences follow the table.

**Goes:** the "Ready to record" chip (a rip with `new` status shows no chip; see L3).

**Done when:** `grep -rniE "\btake\b|find(ing)? tracks|tracklist" web/src src/vinylrip` shows only code
names, the literal track list, and comments; the suite passes; the page reads right from New rip to Done.

**In the browser:** the app as it is today, with the new words.


### D0. A pretend interface for `vinylrip serve`

**Why:** `Recorder` can already play a file in instead of the interface (`fake`, used by the tests'
`record_server`). Only tests can switch it on.

**What:** `vinylrip serve --fake-input FILE` (hidden from `--help`'s main list, described as for development):
passes `fake` to the `Recorder`, lists one interface called "Pretend interface (FILE's name)". A second flag,
`--fake-input none`, lists no interface, for 1.2.

**Done when:** with the flag, Record → Stop in a browser makes a rip from the file; a test covers the flag;
without the flag nothing changes.

**In the browser:** recording can be tried without a turntable.


### L1. The frame: title bar, sidebar, action bar

**Mocks:** every screen's outer parts. 3.7 for the sidebar hidden.

**What:**

- Replace `MenuBar` in `main.tsx` with the frame in section 4.
- **Title bar:** the sidebar toggle (a button, `aria-pressed`, remembers its state in `localStorage`; ⌃⌘S),
  the mark and "vinylrip" centred between stripes, and on the right what's running, as today's `Running`
  shows it (REC and the time, SAVING, or the spinner and what's being done, each a link to its rip, with
  `MadeBar` under it). `Health` (ffmpeg missing) and `OfflineBanner` stay, under the title bar.
- **Sidebar**, top to bottom: "New rip" with a + at its right (`#/`); "Rips" with the count of all rips;
  "To review" with the count of rips whose chip is a "your turn" one (`#/rips/review`); a "Recent" heading and
  up to eight rips, each a cover (or the disc drawing for one with no release), its name on one line cut with
  an ellipsis, and its status chip, linking to the rip; pinned to the foot, "Interface" with the chosen
  interface's name and "Inputs 1–2 · 96 kHz · 24-bit" (from the settings and `/api/record/inputs`; "None
  found" in accent ink when there is none); and "Settings" with "⌘," at its right. The entry for the page
  you're on is inverted (ink background).
- **Action bar:** a slot each page fills. Left side: quiet text or a danger link. Right side: buttons, the
  main one last.
- Extend `/api/activity` as section 4 says.
- The old pages render inside the frame unchanged, so everything still works after this package alone.

**Goes:** the top menu bar's tabs, and the open-rip tab with its close button (`openRip` in `nav.ts` can go
once nothing reads it).

**Tests:** `test_a_rips_tab_and_the_rips_page_in_the_browser` is about the tab that goes: rewrite it as the
sidebar's Recent list and counts. Add: the toggle hides and shows the sidebar and survives a reload; the
counts follow a rip from "Needs release info" to "Done".

**In the browser:** the new frame around the old pages; every page still reachable and working.


### L2. Rips

**Mocks:** 5.1, 5.2, 5.3.

**What:**

- 5.1 `#/rips`: when a rip is waiting on you, a "Your turn" panel at the top for the newest such rip (cover,
  name, artist, what's known, "Listen" and "Review →", or "Add release info →" for one that needs it). Then
  the list: cover, name, artist or "21 minutes recorded", chip. Delete stays, as today (a bracket button at
  the row's right on hover and focus). Action bar: "23 rips" at the left; "New rip →" at the right. (The
  mock's "Show in Finder" goes, with every other such button: F4.)
- 5.2 `#/rips/review`: the same list, only rips whose chip is a "your turn" one, each with its one action as a
  button. Under it: "Everything else is done, or working by itself." Action bar: "2 of 23 rips need you".
- 5.3: no rips yet. One panel: "Put a record on and press “Record”. vinylrip records the side, works out
  where each track starts and ends, and makes a tagged file for each." and "New rip →".

**Goes:** any list of recordings that aren't rips. After S5 there are none: every recording is a rip, in the
one list.

**Not built:** file counts and sizes in the action bar (the server doesn't report them; decided 11 December).

**In the browser:** the three states, by deleting every rip, then making one, then leaving one to review.


### L3. New rip

**Mocks:** 1.1, 1.2, 1.3, 1.8.

**What:** `NewRipPage` becomes two numbered steps.

- **"1 Recording // make one now, or use one you already have"**: two boxes side by side with a dashed "or"
  between them.
  - **Record it now** (wider). Title bar aside: "41 hours of disk space" (from `disk_seconds`). One row:
    interface, inputs, sample rate, as three selects (today's `InputPicker`, relaid). Opening the interface
    select lists the interfaces with a tick on the chosen one and "// the Mac's default input" after that one
    (1.8). Under the row, the level meter with the target area (−12 to −6 dBFS) highlighted and one line of
    advice under it. **The meter is live** (decided 11 December, replacing the 8 December decision): the
    page starts a level check (`/api/record` with `mode: "check"`) when New rip is the page in front and an
    interface is chosen, and stops it when you leave the page, hide the tab, or press "Record" (which turns
    the check into a recording, as the server already allows). Nothing is saved by a check. While files are
    being made the meter still runs.
  - No interface (1.2): the box shows a callout, "No audio interface found. Plug the interface in, then
    refresh the list", with the refresh icon button (the `reset` icon) that asks `/api/record/inputs` again.
    "Record" in the action bar is disabled.
  - **Use a file.** A dashed drop area: "Drop a recording you already have", "WAV, AIFF or FLAC. One at a
    time: each is a rip of its own.", "Choose a file", and "The file opens as a rip. Release info filled in
    below goes with it; if it's empty, the rip asks for it." Dropping or choosing uploads it and opens the
    rip, as `ripOf` does today. MP3 is accepted today (`ACCEPT` in `Home.tsx`): keep accepting it and add it
    to the sentence. A browser can't tell the server where a dropped file is, only send it, so until the Mac
    app the file is copied: into the Recordings folder once F2 is done, and the sentence says so. The Mac app
    uses it where it is (M1).
- **"2 Release info // the same for both. Give it now, while it records, or afterwards"**: the release info
  box (see L5, which owns the box; L3 uses it). Empty: the field and three hints in a row (A link, A copied
  page, Typed). Filled (1.3): the field, and under it what was read: release at the left, tracks at the right.
- **Action bar:** at the left, "At “Stop”, the rip asks for its release info." or, with release info given,
  "At “Stop”, “ID tracks” starts."; at the right, "Record" (accent). While files are being made, "Record" is
  disabled and the text says "Recording waits while the files are made."

**Stays though not drawn:** the line saying what will be made, with its link to Settings.

**Goes:** the "Stop by itself when the record ends" checkbox (it becomes a setting: S1). The "Check level"
link (the meter is live). The list of recordings waiting in the folder (`Waiting` in `Home.tsx`): after S5
every recording is a rip, so there is nothing to list.

**Tests:** `test_the_tracklist_box_on_new_rip_in_the_browser`, `test_record_in_the_browser`.

**In the browser:** with D0's flag, all four states; a dropped file opens its rip.


### L4. Recording

**Mocks:** 1.4, 1.5, 1.6, 1.7. Needs L3.

**What:** the rip page while its status is `recording` (`RecordingStage`).

- **Header:** the cover or disc, "Rip // Today, 21:06", the name ("Recording, Today at 21:06" until there's a
  release), "21:40 recorded" counting up, the "Recording" chip.
- **The waveform** (`TakeWave`): the last six minutes. New audio is drawn at a fixed "Now" line 84% of the
  way across and slides left; the 16% to the right of Now stays empty. Until six minutes have passed, the
  drawing starts at a dashed "Record pressed" marker that slides left with the audio. Caption under it: "The
  last 6 minutes // new audio is drawn at Now and slides left ←". The meters sit under or beside it as today.
- **Two boxes under it:** "Release info" (the L5 box; with nothing in it: "It can wait. Without it, the rip
  asks for it when you press “Stop”."), and "Notes": the recorder's advice (`Advice`), each line with a tick
  or a warning, and "Flip the record whenever you like. The recording carries on."
- **The record has ended** (1.6, live state `run_out`): a callout, "Nothing but run-out groove for 20
  seconds. Flip it and the recording carries on, or press “Stop”.", with "Stop now" and "Auto-stop settings"
  (to `#/settings/recording`).
- **Saving** (1.7, recorder phase `stopping` or `saving`): the chip and the title bar say "Saving"; the
  waveform stops, its Now label reads "End"; the action bar's buttons are disabled.
- **Action bar:** "Recording // Today, 21:06" at the left; "Start again" (danger link) and "Stop" at the
  right.

**Tests:** `test_record_in_the_browser`, `test_the_interface_unplugged_while_recording_in_the_browser`. Add
one for the Now line: after a few seconds of the pretend interface, the newest audio is left of Now and
nothing is drawn right of it.

**In the browser:** with D0's flag: Record, watch it draw, paste a link while it records, Stop, see Saving,
land on the rip.


### L5. A rip before its tracks are ID'd

**Mocks:** 2.1 to 2.6.

**What:** the rip page while `beforeTracks(job)` is true or it's queued or analysing.

- **Header** as L4's, with the right chip.
- **"Recording" box:** a play button and the whole recording's waveform, with "21:40 // 96 kHz, 24-bit" in
  its title bar. Play works today for a rip that has its file (`/api/inbox/{name}`). The waveform before
  ID'ing needs S4.
- **The release info box**, one component used on New rip, while recording, and here (today:
  `TracklistField` and `WhatWasIt`). One rule everywhere: the field at full width; under it, what vinylrip
  made of it.
  - Empty (2.1): label "A release link, a copied Discogs page, or the tracks typed", the field, three hints in
    a row.
  - A question (2.2): under the field, at the left, the question as a callout ("Is “Mojo Rhythm” the artist
    or the album?" with a button for each answer); at the right, the tracks as read so far.
  - Read (2.3): at the left, cover, album, artist, "read as 4 tracks // found on Discogs: cover, year, label";
    at the right, the tracks.
  - The field is one line for a link and grows with typed lines.
  - Today's format help (`FormatHelp`, `FormatGuide`) stays, behind a small "How to type it" link by the label.
- **Check the recording** (2.4): a callout with what's wrong and what to do, above the release info box.
  Action bar: "Start again" with "The recording goes to the Trash; the rip stays, to record again." and "ID
  tracks anyway →".
- **Action bar otherwise:** "Start again" at the left; a hint ("Paste a link to the release, or its
  tracklist, first." / "Nothing starts until the tracklist reads cleanly."); "ID tracks →" at the right,
  disabled until the release info reads.
- **Waiting** (2.5): a "Waiting" box saying what it's waiting for (`useWaitingFor`) and "“ID tracks” starts
  by itself when the recording stops." Action bar: "Cancel".
- **ID'ing tracks** (2.6): a "Progress" box with the steps as a checklist (today's `Progress`), the time left
  in its title bar. Action bar: "Cancel".
- **Cancel**, on Waiting and on ID'ing, puts the rip back to "Recorded" (2.3), ready for “ID tracks” again,
  with nothing lost. It doesn't show a "Stopped" page. Today the server makes such a rip `cancelled`: either
  have `/cancel` put a rip that was queued or analysing back to `recorded`, or have the page show a
  `cancelled` rip whose stage is `analyse` as 2.3. The first is cleaner; say which was done.

**Tests:** `test_a_rip_with_no_tracklist_asks_what_it_was_in_the_browser`, `test_rip_in_the_browser`.

**In the browser:** drop a file with no release info; answer the question; ID the tracks; watch progress.


### L6. Review

**Mocks:** 3.1 to 3.7. The largest package. Split it into two pull requests in this order if that helps:
(a) the layout and the Tracks table, (b) the inspector.

**What:**

- **Main column, top to bottom:**
  - **"Recording" box** (`Waveform`): the overview strip with the track names above it (the current one
    inverted) and diagonal hatching over a gap such as the flip; the zoomed waveform with "End // A1" and
    "Start // A2" flags; the time axis. Zoom buttons, the playhead, dragging, and every key stay. The
    waveform's two-layer drawing stays exactly as `drawWave` draws it.
  - **Things to check** (`ToCheck`): an accent callout, "1 thing to check." and the thing, with "Show" and
    "Looks right". Gone when nothing's left (3.3).
  - **"Tracks" box**, running down to the action bar with no gap under it: the column headings (Title,
    Artist, Length, Release, Preview, Rec'd); then per release a heading row (cover, "Artist – Album", "Label
    // Cat // Year // Genre // 4 tracks, all recorded", where it's from, "Edit release info" / "Done"), which
    opens the release's fields under itself (3.5: Artist, Album, Year, Genre, "Change cover"; today's
    `ReleaseFields`); then the tracks. A track with something to check has its number in accent.
  - **A track opens under its own row** (3.4; decided 11 December, as the app does today with
    `TrackEditor`): clicking a row inverts it and opens, on a tinted ground, Title, Artist, Start and End
    fields in one row; under them "Length 6:09 // 2 s shorter than the release's 6:11" at the left and "Set
    to playhead" and "Revert" at the right; under a dotted rule, a "Clean this track" switch at the left and
    "Done" at the right. One track is open at a time. The release's fields open the same way under its
    heading, so both kinds of metadata are edited in the table.
- **Inspector** (right, 300px), with no heading of its own. It holds only what applies to the whole rip,
  and scrolls by itself:
  - "Cleanup" group (Clicks, Crackle, Hiss, Rumble filter, Mono bass below 100 Hz, Volume: today's
    `CleanupPanel` and the level control);
  - "EQ" group with its on/off switch sitting on the group's top border at the right, the curve with all
    three handles, and one line saying what it does (`EqPanel`);
  - "Output" group, edited in place (`OutputFields`): Format (one choice: see below), bit depth, sample rate,
    "Keep the recording too", file name, folder, "Makes: …", "Back to the defaults".
- **Action bar:** Play, the position, the Original / Cleaned / Removed switch, then at the right "Delete rip"
  (danger link) and "Make AIFFs →".
- **Sidebar hidden** (3.7): the main column takes the room.

**EQ off:** turning the switch off sends `eq: null`; the page keeps the bands (in `localStorage`, by rip) and
sends them back when it's turned on. The server needs no change.

**Stays though not drawn:** the keyboard shortcuts and their help (move the "?" button to the "Recording"
box's title bar); ⌘Z and "Saved · ⌘Z undoes"; the MP3 quality, shown when the format is MP3; leftover files;
`Notes`.

**One format** (decided 11 December): Format is a single choice (AIFF, WAV, FLAC, ALAC, MP3), here and in
Settings. The page sends `formats` with one entry; the server and the CLI keep taking several. A rip saved
with several shows the first and, beside it, "also made: MP3" until the format is changed.

**Goes:** making several formats at once from the page. The bar of key hints under the waveform. "Start again" on Review (the server refuses it once
tracks are ID'd): "Delete rip" takes its place.

**Tests:** `test_review_by_keyboard_in_the_browser`, `test_cleanup_in_the_browser`,
`test_the_cleanup_box_at_every_width_in_the_browser` (the box now lives in a 300px column: test the inspector
at the widths the frame gives it), `test_the_output_box_and_a_corrected_title_in_the_browser`,
`test_cover_in_the_browser`.

**In the browser:** review a rip end to end: move a start, undo it, fix a title, change cleanup and EQ, turn
EQ off and on, change the output format, edit the release, hide the sidebar.


### L7. Making, done, and when it stops

**Mocks:** 4.1 to 4.6.

**What:**

- **Making files** (4.1): header with where the files go and what they are; a "Making files" box with the
  bar, "Track 3 of 4", the time left, and a row per track ("Made" with its length, LUFS and clicks repaired;
  "Cleaning"; "Waiting"). Action bar: "Recording waits while the files are made." and "Stop".
- **Done** (4.2): "Files" box: a row per file (play, number, file name, length, LUFS), then the folder line
  and what was kept beside them. If the report has something, a dashed note: "1 thing in the report: …" with
  "View report". Action bar: "Delete rip"; "Back to review" ("Review again" until F5), "View report", "New rip →".
  (F5: Done is the success screen, shown once after a make.) (The mock's "Show in
  Finder" goes: F4 makes the folder line the way to the files.)
- **The report** (4.3): today's modal (`Report.tsx`), unchanged but for the words.
- **Failed** (4.4): what failed, in a callout; "Nothing was written. “Try again” uses whatever was already
  worked out, so it's quicker."; the log, open. Action bar: "Delete rip"; "Try again".
- **Interrupted** (4.5): "**vinylrip was quit while the files were being made.** 2 of 4 were finished.
  “Carry on” picks up where things left off." and the per-track rows. Action bar: "Carry on".
- **Stopped** (4.6): "**You stopped the file creation.** The recording, its release info, and your review are
  kept along with the already generated files." and the rows. Action bar: "Delete rip"; "Back to
  review", "Make AIFFs →".
- Interrupted and stopped while ID'ing (not making files) need their own sentences: "vinylrip was quit while
  the tracks were being ID'd. “Carry on” starts that again." and "You stopped the ID'ing. The recording and
  its release info are kept."

**Tests:** `test_making_the_files_in_the_browser`,
`test_files_out_of_date_after_an_edit_are_made_again_in_the_browser`, `test_the_report_in_the_browser`.

**In the browser:** make the files, stop half way, make them again, open the report; kill the server mid-make
and start it again to see Interrupted.


### L8. Playing a finished file

**Mock:** 4.7. Needs L7 and S3.

**What:** on Done, a file's play button opens that row: the button becomes pause (inverted), the row goes
bold, and under it sits the file's waveform (drawn as everywhere else, from S3's peaks) with the played part
tinted and an accent line at the position, and "2:21 / 6:09" at its right. Click or drag in the waveform to
move. Space plays and pauses. Only one row is open; playing another closes this one. Playback stops at the
end of the file. The "Files" title bar says "drag in the waveform to move // Space to pause" while a row is
open.

Use `player.ts`, as Review's `useMp3` does to play a made file. The waveform is a new small component, not `Waveform` (which
is about track edges).

**In the browser:** play each file, scrub, pause with Space, switch files.


### L9. Settings

**Mocks:** 6.1 to 6.6.

**What:** `SettingsPage` becomes six panes with a tab row (General, Recording, Cleanup, Output,
Notifications, Discogs) and a "Saved" mark at the right that shows after a change. `#/settings/<pane>`.

- **General:** "Appearance" (Theme: System / Light / Dark, and what that is now). "The app" (Open vinylrip at
  login; Show the recording in the menu bar; Show progress on the Dock icon): built, but shown only when
  `host.native` (section 4), so not in the browser.
- **Recording:** the interface, inputs and sample rate, as on New rip, with "What “Record” records from…
  Recording always makes a 24-bit WAV."; the level meter (live while this pane is open, as on New rip: L3);
  "The end of the record" (S1).
- **Cleanup:** "New rips cleanup": Off / Gentle / Normal / Strong (the server's `none`, `light`, `standard`,
  `heavy`); "Low end": Rumble filter, Mono bass below 100 Hz (S2); "Volume": Peak −1 dB / As recorded /
  Loudness, and for Loudness the target and the most limiting.
- **Output:** today's `OutputFields`, with Format as one choice (L6), with the example of what's made, and "Each rip can be changed in its
  review. Changing these doesn't change rips already started."
- **Notifications:** today's, with the new words.
- **Discogs:** today's token field.

**Goes from the page:** the "Folders" section (decided 11 December: choosing the folder is a later, larger
piece of work). The folders stay where they are and `vinylrip serve --folder/--out` still set them. F3 adds a
seventh pane, **Files**, which shows where recordings and files go and takes the name templates from Output.

**Tests:** `test_settings_and_offline`, `test_notifications_in_the_browser`, `test_theme_in_the_browser`.

**In the browser:** every pane but the three native switches.


### S1. Auto-stop after a chosen time in the run-out groove

**Shown in:** L4 (1.6's link), L9 (6.2).

**Today:** `RecordStart.stop_at_end` is a tick on New rip, off by default. With it on, `live.Take` stops the
recording when the needle has been *up* for `NEEDLE_UP_LONG_S` (120 s) after music.

**Wanted:** a setting, off by default: "Auto-stop recording when the record ends", and with it on, "After
[1 minute] of run-out groove", from 10 seconds to 5 minutes (choices: 10 s, 20 s, 30 s, 1 min, 2 min, 5 min).
Flipping the record within that time carries the recording on.

**Change:**

- `server/schemas.py` `Defaults` / `AppSettings`: `record_stop_at_end: bool = False` and
  `record_stop_after_s: float = 60` (10 to 300). Saved with the other settings.
- `RecordStart`: keep `stop_at_end`; add `stop_after_s`. When the page leaves them out, the server uses the
  saved settings (so the Mac app's menu bar, later, needn't know them).
- `live.Take`: with `stop_at_end`, set `should_stop` when the state has been `run_out` **or** `needle_up`
  for `stop_after_s` since the music ended, whichever comes first. Music starting again resets it. The fixed
  120 s rule goes. Mind `_locked_groove()`: a locked groove's click must not count as music starting again.
  `RUN_OUT_S` (20 s, when the page first says the side has finished) doesn't change, so a 10 s setting stops
  the recording before that message would have shown: that's fine, and worth a test.
- The stop's `reason` stays `"end"`, and the `take_end` notification still fires.
- The page: 6.2's two rows; the second greyed out while the first is off. No tick on New rip.

**Tests** (`tests/test_live.py`, with made-up audio as the others there): stops after the chosen time in the
run-out; doesn't stop when off; a flip inside the time carries on; a needle lifted straight after the music
also stops after the time; 10 s and 300 s both honoured.

**In the browser:** with D0's flag and a file that ends in run-out noise, turn it on at 10 seconds and watch
the recording stop by itself.


### S2. Defaults for the rumble filter and mono bass

**Shown in:** L9 (6.3).

**Today:** new rips' cleanup default is one preset (`Defaults.clean`). Every preset but `none` turns the
rumble filter on; none sets mono bass.

**Change:** `Defaults` gains `derumble: bool | None = None` (None: as the preset says) and
`mono_bass: float | None = None` (Hz; None: off). `Settings.specs()` in `server/jobs.py` lays them over the
preset. `NewJob` gets the same two so a rip is started with them. The CLI is unchanged.

**Tests:** in `tests/test_server.py`: a rip started with the defaults has them in its plan's cleanup; with
the preset `none` and the rumble filter on, only the rumble filter runs.


### S3. Waveform peaks for a made file

**Shown in:** L8.

**Change:** `GET /api/jobs/{job_id}/files/{name}/peaks`, in the same form as `/api/jobs/{id}/peaks` (int8
min and max pairs and the same headers, with the offset 0), worked out from the made file with the function
that makes the recording's (`pipeline.waveform_peaks`), and kept beside the plan's cache so a second ask is
free. Only for a file the plan lists (as `job_file` checks). Where a rip makes several formats, the peaks of
one serve them all.

**Tests:** in `tests/test_server.py`: the peaks' length matches the file's; a name not in the plan is a 404;
the second ask doesn't read the file again.


### S4. The recording's waveform before its tracks are ID'd

**Shown in:** L5's "Recording" box. Decided 11 December: do it.

**Today:** peaks are made during ID'ing (`pipeline.py`), so a rip that's only been recorded has none.

**Change:** make the peaks when the recording is saved (the recorder already holds a coarse wave) or on first
ask, for a rip with a file and no plan: `GET /api/jobs/{id}/peaks` answers from them instead of 404.

L5 can be built before S4 lands: until then its box shows the play button and a plain position bar.


### S5. Every recording is a rip

**Shown in:** L2 (one list), L3 (no list of waiting files), L6 and L7 ("Delete rip").

**Why:** decided 11 December. A recording file with no rip can come about in two ways today: a rip is
deleted and its recording stays in the folder, or a file is copied into the folder by hand. Showing those
means showing the folder, which is to stay out of sight. So neither is allowed to last.

**Change 1: "Delete rip" takes the recording with it.** `Jobs.delete` (in `server/jobs.py`) moves the rip's
folder to the Trash today and leaves `job.recording` where it is. It should also move the recording to the
Trash (`inputs.trash`), whether it was recorded here or brought in, unless another rip uses the same file
(`Jobs.uses`). If the recording has already gone, the delete still succeeds. The confirmation on the page
says so: "Delete this rip? The rip and its recording go to the Trash." Files already made are left where they
are, as today. ("Start again" is unchanged: it bins only a recording made here.)

**Change 2: a recording found in the folder becomes a rip.** When the server starts, and each time the list
of rips is asked for (or on a timer of a few seconds; say which), any audio file in the folder that no rip
uses (`/api/inbox`'s `used_by` is null) gets a rip made for it with `Jobs.create`, with no release info, so it
shows as "Needs release info". Take care with:

- a file still being copied in: leave it until its size has stayed the same for a few seconds;
- the file the recorder is writing, and unfinished takes that settle at startup: they have their rip already;
- dot-files and anything `audio.probe` can't read: left alone, and not tried again on every pass;
- a file put back from the Trash after its rip was deleted: it becomes a new rip, which is right;
- the first start after this lands: every file sitting in the folder becomes a rip at once. Say so in the
  pull request, and in the README.

Text files in the folder are no longer offered anywhere on the page (the API's `NewJob.tracklist` stays).

**Tests** (`tests/test_server.py`, with `inputs.trash` stubbed as elsewhere): deleting a rip trashes its
recording; not when another rip uses it; a file copied into the folder becomes a "Needs release info" rip,
once only; a file that's still growing doesn't yet; the recorder's own file isn't picked up twice.

**In the browser:** copy a WAV into the folder in Finder and watch it appear under Rips; delete it and see
both the rip and the file in the Trash.

**Update, 11 December.** Built (7848e60). Two parts of it change with the files packages:

- **Change 1 is narrowed:** "Delete rip" (and "Start again") trash the recording only if vinylrip wrote it: a
  recording made in vinylrip, or the copy a dropped file was saved as. A file that belongs to the person, used
  where it is (M1), is never trashed. F2 adds what tells the two apart. The confirmation then says "The rip and
  its recording go to the Trash." only when that is so, and "The rip goes to the Trash. Your recording stays
  where it is." otherwise.
- **Change 2, the folder watcher** (`server/found.py`, which makes a rip of any recording it finds in the
  to-process folder), goes with that folder in F2 (decided 11 December: no folder is watched). Rips start only
  from "Record" and from a dropped or chosen file. A recording put back from the Trash is a file again, not a
  rip: drop it on the page to rip it again.


### F1. Where vinylrip keeps its own things

**Why:** decided 11 December. Installed, vinylrip keeps its rips, settings, LAN key, Discogs token and cache
in `~/Music/vinylrip/` (`paths.py`), beside the person's music. They are vinylrip's working files, not
something to browse, and the Mac has places for those.

**Change** (installed only; a checkout keeps everything in the repo, as now):

- Rips, settings, the LAN key and the Discogs token: `~/Library/Application Support/vinylrip/`.
- The analysis and lookup cache, and the listening slices: `~/Library/Caches/vinylrip/`.
- The environment variables still move each of them (the tests rely on it).
- The listening slices (`PreviewCache` in `server/app.py`) move out of each rip's folder into the cache, under
  `previews/<rip id>/`, with one limit across all rips (by size, oldest first; say what was chosen) in place of
  today's 40 + 6 per rip kept until the rip is deleted. Deleting a rip removes its slices. macOS may empty the
  Caches folder: everything in it is made again when it's asked for.
- **Nothing is moved from the old places.** That would only help a copy installed with pip and run outside the
  checkout, and there isn't one: checked on Nik's Mac on 12 December, no `~/Music/vinylrip` folder and no
  installed `vinylrip`.
- `docs/mac-app-plan.md`'s A3 sets these same places for the Mac app through the environment variables; after
  F1 they are what an installed copy uses anyway (see M1).

**Tests:** the paths installed and in a checkout (patch `in_checkout`); the slices' limit across two rips.

**In the browser:** nothing changes on screen. Update the table in `paths.py`'s docstring and the README.


### F2. The Recordings folder, in place of to-process

**Why:** decided 11 December. A recording made in vinylrip is an original, not a file waiting to be processed,
so it goes in a folder the person chooses, where they can find it. The to-process folder is retired. And a
file the person already has shouldn't be copied: before M1 that can't be helped (a browser can only send the
file), but this package sets up what M1 needs to stop copying.

**Change:**

- **Two folders become settings** (`server/schemas.py` `Defaults` and `AppSettings`): `recordings_folder`,
  where recordings go (the "Recordings folder" in this plan, Raw Recordings by default), and `files_folder`,
  where the made files go (today's `--out`; "Processed files" in the Files pane). Before M1 each is set by
  typing its path in the Files pane (F3; decided 11 December); M1 adds "Change…" with the Mac's folder panel.
  A path is checked as it's saved: `~` is understood, a folder that isn't there is made (its parent must be),
  and one that can't be written to is refused, with why. If it stops being writable later (a drive
  unplugged), "Record" and "Make files" say so before starting, not halfway. Their defaults, installed
  (decided 11 December): `~/Music/vinylrip/Raw Recordings` and `~/Music/vinylrip/Processed Rips`. With F1,
  those two are all an installed copy keeps in `~/Music/vinylrip`. A checkout keeps git-ignored folders
  in the repo, as today. `vinylrip serve --folder` and `--out` stay, for development and the tests: given, they win for
  that run, and the pane shows the folder with "set by `vinylrip serve`" and doesn't let it be typed over.
- **The recorder records there** (`Recorder`): the take as it records (`.name.recording`), the free disk space,
  and takes left unfinished, settled at start (look in the old to-process folder too, for one left from before).
- **A dropped or chosen file is copied there** (the upload; the `same_file` check now against that folder). The
  page says so: "The file is copied into Music › vinylrip › Raw Recordings and opens as a rip." (with the folder
  the person chose).
- **A rip keeps its recording as a path**, not a name in the folder: `Job.recording` becomes the full path (job
  format v6, as F5 took v5; an older rip's name becomes the path in the old to-process folder, so old rips keep
  working where their files are). Everything that reads `inbox / job.recording` reads the path;
  `JobManager.uses` compares paths. This is what lets M1 use a file where it is.
- **A rip knows whether vinylrip wrote its recording**: a new `Job` field (say `ours`), true for a take made
  here and for an upload's copy (and for a rip from before v6, whose recording sits in vinylrip's folder).
  "Delete rip" and "Start again" trash the recording only when it is (S5's update).
- **Changing a folder moves nothing:** rips keep their paths; the next recording goes to the new folder.
  Files already made stay where they were made (an installed copy's `~/Music/vinylrip/output` included).
  "Make files" on a rip made before a change of folder writes into the folder set now, as any make does: the
  rip doesn't remember where its files went (F5, decided 12 December). Test it.
- **"Keep the recording too" makes no copy** (decided 11 December): it writes the cue sheet and the exact splits
  beside the recording itself, named after it (`<recording>.cue`, `<recording> - splits.json`), the cue
  sheet's `FILE` line naming the recording as it is. No FLAC is made (`archive.write` loses its encode, and
  with it the "isn't lossless" note: a cue sheet suits any recording). The switch says what it does now, say
  "Cue sheet beside the recording", in the inspector (L6) and the Output pane; the Done page's line ("the
  recording kept beside them as FLAC, with a cue sheet") says where the cue sheet is; the CLI's `--archive`
  help and the README's "What's made" follow. "Delete rip", when it trashes a recording, takes the cue sheet
  and splits vinylrip wrote beside it too. From M1, a recording the person brought may sit in a folder
  vinylrip can't write to: the report says the cue sheet couldn't be written there, and the make still
  finishes. FLACs made by earlier rips stay where they are.
- **"Make files" stops asking about the archive** (F5's check): `JobManager.would_write` lists `archive.names`
  while the FLAC, cue sheet and splits are written beside the files. Beside the recording, the cue sheet and
  splits are vinylrip's own and are replaced without asking, so they come out of that list, and `_own`'s case
  for the `archive` step (a make stopped while it wrote them) goes with them. The tracks and the report are still
  asked about.
- **The CLI:** `--folder` (where to look for the newest recording) defaults to the Recordings folder, and
  `--out` to the made files' folder, from the settings.

**Goes:** the to-process folder as a place vinylrip looks in or writes to; `/api/inbox` (the list, the delete,
the text preview) and `/api/open/inbox`; `NewJob.tracklist` (a .txt dropped on the page already goes into the
release info box). The upload may keep its route (names in the API stay, as W1 says). The folder watcher
(`server/found.py`, and the `watch_folder` argument of `create_app`): no folder is watched (decided 11
December). Recordings already in to-process stay there: their rips go on
reading them, and nothing else does. Say so in the pull request and the README, and take every mention of
to-process out of the README.

**Tests:** a take lands in the folder set; after changing it, the next take lands in the new one and the old
rip still plays; a typed folder that can't be written to is refused, and one that isn't there is made; an
upload's copy lands there; a v5 rip migrates and plays; the cue sheet and splits land beside the recording, and
no FLAC is made; making again doesn't ask about them (the opposite of what F5's
`test_make_files_asks_about_the_recording_kept_beside_them` checks today, so it changes); a file put in the
Recordings folder by hand doesn't become a rip; "Delete rip" trashes a recording vinylrip wrote and not one it
didn't (make that rip with a path outside the folder, as M1 will); the CLI's defaults. The tests that put a file
in to-process and make a rip of it change to give a path.

**In the browser:** with D0's flag (and the folder set with `--folder` until F3 gives it a field), record and
find the file in the Recordings folder in Finder; drop a file and find its copy there; make a rip's files with
the cue sheet switch on and find the cue sheet beside the recording; delete both rips and see the take, the
copy and the cue sheet in the Trash.

**Decided as it was built (12 December):**

- A checkout's folders are `recordings/` (new, git-ignored) and `output/` (as before).
- A file put in the Recordings folder by hand is the person's: never `ours`, even when the same file is then
  dropped on the page and the one there is used. So is a cue sheet or splits file of the same name that
  vinylrip didn't write for that recording: left as it is, with a note in the report.
- `POST /api/jobs` takes a name in the Recordings folder (what the upload gives back) or a whole path, read where
  it is. A path only from this Mac (403 from another device). M1's `inbox/local` can be this.
- The old to-process folder is looked in for an unfinished take only when `--folder` isn't given.
- With `--folder` or `--out` given, the API refuses to change that folder. `AppSettings` says which are given
  (`recordings_folder_by_flag`, `files_folder_by_flag`), for F3's "set by `vinylrip serve`".
- The make has no `archive` step any more: writing the cue sheet takes no time to speak of.


### F3. The Files pane: where things go, said once

**Why:** decided 11 December. Nothing on the page says where files go. Settings' name example starts at the
date folder, the Done page shows the last two parts of the path ("output › Vinyl Rips 2026-12-11"), and the
"Folders" section left with L9.

**What:**

- **A seventh Settings pane, Files** (`#/settings/files`), after Output:
  - "Recordings": the Recordings folder (F2), as a path field: shown as section 2 says, typed into as a path
    (`~/Music/…`), saved and checked when you leave the field, as the name templates are, with the reason
    under it if it's refused. M1 adds "Change…" beside it.
  - "Processed files": the made files' folder, the same way. (Named so on 11 December, to sit beside
    Processed Rips, the folder's default name. "Made files" in this plan means the same thing.)
  - The file name and folder templates, moved here from Output (the review's inspector keeps them, per rip:
    L6), with the example as the whole path from the folder: "Music › vinylrip › Processed Rips › Artist - Album EP ›
    Artist - Title (Original Mix).aiff". `/api/names/example` returns it from the folder down. The
    inspector's example does the same.
- The **Output** pane keeps the format, its quality, bit depth and sample rate, and the cue sheet switch (F2).
- **The default folder template** becomes one folder per release, `{album_artist} - {album}`, in place of
  `Vinyl Rips {date}` (`output.DEFAULT_FOLDER`, and the CLI's `--folder-name`), so a rip's folder holds only
  that record. A rip with neither falls back to the date (a second template, or a rule in `output.render`; say
  which). Settings saved already keep the template they have. The report keeps its name after the release.
- **New rip's line** saying what will be made ends with where: "… in Music › vinylrip › Processed Rips."
- **Every path the page shows** is written one way (section 2), by one helper in `ui.tsx`, with the whole
  path in its help balloon (`help()`). `folderName` in `Files.tsx` (the last two parts) goes.

**Tests:** `test_settings_and_offline`; the name example from the folder down; the new default and its
fallback, in `tests/test_output.py`.

**In the browser:** the Files pane; type a template and watch the whole path change; the inspector's example;
New rip's line.

**Decided as it was built (12 December):**

- The fallback is a second template, `output.NAMELESS_FOLDER` (`Vinyl Rips {date}`), used whenever a folder
  template comes out empty, not only the default one: files never lie loose among the releases' folders.
- A recording with several releases now makes a folder for each, so the rip's folder is the one they share
  (`Plan.folder`, with `Plan.folders`): the report says "Files are in" that one and gives each track's, the
  question before replacing files names each from there, and Done lists every folder. Two files of one name, in
  two releases' folders, are told apart on the page by their folder.
- A folder field reads "Music › vinylrip › Raw Recordings" until it's in use; then it's `~/Music/…`, to type
  over. Emptied, it goes back to the default; Esc leaves it as it was.
- `FilesThere` lost its `folder`: the page writes every path itself, from the whole one.


### F4. The path is the control

**Why:** decided 11 December. There are three "Show in Finder" buttons (Rips' action bar, which opens the
folder above every rip; Done's action bar; the report; a fourth, over Review, went with F5), they open a Finder
window from a page, and they don't all open the same folder. Where the files are should be shown, and showing
it should be the way there. In a Mac app, "Show in Finder" belongs in a menu.

**What:**

- **Goes:** the three buttons; `/api/open/{which}` and `api.openFolder`.
- **The folder line is the control:** on Done (the "Files" box's folder line), the path (F3's way of
  writing it, with the folder icon before it) is a button. (Narrowed on 12 December by F5: the "made in"
  strip over Review is gone, and in the report the path is plain text, a record of where the files were
  made, not a control.)
  Pressing it shows the files in Finder with the first one selected (`open -R`, in place of `inputs.reveal`'s
  `open` of the folder). It reads as a path: no brackets or button border; underlined on hover; its help
  balloon says "Show in Finder".
- **Each file row** on Done (the success screen, F5) gets a "More" button (⋯, `aria-haspopup="menu"`), shown on hover and focus as
  Delete is on Rips, and the same menu opens on a right-click on the row. Its one item for now is "Show in
  Finder", which selects that file in Finder. A menu is new to the kit: add `Menu` to `ui.tsx` once (arrow
  keys, Enter, Escape; closes on a click outside).
- `POST /api/jobs/{id}/reveal` takes an optional file name, one the plan lists (as `job_file` checks); with
  none, the first file.
- **The question before replacing files** (F5's; added on 12 December, in the build): its folder and each file it
  lists are controls too, to look at them or move them before answering. Pressing one shows it in Finder and
  leaves the question open. (`reveal` takes `{"there": true}` for these, as they needn't be files this rip made.)
- Revealing opens Finder on the Mac the server runs on, so a page opened from another device (`--lan`) doesn't
  offer it: the server tells the page whether it is local, and refuses the call from elsewhere.

**Tests:** the folder line reveals the first file and the menu a chosen one (`inputs.reveal` stubbed, as
`inputs.trash` is); the menu by keyboard and by right-click; a name not in the plan is a 404; no button named
"Show in Finder" anywhere; refused from another device. `test_rip_in_the_browser`,
`test_making_the_files_in_the_browser` and `test_the_rips_pages_in_the_browser` look for or press a "Show in
Finder" button today, and `test_settings` (in `tests/test_server.py`) asks `/api/open/…`: they change to
follow this.

**In the browser:** make a rip's files, press the folder line, then "Show in Finder" on the third row's menu
and by right-clicking the second: Finder selects each.


### F5. The files made are exports

**Why:** decided 12 December. A rip is the document: the recording, and everything decided about it (its
splits, release info, cleanup and output settings). The files made from it are exports, as the PNGs
exported from a PSD are: once made they are the person's, to rename, re-tag, move or delete, and vinylrip
stops keeping track of them. Today it doesn't: a finished rip reopens to its files, plays them from where
they were made, and says when they're "out of date". All of that goes stale the moment a file is touched,
and "out of date" confused more than it helped.

**What:**

- **Done becomes the success screen**, shown after a make, with everything it has now (the files, playing
  them and their waveforms, the folder line, the report). It lasts until it has been seen once: a make can
  finish in the background (the "Files made" notification), so a finished rip opens to it the first time,
  and to Review after that. A `Job` field (say `made_seen`) is set when the page shows the screen; a reload
  while on it goes to Review, which is fine. A notification clicked after that also opens Review.
- **A finished rip opens to Review**, with a quiet line where the "made in" strip was: "Made · View
  report" (no date: decided 12 December, in the build). "View report" opens the report modal as now. The line
  says nothing about the files and checks nothing on disk.
- **Review doesn't play the files** (decided 12 December, in the build): the "MP3"/"File" column in the
  track list, which played each made file and showed its loudness, goes, and with it the made file's line
  (format, LUFS, true peak, gain) in the track's inspector. It read the files where they were made, so it
  went stale as the rest did. Playing them is the success screen's. The cleanup's figures in the inspector
  stay.
- **"Make files" is always the button**, never "Make files again" (the `plan.made ? " again"` in
  `JobPage.tsx`; its `again` is the label for a make that stopped, and stays). It is there on Review for a
  finished rip too: today it only shows while the status is `review`.
- **No "out of date":** the idea goes entirely. `Jobs.edit` no longer sends a finished rip back to review
  (`back = stale and …` and the `stale` argument), so a made rip stays "Made" whatever is edited after, and
  To review only ever holds rips that have never had files made. The "Files out of date" strip, the button
  that puts the rip back as it was made, `POST /api/jobs/{id}/revert`, `Jobs.revert`, `revertible` in the
  plan's schema and `api.revert` go. `plan-made.json` stays: the report is gathered from it.
- **Asked before replacing:** "Make files" first works out the names it would write (the audio files and the
  report) and, if any are already there, the page asks: "12 files with these names are already in
  Processed Rips › Artist - Album. Replace them?" with "Replace" and "Cancel". The check is made at that
  moment, on disk; nothing is remembered. (Built as: `POST /api/jobs/{id}/render` takes `{"replace": true}`;
  without it, files of the same names there are a 409 with the folder and their names.) The cue sheet and
  splits beside the recording (F2) are vinylrip's own and are replaced without asking. Until F2 lands, they and
  the recording's FLAC are written beside the files, so they are asked about with them.
  A make that stopped, tried again ("Try again", "Carry on", or its "Make files"), asks the same way, but not
  about the files it wrote itself before it stopped (`written.json`, in the rip's folder until the make ends).
- **Rips from before:** one that an edit had put back to review after its files were made goes back to "Made"
  when it's opened (version 5 of `job.json`).
- **The report stays** as it is: it says how the files were made, not where they are now, and is never
  checked against the disk.
- **The engine's file routes** (`/files/{name}`, its peaks, `/made/{index}`) stay as they are, used by the
  success screen only.

**Tests:** a make leaves `made_seen` unset, the page showing the success screen sets it, and the rip then
opens to Review with the "Made" line; an edit to a made rip leaves it "Made"; no "again" and no "out of
date" anywhere (the tests that look for either change); the revert route is gone; a make over existing
files is refused without `replace` and asked on the page, and goes ahead with it; a make into an empty
folder asks nothing.

**In the browser:** make a rip's files; see the success screen; go to Rips and back: Review, with "Made …".
Nudge a split: still "Made". "Make files": asked to replace; "Replace": the success screen again.


### Q1. The whole journey

Needs everything above.

**What:** one person, in a browser, with D0's flag and then (Nik) with a real turntable: New rip → Record →
release info pasted while recording → Stop → ID → Review (one edit of each kind) → Make → play a file → the
report → Rips → Settings. Then the side roads: a dropped file, no interface, a question about the release
info, check the recording, a second rip waiting, stop while making, interrupted, failed. Light and dark, the
window at 1320 × 840 and at 1100 × 700.

Compare every screen with its mock and list the differences: each is fixed, or written down as intended.

Then: update the README's screenshots and its "Web app" section; merge `feature/mac-layout` to `main`.

**Update, 12 December.** Counted as done. `feature/mac-layout` was merged in PR #79, which says Nik went
through most of the journey on a real turntable. Two parts weren't tried, and move elsewhere:

- The help balloons in Safari: in `docs/mac-app-plan.md`'s A1, the Safari pass.
- The run-out with auto-stop off: with the two fixes to run-out detection PR #79 proposed and didn't make
  (a run-out missed when surface noise wavers more than 3 dB; a quiet passage taken for a locked groove).
  To be one issue. It doesn't block M1, but matters before the app's Q2, which records a whole side with
  the window closed.


### M1. The Mac app

Last. Nothing above depends on it. Planned in detail in `docs/mac-app-plan.md` (written 11 December, merged
to `main` in PR 82). The decisions about files made here afterwards (the F packages, and the bullets below
marked "decided 11 December") were newer; on 12 December that plan was brought in line with them, as
follows:

- **A3** sets the app's places for rips, settings and the cache through the environment variables; F1 makes
  those the default for any installed copy, and F2 makes the two folders settings, so A3 sets nothing. A3's "Recordings:
  not named anywhere, not movable from the page" is replaced: the person chooses the Recordings folder and
  the page names it (F2, F3). "Files made" moves from Settings › Output to the Files pane (F3). The defaults
  are `~/Music/vinylrip/Raw Recordings` and `~/Music/vinylrip/Processed Rips`, in place of A3's
  `~/Music/vinylrip/Recordings/` and `~/Music/`. A3's `POST /api/inbox/local` no longer copies the file (as a
  clone or otherwise): it makes a rip of the file where it is.
- **B6:** a recording dropped on the Dock icon, opened with File › Open Recording… or with "Open With" is used
  where it is, through that same call.
- **B8:** the folder panel serves both of the Files pane's folders, not only the one rips are saved in.
- **Its rule "Don't name the folder recordings are kept in"** goes: the folder is the person's and is named
  as section 2 says.
- **A3b** (bringing a checkout's rips over) isn't done: the app starts empty (decided 12 December).
- **Added there on 12 December:** "Locate…" in A3 and B6, the window's drop and "Choose a file…" returning a
  path (A5, B6), File › Show in Finder only on the success screen (F5), and two more questions for B0's spike.

What's known here, besides that plan:

- **Shape:** a small native window that shows the page from a bundled `vinylrip serve`, started with the app
  and stopped with it. The page and the engine don't change; `host.ts` is the only seam.
- **What the app adds:** real window buttons in the title bar (the page leaves 78px for them when
  `host.native`); a menu bar item with the time, the levels and Stop while recording; progress on the Dock
  icon; open at login; ⌘, for Settings, ⌃⌘S for the sidebar, and a File menu; dropping a file on the Dock
  icon; native notifications in place of the `osascript` ones; the microphone permission asked for the app
  itself, not Terminal.
- **Files used where they are** (decided 11 December): a file dropped on the window or the Dock icon, or
  picked with "Choose a file…" (an `NSOpenPanel`), is used where it is. The rip keeps its path (F2). No
  bookmark (decided 12 December): a moved or renamed file is found again with "Locate…", below. Nothing is
  copied, and "Delete rip" never trashes it (S5's update). The upload stays for the browser only.
- **A recording that has gone missing:** the rip says "Can't find “name”." with "Locate…", as Ableton asks
  for a missing sample. The file picked must be the same recording (its sha256, which the analysis already
  works out for its cache), or the rip says it's a different file.
- **Showing files:** File › Show in Finder (⇧⌘R, as in Music) for the files on the success screen (F5), beside
  F4's folder line and row menu, and only there. (Dragging a file's row out of the window was dropped on 12
  December.)
- **Choosing the folders:** the Files pane's folders (F3) get "Change…", which opens the Mac's folder picker.
- **What must be bundled:** Python and the package's dependencies, and ffmpeg (check its licence terms for
  shipping; see `docs/before-launch.md` on licences).
- **Decided in `docs/mac-app-plan.md`:** the wrapper (a Swift shell with a web view), signing and
  notarising, and updates (Sparkle). Where the app keeps its own data is decided (F1); the folders for
  recordings and files are the person's (F2, F3).


## 7. Decisions

Settled on 11 December 2026, and written into the packages above:

| | Decided | Where |
|---|---|---|
| Where the work lands | `feature/mac-layout`, merged to `main` after Q1 | section 5 |
| The level meter on New rip | Live while the page is in front, as the mock shows (this replaces the 8 December decision not to listen until "Record" or "Check level") | L3, L9 |
| Recordings in the folder that aren't rips | There are to be none: "Delete rip" trashes the recording too, and a file found in the folder becomes a rip by itself. No list of them anywhere | S5, L2, L3 |
| Output formats | One format per rip from the page | L6, L9 |
| Editing a track | Under its row in the Tracks table, as the release is; the inspector holds only rip-wide settings | L6 |
| The waveform before ID'ing | Do it | S4, L5 |
| "Cancel" on Waiting and ID'ing | Back to "Recorded" (2.3) | L5 |
| Phone layout | Dropped: desktop only | section 4 |
| The third volume choice | Stays "Loudness" (it is the one that targets LUFS) | L6, L9 |
| The to-process folder | Retired. The person chooses where recordings go | F2 |
| vinylrip's own files (rips, settings, caches) | Out of `~/Music`: into Application Support and Caches | F1 |
| Copies of a file the person already has | None once the Mac app uses files where they are; until then a dropped file is copied into the Recordings folder | F2, M1 |
| What "Delete rip" trashes | The recording only if vinylrip wrote it; never a file the person brought | S5, F2, M1 |
| A recording that has gone missing | "Locate…", checked by its checksum | M1 |
| Saying where files go | A Files pane in Settings: both folders, the name templates, and an example with the whole path | F3 |
| The made files' default folder | One per release, `{album_artist} - {album}`, in place of `Vinyl Rips {date}` | F3 |
| "Show in Finder" | No buttons. The path is the control; each file row has a "More" (⋯) menu, also on right-click, with "Show in Finder" | F4 |
| Setting the two folders before M1 | A path typed in the Files pane, checked as it's saved; M1 adds "Change…" | F2, F3 |
| "Keep the recording too" | No copy: the cue sheet and splits go beside the original recording | F2 |
| Watching a folder | None: the folder watcher goes. Rips start from "Record" or a dropped or chosen file | S5, F2 |
| The two folders' defaults | `~/Music/vinylrip/Raw Recordings` for recordings; `~/Music/vinylrip/Processed Rips` for the files made (each release's folder is made in it) | F2, F3 |

Then on 12 December:

| | Decided | Where |
|---|---|---|
| The files made | Exports: vinylrip stops keeping track of them once the success screen has been seen | F5 |
| The success screen (Done) | Shown after a make until it has been seen once; a finished rip opens to Review after that | F5 |
| "Out of date" | Gone, with the button that put a rip back as it was made. A made rip stays "Made" whatever is edited after | F5 |
| Making the files of a finished rip | The same "Make files" button, never "again" | F5 |
| Files already there with the same names | Asked before replacing ("Replace" or "Cancel") | F5 |
| The report | Kept: how the files were made, never checked against the disk | F5 |
| A recording that has moved (in the app) | "Locate…" only, no bookmarks | M1 |
| Dragging a made file out of the window | Not done | M1 |

Nothing is open. F1's move of an installed copy's data was, until that day: there's no such copy, so it isn't
done.


## 8. Not part of this

- Using a file where it is, with no copy, before M1: a browser can only send a dropped file, not say where it
  is (F2 copies it into the Recordings folder until then).
- Editing a release's label, catalogue number, style and link (left out on 11 December; it belongs with
  issue 12's "Tags" section).
- File counts and sizes on the Rips page.
- Sides and the flip as things the app knows about; naming the recording after the release; stop after the
  last side (step 4 of the record-first plan, still waiting).
- A layout for phones.
- The older static mock set (W screens) and the first Swift-style set: superseded by the screens here.
- Keeping track of the files made after the success screen: where they went, whether they're still there,
  or whether they match the rip (F5).
- Dragging a made file out of the window (M1), and bookmarks for recordings (M1 uses "Locate…").
