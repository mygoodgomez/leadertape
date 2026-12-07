# vinylrip

Split a vinyl recording (one long AIFF, WAV, FLAC or MP3 file) into tagged 320 kbps MP3s, using its tracklist: a screenshot (usually from Apple Music, but a Discogs or Bandcamp page works too) or text (see [Tracklist as text](#tracklist-as-text)).

```
vinylrip
```

Or use the web app on this Mac: `vinylrip serve` (see [Web app](#web-app)).

Put the recording and the screenshot in this repo's `to-process/` folder (git-ignored). With no arguments it takes the newest recording and the newest screenshot there. It writes the MP3s, all in one folder, to `output/Vinyl Rips <recording date>/` in this repo (git-ignored) as `Artist - Title.mp3`, plus a report named after the release (`Artist - Album - vinylrip report.md`, so rips recorded on the same day, which share the folder, each keep theirs). Use `--out DIR` to write somewhere else. A macOS notification tells you when it's done and how many things need checking.

## How it works

The script does everything that can be measured. Claude, through `claude -p` (Claude Code's print mode), does the three things that need judgement. That uses your Claude subscription, so there's no API key to set up.

1. **Tracklist (Claude).** Claude reads the screenshot: title, artist, album, length and vinyl position of each row, plus a catalogue number if one is shown. A text tracklist in vinylrip's format is read without Claude; other text goes to Claude.
2. **Release lookup**, first match wins:
   1. **Apple Music.** The iTunes Search API gives each release's tracklist, numbering, year, genre, 1400×1400 artwork and 30 s previews. It tries several storefronts.
   2. **Discogs**, for vinyl-only records. It needs a token (see Setup). It gives tracklists with A1/B2 positions, label and catalogue number, styles and artwork. It picks the vinyl release whose tracklist has every recorded title, and the earliest pressing when there are several.
   3. **The web (Claude).** Claude searches for the release: the Discogs page, the artist's or label's Bandcamp page, or shop pages. The script reads a Bandcamp page itself, for the tracklist, art and full-length streams.
3. **Identity and order.** Each preview is located in the recording by correlating spectral features. That confirms every track is there, and shows the order it was recorded in, even when that differs from the screenshot.
4. **Split points.** For each track, the script looks for the quietest stretch near where its start plus its release length lands. That copes with any gap length, including side changes. If a length is unknown (Discogs often has none for vinyl), it uses the clearest gaps in the whole recording instead, and every split goes to review. It trims silence at each end and leaves 200 ms, which fades in before the music and out after it, so a track never starts or stops on a jump in the noise. A raw rip's lead-in groove (the hiss between the needle drop and the music) and run-out groove are left out of the first and last tracks. It flags:
   - splits with no real gap, where tracks may run together;
   - splits with a rival quiet point nearby;
   - previews found outside their track's segment;
   - tracks whose length is far off the release's.
5. **Review (Claude).** Claude sees the findings and:
   - chooses a broad genre per release, such as House, Techno, Electro or UK Garage (Apple's genre is only a hint; a house EP Apple calls "Ambient" gets House);
   - checks the year;
   - picks among the candidate split points for any flagged split;
   - adds notes, such as whether unrecorded tracks are on the vinyl.
6. **Cleanup and loudness (only when asked for).** See [Cleaning up dirty vinyl](#cleaning-up-dirty-vinyl).
7. **Encode and tag.** Each track gets a gain that brings its peak to −1 dBFS. It's encoded at 320 kbps at the recording's sample rate. The MP3's true peak (including peaks between samples, measured by EBU R128) is checked, and the track is re-encoded quieter if it's at or above −0.1 dBTP. Tags written: title, artist, album artist, album, track n/total (the release's own numbering), year, genre and cover.
8. **Report.** It lists:
   - uncertain splits;
   - tracks that look cut off (much shorter than the release and stopping abruptly);
   - tracks on each release that weren't recorded;
   - Claude's notes;
   - when cleanup or loudness ran, what each step did to each track.

   The recording is checksummed before and after, and never modified.

## Setup

Requires macOS (Apple silicon or Intel) and:

- Python 3.11 or newer. macOS's own `python3` is 3.9, which is too old; `brew install python` gives a current one.
- `ffmpeg`: `brew install ffmpeg`.
- Node.js 20.19 or newer, to build the web app's page: `brew install node`.
- [Claude Code](https://claude.com/claude-code), installed and logged in (`claude` on your PATH).

```
brew install python ffmpeg node
git clone https://github.com/mygoodgomez/vinylrip.git
cd vinylrip
"$(brew --prefix)/bin/python3" -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Installing builds the web page too. After pulling changes, `vinylrip serve` rebuilds it if it's out of date. Without Node.js everything else still works, and the page says what to install.

To check the setup, run the tests: `.venv/bin/playwright install chromium` once (for the browser test), then `.venv/bin/pytest`. They make no Claude calls and go nowhere online.

Nothing moves between computers with the repo:
- your rips and settings (`data/` in the repo, which git ignores);
- the cache of Claude's answers and lookups (`data/cache/`);
- the Discogs token.

On a new Mac, a recording you've already ripped is read and looked up again, which uses Claude.

Optional, for decrackle with a decrackle plugin (installed as a VST3 in `/Library/Audio/Plug-Ins/VST3/`): `.venv/bin/pip install -e '.[clean]'`, which adds Spotify's pedalboard. Without it, decrackle uses ffmpeg. Everything else, the limiter included, is vinylrip's own and needs no plugins.

Then run `.venv/bin/vinylrip`. Or link it onto your PATH: `ln -s "$PWD/.venv/bin/vinylrip" ~/.local/bin/vinylrip`.

### Discogs token (recommended for vinyl-only records)

Discogs' API needs a personal access token, which is free:

1. Go to [discogs.com/settings/developers](https://www.discogs.com/settings/developers) and choose **Generate new token**.
2. Save it, either:
   - in Settings in the web app, which writes it to `.env` in the repo (git ignores it), or
   - yourself, as a line `DISCOGS_TOKEN=your-token` in `.env`, or in the `DISCOGS_TOKEN` environment variable.

Without a token, releases that aren't on Apple Music are looked up by Claude on the web, which is slower and less reliable.

## Usage

1. Put the recording (`.aif`, `.wav`, `.flac` or `.mp3`) and the tracklist screenshot in `to-process/`. A lossless recording is best: an MP3 recording is decoded and encoded to MP3 again, which loses a little more.
2. Run `vinylrip` (add cleanup options for a dirty record).
3. Collect the MP3s from `output/Vinyl Rips <date>/` and read the release's `vinylrip report.md` there.

```
vinylrip [recording.aif] [screenshot.png] [--start TIME] [--dry-run] [--tracklist FILE]
         [--folder DIR] [--out DIR] [--model opus] [--no-claude] [--refresh] [--no-notify]
         [cleanup options: see below]
```

- `--folder DIR`: where to look for the newest recording and screenshot. The default is this repo's `to-process/` (or `~/Music/vinylrip/to-process/` if vinylrip is installed rather than run from a clone; the MP3s then go to `~/Music/vinylrip/output/`).
- `--out DIR`: where the `Vinyl Rips <date>` folder goes. The default is this repo's `output/`.

- `--start 0:09:322`: ignore everything before this point, such as a false start. It accepts `m:ss:mmm` (as Ableton shows it), `m:ss.mmm` or seconds.
- `--dry-run`: find the tracks and print the plan, including any cleanup chain, without encoding anything.
- `--tracklist FILE`: the tracklist as a text file instead of a screenshot (see below).
- `--no-claude`: no Claude calls. You need `--tracklist` in vinylrip's format, Apple's genres are kept, and flagged splits stay as detected.
- `--model`: any model name `claude --model` accepts. The default is `opus`.
- `--refresh`: redo the tracklist reading, lookups and analysis instead of using the cache. The cache is in `data/cache/` in the repo (or `$VINYLRIP_CACHE`), keyed by the recording's checksum.

Running it again on the same recording overwrites the MP3s it made before, with the same names.

### Tracklist as text

Instead of a screenshot, the tracklist can be text: pasted into the web page, or a file given with `--tracklist`.

```
Artist: DJ Chupacabra
Album: Modem
Cat: HAWS009

A1  Modem            5:41
A2  Second Track     6:02
B1  Another One      4:30
```

- `Artist:` and `Album:` apply to the tracks below them. A new `Album:` partway down starts another release.
- One track per line, in the order they were recorded. The vinyl position (`A1`, `B2`, `1.`) and the length (`m:ss`) are optional; lengths help when a track has no preview to match against.
- For a compilation, leave out `Artist:` and write each track as `Artist – Title`.
- `Cat:` (the catalogue number) is optional. Lines starting with `#` are ignored. The older form, one `Title | Artist | Album | m:ss` line per track, still works.
- Text that isn't in this form, such as a tracklist copied from Discogs or Bandcamp, is read by Claude, as a screenshot is.

## Web app

```
vinylrip serve            # opens http://127.0.0.1:8765/
```

The same rip, in the browser:

1. Drop the recording and its tracklist onto the page: a screenshot, or switch to **Text** and paste it (the page says whether vinylrip reads it itself or Claude will). The newest recording and screenshot in `to-process/` that no rip has used are chosen for you; other files wait under **other files**. When a rip starts, its screenshot or text moves into the rip's own folder, and its files leave the New rip box. The cleanup and loudness start as set in **Settings**; you change them while reviewing.
2. **Find tracks** shows each step as it happens. You can close the page; the rip carries on, and a notification says when it's ready.
3. Review what was found, with the whole recording as a waveform:
   - Next to **Play**, the playhead's time in the recording and in the track playing (from its in point, as in its MP3).
   - **Things to check** are grouped by kind (uncertain splits, tracks that may be cut off, tracks with no preview to check against, and so on), each with chips for the tracks it's about: a chip shows the split or the track's ending on the waveform, or opens the track. Hover over a heading for what it means. **Dismiss** takes the whole group off the list (**Looks right**, for uncertain splits). Tracks with something to check have an amber mark in the track list.
   - **Splits**: click one to zoom to it. Drag it (or nudge it 10 ms with ← and →, 100 ms with ⇧), or click one of the amber marks (other places the gap could be) to move it there.
   - **Tracks**: one line each, with lengths against the release and whether each was confirmed by its preview. Click one to correct its title or artist, set its in and out points, or hear how it starts and ends. Each release has a heading over its tracks, with its cover, the link to where it was found, and how many of its tracks were recorded; **Edit release info** there corrects the album, album artist, year and genre.
   - **EQ**: a low shelf, a bell and a high shelf, drawn over a live spectrum of what's playing, to match a record or cartridge to how the release should sound (too bright, dull, boomy or recessed). Drag a dot sideways for its frequency (low shelf 20–500 Hz, bell 100 Hz–10 kHz, high shelf 1–16 kHz) and up or down to cut (up to 6 dB) or boost (up to 4 dB); scroll over the bell's dot to make it wider or narrower (Q 0.3–4), and double-click a dot to make its band flat. Switched on, it starts as a high shelf cutting 4 dB above 11 kHz. You hear it straight away on **Cleaned** (the page runs the same filters ffmpeg will), and changing it switches to Cleaned; **Original** is the recording without it, to compare. **Reset** puts it back to where it starts. It's applied to every track before the loudness, so the loudness target allows for it. It isn't part of the cleanup presets.
   - **In and out points**: each track's start and end are the lines flagged IN and OUT on the waveform (dashed while automatic: the music plus 200 ms of silence), and what's between one track's end and the next's start is hatched. Drag one (past the split, it pushes the split and the next track's start along, or the one before's end), press I or O to set it at the playhead, or use **Set to playhead** in the track's editor, to leave out a false start, too much silence, or crackle and noise. Anything outside them isn't in the MP3, and the edge fades over at least 200 ms so the cut doesn't click. **Revert to auto-detected point** puts it back. The web app has no start time to skip: set the first track's in point instead (`--start` stays on the command line).
   - **Cleanup**, beside the EQ: switch between **Original** (the recording, with no cleanup or EQ), **Cleaned** (as the MP3 will sound) and **Removed** at the same spot while it plays, and change any step or the loudness while listening. Zoomed in, the clicks that will be repaired are marked in red. The **Clean** column of the track list says which tracks get cleaned.

   Every change is saved as you make it; ⌘Z undoes. Press **?** for the keyboard shortcuts.
4. **Make MP3s**. The page stays as it was, with a bar at the bottom saying where they are (with **View report** and **Show in Finder**), and a play button on each track for its MP3 and its loudness; open a track for its true peak, gain and what the cleanup did to it. Change anything afterwards and the bar says the MP3s are out of date, with **Make MP3s again**, or **Undo changes since** to go back to what they were made with (settings, splits and tags), which makes them up to date again. Ticking off things to check doesn't count as a change.

Every rip is listed on the home page, and can be opened, retried if it failed or was stopped, or made again. Deleting a rip only removes it from the list: the recording and the MP3s stay.

**Settings** sets what new rips start with (cleanup, loudness, the Claude model), saves a Discogs token, and opens the folders. If the server stops, the page says so and reconnects by itself when it's back.

Options: `--port`, `--folder`, `--out`, `--no-open`, `--no-notify`, and:

- `--lan` also listens on the home network, for a phone. It prints a link and a QR code that sign the phone in. The key in it is kept in `data/lan_key` (delete it to sign every device out). The connection isn't encrypted, so use it at home or over [Tailscale](https://tailscale.com).

Without `--lan` it listens on 127.0.0.1 only, so it can't be reached from another computer. Pages from other websites can't use it either: it only answers to `localhost` and `127.0.0.1`, and anything that changes something needs a token that only its own page has. With `--lan`, another device also needs the key, as a cookie. Rips are kept in `data/jobs/` in the repo.

## Cleaning up dirty vinyl

Off unless you ask for it: with none of these options, nothing about the audio changes.

```
vinylrip --clean                 # standard: derumble + declick
vinylrip --clean light           # derumble + gentle declick
vinylrip --clean heavy --loud    # derumble + declick + decrackle + 8 dB dehiss, then loudness
vinylrip --declick strong --dehiss 6 --clean-tracks 2-3 --keep-removed
```

| Option | What it does | How |
|---|---|---|
| `--clean [light\|standard\|heavy]` | a preset (plain `--clean` is standard): light is derumble + gentle declick, standard adds a normal declick, heavy adds decrackle and 8 dB dehiss | see above; the step options below override it |
| `--derumble` | removes rumble below 20 Hz; kick and bass are untouched, in shape as well as level | vinylrip's own zero-phase high-pass (below) |
| `--declick [gentle\|normal\|strong]` | removes clicks: spikes at least 24 / 20 / 16 dB above the audio just before and after them, that don't start a new sound | vinylrip's own targeted repair (below) |
| `--decrackle [gentle\|normal\|strong]` | removes dense crackle | a decrackle plugin; ffmpeg has no real decrackler, so it falls back to gentle noise reduction |
| `--dehiss [3–12]` | reduces surface noise and hiss by up to that many dB (default 8) | ffmpeg `afftdn`, with the noise learned from the longest clean stretch of groove noise: a gap between tracks, the lead-in or the run-out |
| `--mono-bass [Hz]` | makes the bass mono below 100 Hz (or Hz); removes vertical rumble. Never in a preset | ffmpeg, side channel only |
| `--loud [LUFS]` | raises each track towards −9.5 LUFS (or LUFS), with a true-peak limiter at −1 dBTP. Never turns a track down unless it's over the ceiling | vinylrip's own true-peak limiter; ffmpeg `alimiter` at 192 kHz only if it fails |
| `--max-limiting DB` | with `--loud`, at most this much limiting (default 4 dB); a track that would need more ends up quieter, and the report says so | |
| `--clean-tracks 1,3-5` | cleans only these tracks (by position in the recording), for sessions that mix clean and dirty records | |
| `--keep-removed` | saves what the cleanup took out of each track, in `removed/` next to the MP3s, so you can hear it | |
| `--backend auto\|plugin\|ffmpeg` | for decrackle: `auto` uses a decrackle plugin when it and pedalboard are installed | |

How it works:

- **Repair runs on the whole recording, before it's cut**: declick → decrackle → derumble → mono bass → dehiss. The result is a 32-bit float copy, the same length as and exactly in step with the original, so the split points still apply. It's checked for alignment before it's used, and deleted when the run finishes. It needs free disk space of about 1.4 GB per hour of stereo audio, in the cache folder.
- **Loudness runs per track**, when encoding: plain gain if the target fits under the ceiling, otherwise gain into the limiter.
- **The limiter is vinylrip's own, not a plugin.** It measures true peak by oversampling 4x, looks 12 ms ahead, and only ever turns the audio down, by no more than each peak needs. The gain moves smoothly (a short hold, then a 60 ms release), so it rides the music rather than clipping it: a steady bass note pushed into it comes out turned down, not distorted. Afterwards it checks its own output and corrects any peak still over, so it holds −1 dBTP by ffmpeg's meter. It's in `limiter.py`, and takes 2–4 s per minute of audio. In one blind listen on a real record, at matched loudness, there was no reliable difference between it and a limiter plugin, and on test signals it distorted less; see `docs/replacing-plugins.md`.
- **The plugin runs headless** through Spotify's [pedalboard](https://github.com/spotify/pedalboard), in a separate process, so a plugin crash can't take the run down. If it fails, ffmpeg does that step and the report says so.
- **a denoise plugin isn't used.** Run this way, its reduction and threshold settings have no effect and it can't be taught a noise profile. Its adaptive mode cut a sustained note by 18 dB in testing.
- **The report gets a "Cleanup and loudness" section.** It shows the chain, and for each track:
  - how much was removed;
  - short repairs a minute, and how many land on drum hits (many suggests the declick setting is catching hats or claps);
  - the change at 8–16 kHz (dulling) and at 40–60 Hz (should be none);
  - loudness before and after, gain, limiting, and the MP3's true peak.

  It warns when any of these looks wrong.
- **Declick only touches clicks.** A vinyl click is a spike far louder than its surroundings that's over within a few milliseconds. A drum hit is loud too, but its energy lasts. So a spike counts as a click only if it stands well above the level both 1–10 ms before and 1–10 ms after it, above 2 kHz. A kick's beater attack is as short as a click, but something always changes after it: the 150 Hz–1 kHz punch, the bass or the treble jumps by 10 dB or more and stays up. After a click, the music carries on unchanged. So a spike followed by a jump like that is left alone. Those few milliseconds are rebuilt from the audio on both sides (least-squares autoregressive interpolation), and every other sample is left exactly as it was.

  a declick plugin and ffmpeg's `adeclick` aren't used. On a techno record, at every setting that removed anything, nearly all of what they removed was kick and hat transients. Music that has very short ticks in it can still trigger the detector, so listen to the removed files. If they're on the beat, use a gentler level.
- **The rumble filter doesn't shift the bass in time.** An ordinary steep high-pass (such as ffmpeg's `asubcut`) delays the bass more the lower it goes (about 6 ms at 60 Hz, 28 ms at 30 Hz), which reshapes the kick and lifts peaks a mastering limiter had flattened: by 1–3 dB on the records tried. vinylrip's is zero-phase instead: a symmetric filter a second long, −3 dB at 20 Hz and 48 dB/octave below, which leaves 25 Hz and up as it was and raised those peaks by 0.2 dB at most. Its one cost is a little ringing before a sudden sound, only at the frequencies it removes.
- **The settings are starting points**, from documentation, synthetic tests and one clean record, not from listening. Before trusting a preset, run it on a genuinely dirty record with `--keep-removed` and listen to the `removed/` files: you should hear clicks and noise, not drums. The values are at the top of `src/vinylrip/clean.py`.

## Limits

- **Tracks that run together:** with known lengths these split well. Without lengths, a silent breakdown inside a track looks just like a gap. Claude's review usually spots it, but it's reported as uncertain rather than guessed.
- **Vinyl-only releases** have no previews, so the script can't confirm by audio that each track is the right song or in the right order. The report says so for each track.
- **Only declick and the limiter have been checked by ear so far**, each on one real record. Decrackle, dehiss and the loudness target are still starting points; see the last point under Cleaning up dirty vinyl.
- **Claude's calls** use your Claude Code subscription's usage. A typical run makes two calls (tracklist and review), plus one per release that isn't on Apple Music or Discogs.

## Code layout

The pipeline runs in two halves. `pipeline.analyse` reads the tracklist, finds the release and the split points, and returns a `Plan` (`plan.py`) that can be saved as JSON and edited: a split moved, a tag corrected, the cleanup changed. `pipeline.render` cleans, encodes and tags from that plan. The CLI runs both back to back; the web app shows the plan for review in between.

- `paths.py`: every place vinylrip keeps things (rips, cache, Discogs token, default folders), each movable by an environment variable.
- `migrate.py`: upgrades for saved rips. `plan.json` and `job.json` carry a format version. Changing either format means bumping its version, adding an upgrade function, and adding an example of the new format to `tests/fixtures/`, which the tests load.
- `services.py`: what the analysis asks the outside world. That's Claude's judgement calls (a `Judge`) and the catalogs that know releases (Apple Music, then Discogs with a token, then Bandcamp pages Claude finds), tried in order. `analyse` is given these rather than calling them itself, so adding a catalog is one class.
- `events.py`: progress goes through `emit()`, printed by default. A caller can collect the events instead, and cancel a run, which also stops the child process it's waiting on (ffmpeg, the plugin host or `claude`).
- `tracklist.py`: the text tracklist format.
- `clean.py`: the cleanup steps. `plan_chain` turns the settings into stages; the analysis and a plan's `set_cleanup` both use it.
- `limiter.py`: the true-peak limiter `--loud` uses.
- `crackle.py`: an experimental crackle repair, not yet used by a rip; `docs/replacing-plugins.md` explains how it compares with a decrackle plugin.
- `preview.py`: a stretch of up to 60 s as original, cleaned or removed, at the gain the MP3 will get. Only that stretch is processed, so a preview takes about a second.
- `server/`: the web app.
  - `app.py`: the API.
  - `schemas.py`: every shape the API sends or accepts. The server checks its answers against them, and `python -m vinylrip.server.openapi` generates the page's TypeScript types from them (`web/src/api.gen.ts`). A test fails if that file is out of date.
  - `jobs.py`: the rips, one at a time in a background thread, each in its own folder (with the screenshot or text it was given).
  - `launch.py`: `--lan`.
  - `webbuild.py`: builds the page, at install and when `serve` finds it out of date.
- `web/`: the page, in React, TypeScript and Tailwind, built by Vite into `src/vinylrip/server/static/` (git-ignored).
  - `JobPage.tsx`: a rip's page: its progress, then the review (which stays after the MP3s are made).
  - `Review.tsx`: the review, drawn on the waveform in `Waveform.tsx`, with the cleanup controls in `Cleanup.tsx` and the EQ in `Eq.tsx`.
  - `player.ts`: the single audio player every Play button shares.

## Tests

```
.venv/bin/pytest
```

The browser test (`tests/test_e2e.py`) needs the page built and Playwright's browser: `.venv/bin/playwright install chromium`. With `VINYLRIP_SHOTS=<folder>`, it saves screenshots of each screen, light and dark, desktop and phone width. No test calls Claude or looks anything up online. Each passes its own services (a scripted judge, its own catalogs), and a guard fails any test that tries to. Every location in `paths.py` is a fresh temporary folder in every test, so tests can't touch your rips, cache or token.
