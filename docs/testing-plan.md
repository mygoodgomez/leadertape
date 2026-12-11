# The tests: what's left to do

Written 10 December 2026 as a plan in packages, each for one agent; trimmed on 11 December 2026 to what's
still to do. R1 to R5, R7 and S1 to S5 are done: they fixed the ⌘Z race and two flaky recorder tests, put a
time limit on every test, build the page once before the browser tests, stub the Trash, notifications and
Finder, keep what a failed browser test saw, added the quick run, and shortened the audio the tests rip. Their
plans are in the git history (this file at `699b492`). The whole suite passed on Nik's Mac on 10 December 2026
(409 passed, none skipped, 29 s).

## Rules for every package

- Set up as the README says. In a cloud container: `python -m venv .venv`, then
  `.venv/bin/pip install -e ".[dev]" playwright==1.63.0`, then `cd web && npm install && npm run build`.
  Don't run `playwright install` there.
- Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass. If something fails
  after a change, the change is wrong or has found a real bug: say which.
- Before and after: run the whole suite once (`.venv/bin/python -m pytest -q -p no:cacheprovider`) and write
  down the passed and skipped counts and the time. A package that claims a speed-up reports both times.
- After any change to a test that waits on something, run the stress check, which found the
  flakes that R1 and R7 fixed. It must pass three times running:

  ```bash
  .venv/bin/python -m pytest -q -p no:cacheprovider -n 12 tests/test_e2e.py tests/test_record.py tests/test_notifications.py tests/test_live.py tests/test_server.py tests/test_serve.py tests/test_plan.py
  ```

- Keep the tests' style: names that say what's true (`test_a_take_stopped_with_stop_doesnt_notify`), plain
  comments, `TEST` in every made-up name, nothing online.
- One package, one branch, one pull request (if asked for one). Don't fold in a second package.

## Found while doing the first packages, not yet dealt with

- **A short last track may be split in the noise after it.** The split after a track is looked for up to
  20 s past where the track should end. With a 15 s last track on the synthetic recording, the noise after
  the last track was chosen as the split ("The recording ran out after 1 of 2 tracks"). Not tried on a real
  record: worth a test in `test_audio.py` that pins it down, then a decision.
- **With `VINYLRIP_SHOTS` set, a browser test failed now and then** at the canvases' colours, straight after
  the review screenshot. Probably the canvases were still blank just after `shoot` put the window back to
  1200 wide. Since S4 the canvases are checked in a test of their own after waiting for the waveform to be
  drawn, and 3 of 3 runs with the variable passed. Whether the cause is gone, or only no longer in that
  test's way, isn't known.
- **A test that has failed has no time limit on its teardown**: pytest-timeout lets go of a test once it
  fails. The browser fixtures ask nothing of a Playwright whose loop has died, which was the one way a
  teardown was seen to hang. Any new fixture whose teardown can wait on something needs a limit of its own.
- **"The rip's files are no longer waiting" checks less than it says**
  (`test_a_rips_tab_and_the_rips_page_in_the_browser`). It expects the text "files waiting in to-process" to
  be hidden, but `TEST tracklist.txt` is still waiting, so the page shows "1 file waiting in to-process",
  which that text doesn't match. It passes because of the plural, and would pass too before the page has
  loaded the list at all. Worth making exact in C6: wait for "1 file waiting", open it, and see the
  tracklist there and no Rip button for the recording.
- **Cleaning a track alone isn't always the same as cleaning the whole recording.** On the synthetic
  recording, with dehiss (ffmpeg's afftdn) on, the second track's first sample comes out up to 4e-5 apart
  (about −88 dB under its 0.3 tone) when the first track is 31 to 40 s long; with 25 s, or 50 s or more,
  it's exactly the same. Inaudible, and not understood: `clean.MARGIN` (2 s) is meant to make the two the
  same. `test_a_track_cleaned_alone_is_as_the_whole_recording_cleaned` keeps tracks of 1:00 and 0:45, where
  they are.

## What has no tests

Measured on 10 December 2026, by coverage (lines missed / lines, per function):

- `metadata.py`: `bandcamp_release` 23/23, `itunes_release` 16/16, `itunes_lookup` 9/9, `fetch` 10/10. The
  code that reads Bandcamp and Apple Music is never run by a test.
- `discogs.py`: `find_release` 24/24, and half of `_get`.
- `cli.py`: `main` 52/52 (the command-line rip, start to finish) and `serve` 36/36 (run once, as a separate
  process, by `test_serve.py`).
- `record_worker.py`: 14% by the report, but that figure is wrong. It runs as a separate process, which
  coverage doesn't follow unless told to. `DeviceInput` (the real audio interface) and `devices()` certainly
  have no tests, as the tests record from a file.
- `server/webbuild.py`: `build` and `up_to_date` (`needs_install` has a test).
- `server/launch.py`: `lan_address`.
- `coreaudio.py`: 29% on Linux. Its two tests run only on a Mac.
- API routes no test calls: `POST /api/jobs/{id}/reveal`, `POST /api/open/{which}` (only its 404),
  `GET /api/steps`. `POST /api/record/dismiss/{id}` is reached only through the browser test.

The page (`web/src/`, about 5,400 lines of TypeScript) is tested only by the browser tests in `tests/test_e2e.py`. They never:

- delete, cancel or retry a rip, or show a rip that failed;
- drop a recording on New rip to upload it;
- drag an in or out point on the waveform with the mouse (only the keyboard nudge is tested);
- touch the EQ;
- see the list of things to check (the synthetic recording gives it nothing to say);
- assert anything at phone width, except in the report (phone screenshots are taken, but only a person
  looks at them);
- sign in from a phone with `--lan` (the API side is tested in `test_launch.py`);
- check accessibility beyond the roles and labels the tests happen to find things by.

And none of the page's plain functions has a test of its own: time-to-pixel on the waveform, how far an in
or out point may move (`edgeRange`, `pushed`), the EQ's curve (`eqDb`), the progress steps (`steps`), the
formatting of durations and sizes, the routes. A slip in any of them shows only if a browser test happens
to cross it.

## The packages left

Any order, except where "Needs" says otherwise.

| Package | What | Size | Needs |
|---|---|---|---|
| R6 | CI | medium | a decision from Nik |
| C1 | Vitest for the page's plain functions | medium | |
| C2 | Tests for the Bandcamp, Apple Music and Discogs readers | medium | sample pages (see package) |
| C3 | Tests for the command line | medium | |
| C4 | True coverage of the recorder process, and its device code | medium | |
| C5 | The untested routes, `webbuild` and `lan_address` | small | |
| C6 | The browser tests' gaps | large, splits up | |
| C7 | Fuzzing the tracklist reader | small | |

### R6. CI

**Needs a decision from Nik first:** there's no CI at all today. GitHub Actions is the obvious one, and for a
private repository the minutes cost money, macOS minutes ten times Linux ones. Ask: Linux only, or Linux
and a Mac? On every push, or only on pull requests?

**If yes, `.github/workflows/tests.yml`:**

- A Linux job: Python 3.13, Node 22, `apt-get install ffmpeg`, `pip install -e ".[dev]"`,
  `playwright install --with-deps chromium`, `npm ci` and `npm run build` in `web/` (which also type-checks
  the page), then `pytest` with `VINYLRIP_REQUIRE_E2E=1` and `VINYLRIP_FAILURES` set, uploading that folder
  as an artifact when the job fails. Cache pip, npm and Playwright's browsers.
- A Mac job with the same steps (`brew install ffmpeg`). It's the only place the 5 tests that skip on
  Linux run, apart from Nik's own Mac. The two Core Audio tests may still skip on a runner with no audio input: that's fine.
  The osascript notification test may not work without a logged-in desktop: if it can't, skip it there for
  that stated reason only.
- A constraints file for the dev tools (`pip install -c constraints-dev.txt`), written from a `pip freeze`
  of a run that passed, so Playwright and its browser can't drift apart. `playwright>=1.48` installs
  whatever is newest: in the cloud, 1.65 wanted a browser the container didn't have, and 1.63.0 worked.

**Check:** a pull request that breaks a test on purpose goes red, with the screenshot attached. Then remove
the break.

### C1. Vitest for the page's plain functions

**Why:** none of the page's arithmetic has a test of its own (see "What has no tests").

**Change:**

- Add `vitest` to `web/package.json`'s dev dependencies, with `"test": "vitest run"`. The page uses
  TypeScript 7; Vitest doesn't compile with `tsc`, so it should work, but check it does before writing
  tests, and say so if it doesn't.
- Tests go beside the source as `web/src/*.test.ts`. Make sure `vite build` and `tsc -b` leave them out of
  the built page (`tsconfig.json`'s `exclude`, or a second tsconfig for tests).
- Start with functions that are already exported and need no browser: `route` (`nav.ts`); `duration`,
  `size`, `when`, `num`, `signed`, `cx` (`ui.tsx`); `changeAt`, `edgeRange`, `pushed`, `clock`
  (`Waveform.tsx`); `eqDb` (`Eq.tsx`); `cleanupNow`, `cleansTrack`, `toggleCleaned` (`Cleanup.tsx`); `levelOf`,
  `formatName` (`Output.tsx`); `sendable` (`Tracklist.tsx`); `doing`, `ripName` (`activity.ts`); `sourceName`
  (`Review.tsx`).
- Then the ones worth exporting to test: `steps`, `plainDetail`, `linkify` (`JobPage.tsx`); `niceStep`,
  `regionAt`, `markX` (`Waveform.tsx`); `addToWave`, `nextMeters` (`Record.tsx`); `sharedAdvice`, `around`,
  `creditedIn` (`Review.tsx`). Importing a `.tsx` file pulls in React, and some pull in modules that touch
  `localStorage` or `window` when loaded (`nav.ts`, `theme.ts`, `player.ts`). If that gets in the way, move
  the plain functions into a `.ts` file of their own beside the component, and import them back. Don't add
  jsdom just to get round an import.
- For each function, test the edges, not just one example: `edgeRange` at the first and last track,
  `pushed` when an in point would cross the next out point, `duration` at 59.5 s and at an hour, `route`
  on the old `#/record` address.
- No component tests in this package. The browser tests cover the components.
- README: `npm --prefix web test`. If R6 is done, add it to the workflow.

**Check:** `npm --prefix web test` passes in a few seconds, `npm --prefix web run build` still works, and
the browser tests still pass.

### C2. Tests for the Bandcamp, Apple Music and Discogs readers

**Why:** `metadata.py`'s `bandcamp_release`, `itunes_release`, `itunes_lookup` and `fetch`, and
`discogs.find_release`, have no test. They read other people's formats, which is where surprises come from.

**Needs:** real examples of what those sites send, which a test run can't fetch (and mustn't: tests go
nowhere online). Either Nik saves a few pages (one Bandcamp album, one Bandcamp track, one Apple Music
album, one Discogs search answer and release), or an agent with network access fetches them once. Cut each
down to what the code reads, replace the names with `TEST` ones where that doesn't change the structure, and
keep them in `tests/fixtures/catalogs/`. Say in a comment where and when each came from.

**Change:** a `tests/test_catalogs.py` that passes each example through the real function, with `fetch`
returning the saved bytes (`Services(catalogs=[...], fetch=...)`, as `offline` in `conftest.py` builds
one; see how `test_services.py` and `test_misc.py` fake Discogs). Assert the release that comes out: artist,
title, label, year, track titles and lengths, cover URL. Then the awkward cases, by editing copies of the
examples: a track with no length, a various-artists release, a page with the data block missing (it should
say so in words, not raise `KeyError`).

**Worth proposing, not doing unasked:** these tests can't notice Bandcamp changing its page. A second,
tiny set marked `live`, left out of every normal run and run by hand (`pytest -m live`), could fetch one
known release from each site and check it still reads. It needs `no_outside_calls` lifted for that marker
only. Ask Nik.

### C3. Tests for the command line

**Why:** `cli.main` (52 lines) is never run by a test: which arguments make which `Options`, what a missing
file or an unreadable tracklist prints, the exit codes.

**Change:** read `cli.main` first, to see how it builds its `Services`. If it builds the real ones inside,
it needs a way for a test to pass its own (an optional `services=` argument, as `create_app` has): a
small change in `src/`. Then `tests/test_cli.py`:
call `cli.main([...])` on `offline_rip` (nothing in `cli.py` names `Services` today, so they're built further in) and check the files made, the exit code and what was printed
(`capsys`), for a plain rip, `--dry-run`, `--start`, the output options, the cleanup options (`cleanup_options` is partly
tested in `test_misc.py`: don't repeat it), a recording that isn't there, and a tracklist that can't be
read. One rip is 6 s, so share one where the assertions allow, and keep the error cases off the slow path
(they should fail before any audio is read: assert that they're quick).

### C4. True coverage of the recorder process, and its device code

**Why:** coverage says 14% for `record_worker.py` because it runs as a separate process. The true figure is
unknown, and `DeviceInput` and `devices()` (the code that talks to the real interface) are untested for
certain.

**Change:**

1. Add `pytest-cov` to the `dev` extras, and a `[tool.coverage.run]` section to `pyproject.toml` with
   `source = ["vinylrip"]`, `branch = true`, `parallel = true` and `patch = ["subprocess"]` (coverage 7.10 or
   later: check the version installed and its documentation for the exact form). Don't add `--cov` to
   `addopts`: it slows every run (4:02 against 3:45, measured). Put the command in the README.
2. Run it and report the real figure for `record_worker.py` and for `cli.serve`.
3. Test what's really missing. For `DeviceInput` and `devices()`, put a fake `sounddevice` module in the
   way (`monkeypatch.setitem(sys.modules, "sounddevice", fake)`) whose `InputStream` calls the callback with
   blocks from `tests/takes.py`: choosing the device and channels, a rate the device refuses, an overflow
   flag becoming a dropout, the device going away mid-take. These run in-process, so they're quick.

**Check:** the suite passes with and without `--cov`. The report shows `record_worker.py` well above 14%.

### C5. The untested routes, `webbuild` and `lan_address`

- `POST /api/open/inbox` and `/api/open/output`, and `POST /api/jobs/{id}/reveal`: with `inputs.reveal`
  replaced by a list's `append`, assert the folder asked for, and that a rip whose output folder is gone
  answers with an error and opens nothing.
- `GET /api/steps`: assert its shape against the steps a real rip's events name, so the page's checklist
  and the pipeline can't drift apart.
- `POST /api/record/dismiss/{id}` in `test_record.py`: after a take with a message (the overflow in the
  first test there gives one), dismiss it and see it gone from `GET /api/record`, and an unknown id refused.
- `webbuild.up_to_date` takes (`needs_install` has a test already) their folders as arguments, so test them on temporary
  folders with `os.utime`: no build, a source newer than the build, a lock file newer than `node_modules`.
  `build` with a fake `npm` on `PATH` (a shell script that records its arguments): nothing to do, install
  then build, a failing build's message, and no `npm` at all.
- `launch.lan_address`: with `socket.socket` replaced, the address it reports, and what it does with no
  network.

All of these are quick tests (no rip), except `reveal`, which needs files made: put it in an existing test
that already has a made rip, such as the report test in `test_server.py`, to save 6 s.

### C6. The browser tests' gaps

S4's helpers (`analysed`, `made`) make each of these a short test. Each is separate, and
they can be shared out. In rough order of worth:

1. **Dragging an in or out point with the mouse** on the waveform: it moves, it can't cross its neighbour
   (`edgeRange`), it's saved, ⌘Z undoes it. This is the main thing people do on the review page, and only
   the keyboard version is tested.
2. **A rip that fails**, and trying again: the client fixture can make `analyse` fail (as
   `test_notifications.py` does), and the page should say why and offer to retry.
3. **The Rips page:** delete a rip (and its open tab goes), cancel one that's running.
4. **Dropping a recording on New rip:** the upload, its progress, and a file that isn't audio refused. The
   cover test shows how to build a drop with `DataTransfer`.
5. **Things to check:** needs a recording whose split is unsure. `tests/takes.py` and `test_audio.py` have
   the makings (tracks with no gap between them, or a second gap almost as quiet, send a split to review). Each item takes you
   to its place on the waveform, and can be dismissed.
6. **The EQ:** a band changed, heard (the request for audio carries it), kept on the rip, reset.
7. **Phone width, asserted:** at 390 wide, no page scrolls sideways
   (`document.documentElement.scrollWidth <= 390`, as the report test does) on New rip, a rip in review,
   Rips and Settings.
8. **The phone over `--lan`:** `create_app(..., lan_key=...)`, open `/?key=...` in a context of its own, and
   use the page.
9. **Accessibility:** run axe-core on each main screen and fail on serious violations. The tests are
   offline, so add `axe-core` to `web/`'s dev dependencies and inject it from `node_modules` with
   `page.add_script_tag(path=...)`. Expect it to find things the first time: list them for Nik rather than
   fixing the page in the same change.

**Considered and not recommended:** comparing screenshots pixel by pixel. Fonts and anti-aliasing differ
between a Mac and Linux, so it would need a set of reference pictures per system and would fail for
reasons nobody cares about. `VINYLRIP_SHOTS` and a person's eye are doing that job well.

### C7. Fuzzing the tracklist reader

**Why:** `tracklist.py` reads whatever a person pastes. Its 26 tests are examples. The property worth
having is: for any text at all, it either reads it or raises `VinylripError` with words in it, and never
anything else, and never takes long.

**Change:** add `hypothesis` to the `dev` extras. In `tests/test_tracklist.py`, a test over arbitrary text,
and one over text built from the pieces of real tracklists (positions like `A1`, titles, lengths, `Artist:`
lines, tabs, dashes of every kind), shuffled and mangled. Give it a fixed, modest number of examples so
the run stays quick, and `derandomize=True` so a failure seen once is seen again. Anything it finds is a
real bug: report it with the text that caused it, and fix it only if the fix is plain.

The same idea fits `migrate.py` (any saved plan from `tests/fixtures/` upgrades to the current version, and
upgrading twice changes nothing) at little cost.
