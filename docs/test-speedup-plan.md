# Plan: make the test suite faster

This is a set of instructions for a coding agent. Follow the steps in order. Each step says exactly what to
change, how to check it, and what result to expect. Do not do more than the steps ask.

## Background

The test suite has 363 tests (357 pass, 6 skip on Linux) and takes about 10 minutes when the tests run one at
a time. Measurements on a 4-core Linux machine showed three cheap ways to make it faster without removing any
test or any assertion:

1. Run the tests in parallel (the big one: 10:01 down to about 2:50).
2. Stop two recorder tests from waiting on slow fake playback, and replace fixed sleeps with waits for a condition.
3. Make the synthetic test recording once per run instead of once per test.

All three were tried together before this plan was written: the full suite passed, in 2:28 with 4 workers.
So if a step fails for you, the likely cause is a typo or a missed line, not a flaw in the idea.

## Rules

- Change only these files: `pyproject.toml`, `README.md`, `tests/conftest.py`, `tests/test_record.py`,
  `tests/test_notifications.py`. Nothing under `src/` changes.
- Do not delete a test, skip a test, mark a test as expected to fail, weaken an assertion, or raise a timeout
  to get a pass. If a test fails after your change, undo that change and re-read the step.
- Do not change any `speed=` value, `time.sleep(...)` call or take length other than the ones this plan names.
  Several other tests depend on real elapsed time (a stalled input is noticed by the clock), so changing their
  pace breaks them.
- Keep the code's comment and docstring style: plain sentences, as in the surrounding code.
- Commit after each step, with a message that says what changed and why. Do not open a pull request unless
  the user asks.

## Step 0: set up and record the starting point

Run these from the repository root.

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]" playwright==1.63.0
```

(In a cloud container, keep the `playwright==1.63.0` pin: it matches the preinstalled Chromium. Do not run
`playwright install` there. On a Mac, leave the pin out and run `.venv/bin/playwright install chromium` once.)

```bash
cd web && npm install && npm run build && cd ..
```

(The browser tests in `tests/test_e2e.py` are skipped unless the page is built. You need them to run.)

Now run two files to get a baseline, and write down the two times:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_record.py tests/test_notifications.py
```

Expected: `39 passed, 1 skipped`, about 150 seconds.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_server.py
```

Expected: `26 passed, 1 skipped`, about 97 seconds.

You do not need to run the whole suite one at a time; it takes 10 minutes and the figure is already known.

## Step 1: make the synthetic recording once per run

**Why:** the `offline_rip` fixture in `tests/conftest.py` calls `make_recording`, which runs ffmpeg and takes
about 0.6 s. About 95 tests use it, and it produces the same bytes every time.

**Change `tests/conftest.py`:**

1. At the top, the imports start with `import base64` then `import subprocess`. Make them:

   ```python
   import base64
   import shutil
   import subprocess
   import time
   from pathlib import Path
   ```

   (`time` is for step 2; adding it now is fine.)

2. Replace the first lines of the `offline_rip` fixture. Now it reads:

   ```python
   @pytest.fixture
   def offline_rip(tmp_path):
       """A synthetic two-track recording and its tracklist file."""
       rec = make_recording(tmp_path / "TEST recording.aif")
   ```

   Change it to:

   ```python
   @pytest.fixture(scope="session")
   def recording_made_once(tmp_path_factory):
       """The synthetic recording, made once for the whole run: every test that wants it gets its own copy."""
       return make_recording(tmp_path_factory.mktemp("recording") / "TEST recording.aif")


   @pytest.fixture
   def offline_rip(tmp_path, recording_made_once):
       """A synthetic two-track recording and its tracklist file."""
       rec = Path(shutil.copy(recording_made_once, tmp_path / "TEST recording.aif"))
   ```

   Leave the rest of `offline_rip` (the tracklist lines and the `return`) exactly as it is.

**Do not** change `make_recording` itself, and do not change the call to it in `tests/test_output.py`
(line 188 or so): that test deliberately overwrites its own copy with a louder recording.

**Why a copy and not the shared file:** tests move, overwrite and delete their recording. Each test must have
its own file in its own `tmp_path`, with the same name as before.

**Check:**

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_server.py tests/test_output.py
```

Expected: everything passes (`39 passed, 1 skipped`), and `tests/test_server.py` alone takes about 82 s
instead of 97 s.

Commit.

## Step 2: wait for a condition instead of the clock, in the recorder tests

**Background you need:** the recorder tests record from a fake input, a WAV file played into the recorder.
`speed=4` means the file is played at four times real time, so an 87-second take takes about 22 seconds of
waiting. `server.recorder.status()["seconds"]` is how many seconds of the take have been recorded so far.

### 2a. Add a helper to `tests/conftest.py`

Add this at the end of the file:

```python
def recorded(recorder, seconds: float, timeout: float = 20.0) -> None:
    """Wait until the take being recorded is at least `seconds` long."""
    deadline = time.monotonic() + timeout
    while recorder.status()["seconds"] < seconds:
        assert time.monotonic() < deadline, f"only {recorder.status()['seconds']} s recorded"
        time.sleep(0.02)
```

### 2b. Change `tests/test_record.py`

1. Change the import `from conftest import offline` to `from conftest import offline, recorded`.

2. In `test_a_tracklist_given_while_recording_starts_find_tracks`, the first line ends
   `T.side(music_secs=40)))), speed=8)`. Change `speed=8` to `speed=32`.

3. In `test_activity_says_whats_happening_anywhere`, the line that calls `server.fake.update` ends
   `T.side(music_secs=40)))), speed=4)`. Change `speed=4` to `speed=16`.

   These are the only two `speed=` values to change. Both tests let the take play to its end and assert
   nothing about how long that takes. Check with `grep -n "music_secs=40" tests/test_record.py`: there are
   three matches, and the one in `test_a_take_goes_into_the_to_process_folder_and_find_tracks_starts` has no
   `speed=` at all; leave it alone.

4. Replace four fixed sleeps with the helper. Find each by its test name:

   | Test | Line now | Change to |
   |---|---|---|
   | `test_start_again_throws_the_take_away_and_keeps_the_rip` | `time.sleep(1.5)` | `recorded(server.recorder, 4)` |
   | `test_stop_without_a_tracklist_waits_for_one` | `time.sleep(2)` | `recorded(server.recorder, 5)` |
   | `test_nothing_starts_while_a_take_records` | `time.sleep(1.5)` | `recorded(server.recorder, 4)` |
   | `test_a_take_is_saved_when_letting_go_of_the_input_hangs` | `time.sleep(1.5)` | `recorded(server.recorder, 4)` |

   The value 5 in the second row matters: that test then asserts `4 < seconds < 30`.

5. **Leave this one alone:** `test_the_take_is_saved_when_the_server_goes_away` also has `time.sleep(1.5)`.
   It starts the recorder as a bare subprocess, so there is no `server.recorder` to ask. Do not change it.

   Leave every other `time.sleep` in the file alone too (the short ones inside polling loops).

### 2c. Change `tests/test_notifications.py`

1. Change the import `from conftest import offline` to `from conftest import offline, recorded`.

2. In `test_a_take_stopped_with_stop_doesnt_notify`, change `time.sleep(1.5)` to
   `recorded(client.recorder, 4)`. (In this file the fixture is called `client`, not `server`.)

   Leave everything else in the file alone, including `time.sleep(0.2)` in `heard` (it checks that nothing
   more arrives) and the `sleep 1` / `sleep 60` inside the shell scripts the tests write.

### Check

Run the two files three times. They must pass all three times, because these tests involve timing:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_record.py tests/test_notifications.py --durations=6
```

Expected each time: `39 passed, 1 skipped`, about 120 s (it was about 150 s). In the durations list,
`test_activity_says_whats_happening_anywhere` should be about 8 s (it was about 25 s).

If a test fails only sometimes, stop and report which test and its output. Do not "fix" it with a longer
sleep or a retry.

Commit.

## Step 3: run the tests in parallel

**Why this is safe here:** every test already gets its own temporary folders (the `private_places` fixture)
and every test server binds its own free port, so tests do not share state.

**Change `pyproject.toml`:**

1. In `[project.optional-dependencies]`, the `dev` line reads:

   ```toml
   dev = ["pytest>=8", "httpx>=0.27", "playwright>=1.48"]
   ```

   Change it to:

   ```toml
   dev = ["pytest>=8", "pytest-xdist>=3.6", "httpx>=0.27", "playwright>=1.48"]
   ```

2. At the bottom, the pytest section reads:

   ```toml
   [tool.pytest.ini_options]
   testpaths = ["tests"]
   ```

   Change it to:

   ```toml
   [tool.pytest.ini_options]
   testpaths = ["tests"]
   # In parallel, one worker a core (pytest-xdist); `-n 0` runs them one at a time, as a debugger needs.
   addopts = "-n auto --dist worksteal"
   ```

Then install the new dependency:

```bash
.venv/bin/pip install -e ".[dev]" playwright==1.63.0
```

(Again: drop the pin on a Mac.)

**Change `README.md`:** line 104 or so says how to run the tests ("To check the setup, run the tests: ...").
After the sentence "They go nowhere online." add one sentence:

> They run in parallel, one worker for each core; `.venv/bin/pytest -n 0` runs them one at a time.

Do not change anything else in the README.

**Check:** run the whole suite twice.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider
```

Expected both times: `357 passed, 6 skipped` on Linux (on a Mac fewer are skipped, so more pass; what
matters is zero failures). On 4 cores it takes about 2:30. With more cores it is faster.

If the count of passed plus skipped is not 363, something was lost: stop and report.

Commit.

## Step 4: report

Push the branch. Then tell the user, in a few lines:

- the time of the full run before (10:01 one at a time, from the measurements above) and after (your number),
  and how many cores the machine has;
- the pass and skip counts from your two full runs;
- anything that failed even once, with the test's name, even if it passed on a second run.

## Not part of this work

These were considered and left out on purpose. Do not start on them:

- shortening the synthetic recording (many assertions hard-code its 111 s length);
- marking slow tests and adding a quick tier;
- trimming tests that overlap;
- sharing one browser between the browser tests.

## If something goes wrong

- **`unrecognized arguments: -n`:** pytest-xdist is not installed in `.venv`. Run the pip command in step 3.
- **Browser tests all skipped (13 or so skips instead of 6):** the page is not built. Run the `npm` line in step 0.
- **`fixture 'recording_made_once' not found`:** the new fixture is missing from `tests/conftest.py`, or misspelt.
- **`NameError: name 'recorded' is not defined`:** the import line at the top of that test file was not changed.
- **A recorder test times out in `recorded(...)`:** check you passed `server.recorder` (or `client.recorder`
  in `test_notifications.py`), not `server`.
- **A test fails that this plan never touched, and fails without your changes too** (check with
  `git stash`, run it, `git stash pop`): report it and carry on; it is not yours to fix.
