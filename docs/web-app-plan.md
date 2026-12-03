# vinylrip as a web app: plan

Status: agreed 2026-12-03 (see §10). **v1 built (M0–M5)**: the engine split into `analyse`/`render` around an editable `Plan`; `vinylrip serve` with jobs, live progress and reconnecting; the review screen (waveform, draggable splits, tag editing, undo); the cleanup panel (Original/Cleaned/Removed, live settings, click marks, listening spots, per-track cleaning); settings, keyboard shortcuts and the offline banner; the page built at install, `--lan` with a QR code, and `--login-item`. Checked in a browser on the real Asphalt DJ rip. What would make the next round easier: [architecture-review.md](architecture-review.md).

## 1. What changes for you

Today a rip runs end to end in one command, and you only see the result at the end. When something is off, you re-run it with different flags, or ask Claude to cut test clips, like the "Subline start" examples.

The web app lets you check and change the work before anything is encoded:

1. Drop in the recording and the screenshot.
2. Watch it find the tracks.
3. On one review screen, see the whole recording as a waveform with the tracks marked. Fix any split by dragging it, correct any tag, and listen to before/after/removed for the cleanup, all in place.
4. Press **Make MP3s**.

The CLI stays exactly as it is. It becomes one front end, and the web app another, over the same engine.

## 2. Key decisions (recommended defaults)

| Decision | Recommendation | Why |
|---|---|---|
| Where it runs | **On your Mac**, as a local server (`vinylrip serve`), opened in the browser. | The plugins are licensed to this Mac. `claude -p` uses your subscription; a hosted server would need a paid API key. A recording is about 1 GB an hour, so uploading it to a server is slow. |
| Phone access | Off by default. `vinylrip serve --lan` makes it reachable on your home network, or over Tailscale, behind a token, with a QR code in the terminal. | You already follow sessions from the iOS app. The review and listening screens work on a phone. |
| Backend | **FastAPI** in the same Python package. Progress goes to the page as Server-Sent Events. | It's in the same language as the engine, so there's no translation layer. It runs async with a background worker. |
| Frontend | **React + TypeScript + Vite**, styled with **Tailwind** on **Radix** primitives (via shadcn/ui), with **wavesurfer.js v7** for the waveform. | Clean, accessible components without designing every control from scratch. wavesurfer can draw from precomputed peaks and has draggable regions. |
| Packaging | The built frontend is served by FastAPI, so it's one command with no Node at runtime. Node is only needed to work on the UI. | One process to start and stop. |
| Storage | One folder per job, `~/Library/Application Support/vinylrip/jobs/<id>/`, holding `plan.json`, `events.jsonl` and `report.md`. MP3s still go to `output/`. No database. | Easy to inspect, back up and delete. Job history is a directory listing. |
| Jobs at once | One runs at a time; the rest queue. | Cleanup and encoding use every core, and the plugins run one process each. |

Not in v1: a hosted or multi-user version, accounts, or editing audio beyond splits and cleanup settings.

## 3. The engine refactor (the real work)

Today `pipeline.run()` is one 230-line function. It prints its progress, asks Claude, applies Claude's decisions and encodes, all in one pass. The web app needs the same steps split in two, with a pause for review between them:

```
analyse(recording, screenshot, options) ──▶ Plan ──(you review and edit)──▶ render(Plan) ──▶ MP3s + report
```

### 3.1 `Plan`: everything that decides the output, as data

The plan is a versioned dataclass, saved as `plan.json`. It holds:

- **Recording:** path, checksum, duration, sample rate, start offset.
- **Releases:** artist, album, label, catalogue number, year, genre and Claude's reason, art URL, full tracklist.
- **Tracks:**
  - position (A1) and number n/total;
  - title and artist;
  - music start/end and cut start/end;
  - release length;
  - preview match time and score;
  - which tags you've edited by hand, so a re-analysis doesn't overwrite them.
- **Flags:** each uncertain split with its candidate times and reasons, and each warning tied to the track or split it's about. Today warnings are only strings in a list.
- **Cleanup and loudness:** the `CleanSpec`/`LoudSpec`, the planned stage chain, the noise-profile span, and which tracks get cleaned.
- **Notes:** Claude's notes, and tracks on the release that weren't recorded.

### 3.2 Changes

1. **Progress events instead of `print`.** `log()` becomes an `emit(Event)` callback. An event carries the step, fraction done, message, and any warning. The CLI's callback prints exactly what it prints now. The server's appends to `events.jsonl` and pushes the event to open pages.
2. **Split `run()` into `analyse()` and `render()`.** The code between steps 1 and 7 becomes `analyse`, and step 8 becomes `render`. `--dry-run` becomes "analyse and print the plan".
3. **Edits are re-checked.** When you move a split, `audio.find_segments(..., overrides=...)` re-trims that track's silence, and the cut-off warning is re-checked. The same function already handles Claude's overrides.
4. **Cancellation.** A cancel flag is checked between steps and between tracks. The plugin worker and ffmpeg child processes are killed on cancel.
5. **Window previews.** One new function, `preview(plan, start, end, variant)`, returns 30 s or less as original, cleaned or removed. It runs the planned chain on that window only, with pre-roll, and applies the track's planned gain so it sounds like the MP3 will. This is the "Subline start" clip workflow made instant.
6. **Waveform peaks.** At analysis time, min/max peaks are computed at 100 per second and saved as a small binary file, about 3 MB for an hour. Detected clicks are saved as a list of times, so the UI can mark them.

The CLI tests keep passing throughout. New tests cover the plan round-trip (analyse → edit → render), edits to splits, and cancellation.

## 4. Screens

### Design rules

- **One main action per screen**, in the same place every time: bottom right on desktop, a sticky bar on the phone.
- **Calm by default, detail on demand:**
  - neutral greys, one accent colour, and red/amber only for things that need you;
  - plain words first ("2 splits to check", "a little quieter than the target"), with the numbers (LUFS, dBTP, scores) a click away.
- **Warnings sit next to what they're about:** on the split, the track row or the tag. They aren't in a separate list.
- **Typography:** Inter, or the system font, with tabular figures for times and dB. Times are always shown as `m:ss.mmm`.
- **Light and dark** follow the system setting. The waveform colours are checked in both.
- **Keyboard first:**
  - Space plays or pauses;
  - J/K go to the previous or next split;
  - ←/→ nudge a split by 10 ms, and Shift+←/→ by 100 ms;
  - 1, 2 and 3 switch between Original, Cleaned and Removed;
  - Enter accepts.
- **Never lose work.** Edits save to `plan.json` as you make them, and an undo stack covers splits and tags.

### 4.1 Home

- A drop zone for "Recording + screenshot". Files are copied into `to-process/`.
- Below it, what's already in `to-process/`, with the newest pair pre-selected, as the CLI does now.
- Below that, recent rips: cover art, artist and release, date, and a status chip (Needs review, Making MP3s, Done, Failed).
- A small status line: ffmpeg ✓, Claude ✓, the plugins ✓, free disk space. Anything missing explains how to fix it.

### 4.2 New rip

- A recording card (name, length, sample rate, date) next to the screenshot thumbnail.
- An optional start point: click the mini waveform to skip a false start (`--start`).
- **Cleanup:** a segmented control with None, Light, Standard, Heavy and Custom. Custom shows the individual steps with one-line explanations.
- **Loudness:** off, or on with a target slider. "Most club tracks are around −9 LUFS" is shown as a hint.
- The main action is **Find tracks**.

### 4.3 Finding tracks

A vertical stepper:

1. Reading tracklist
2. Finding the release
3. Matching previews
4. Finding splits
5. Claude's review

Each step shows a tick and a one-line result, such as "Found SNTMNT001 on Bandcamp · 4 tracks". The raw log is under a collapsed **Details** section. You can leave the page; the job keeps running, and a macOS notification arrives when it's ready to review.

### 4.4 Review (the main screen)

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ◀ Rips   Asphalt DJ — SNTMNT001 · 2026 · Techno          [Cleanup ▾] [Make MP3s] │
├──────────────────────────────────────────────────────────────────────────────┤
│  overview  ▁▂▅▇▇▇▆▇▇▇▇▇▇▅▂ ▁▂▆▇▇▇▇▇▇▇▇▇▇▆▃▁                                 │
│            └──── A1 Subline ────┘ └──── A2 Underflow ────┘                   │
│  zoomed   ▕▇▆▇▇▇▅▂▁   ┃   ▁▃▆▇▇▇▆▇▇▕   ┃ = split (drag)   ' = clicks found       │
│            6:28        6:30   6:32        6:34                                │
│  ▶ 0:00 / 12:43   [Original | Cleaned | Removed]   ⟲ 5 s across this split      │
├──────────────────────────────────────────────────────────────────────────────┤
│  #   Pos  Title / Artist                  Length    vs release   Check         │
│  1   A1   Subline · Asphalt DJ            6:22.5    +2.5 s        ✓ preview    │
│  2   A2   Underflow · Asphalt DJ          5:59.4    −0.8 s        ✓ preview    │
│      Not recorded: B1 …, B2 …                                                  │
└──────────────────────────────────────────────────────────────────────────────┘
```

- **Waveform:**
  - the overview strip shows the whole recording, with the tracks as coloured regions;
  - the zoomed view below follows the playhead;
  - splits are handles you can drag, with an amber ring on flagged ones. A flagged split's candidate points show as faint ticks, and clicking one snaps the split to it;
  - lead-in and run-out are greyed out, so you can see they're excluded.
- **Track rows:** clicking a row selects the track and opens a drawer with:
  - editable tags (title, artist, album, year, genre, n/total) and cover art;
  - **Play start** and **Play end**, which play the first and last 5 s of the cut;
  - the Claude review reason for any split it moved.
- **The release header** opens the release details: label, catalogue number, the source (Apple Music, Discogs or Bandcamp) with a link, and Claude's genre and reason.
- **To-do list:** when anything is flagged, a slim banner reads, for example, "2 things to check". Clicking it steps through them one at a time. Each one is resolved with **Keep**, a fix, or **Mark as fine**.

### 4.5 Cleanup (a panel on the Review screen)

- **Listening window:** a 30 s region on the waveform. It defaults to suggested spots:
  - the busiest stretch for clicks;
  - the quietest intro, where hiss shows;
  - the loudest part, for limiting.
- **The Original | Cleaned | Removed switch** swaps the source at the same playhead without a gap. All three are level-matched to the MP3's gain.
- **Controls:** each step (declick, decrackle, dehiss, rumble, mono bass) has an on/off switch and a level. Changing one re-renders the window in a couple of seconds, with a small spinner on the switch.
- **Click markers** on the waveform show what declick will repair. Hovering over one plays 1 s around it.
- **A per-track "Clean this track" switch** replaces `--clean-tracks`.
- **Quality hints** use the report's figures in plain words. For example: "4% of repairs land on drum hits: fine", or "Highs (8–16 kHz) unchanged".

### 4.6 Making MP3s

- A row per track: Cleaning → Encoding → Tagging, with a progress bar.
- When it finishes, each track gets a player, its loudness and true peak in small text, and a **Show in Finder** button. The rendered report is below.
- **Change something** returns to Review with everything kept. Re-rendering reuses the cache.

### 4.7 History and Settings

- **History:** every rip, with filters for Needs review and Done. Any rip can be opened again. Deleting a rip removes the job folder and its cache, never the recording, and asks first.
- **Settings:**
  - the Discogs token, stored in the existing file;
  - the Claude model;
  - the output folder;
  - default cleanup and loudness;
  - LAN access and its token.

### 4.8 Phone layout

- The waveform goes full width, and the track list becomes cards.
- Split handles get larger touch targets, with nudge buttons as well as dragging.
- The main action sits in a sticky bottom bar.
- Listening and approving are the focus. Typing tags works, but isn't optimised for a phone.

## 5. API

All endpoints are under `/api`, and use JSON unless noted.

| Method & path | Purpose |
|---|---|
| `GET /system` | health: ffmpeg, claude, pedalboard, the plugins found, free disk space |
| `GET /inbox` · `POST /inbox` (multipart) | list `to-process/` · add files to it |
| `POST /jobs` | create a job from inbox file names and options; starts `analyse` |
| `GET /jobs` · `GET /jobs/{id}` | list jobs · one job's status and summary |
| `GET /jobs/{id}/events` | SSE stream of progress events; replays from `events.jsonl` on reconnect |
| `GET /jobs/{id}/plan` · `PATCH /jobs/{id}/plan` | read the plan · apply edits (split times, tags, cleanup, tracks to clean); returns the updated plan with re-checked warnings |
| `GET /jobs/{id}/peaks` | binary waveform peaks |
| `GET /jobs/{id}/audio?start&end&variant=original\|cleaned\|removed` | a WAV slice, 16-bit, at most 60 s; cached by settings hash |
| `POST /jobs/{id}/render` · `POST /jobs/{id}/cancel` | make the MP3s · stop the running step |
| `GET /jobs/{id}/files/{name}` | an output MP3, the report, or a removed file |
| `DELETE /jobs/{id}` | delete the job folder and cache (never the recording) |

Browsers other than Safari can't play AIFF, so audio is always served as WAV slices made by ffmpeg, never the whole file.

## 6. Security and safety

- **Network:**
  - listens on `127.0.0.1` only, unless `--lan` is given;
  - with `--lan`, every request needs a random token, set once by the QR link and then kept in a cookie;
  - state-changing requests need that token header, which also stops cross-site requests.
- **Files:**
  - the browser never sends file paths, only names inside `to-process/`, `output/` and the job folder, which are checked against those roots;
  - uploads are size-checked and written to a temporary name, then renamed;
  - **the recording is never modified:** it's checksummed before and after, as now, and shown in the UI.
- **Claude calls** keep their current sandbox: an empty working folder, a fixed tool list, and no settings or MCP.
- **Never exposed to the internet.** The README will say so. For access away from home, use Tailscale rather than port forwarding.

## 7. Testing

- **Engine:** the existing pytest suite, plus plan round-trip, split-edit and cancellation tests.
- **API:** FastAPI `TestClient` tests on a synthetic TEST recording (tones and gaps) with a `--tracklist` file and `--no-claude`, so they run offline and fast.
- **Frontend:** Vitest for the time/zoom maths and plan-edit reducers.
- **End to end:** Playwright drives the full flow (drop files → review → move a split → make MP3s) on the synthetic recording, and takes screenshots in light and dark, on desktop and phone widths, for visual review.
- **By ear:** each cleanup change is still checked on a real rip with the Removed view. The UI makes that a one-click step instead of a request to Claude.

## 8. Milestones

Each milestone ends usable, tested and pushed.

| # | Milestone | Done when | Size |
|---|---|---|---|
| M0 | **Engine refactor**: `Plan`, `analyse`/`render`, events, cancel, peaks, `preview()` | the CLI output is unchanged, all tests pass, plus the new plan tests | L |
| M1 | **Server skeleton**: `vinylrip serve`, jobs and queue, SSE, Home → Finding tracks → Results with no editing | a rip can be run from the browser with default settings | M |
| M2 | **Review screen**: waveform, draggable splits, flagged-split walkthrough, tag drawer, listening across splits | a wrong split can be fixed in the browser without re-running | L |
| M3 | **Cleanup panel**: Original/Cleaned/Removed, live previews, click markers, per-track cleaning | today's clip-by-clip listening is replaced | M |
| M4 | **Polish**: history, settings, dark mode, keyboard shortcuts, empty/error/offline states, phone layout, undo | Playwright screenshots pass a design review at both widths | M |
| M5 | **Packaging**: built assets in the wheel, an optional launch-at-login agent, `--lan` with QR, README | a fresh clone runs `vinylrip serve` with one install command | S |

M0 is the foundation and the biggest risk. M2 and M3 deliver most of the value.

## 9. Risks

| Risk | Mitigation |
|---|---|
| Waveforms of hour-long recordings are slow to draw | precomputed peaks at several zoom levels; draw only the visible range |
| Cleanup previews feel slow (the plugins start up each time) | keep one warm worker process per plugin chain while a job is open; cache preview slices by settings hash |
| A preview's loudness doesn't match the final MP3 | the preview applies the track's planned gain and limiter, not a fresh measurement of the window |
| The server restarts mid-job | the job is marked "Interrupted", with **Resume**; the existing cache makes resuming cheap |
| The page is closed during a job | jobs run on the server, and events replay when you return |
| Claude usage limits mid-analysis | the error is shown in plain words, with **Retry**; cached answers are reused |
| Disk fills up (the cleaned copy is about 1.4 GB an hour) | free space is checked before rendering; cleaned copies are deleted after the run, as now |

## 10. Decisions

Agreed on 2026-12-03:

1. **Mac only for v1**, run locally. Phone access over the home network or Tailscale is still an option (`--lan`).
2. **Minimal visual style**: neutral greys, one accent colour, generous whitespace, no decoration. Cover art appears only where it identifies a release.
3. **Output is just MP3 files** in the output folder. Nothing is added to Music.app or copied anywhere else.
4. **No shared settings file.** The web app keeps its own defaults (Settings, §4.7); the CLI keeps its flags.
