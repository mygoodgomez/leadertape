# Leadertape from source

Running Leadertape from its source, building the Mac app, and finding your way around the code. Using it is in [guide.md](guide.md).

Leadertape began as a command line and a page in the browser, and runs that way from its source, on any Mac (Apple silicon or Intel). It's the same Leadertape: the app runs it inside a window of its own.

## Quick start

On a Mac with nothing set up yet:

```
brew install python@3.13 ffmpeg node
git clone https://github.com/mygoodgomez/leadertape.git
cd leadertape
"$(brew --prefix)/bin/python3.13" -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/leadertape serve
```

The last line starts the web app at http://127.0.0.1:8765/: open that in the browser (a tab left open reconnects by itself when Leadertape starts again). Ctrl-C stops it. The lines before it are needed once. After that, from the `leadertape` folder:

```
.venv/bin/leadertape serve     # the web app
.venv/bin/leadertape           # a rip from the command line
```

To type just `leadertape`, link it onto your PATH (see [Setup](#setup)).

## Setup

Requires macOS (Apple silicon or Intel) and:

- Python 3.11 to 3.13. macOS's own `python3` is 3.9, which is too old, and Homebrew's plain `python` may be newer than Leadertape is tested on, so install 3.13 by name: `brew install python@3.13`.
- `ffmpeg`: `brew install ffmpeg`.
- Node.js 20.19 or newer, to build the web app's page: `brew install node`.

The commands are in [Quick start](#quick-start).

Installing builds the web page too. After pulling changes, `leadertape serve` rebuilds it if it's out of date. Without Node.js everything else still works, and the page says what to install.

To check the setup, run the tests: `.venv/bin/playwright install webkit` once (for the browser test), then `.venv/bin/pytest`. They go nowhere online. They run in parallel, one worker for each core; `.venv/bin/pytest -n 0` runs them one at a time.

Nothing moves between computers with the repo:
- your rips and settings (`data/` in the repo, which git ignores);
- the cache of analyses and MusicBrainz's answers, and the slices you listen to while reviewing (`data/cache/`);
- the Discogs token (`.env`).

Installed with pip rather than run from a clone, Leadertape keeps those where the app does (see [Where it keeps things](guide.md#where-it-keeps-things)). `LEADERTAPE_HOME`, `LEADERTAPE_ENV` and `LEADERTAPE_CACHE` move each of them.

Every cleanup step and the limiter are Leadertape's own or ffmpeg's: no plugins are needed.

Then run `.venv/bin/leadertape`. Or link it onto your PATH: `ln -s "$PWD/.venv/bin/leadertape" ~/.local/bin/leadertape`.

## Discogs token

Needed from source, for Discogs links and lookups. Discogs' API answers only calls signed with a key: reading a link, looking a release up by its artist and album, and getting its cover. The Mac app carries Leadertape's own key, so it needs nothing more. Run from source, there's no such key (it's never in the repo), so Discogs needs a personal access token of your own. It's free:

1. Go to [discogs.com/settings/developers](https://www.discogs.com/settings/developers) and choose **Generate new token**.
2. Save it, either:
   - in Settings in the web app, which writes it to `.env` in the repo (git ignores it; installed, `~/Library/Application Support/Leadertape/.env`), or
   - yourself, as a line `DISCOGS_TOKEN=your-token` in `.env`, or in the `DISCOGS_TOKEN` environment variable.

Without a token, a Discogs link can't be read: paste the release's Discogs page instead (see [The tracklist](guide.md#the-tracklist)), and give a cover with `Art:` if you want one.

## Usage

1. Put the recording (`.aif`, `.wav`, `.flac` or `.mp3`) and the tracklist (`.txt`) in `recordings/`, or give their paths. A lossless recording is best: an MP3 recording is decoded and encoded to MP3 again, which loses a little more (and making lossless files from it gains nothing).
2. Run `leadertape` (add cleanup options for a dirty record).
3. Collect the files from `output/Artist - Album/` and read the `Leadertape report.md` there.

```
leadertape [recording.aif] [tracklist.txt | release link] [--tracklist FILE | -] [--start TIME] [--dry-run]
         [--folder DIR] [--out DIR] [--refresh] [--no-notify] [output options: see What's made]
         [cleanup options: see Cleaning up dirty vinyl]
```

- The recording, the tracklist file and a link can be given in any order. A link alone is the whole release; with a `.txt` as well, it's that file's release.
- `--tracklist FILE`: the tracklist file. `--tracklist -` reads it from standard input, so a page you've copied goes straight in: `pbpaste | leadertape --tracklist -`.
- `--folder DIR`: where to look for the newest recording and tracklist, instead of the Recordings folder.
- `--out DIR`: where the `Artist - Album` folder (or the one `--folder-name` names) goes, instead of the folder for processed files. See [The two folders](#the-two-folders).
- `--start 0:09:322`: ignore everything before this point, such as a false start. It accepts `m:ss:mmm` (as Ableton shows it), `m:ss.mmm` or seconds.
- `--dry-run`: find the tracks and print the plan, including any cleanup chain, without encoding anything.
- `--refresh`: redo the analysis instead of using the cache. The cache is in `data/cache/` in the repo (`~/Library/Caches/Leadertape/` if installed, or `$LEADERTAPE_CACHE`), keyed by the recording's checksum.

Running it again on the same recording overwrites the files it made before, with the same names. Files made before under other names or formats are left as they are.

## The two folders

Leadertape keeps its own things (the rips, its settings, its cache) out of your way (see [Setup](#setup)). Two folders are yours:

| | From a clone | Installed |
|---|---|---|
| **Recordings**: what **Record** records, and copies of the files dropped on the page in a browser | `recordings/` in the repo | `~/Music/Leadertape/Raw Recordings/` |
| **Processed files**: a folder for each rip's files | `output/` in the repo | `~/Music/Leadertape/Processed Rips/` |

Each can be another folder: type its path (`~/Music/…`, or `/Volumes/…` for another disk) in **Settings › Files & Output** (in the app, **Change…**); emptied, a field goes back to the folder above. The command line goes by them too, and `--folder` and `--out` set them for one run. If a folder isn't there it's made (unless it's on a disk that isn't connected: then they say to connect it), and if it can't be written to, **Record** and **Make MP3s** say so before they start. Choosing another folder moves nothing: a rip goes on reading its recording where it is, the next recording goes in the new folder, and files are made in the folder that's set when you make them.

A file put in the Recordings folder by hand is left alone; nothing in it becomes a rip by itself. Recordings made before there was one, in the `to-process/` folder, stay there, and their rips go on reading them.

## The page in a browser

```
leadertape serve            # at http://127.0.0.1:8765/
```

The same rips, in the browser. A file chosen with **Choose a file** or dropped on the page is copied into the Recordings folder (the app uses it where it is). Notifications are sent through `osascript`, so in System Settings › Notifications they're listed under Script Editor. Settings are kept in `data/settings.json`.

Options: `--port`, `--folder`, `--out`, `--open` (open the page in the browser), `--no-notify` (no notifications until it starts again, whatever Settings says), and:

- `--fake-input FILE`, for trying recording without a turntable, records a recording you already have, played in real time, from a pretend interface (`--fake-input none`: no interface at all). It isn't listed in `--help`.
- `--fake-host` shows the page as the Mac app does (`docs/mac-app.md`), with a pretend app in place of the real one, so what only the app shows can be seen in a browser: room for the window's buttons, the app's switches and version in **Settings**, **Change…** beside each folder under **Files & Output**, **Choose a file** on New rip asking the app (the path typed in is a rip of that file, where it is), and **Locate…** on a rip whose recording has moved. Every message the page sends the app is kept in `window.leadertapeHostCalls`; a folder or file the app would ask for with the Mac's panel is typed into a box instead; `window.leadertapeHost.answers.notifications = "denied"` pretends macOS doesn't let Leadertape notify; and `window.leadertapeHost.send(name, detail)`, from the browser's console, sends the page what the app would (`navigate`, `toggleSidebar`, `undo`, `window`, `showInFinder`). It isn't listed in `--help` either.

It listens on 127.0.0.1 only, so it can't be reached from another computer. Pages from other websites can't use it either: it only answers to `localhost` and `127.0.0.1`, and anything that changes something needs a token that only its own page has. Rips are kept in `data/jobs/` in the repo.

## Building the Mac app

On a Mac with Apple silicon, the Command Line Tools (or Xcode 26 or later, for its icon's Liquid Glass) and Node.js:

```
mac/build.sh               # makes dist/Leadertape.app
open dist/Leadertape.app
mac/check.sh               # builds it for checks, launches it on a pretend interface, records with it and quits it
```

There's nothing else to install. Python (from python-build-standalone), Leadertape's dependencies, the sources of ffmpeg and what it's built with, and the tools that build them are downloaded into `mac/.cache`, each checked against the checksum written in the scripts or in `mac/requirements.lock`. The first build takes a few minutes, as ffmpeg is built from source; after that it's under a minute. After changing a dependency in `pyproject.toml`, `mac/build.sh lock` writes the lock again, at the versions in `.venv`.

The app is signed ad hoc unless `LEADERTAPE_SIGN_IDENTITY` names a signing identity, so macOS asks for the microphone again after each build. It keeps its rips where an installed Leadertape does (see [Where it keeps things](guide.md#where-it-keeps-things)), not in this checkout's `data/`, and writes what it does to `~/Library/Logs/Leadertape/` (`shell.log`, and the engine's own `engine.log`, each started afresh at 5 MB). If its engine doesn't start, or stops, the window says so, with the end of `engine.log`, "Try again" and "Show the log".

`mac/install.sh` builds it signed with your certificate and puts it in Applications; `mac/release.sh` makes the disk image, notarised, and the update feed's entry, which `site/publish-feed.sh` publishes at leadertape.app (see `site/README.md`). `docs/mac-app.md` says how the app is put together, and why; `docs/releasing.md`, how a release is made and kept up.

## Code layout

The pipeline runs in two halves. `pipeline.analyse` reads the tracklist, finds the release and the split points, and returns a `Plan` (`rip/plan.py`) that can be saved as JSON and edited: a split moved, a tag corrected, the cleanup changed. It's saved in four parts: what was measured, what the person decided, what's derived from those two, and what the last make did. `pipeline.render` cleans, encodes and tags from that plan. The CLI runs both back to back; the web app shows the plan for review in between.

- `mac/`: the Mac app (see [Building the Mac app](#building-the-mac-app)). `Sources/Leadertape/`: the shell, in Swift, a Swift package with no Xcode project (`main.swift` says which file does what). `build.sh`: makes the app; `build-ffmpeg.sh`: its ffmpeg and ffprobe, and the libraries they share; `requirements.lock`: the very files of Leadertape's dependencies the app has (`build.sh lock` makes it); `Info.plist.in`; `icon/`: the app's icon, `Leadertape.icon` (an Icon Composer document: open it in Icon Composer, or edit its SVGs and `icon.json`), and `make.sh`, which makes the icon from it on each build, with Liquid Glass when Xcode 26 or later is there and flat when it isn't (run `mac/icon/make.sh` and look at the previews it made in `mac/build/icon/previews`); `licences/`: licence texts the packages don't carry themselves. `check.sh`: the app, launched and recorded with.
- `src/leadertape/`: the engine, in packages, with what they all share beside them.
  - `rip/`: a rip, from its recording to its files.
    - `pipeline.py`: running an ID (`analyse`): the order of the steps, and what each is told. `making.py`: a make (`render`): each track cleaned, encoded and tagged, how far it has got, and what came of it. The steps themselves:
      - `release_info.py`: the release for a tracklist (`find_releases`): read from its link, or looked up in the catalogs, or made from the tracklist itself. It needs nothing of the recording.
      - `recording_cache.py`: what's worked out from a recording once and kept: its checksum and its samples' checksum, its analysis copy (mono, 8 kHz), its waveform's peaks and its level scan. If two ask for the copy at once, it's made once: the locks are here.
      - `checking.py`: the checks of the recording (with `sound/levels.py` and `capture/rig.py`), and each side's wow and speed measured (with `sound/wow.py` and `sound/speed.py`).
      - `encoding.py`: one track's files: the wow and speed corrected, the EQ, the level or the loudness, each format encoded, and tagged.
    - `mixes.py`: a mix, whose tracklist gives the time each track starts: where each starts in the recording.
    - `sources.py`: a rip's recordings, for one of several (a record's sides, a file each): where each is on the rip's one timeline, and a time on that as one in its own recording. In memory a track's times are on the timeline; in `plan.json` they're in their own recording's.
    - `unreleased.py`: the tracks of a record that isn't released, from the gaps in it (`sound/gaps.py`), and which side each is on (`sound/needle.py`).
    - `arranging.py`: the track list as it's made: the tracks found, with those the person split in two and those joined with the next, and which of the release's tracks each is.
    - `again.py`: ID tracks run again for another release: what the person did to the tracks, taken from the plan as it was to the new one.
    - `finished.py`: the tracks a make has finished, kept as it goes, so one that stopped can be gone on with. `as_json.py`: dataclasses as JSON and back, as those and a plan are saved.
    - `waveform.py`: the waveform as the page draws it, and a made file's peaks and its play button's meter.
    - `fitting.py`: the release picked, checked against the recording (`recorded.fit`) before ID tracks.
    - `recorded.py`: which of a release's tracks are on the recording, from their lengths.
    - `preview.py`: a stretch of up to 60 s as original, cleaned or removed, at the gain the files will get. Only that stretch is processed, so a preview takes about a second.
    - `migrate.py`: upgrades for what's saved: a rip's `plan.json` and `job.json`, and `settings.json`. Each carries a format version. Changing a format means bumping its version, adding an upgrade function, and adding an example of the new format to `tests/fixtures/`, which the tests load. An upgrade has its own copy of the values and words it writes, and nothing of the engine's, so a change to the cleanup can't change it. One from a newer version (`migrate.Newer`), or a rip from before 0.5.0, the first release (`migrate.Older`), is refused and left as it is.
    - `output.py`: what's made: the formats, bit depth, rate and level (`OutputSpec`), and the file and folder name templates.
    - `tagging.py`: the tags, written by one function per kind of file (ID3 in MP3, AIFF and WAV; Vorbis comments in FLAC; MP4 atoms in ALAC).
    - `art.py`: covers: which image a release is tagged with, a catalog's made square, and any other image made into a JPEG or PNG.
    - `archive.py`: `--archive`: the cue sheet and splits beside the recording.
    - `one_file.py`: `--one-file`: the whole rip as one file, as well as its tracks: what's in it, where each track starts, and its cue sheet.
    - `reporting.py`: the report, gathered once as data (`gather`) and written out as Markdown (`render_report`) for the file and the CLI, or sent as it is to the page, so the two can't say different things.
    - `sound_code.py`: the way in to the modules that work on the sound (`sound/`, `capture/rig.py` and the rip's own) for what's loaded without them (a plan, the server, the command line), which import them from it inside the functions that work on the sound. So a rip is read, shown and converted without loading them, and the server starts without them: `serve` loads them in the background once it has answered.
  - `sound/`: the sound itself. It imports nothing from the other packages, and `tests/test_packages.py` holds it to that.
    - `audio.py`: what ffmpeg does: reading a recording, measuring a file's peak and loudness, and encoding.
    - `sound_types.py`: what's asked of the cleanup, the EQ and the loudness, and what's found in a recording, as plain types that need neither numpy nor scipy; the modules that work on the sound export them too.
    - `track_edges.py`: where each track starts and ends, from the recording's level.
    - `gaps.py`: the gaps between a recording's tracks, with no lengths to find them by. `needle.py`: which side of the record each drop of the needle is on, by the rule the Recording page goes by (`web/src/sides.ts`): both are held to `tests/fixtures/sides.json`.
    - `levels.py`: the recording level: clipped tracks, and a recording that's too quiet. Its read of the recording also gathers what `rig.py` needs.
    - `wow.py`: off-centre wow: each side's measured from the music, the time map it's corrected through, and Leadertape's resampler.
    - `speed.py`: the turntable's speed, measured from the locked groove after each side.
    - `wavfile.py`: the recording's 24-bit WAV, with its header kept up to date as it grows, RF64 past 4 GB, and the repair of one left unfinished.
    - `cleanup/`: what the cleanup and the loudness do to the sound, none of which the page sees.
      - `clean.py`: the cleanup steps. `plan_chain` turns the settings into stages; the analysis and a plan's `set_cleanup` both use it.
      - `clicks.py`: declick's own click repair, and the clicks marked by hand.
      - `crackle.py`: decrackle's targeted crackle repair.
      - `hiss.py`: dehiss, learned from a stretch of plain groove noise.
      - `hum.py`: mains hum measured between the tracks, and taken out only as far as it's the hum.
      - `limiter.py`: the true-peak limiter `--loud` uses.
  - `catalogs/`: finding what a record is.
    - `tracklist.py`: reads the tracklist text (Leadertape's format, links, pasted pages, typed lists) into blocks of rows, or says what it needs.
    - `links.py`: which site a release link is for, and what Leadertape says about it.
    - `services.py`: what the analysis asks the outside world: the catalogs that know releases (Discogs with Leadertape's key or a token, then MusicBrainz, searched in order; Bandcamp only reads links), and the same pressing in another catalog, for a release missing lengths. `analyse` is given these rather than calling them itself, so adding a catalog is one class.
    - `discogs.py`, `musicbrainz.py`: the two catalogs' APIs. `musicbrainz.py` keeps to MusicBrainz's once a second, and keeps its answers in the cache. A search from the release info box asks each once, for 5 or 8 s at most, and doesn't wait for a limit: Discogs at its limit is let be for a minute, and a MusicBrainz search that can't have its turn within 1.5 s (ID tracks on another rip shares it) goes without.
    - `search.py`: the search from the release info box: both catalogs asked at once, their pressings merged into albums and rows, and the small pictures of the pressings fetched for the page.
    - `metadata.py`: what a release and its tracks are, matching titles, downloads, and reading Bandcamp's pages.
    - `genres.py`: the table of styles to broad genres.
  - `capture/`: recording from the audio interface.
    - `record_worker.py`: the recording process: PortAudio (or a file, for tests), the WAV and `live.py`, talking to the server in JSON lines.
    - `live.py`: what a rip's page says while it records: the meters, what's happening at the turntable, and the advice, from the same scan as `levels.py` (`levels.Scanner`, fed as the audio comes in).
    - `rig.py`: problems with the turntable and what recorded it: hum, the wrong speed, channel faults and dropouts.
    - `keeping.py`: a recording made a FLAC once it's over, checked against its WAV sample by sample before the WAV goes.
    - `take.py`: what the server and the recording process both go by for a take: its hidden file's name, and auto-stop's wait.
    - `monitor_worker.py`: the Monitor button's process: the input played through the Mac's output while it comes in.
    - `coreaudio.py`: whether an interface is still there, and at what rate, asked of Core Audio directly.
  - Beside the packages, `cli.py`, the command line, and what they all share:
    - `paths.py`: every place Leadertape keeps things (rips, cache, Discogs token, default folders), each movable by an environment variable.
    - `settings.py`: reading and writing `settings.json` (what's in it is `server/schemas.Defaults`): newer settings or ones that can't be read are left as they are, and said to be.
    - `events.py`: progress goes through `emit()`, printed by default. A caller can collect the events instead, and cancel a run, which also stops the child process it's waiting on (ffmpeg). How far a long piece of work has got goes the same way to a caller that follows it: the work says how far it is, 0–1 (ffmpeg's `-progress`, or the chunks of Leadertape's own cleanup steps), and each layer around it says what share of its own work that is (`portion`, `Parts`).
    - `folders.py`: the two folders of the person's: which they are, and whether they can be written to.
    - `inputs.py`: the input files and facts about them (a checksum, a length in words), and the Trash, the Finder and notifications.
    - `macos.py`: where in System Settings Leadertape sends the person, for the macOS it runs on, from `system_settings.json`.
  - `server/`: the web app.
    - `app.py`: `create_app`, which puts the server together: who it answers, what it says when something goes wrong, the API and the page.
    - `routes/`: the API's endpoints, a module for each area: `new_rip.py`, `rip.py` (a rip and its plan), `listening.py`, `files.py` (with the report), `recording.py`, `settings.py`, and `activity.py` (what the title bar, the sidebar and the Mac app ask).
    - `shared.py`: what those share, one of each: the job manager, the recorder, the two folders, the settings and their lock.
    - `views.py`: what the page is told about a plan, as plain functions that need no server.
    - `previews.py`: the cache of the stretches of a recording the page plays.
    - `schemas.py`: every shape the API sends or accepts. The server checks its answers against them, and `python -m leadertape.server.openapi` generates the page's TypeScript types from them (`web/src/api.gen.ts`). A test fails if that file is out of date.
    - `jobs.py`: the rips, from the moment Record is pressed (or a file is dropped), each in its own folder (with the release info it was given, and its recording's checksum, so a recording that's moved can be found again: `locate`); ID'ing tracks and making files run one at a time in a background thread, held while something records. `job.py`: one rip as it's saved (`job.json`); `written.py`: what a make has written so far (`written.json`), so one that stopped can be gone on with; `left_alone.py`: the rips this version can't read, and what's said of them.
    - `recorder.py`: the recording (a "take" in the code): starts the recording process for its rip, keeps what it says for the page, and gives the recording to the rip at Stop. `unfinished.py`: the recordings that didn't finish, made whole and given to their rips; `monitor.py`: the input played through the Mac's output meanwhile.
    - `notices.py`: the macOS notifications, each sent only if switched on in Settings.
    - `shell.py`: `serve --app`, the engine as the Mac app starts it: a ready line, the notifications and what's running as JSON on stdout, the app's own token, and stopping when stdin closes; and what the app asks before quitting.
    - `webbuild.py`: builds the page, at install and when `serve` finds it out of date.
- `site/`: leadertape.app, on Cloudflare: the home page and the update feed, which counts the checks by version (`site/README.md`).
- `web/`: the page, in React, TypeScript and Tailwind, built by Vite into `src/leadertape/server/static/` (git-ignored).
  - `JobPage.tsx`: a rip's page: its stage before the tracks are ID'd (`RipStages.tsx`: Record, the recording being made, its release info), its progress (while the files are made, the tracks as a checklist), the files once made (shown once: `made_seen`), then the review (which stays after the files are made, and asks before Make files replaces files of the same names). `ripView.ts` says which of those it shows, `useJob.ts` follows the rip as it runs, and `planEdits.ts` saves each change to its plan, and undoes it.
  - `Home.tsx`: New rip; `WillMake.tsx` and `choices.ts`: its strip of what the rip will make. `Rips.tsx`: every rip; `ripList.ts`: which of them a tab or a search has, and what each says. `nav.ts`: the routes; `activity.ts`: what's running and the rips, for the title bar and the sidebar; `Shell.tsx`: the frame (title bar, sidebar, action bar); `host.ts`: browser or Mac app, and every message between the page and the app (`docs/mac-app.md`, “The bridge”, says what each is for).
  - `fakehost.tsx`: the pretend app of `--fake-host`. A second script in the build (`vite.config.ts`), `fakehost.js` beside the page, which the server serves, and puts before the page's own script, only under that flag.
  - `Tracklist.tsx`: the release info box, what's read from it, its explainer (**what Leadertape reads**), and keeping a rip's. `unreleased.ts`: the lines that say there's nothing to look up.
  - `Report.tsx`: **View report**: the report in a modal, from `GET /api/jobs/{id}/report/data`, the plan the files were made with (`plan-made.json`).
  - `Output.tsx`: what's made, in Settings and each rip's Output format box; the volume, set with the cleanup.
  - `Settings.tsx`: Settings. `NameFields.tsx` and `nameBlocks.ts`: the files' and folders' names as blocks, read from the template that's saved and written back to it. `notifications.ts`: which notifications there are, and what each says.
  - `Review.tsx`: the review, with its tracks in `ReviewTracks.tsx`, what's to check in `ReviewChecks.tsx`, the waveform in `Waveform.tsx`, each start and end close up in `CloseUps.tsx`, the cleanup in `Cleanup.tsx` and the EQ in `Eq.tsx`; **Change release…**, and what's said once its tracks are ID'd again, in `ChangeRelease.tsx`. The rules they go by are plain functions with tests beside them: `edges.ts` (a track's start and end: where each can be moved to, and what it pushes along), `arranging.ts` (splitting a track and joining it with the next: what can be done where, and its words), `tracks.ts` (the tracks: their numbers, how many), `joined.ts` (a rip's recordings: their order, and where each joins the next), `again.ts` (ID'ing the tracks again: what's kept, and why it can't start), `checks.ts` (where each check is shown), `levels.ts` (the cleanup's levels).
  - `Recordings.tsx`: a rip's recordings: the row that adds the next side, and their list. `RecordingBox.tsx`: them with their waveforms, before the tracks are ID'd.
  - `player.ts`: the single audio player every Play button shares.
  - `Record.tsx`: Record, set up and pressed: the interface, the live meter and Record, on New rip and on a rip waiting for its recording. `RecordingStage.tsx`: the recording as it's made, with its waveform in `TakeWave.tsx`; `sides.ts`: which side and track is playing, and what to say of it. `RecordParts.tsx`: what those and Settings share (the interface's picker, the meters, Monitor). `take.ts`: the recording, live from the server.
  - `ui.tsx`: the page's own parts (buttons, controls, notices, windows); `Select.tsx`, `Menu.tsx`, `Modal.tsx`, `Balloons.tsx`, `Cover.tsx` and `StatusChip.tsx`: the bigger ones, a file each. What each is for is in [design-system.md](design-system.md). `format.ts`: how times, sizes, days, numbers and paths are written. `canvas.ts` and `wave.ts`: drawing on a canvas, and a waveform on one.

## Tests

Start with the tests nearest the change in the table below. For a bug, reproduce it with a focused test
where possible, then check the fix. See [Choosing local tests](checks.md#choosing-local-tests) for what
to run before opening a PR, which tests to repeat and when to check a failure on the unchanged base.
Every PR needs **Checks on a Mac** on its latest commit.

For a quick check of the tests that don't rip, serve or record, run

```
.venv/bin/pytest -m "not slow"
```

A test is marked `slow` by the fixtures it uses (`offline_rip`, `job`, `client`, `server` and the like), plus a few named in `tests/conftest.py` that are slow without them (they make minutes of audio of their own) or quick despite them. `.venv/bin/pytest -m "not slow" --durations=20` shows whether a quick test has grown slow.

For the whole suite, run `LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest`. The [release checks](releasing.md#making-a-release) require it on the release commit.

To run the tests nearest what you changed (the engine's modules are in `src/leadertape/`, the tests in `tests/`, those of the audio itself in `tests/sound/`):

| What changed | Tests |
|---|---|
| `catalogs/tracklist.py`, `catalogs/links.py` | `test_tracklist.py` |
| `rip/release_info.py`, `catalogs/services.py`, `catalogs/discogs.py`, `catalogs/musicbrainz.py`, `catalogs/genres.py`, `catalogs/metadata.py` | `test_services.py`, `test_musicbrainz.py`, `test_misc.py` |
| `rip/pipeline.py`, `rip/plan.py`, `rip/preview.py`, `events.py` | `test_plan.py`, `sound/test_make_progress.py` |
| `rip/sources.py`, several recordings in one rip | `test_sides_apart.py`, `test_server_recordings.py`, `test_e2e_recordings.py` |
| `rip/mixes.py`, the start times in `catalogs/tracklist.py` | `test_mixes.py`, `test_tracklist.py` |
| `rip/making.py`, `rip/finished.py`, `server/written.py` | `test_output.py`, `test_server_files.py`, `sound/test_make_progress.py`, `sound/test_fixes.py`, `sound/test_wow.py`, `sound/test_speed.py` |
| `rip/encoding.py` | `test_output.py`, `sound/test_loud.py`, `sound/test_speed.py`, `sound/test_make_progress.py` |
| `rip/checking.py` | `sound/test_levels.py`, `sound/test_rig.py`, `sound/test_wow.py`, `sound/test_speed.py` |
| `rip/recording_cache.py`, `rip/waveform.py` | `test_server_review.py`, `test_server_files.py`, `test_plan.py`, `sound/test_audio.py` |
| `rip/output.py`, `rip/tagging.py`, `rip/archive.py` | `test_output.py`, `test_covers.py` |
| `rip/art.py` | `test_covers.py` |
| `rip/reporting.py` | `test_reporting.py` |
| `rip/migrate.py`, `rip/as_json.py`, `server/job.py`, `server/left_alone.py`, `settings.py`, `tests/fixtures/` | `test_migrate.py` |
| `sound/cleanup/clean.py`, `sound/cleanup/clicks.py` | `sound/test_clean.py`, `sound/test_clicks.py` |
| `sound/sound_types.py`, `rip/sound_code.py` | `test_sound_code.py`, `test_plan.py`, `sound/test_clean.py`, `test_server_cleanup.py` |
| `sound/cleanup/crackle.py` | `sound/test_crackle.py` |
| `sound/cleanup/hum.py`, a fault of the setup fixed in the files | `sound/test_fixes.py`, `test_server_cleanup.py`, `test_e2e_cleanup.py` |
| `sound/cleanup/limiter.py` | `sound/test_limiter.py`, `sound/test_loud.py` |
| `sound/levels.py` | `sound/test_levels.py` |
| `capture/rig.py` | `sound/test_rig.py` |
| `capture/live.py` | `sound/test_live.py` |
| `rip/recorded.py` | `test_recorded.py` |
| `rip/unreleased.py`, `sound/gaps.py`, `sound/needle.py` | `test_unreleased.py`, `sound/test_gaps.py`, `sound/test_live.py` |
| `sound/audio.py`, `sound/track_edges.py`, `inputs.py` | `sound/test_audio.py`, `test_misc.py` |
| `sound/wavfile.py`, `capture/take.py`, `capture/record_worker.py`, `server/recorder.py`, `server/unfinished.py` | `test_record.py`, `test_keeping.py` |
| `capture/monitor_worker.py`, `server/monitor.py` | `test_monitor.py` |
| `capture/keeping.py`, the samples' checksum in `sound/audio.py` | `test_keeping.py`, `test_server_mac_app.py` |
| `capture/coreaudio.py` | `sound/test_coreaudio.py` (macOS only) |
| `server/app.py`, `server/routes/`, `server/shared.py`, `server/jobs.py` | `test_server_*.py`, `test_record.py`, `test_notifications.py` |
| `server/views.py` | `test_views.py`, `test_server_*.py` |
| `server/notices.py` | `test_notifications.py` |
| `server/schemas.py` | `test_openapi.py`, `test_server_*.py` |
| `cli.py` (`serve`), `server/shell.py` | `test_serve.py` |
| `web/` | `test_e2e_*.py`, a file for each screen, and the page's own tests beside its files (`web/src/*.test.ts`): `npm test` in `web/` |

The browser tests (`tests/test_e2e_*.py`) need the page built and Playwright's browser: `.venv/bin/playwright install webkit`. The test run builds the page itself, once before any test starts, when `web/` has changed since the last build, so the browser tests never run against an old page. If it can't (no Node, a failed build), the browser tests skip and say why. Set `LEADERTAPE_REQUIRE_E2E=1` when they must run: then a page that can't be built, or Playwright missing, ends the run with an error instead of a quiet skip. They run in WebKit, the engine of Safari and of the Mac app's window, so the page in a browser is checked in Safari's engine, and not in Chrome. To try it there by hand: `.venv/bin/playwright install chromium` once, then `LEADERTAPE_E2E_BROWSER=chromium .venv/bin/pytest tests/test_e2e_*.py`. With `LEADERTAPE_SHOTS=<folder>`, they save screenshots of each screen, light and dark, at 1320 × 840 and 1100 × 700. With `LEADERTAPE_FAILURES=<folder>`, a browser test that fails leaves what it saw in `<folder>/<test name>/`: a screenshot of each page, the console messages and page errors (`console.txt`), and a Playwright trace of every step (`trace-1.zip`, opened with `.venv/bin/playwright show-trace`). With only `LEADERTAPE_SHOTS` set, they go in its `failed/` folder. The trace is recorded only while one of the two is set, as it slows the browser tests by about a third. No test looks anything up online. Each passes its own services (its own catalogs), and a guard fails any test that tries to. Every location in `paths.py` is a fresh temporary folder in every test, so tests can't touch your rips, cache or token. A test still running after 5 minutes has hung: it's stopped, with a traceback (`pytest-timeout`).
