# Listening

A developer tool for comparing cleanups by ear on real recordings: the original, the cleanup on `main`, and the
cleanup on a branch. It isn't part of the app. A coding agent writes the session and renders the clips; the
listener plays them on a page, switching between them mid-play, and gives a verdict on each; the agent reads the
verdicts.

| File | What |
|---|---|
| `clips.py` | Renders a session's windows through every variant, level-matched, as WAV clips |
| `find.py` | Finds the windows where two variants differ most, ready for a session |
| `serve.py` | The listening page (`page.html`), on 127.0.0.1, and the verdicts |
| `render.py` | Run by the others with each variant's own Python: renders that variant |
| `listening.py` | What they share: the session file, reading, level matching |

## Setting up

Each variant runs with the Python of its own worktree's venv, so it cleans with that worktree's code and no other
(a venv that imports Leadertape from somewhere else is refused). For `main` and a branch:

```sh
git -C ~/dev/leadertape worktree add ~/dev/lt-main origin/main
git -C ~/dev/leadertape worktree add ~/dev/lt-branch feature/the-branch
cd ~/dev/lt-main && "$(brew --prefix)/bin/python3.13" -m venv .venv && .venv/bin/pip install -e '.[dev]'
# the same in ~/dev/lt-branch
```

The tools themselves need only numpy and scipy: run them with any of those venvs. Clips go in a folder outside any
repo (they're refused inside one), and recordings and clips never go in the repo.

## A session

```json
{
  "title": "Declick: main vs the branch",
  "out": "~/Listening/declick",
  "blind": true,
  "removed": true,
  "recordings": {
    "techno": "~/Music/Leadertape test audio/a techno 12-inch.wav",
    "dub": {"path": "~/Music/Leadertape test audio/a dub LP.wav", "gap": [2.1, 7.5]}
  },
  "variants": [
    "original",
    {"name": "main", "python": "~/dev/lt-main/.venv/bin/python", "spec": "standard"},
    {"name": "branch", "python": "~/dev/lt-branch/.venv/bin/python", "spec": {"derumble": true, "declick": "normal"}},
    {"name": "wow", "python": "~/dev/lt-branch/.venv/bin/python", "call": "~/tries/wow.py:render_window",
     "options": {"strength": 1.0}, "removed": false}
  ],
  "windows": [
    {"recording": "techno", "start": 138.1, "end": 150.1, "label": "hats", "note": "busy hats over crackle"}
  ]
}
```

- **Variants.** `"original"` is the recording as it is, and is always there: everything is matched to it. A
  cleanup gives `spec`, a preset's name (`light`, `standard`, `heavy`, or one the branch adds) or a `CleanSpec`'s
  fields, and is cleaned as a make cleans a track (`clean.Cleaner.span`: with 2 s of the recording either side,
  then cut to the window by sample). Names are letters, digits, `-`, `_` and `.`.
- **A custom variant** (`call`) is for what isn't a cleanup stage, such as wow and speed correction:
  `"module:function"` importable by that Python, or `"/path/to/try.py:function"`. It's called as
  `function(recording: Path, start: float, end: float, out: Path, options: dict) -> None` and writes `out`, a WAV of
  the recording's `start`..`end` (s) at its rate and channel count, in step with the original. It reads whatever
  context it needs from `recording`. A result of another length is cut or padded to the window, and `clips.json`
  says by how much (`length_off_by`).
- **`removed`** (for the session, or a variant) adds what a variant took out: the original minus the variant, at
  its own level.
- **`gap`**: surface noise (s, in the recording) for dehiss to learn from; without it, ffmpeg's built-in profile.
- **`blind`**: the variants other than the original are shuffled for each clip and shown as A, B, C….
- Paths can start with `~`, or be relative to the session file.

## Using it

```sh
PY=~/dev/lt-main/.venv/bin/python
$PY tools/listen/find.py session.json --a main --b branch --above 4000 --count 8 --add   # windows that differ most
$PY tools/listen/clips.py session.json                                                   # render the clips
$PY tools/listen/serve.py ~/Listening/declick --open                                     # listen
$PY tools/listen/serve.py ~/Listening/declick --summary                                  # the verdicts so far
```

`find.py` runs both variants over the recording (or `--from`..`--to` of it) a minute at a time, and lists the
`--count` windows, `--length` s long (15 by default) and not overlapping, where their difference is loudest, in
dBFS, or with `--relative`, relative to the music (`--a`'s level there). `--above HZ` and `--below HZ` measure it
in a band only: above 4000 Hz for crackle and hiss, below 300 Hz for rumble and mono bass. It prints the windows as
JSON, or with `--add` adds them to the session's. `--a` is the original unless given.

On the page: **1**–**9** switch between the clips of a window as it plays (every clip plays together; switching
crossfades in 6 ms), **Space** plays and pauses, **←**/**→** go 2 s back or on, **L** loops, **↑**/**↓** go to the
previous or next window, and a click on the bar goes there. Under each window: "A better", "B better" or "Can't
tell" (with three or more compared, click them best first), and a note, saved when you leave the box. Every answer
is saved as it's given. Results shows the tally, and which letter was which for the windows answered.

## What it writes

In the clips folder:

- `NN-<variant>.wav`, `NN-<variant>-removed.wav`: 24-bit WAVs, every one of a window exactly as long.
- `clips.json`: the session as rendered: each variant's spec or call, the Leadertape it ran and its commit
  (`+changes` when the worktree had uncommitted changes), and for each clip its loudness, the gain it was given,
  its peak, the cleanup's chain, the clicks declick repaired, and how long it took to render.
- `blind.json`: the shuffle, kept so it stays the same when the server starts again. The page is never told it,
  and clips are served by window and slot, not by name.
- `verdicts.json`: every answer, in order (the last for a window counts): the letters chosen, the winner and the
  ranking by name, the note, and the mapping of letters to variants. Rendering again into a folder with verdicts
  needs `--over`, and keeps them as `verdicts-<time>.json`.

## Level matching

Every variant of a window is brought to the original's integrated loudness (ITU-R BS.1770: K-weighted and gated),
measured over the window, so a louder variant can't pass for a better one. K-weighting hears roughly as an ear
does: taking out deep bass (derumble, mono bass) or the top octave barely moves it, where plain RMS is ruled by
the bass and would turn such a variant up to make up for what it took out. The gates leave out silence. If any
clip of a window would then peak above -0.1 dBFS, all of that window's clips, the original too, come down by the
same amount (`trim_db`). What was removed isn't matched: it plays at its own level.

## Limits

- A window is rendered with only 2 s of context either side, as the make cleans a track; a cleanup that needs to
  hear more of the recording (wow correction, say) reads it from `recording` itself, as a custom variant.
- Speed or wow correction changes timing, so its clip drifts from the original's within a window: switching
  between them then jumps a little, and `find.py`'s difference is mostly the timing.
- The render time in `clips.json` includes the context either side and starting each variant's Python once.
