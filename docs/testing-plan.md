# The tests: where they stand, and what to do next

Written 10 December 2026, from `main` at `adf1163`. Part 1 is what was measured. Part 2 is the work, cut
into packages that can each be handed to a separate agent. Each package says what to change, why, how to
check it, and what it depends on.

Figures marked "measured" came from runs on a 4-core Linux cloud container. Figures marked "estimate" are
reasoned from those and need measuring by whoever does the work.

## Part 1: what was measured

### The suite today

- 396 tests in 26 files: 391 pass and 5 skip on Linux (2 Core Audio, 2 HEIC covers, 1 osascript: all
  macOS-only). Run as the README says, with one worker a core (`-n auto --dist worksteal`).
- **3:45 on 4 cores** (measured, 225 s). The tests add up to 830 seconds of work, so 4 workers can't do
  better than 208 s: the parallel run is already nearly as good as it can be. More speed has to come from
  the tests doing less work, or from more cores.
- 86% of lines and branches are covered (measured with pytest-cov, which isn't a project dependency).
- There is no CI, no per-test timeout, no linter, no JavaScript test of any kind, and no pinned versions for
  the Python dev tools.

### Where the time goes

| Seconds | Tests | File |
|---:|---:|---|
| 149 | 8 | `test_loud.py` |
| 118 | 33 | `test_plan.py` |
| 117 | 29 | `test_server.py` |
| 80 | 7 | `test_e2e.py` |
| 69 | 21 | `test_record.py` |
| 63 | 19 | `test_notifications.py` |
| 58 | 25 | `test_live.py` |
| 55 | 25 | `test_output.py` |
| 54 | 6 | `test_make_progress.py` |
| 67 | 223 | the other 17 files together |

- The 20 slowest tests are 41% of the time, and the 40 slowest are 60%.
- 235 tests take under half a second each, and 16 seconds between them.
- The slowest single test is `test_rip_in_the_browser` at 48 s. No number of cores gets a run under that.
- 98 tests use the synthetic recording (`offline_rip`), 111 seconds of audio. Ripping it once, alone on the
  machine, takes about 5.7 s (measured):
  - `pipeline.analyse` takes 2.0 s with an empty cache and 0.14 s when the recording's scan is already
    cached. Every test has a cache of its own (`private_places`), so every test pays the 2.0 s.
  - `pipeline.render` takes 3.6 to 3.9 s, all of it waiting on ffmpeg: for each track, an encode (about
    0.8 s) and two loudness measurements (about 0.5 s each). It grows with the length of the audio.
- `test_loud.py` is 18% of all the time in 8 tests. Each rips a recording of a 60 s and a 45 s track to MP3
  and WAV through the limiter, which takes 2 to 4 s per minute of audio, and some make each MP3 up to three
  times.

### A test that fails now and then: found, reproduced, explained

Running the timing-sensitive files three times with 12 workers on 4 cores, `test_rip_in_the_browser` failed
once, at `tests/test_e2e.py:268` (`assert not any(t["start_set"] or t["end_set"] ...)`, inside `nudged`).

The cause is a race in the test. `nudged` presses a key, polls **the server** until the nudge is saved, then
presses ⌘Z at once. But the page adds the nudge to its undo history only when the save's answer reaches it
(`usePlanEdits` in `web/src/Review.tsx`: `onPlan(await api.edit(...))`, then `history.current.push(undo)`).
The server has the change a moment before the page knows. If ⌘Z lands in that moment there is nothing to
undo, the press is lost, and the test waits 5 s for an undo that never comes.

It was reproduced every time by holding the page's PATCH answers back by 300 ms (a `page.add_init_script`
that wraps `window.fetch`). The same thing can happen to a person: ⌘Z pressed while a save is still on its
way does nothing. Package R1 fixes the test, and says what to do about the page.

### Other risks to reliability, from reading the code

1. **The browser tests can run against an old build of the page.** They serve whatever is in
   `src/vinylrip/server/static/`. Nothing checks it's newer than `web/src/`. After a pull or an edit to the
   page, they pass or fail against yesterday's page.
2. **One test can rebuild the page while others are using it.** `tests/test_serve.py` starts
   `vinylrip serve`, which calls `webbuild.build()`. If the build is out of date, that runs `npm ci` and
   `npm run build` inside the test (which allows the server 20 s to start), writing into `static/` while the
   browser tests on other workers read from it.
3. **The browser tests skip without saying much.** With Playwright missing or the page not built, all 7 skip,
   and the run still ends green. On a fresh checkout that's easy to miss.
4. **Nothing stops a test that hangs.** There's no per-test timeout, and `serve()` in `test_e2e.py` waits for
   the server with `while not srv.started` and no deadline. (A hang of this kind has happened: commit
   `ec5cb5f`, "the Removed preview could wait for ever on a busy Mac".)
5. **Some macOS side effects are only stubbed where someone remembered.** `inputs.trash` (osascript) is
   replaced in each fixture that expects a delete, but not in `test_e2e.py`'s `server` fixture.
   `pipeline.notify` is kept quiet by passing `notify=False`. There's a backstop for the network
   (`no_outside_calls`) and none for these.
6. **A failed browser test leaves little behind.** No screenshot, trace, console log or server log is kept,
   so a failure seen once (like the one above) has to be reproduced to be understood.
7. **Free ports are found by binding, closing and binding again** (`serve()` in `test_e2e.py`, `free_port()`
   in `test_serve.py`). Another worker can take the port in between. It's unlikely, but it's cheap to remove.
8. **Dev tool versions float.** `playwright>=1.48` installs whatever is newest, which has to match a browser
   build: in the cloud, 1.65 wanted a browser the container didn't have and 1.63.0 worked.

### What has no tests

By coverage (lines missed / lines, per function):

- `metadata.py`: `bandcamp_release` 23/23, `itunes_release` 16/16, `itunes_lookup` 9/9, `fetch` 10/10. The
  code that reads Bandcamp and Apple Music is never run by a test.
- `discogs.py`: `find_release` 24/24, and half of `_get`.
- `cli.py`: `main` 52/52 (the command-line rip, start to finish) and `serve` 36/36 (run once, as a separate
  process, by `test_serve.py`).
- `record_worker.py`: 14% by the report, but that figure is wrong. It runs as a separate process, which
  coverage doesn't follow unless told to. `DeviceInput` (the real audio interface) and `devices()` certainly
  have no tests, as the tests record from a file.
- `server/webbuild.py`: `build` and `up_to_date`, untested (and risk 2 above lives here).
- `server/launch.py`: `lan_address`.
- `coreaudio.py`: 29% on Linux. Its two tests run only on a Mac.
- API routes no test calls: `POST /api/jobs/{id}/reveal`, `POST /api/open/{which}` (only its 404),
  `GET /api/steps`. `POST /api/record/dismiss/{id}` is reached only through the browser test.

The page (`web/src/`, about 5,400 lines of TypeScript) is tested only by the 7 browser tests. They never:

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
to cross it. `docs/architecture-review.md` (item 8) already suggested Vitest for these.

## Part 2: the work, in packages

### Rules for every package

- Set up as the README says. In a cloud container: `python -m venv .venv`, then
  `.venv/bin/pip install -e ".[dev]" playwright==1.63.0`, then `cd web && npm install && npm run build`.
  Don't run `playwright install` there.
- Never delete or skip a test, weaken an assertion, or raise a timeout to get a pass. If something fails
  after a change, the change is wrong or has found a real bug: say which.
- Before and after: run the whole suite once (`.venv/bin/python -m pytest -q -p no:cacheprovider`) and write
  down the passed and skipped counts and the time. A package that claims a speed-up reports both times.
- After any change to a test that waits on something, run the stress check, which is what found the flake
  above. It must pass three times running:

  ```bash
  .venv/bin/python -m pytest -q -p no:cacheprovider -n 12 tests/test_e2e.py tests/test_record.py tests/test_notifications.py tests/test_live.py tests/test_server.py tests/test_serve.py tests/test_plan.py
  ```

- Keep the tests' style: names that say what's true (`test_a_take_stopped_with_stop_doesnt_notify`), plain
  comments, `TEST` in every made-up name, nothing online.
- One package, one branch, one pull request (if asked for one). Don't fold in a second package.

### Order

Done by 10 December 2026: R1 to R5, R7, S1 to S5. Their sections are kept below as the record of what was
asked for. What's left can go in any order, except where "Needs" says otherwise.

S4 split the 48 s browser test into 11 (measured, 4 cores): the browser tests went from 44 s longest and 68 s
in all to 14 s longest and 93 s in all, and the whole run's longest test is now one in `test_loud.py`
(15 s). The whole run took about as long as before (169 s, against 173 s), as the cores were already busy:
what it bought is a shorter floor for more cores, and a failure early in the journey no longer hides the
rest. One part became two tests where the plan had one: making the files (cleaned, so the checklist is on
screen long enough to be seen) and making them again after an edit (from MP3s made by the API, uncleaned),
as together they took 26 s.

What doing them turned up, that nobody has dealt with yet:

- ~~⌘Z during a save does nothing, for a person too~~ (R1). Fixed on 10 December 2026: ⌘Z takes back a nudge
  that hasn't been sent yet, and otherwise waits for the saves on their way.
- The whole suite passed on Nik's Mac on 10 December 2026 (399 passed, none skipped, 33 s on 18 workers).
- **A short last track may be split in the noise after it** (S3). The split after a track is looked for up to
  20 s past where the track should end. With a 15 s last track on the synthetic recording, the noise after
  the last track was chosen as the split ("The recording ran out after 1 of 2 tracks"). Not tried on a real
  record: worth a test in `test_audio.py` that pins it down, then a decision.
- **With `VINYLRIP_SHOTS` set, `test_rip_in_the_browser` fails now and then** at the canvases' colours,
  straight after the review screenshot (R5: 2 of 3 runs, on the code from before R5). Probably the canvases
  are still blank just after `shoot` puts the window back to 1200 wide. Runs without the variable aren't
  affected. Since S4 the review screenshot ends the test that finds the tracks, and the canvases are checked
  in a test of their own after waiting for the waveform to be drawn: 3 of 3 runs with the variable passed.
  Whether the cause is gone, or only no longer in that test's way, isn't known.
- **A test that has failed has no time limit on its teardown** (found merging R5): pytest-timeout lets go of a
  test once it fails. The browser fixtures now ask nothing of a Playwright whose loop has died, which was
  the one way a teardown was seen to hang. Any new fixture whose teardown can wait on something needs a
  limit of its own.
- **S2 saved about 25 s on 4 cores, not the 45 s estimated**: 12 tests have to keep an empty cache.
- **"The rip's files are no longer waiting" checks less than it says** (found in S4, moved unchanged into
  `test_a_rips_tab_and_the_rips_page_in_the_browser`). It expects the text "files waiting in to-process" to be
  hidden, but `TEST tracklist.txt` is still waiting (the rip's tracklist was typed, not taken from it), so the
  page shows "1 file waiting in to-process" (seen), which that text doesn't match. It passes because of the
  plural, and would pass too before the page has loaded the list at all. Worth making exact in C6: wait for
  "1 file waiting", open it, and see the tracklist there and no Rip button for the recording.
- **Cleaning a track alone isn't always the same as cleaning the whole recording** (found in S5). On the
  synthetic recording, with dehiss (ffmpeg's afftdn) on, the second track's first sample comes out up to 4e-5
  apart (about −88 dB under its 0.3 tone) when the first track is 31 to 40 s long; with 25 s, or 50 s or more,
  it's exactly the same. Inaudible, and not understood: `clean.MARGIN` (2 s) is meant to make the two the same.
  `test_a_track_cleaned_alone_is_as_the_whole_recording_cleaned` keeps tracks of 1:00 and 0:45, where they are.
- ~~Making the files again cleans every track again~~ (found in S4). Kept as it is, decided on 10 December
  2026. It's deliberate: `pipeline.render` deletes the cleaned audio after every make (`cleaner.forget()`), as
  for a whole record it's 1–2 GB, so a make after a tag edit takes as long as the first one.

| Package | What | Size | Needs |
|---|---|---|---|
| R1 | Fix the ⌘Z race | small | |
| R2 | Stop tests that hang | small | |
| R3 | The page is built, fresh, once | small | |
| R4 | Backstops for the Trash, notifications and Finder | small | |
| R5 | Keep what a failed browser test saw | medium | |
| R6 | CI | medium | R2, R3; a decision from Nik |
| R7 | Two recorder tests that fail now and then | small | |
| S1 | A quick run for while you work | small | |
| S2 | Start each test with the recording already scanned | small | |
| S3 | Shorter audio in `test_loud.py` | small | |
| S4 | Split the big browser test | large | R1, R5; better after S2 |
| S5 | A shorter synthetic recording | large | S2, measured first |
| C1 | Vitest for the page's plain functions | medium | |
| C2 | Tests for the Bandcamp, Apple Music and Discogs readers | medium | sample pages (see package) |
| C3 | Tests for the command line | medium | |
| C4 | True coverage of the recorder process, and its device code | medium | |
| C5 | The untested routes, `webbuild` and `lan_address` | small | R4 |
| C6 | The browser tests' gaps | large, splits up | S4 |
| C7 | Fuzzing the tracklist reader | small | |

---

### R1. Fix the ⌘Z race

**Why:** see "A test that fails now and then" above.

**Change, in `tests/test_e2e.py`:** in `nudged`, and in the single nudge before it (around line 239), wait
for what the *page* shows before pressing ⌘Z: `expect(page.get_by_text("Saved · ⌘Z undoes")).to_be_visible()`.
After ⌘Z, wait for that text to go (the history is empty again) and then check the server. Replace the
hand-written `for _ in range(50): ... wait_for_timeout(100)` loops there with those waits.

**Prove it:** first, without the fix, add the 300 ms delay and watch the test fail:

```python
page.add_init_script("""{ const real = window.fetch; window.fetch = async (u, o) => { const r = await real(u, o);
  if (o && o.method === 'PATCH') await new Promise((d) => setTimeout(d, 300)); return r; }; }""")
```

(before `page.goto(server)`). With the fix, the nudges pass with the delay in. The test will then fail later,
at the check that a quick save doesn't show "Saving": that's the delay's doing, so take the delay out again
before committing.

**The page, separately:** ⌘Z during a save is lost for a person too. The fix is small (in `usePlanEdits`,
add the undo to the history before the request and take it back out if the save fails, or have `undo` wait
for the save in flight), but it changes the app, so ask Nik before doing it. If it's done, keep the delayed
test as a permanent test of it, with a delay under `SAVING_AFTER_MS` (400 ms).

### R2. Stop tests that hang

**Change:**

- Add `pytest-timeout` to the `dev` extras in `pyproject.toml`, and `timeout = 300` under
  `[tool.pytest.ini_options]`. The slowest test takes 48 s on a busy machine, so 300 s only ever stops a hang.
- Give `serve()` in `tests/test_e2e.py` a deadline (10 s) on `while not srv.started`, and have it fail saying
  the server didn't start.
- In the same function, stop finding a port by bind-close-bind: start uvicorn on port 0 and read the port
  it got from `srv.servers[0].sockets[0].getsockname()[1]` once started. `free_port()` in
  `tests/test_serve.py` starts a separate process, so it can't do the same: leave it, or have it retry once
  on "address in use".

**Check:** the suite passes. Put `time.sleep(400)` in one test for a moment, and see it stopped at 300 s
with a traceback instead of running for ever.

### R3. The page is built, fresh, once

**Why:** risks 1, 2 and 3 above.

**Change, in `tests/conftest.py`:** add a `pytest_configure` hook that does its work only in the main process
(`if not hasattr(config, "workerinput")`), so it runs once, before any worker starts:

- If `web/package.json` is there and `webbuild.up_to_date()` is false, call `webbuild.build()`. If it
  returns a problem (no Node, a failed build), remember it.
- If the environment has `VINYLRIP_REQUIRE_E2E=1`, a build problem or a missing Playwright ends the run
  with an error (`pytest.exit(..., returncode=1)`). Without it, the browser tests skip as now, and the skip's
  reason gives the build problem.

Because the build is fresh before any test starts, `vinylrip serve` in `test_serve.py` finds nothing to
build, and risk 2 goes without changing anything under `src/`.

**Also:** in the README's Tests section, say that the page is built by the test run when it's out of date,
and what `VINYLRIP_REQUIRE_E2E=1` is for.

**Check:** `touch web/src/main.tsx`, run `pytest tests/test_e2e.py -k theme`, and see the page built once
(the file times in `static/` change) and the test pass. Move `static/` away, set `VINYLRIP_REQUIRE_E2E=1` with
`PATH` holding no `npm`, and see the run end with an error, not a skip.

### R4. Backstops for the Trash, notifications and Finder

**Why:** risk 5. `no_outside_calls` in `conftest.py` is the pattern: a test that forgets fails, and nothing
real happens.

**Change, in `tests/conftest.py`:** autouse fixtures that replace

- `vinylrip.inputs.trash` with a function that fails the test ("a test tried to put … in the Trash");
- `vinylrip.pipeline.notify` with one that fails the test in the same way.

Fixtures that expect either already replace them, and a later `monkeypatch.setattr` wins, so those tests
don't change. Then run the suite: any test that now fails was reaching macOS without meaning to. Give it the
stub it needs (for the browser tests' `server` fixture, the one `record_server` uses).

`subprocess.run(["open", ...])` in `server/app.py` (two places: `open_folder` and `reveal`) can't be stubbed
as neatly. Make it one function, `vinylrip.inputs.reveal(path)` beside `trash`, call it from both, and give it
a failing backstop too. Package C5 then tests both routes by replacing it.

**Check:** the suite passes on Linux. On a Mac, nothing appears in the Trash, the Finder or Notification
Centre during a run. (A cloud agent can't check the Mac half: say so in the pull request.)

### R5. Keep what a failed browser test saw

**Why:** risk 6. It's also the groundwork for S4: all 7 browser tests repeat the same dozen lines.

**Change, in `tests/test_e2e.py`:**

- A `browser` fixture, one per worker (`scope="session"`), and a `page` fixture per test that makes a fresh
  context at 1200 × 900 and collects `pageerror` and `console` errors. After the test, the fixture asserts
  there were no page errors, so that check can't be forgotten and still runs when the test fails early.
  (`test_theme_in_the_browser` makes contexts of its own: let it take `browser`.)
- When a test fails, and `VINYLRIP_SHOTS` or a new `VINYLRIP_FAILURES=<folder>` is set, save a full-page
  screenshot, the console messages and a Playwright trace (`context.tracing.start(screenshots=True,
  snapshots=True)` at the start, `tracing.stop(path=...)` only on failure, as recording costs time: measure
  it, and if it's more than a few percent make tracing depend on the variable being set). Knowing in a
  fixture whether the test failed needs the usual `pytest_runtest_makereport` hook in `conftest.py`.
- Replace the fixed wait at line 208 (`page.wait_for_timeout(1000)`, there for the tracklist's save) with
  a wait for that save: `with page.expect_response(lambda r: r.url.endswith("/tracklist") and
  r.request.method == "PUT")` around the `fill`.
- Replace the remaining polling loop (the canvases redrawn in dark mode, around line 226) with
  `page.wait_for_function` on the same condition.

**Check:** the suite and the stress check pass. Break an expectation on purpose and see the screenshot and
trace in the folder; `playwright show-trace` opens it.

### R6. CI

**Needs a decision from Nik first:** there's no CI at all today. GitHub Actions is the obvious one, and for a
private repository the minutes cost money, macOS minutes ten times Linux ones. Ask: Linux only, or Linux
and a Mac? On every push, or only on pull requests?

**If yes, `.github/workflows/tests.yml`:**

- A Linux job: Python 3.13, Node 22, `apt-get install ffmpeg`, `pip install -e ".[dev]"`,
  `playwright install --with-deps chromium`, `npm ci` and `npm run build` in `web/` (which also type-checks
  the page), then `pytest` with `VINYLRIP_REQUIRE_E2E=1` and `VINYLRIP_FAILURES` set, uploading that folder
  as an artifact when the job fails. Cache pip, npm and Playwright's browsers.
- A Mac job with the same steps (`brew install ffmpeg`). It's the only place the 5 skipped tests run apart
  from Nik's own Mac. The two Core Audio tests may still skip on a runner with no audio input: that's fine.
  The osascript notification test may not work without a logged-in desktop: if it can't, skip it there for
  that stated reason only.
- A constraints file for the dev tools (`pip install -c constraints-dev.txt`), written from a `pip freeze`
  of a run that passed, so Playwright and its browser can't drift apart (risk 8).

**Check:** a pull request that breaks a test on purpose goes red, with the screenshot attached. Then remove
the break.

### R7. Two recorder tests that fail now and then

**Why:** the stress check, run about 30 times in all while R1 to R4 were done, failed on two tests in
`tests/test_record.py` that have nothing to do with those packages. Neither has been reproduced on purpose
yet: the causes below come from reading the code, so prove each before changing anything.

1. `test_the_input_going_away_while_audio_carries_on` (seen 3 times). The fake input goes at 20 s
   (`gone_at=20.0`) and the test expects the take's problem to say "stopped at 0:20". It said 0:21 once and
   0:24 once. The likely cause: the recorder asks after the device on a timer (find the interval in
   `record_worker.py` or `server/recorder.py`), and the take plays at `speed=8`, so on a busy machine
   several seconds of audio pass between one check and the next. The file's length is already allowed a
   second either way; the message is held to the exact second.
2. `test_activity_says_whats_happening_anywhere` (seen once). It waits until `/api/activity` has a `running`
   rip, then asserts that rip's status is `analysing`. A rip is `queued` for a moment first, and the test
   caught it there.

**Change:** for the second, wait for the status the test means (`analysing`), not for any running rip. For
the first, decide which is wrong, the test or the recorder. If the device check's interval is real time
and the fake input's speed makes it coarse, that's the test's doing: lower the speed for this test, or
assert the time within what the interval allows, and say what that is in a comment. If the recorder could
know more exactly when the input went (and tell a person the right time), that's a product change: ask Nik.
Don't simply widen the assertion until it passes.

**Prove it:** make each fail on purpose first (a `time.sleep` in the worker's device check, or in the job
worker before it sets `analysing`), then show it pass with the same delay in, then take the delay out.
Run the stress check ten times, keeping every run's full output, and report any failure by test name.

---

### S1. A quick run for while you work

**Why:** 235 tests take 16 s between them, and the other 161 take 814 s. While working on, say, the tracklist
reader, nobody should wait for the browser.

**Change:**

- In `tests/conftest.py`, a `pytest_collection_modifyitems` hook that marks a test `slow` when it uses any
  of the fixtures that rip, serve or record (`offline_rip`, `job`, `client`, `server`, `record_server` and the
  like: build the list from the fixtures, and check it against `--durations=0`, so that nothing over about a
  second is left unmarked and nothing quick is marked). Marking by fixture keeps itself up to date, which a
  hand-kept list of test names wouldn't. Register the marker in `pyproject.toml`.
- In the README's Tests section: `pytest -m "not slow"` for the quick run (say how long it took you), the
  full run before a pull request, and a short table of which test files go with which source files
  (`tracklist.py` → `test_tracklist.py`; `server/` → `test_server.py`, `test_record.py`,
  `test_notifications.py`; `web/` → `test_e2e.py`, and so on).

**Check:** the quick run passes in well under a minute. Marked plus unmarked equals every test.

### S2. Start each test with the recording already scanned

**Why:** `analyse` takes 2.0 s with an empty cache and 0.14 s with the scan cached, and 98 tests scan the
same bytes. That's up to about 180 s of the 830 (estimate), so perhaps 45 s off a 4-core run.

**Change, in `tests/conftest.py`:** a session fixture that analyses `recording_made_once` once, into a cache
folder of its own, and keeps that folder. Then `offline_rip` copies it into the test's own cache
(`VINYLRIP_CACHE`, from `private_places`) before the test starts. Every test still has a private cache; it
just doesn't start empty. Look at `pipeline.analyse` (around line 92: the cache is keyed by the first 16
characters of the recording's SHA-256) to see what's kept.

**Take care:**

- Some tests are *about* the scan or the cache: `test_levels.py`, anything passing `refresh`, the recorder
  tests that compare a kept scan with a fresh one, and tests that assert the progress events of a first
  analysis (`test_make_progress.py`, parts of `test_notifications.py` and `test_server.py`). Give them a way
  out (a `cold_cache` marker that skips the copy), and use it wherever a test fails or would no longer test
  what its name says. Read each test you touch.
- Tests that make their own recording (`test_loud.py`, `test_output.py` around line 188, `test_record.py`)
  have different bytes, so the copied cache doesn't apply to them, and that's right.
- A session fixture is made once per worker under xdist. That's fine here (2 s a worker).

**Check:** the suite's passed and skipped counts are unchanged; report the time before and after.

### S3. Shorter audio in `test_loud.py`

**Why:** 149 s in 8 tests. The limiter and ffmpeg both take time in proportion to the audio's length, and
nothing these tests assert depends on a track being 60 s long: they're about levels.

**Change:** `LENGTHS = (60, 45)` at the top of `tests/test_loud.py`, and the tracklist lengths written in
its `rip` fixture ("1:00", "0:45"), which must change together. Try `(20, 15)`. The loudness measurement
needs a few seconds of audio to be meaningful, so don't go under about 10 s, and if any assertion's
tolerance has to be loosened to pass, the tracks are too short: lengthen them, don't loosen it.

**Check:** all 8 pass, 5 times running (`pytest tests/test_loud.py --count` isn't available: just run it 5
times). Report the file's time before and after. A third of the time is the hope (estimate).

**Not in this package:** the limiter itself taking 2 to 4 s per minute, and `render` measuring loudness
with two extra ffmpeg passes a track, are the app's own speed. Making them faster would speed up every
rip test and the app, but that's a product change for Nik to ask for.

### S4. Split the big browser test

**Why:** `test_rip_in_the_browser` is 48 s and about 320 lines: the longest thing in the suite, so the limit
on any parallel run, and when it fails at line 268, nothing after that line has been tested at all.

**Change:** cut it into tests that each start where they need to be, using the API to get there (as
`test_cover_in_the_browser` already does with `page.request.post`):

1. New rip and the tracklist box (no rip needed): what it reads, what it refuses, the guide's modal.
2. "What was it?": a rip started with no tracklist, the box kept across a reload, Find tracks.
3. Review, keyboard: the canvases' colours, play, nudge, undo, J and K.
4. Cleanup: click repair, Removed, hiss, the switch while a stretch is loading.
5. Layout: the Loudness fields at each width, and the box's height.
6. The Output box, and correcting a title.
7. Making the files: the checklist, playing an MP3, out of date after an edit, making again.
8. The report's modal: keys, clicks outside, the download, phone width.
9. The rip's tab, the Rips page, and the files no longer waiting.

Add two helpers: `analysed(page, server)` posts a job and waits for review by polling the API, and
`made(page, server)` goes on to render it. Tests 3 to 6 start from `analysed`, 8 and 9 from `made`. Keep
every assertion and every `shoot(...)` call: this is a move, not an edit. One way to be sure is to list
every `expect(` and `assert` line before and after and compare.

Keep one short test that goes the whole way through by clicking (drop in a tracklist, Find tracks, Make,
see the files), with none of the detail, so the journey itself stays tested.

**Check:** the suite and the stress check pass. `VINYLRIP_SHOTS` produces the same set of file names as
before. Report the browser tests' total and longest times, before and after. The longest should be under
about 15 s (estimate), and the total will go up a little, as more tests each rip once.

### S5. A shorter synthetic recording

**Do this only after S2, and measure first.** `render` is about 3.7 s of ffmpeg for 105 s of music.
Tracks of 20 s and 15 s would take perhaps a third of that (estimate) across the roughly 50 tests that
render. But `make_recording`'s lengths are written into dozens of assertions (`1:00`, `0:45`, start times
like `1:03.800`), and into `PAGE` and the tracklists in six test files.

So first run `--durations=0` after S2 and add up what's left in the tests that render. If it's under about
a minute of the run, stop and say so. If it's worth it, change `make_recording`'s default parts and every
length that follows from them, file by file, running each file as you go. The gap-finding has minimum
lengths of its own (see `audio.find_segments`), so the tracks can't shrink to nothing: if a split point
moves for a reason you can't explain, that's the limit.

**Done, 10 December 2026.** Measured first, on 4 cores, with S2 and S4 in: the analyses and makes of the
synthetic recording (timed inside `pipeline.analyse` and `pipeline.render`, in the tests that use it, the
browser tests' server included) added up to about 310 s of the run's 790 to 870 s. Alone, 40 s of music in
place of 105 s took 55% less time to make (3.9 s to 1.7 s; cleaned, 14.0 s to 7.3 s) and to scan cold (1.8 s to
0.8 s). Worth it, so done.

The tracks are now 0:35 and 0:20 (`TRACKS` in `conftest.py`), a 61 s recording. Shorter isn't possible:

- the last track needs about 20 s: the split after a track is looked for up to 20 s past where it should end,
  and with less after it, the noise after the last track was taken for the split (as in S3);
- the first track needs over 30 s: the cleanup's listening spots (`listening_spots` in `server/app.py`) look for
  20 s of music at least 5 s inside a track, and with less, only "The intro" is offered;
- 35 s and not 32: at 32 s the first track's detected end lands one 10 ms frame later than at 60, 35 or 25 s, so
  its MP3 (`test_edit_then_render`) came out 0.100000000000001 s from the length it's checked against.

Three tests keep tracks of 1:00 and 0:45 (`LONGER`, `longer(job)` in `conftest.py`), and say why: tracks placed
with no lengths (a split is only looked for 45 s into the music, in `find_segments`), a release that says the
first track is 15 s longer than it is (with a 20 s last track, the search 20 s past it reaches the end's noise),
and the track cleaned alone (above, under Order). The refusal of a preview over 60 s is tried on a 1:00 + 0:45
recording made for it, as on a shorter one a preview is cut to the recording's end. A preview's excerpt in
`test_a_preview_is_its_own_tracks_whatever_was_ripped_before` went from 20 s to 10 s, to fit in a 20 s track.

Result (4 cores; the container varied by 30 s between runs of the same code, so three of each):

| | before | after |
|---|---|---|
| passed, skipped | 404, 5 | 404, 5 |
| wall time | 3:56, 3:33, 3:27 | 3:10, 3:11, 3:16 |
| summed test time | 868 s, 816 s, 796 s | 671 s, 685 s, 676 s |

Runs side by side gave 22 s and 11 s off the wall time. The files that rip it went from (third runs) 103 s to
71 s (`test_server.py`), 88 to 65 (`test_plan.py`), 120 to 105 (`test_e2e.py`), 49 to 32 (`test_output.py`),
50 to 39 (`test_make_progress.py`), 27 to 19 (`test_covers.py`). The stress check passed 3 times (1:54 to 1:57),
and the quick run took 14 s. On Nik's Mac, the whole suite passed (409 passed, none skipped, 29 s).

---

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
small change in `src/`, in the spirit of item 2 of `docs/architecture-review.md`. Then `tests/test_cli.py`:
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

**Needs R4** (for `inputs.reveal`).

- `POST /api/open/inbox` and `/api/open/output`, and `POST /api/jobs/{id}/reveal`: with `inputs.reveal`
  replaced by a list's `append`, assert the folder asked for, and that a rip whose output folder is gone
  answers with an error and opens nothing.
- `GET /api/steps`: assert its shape against the steps a real rip's events name, so the page's checklist
  and the pipeline can't drift apart.
- `POST /api/record/dismiss/{id}` in `test_record.py`: after a take with a message (the overflow in the
  first test there gives one), dismiss it and see it gone from `GET /api/record`, and an unknown id refused.
- `webbuild.up_to_date` and `needs_install` take their folders as arguments, so test them on temporary
  folders with `os.utime`: no build, a source newer than the build, a lock file newer than `node_modules`.
  `build` with a fake `npm` on `PATH` (a shell script that records its arguments): nothing to do, install
  then build, a failing build's message, and no `npm` at all.
- `launch.lan_address`: with `socket.socket` replaced, the address it reports, and what it does with no
  network.

All of these are quick tests (no rip), except `reveal`, which needs files made: put it in an existing test
that already has a made rip, such as the report test in `test_server.py`, to save 6 s.

### C6. The browser tests' gaps

**Needs S4**, whose helpers (`analysed`, `made`) make each of these a short test. Each is separate, and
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
