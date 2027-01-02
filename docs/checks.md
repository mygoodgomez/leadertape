# Checking a change

Run these commands from a Leadertape checkout. Checks use temporary data and the pretend interface.
Only run code you trust on your own machine. Installing the project and running its tests execute code
from the checkout.

| Command | What it does | GitHub |
| --- | --- | --- |
| `./checks.sh --setup` | Prepare this checkout's Python environment, page and WebKit | No status |
| `./checks.sh --what web/src/Home.tsx` | Show what the given paths require, across platforms | Offline |
| `./checks.sh --plan 245` | Show the commit, changed files and what this machine will run | Reads the PR |
| `./checks.sh --local` | Run everything available here, including uncommitted changes | No status |
| `./checks.sh --local origin/main` | Run just what changed against that local ref, including working tree changes | No status |
| `./checks.sh 245` | Check the PR's head in a temporary worktree | Posts a commit status |
| `./checks.sh --all 245` | Repeat even the steps that passed on this commit | Posts a commit status |

Omit the number for the open PR of the checked-out branch. For PR commands, configure `origin` and
authenticate the GitHub CLI (`gh`). Publishing requires permission to write commit statuses. If GitHub
refuses the pending status, the checks still run on the chosen commit. The script reports the result
locally and exits with code 2 when it cannot publish the final status. Use the log or PR description to
share those counts. For a local check, Git needs a checkout with a commit but no remote or GitHub credentials. The first setup
may download packages. Local runs always rerun the selected checks.

## Choosing local tests

Start with the [tests nearest the change](from-source.md#tests). For a bug, try to reproduce it with a
focused test before fixing it. Run that test again with the fix. For example, to check the permission
notice in the pretend Mac app, run `LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest tests/test_e2e_mac_app.py -k microphone`.
Keep WebKit required whenever you select browser tests.

Before opening a PR, run the relevant unit tests and type checks listed in
[AGENTS.md](../AGENTS.md#checking-a-change). Include the commands and counts in the PR, along with what
you checked by eye and what remains untested. A passing run on the finished change counts once, even
if you ran it during development. For a docs-only change, check the instructions, links and examples.

**When to repeat.** Run the affected tests three times for changes to concurrency, playback or the
timing of recording, and for fixes to flaky tests. Reproduce the conditions that exposed the problem,
including parallel load if relevant. For example, if you change when Record can take over from a
level check, run the following command three times.

```sh
LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest -q tests/test_e2e_record.py tests/test_record.py \
  -k 'level_check or check_level or record_waits'
```

Investigate any failure and report it even if a later run passes. Editing a label in a test that waits
for a control doesn't by itself need three runs. The PR script leaves these repeats to you.

**When to go wider.** If a failure might already be present, run the failing case on the unchanged
base under the same conditions. Run a full baseline only if diagnosing that failure needs it. For a
routine change, let the required **Checks on a Mac** run the selected groups on the PR head after each
push. Even a docs-only PR needs that status. Before a release, run the
[full checks on the release commit](releasing.md#making-a-release), including all visual, audio and
release tests.

## Setup

Use Python 3.13 by name, Node.js with npm (the hosted workflow uses Node 22), Git, ffmpeg, ffprobe and
xmllint. On a Mac the script prefers Homebrew's Python 3.13. For native checks see
[the Mac app](mac-app.md). Run `./checks.sh --setup` to check dependencies or let the first run prepare
what it needs. Setup uses `.venv` and the project's development dependencies. If Python lacks
`ensurepip`, install `uv` or the distribution's Python 3.13 venv package.

On Linux install PortAudio and the browser dependencies. On Debian or Ubuntu, the packages
`libportaudio2`, `libxml2-utils` and `ffmpeg` provide the audio library, xmllint and ffmpeg tools.
Playwright's `.venv/bin/playwright install-deps webkit chromium` installs browser dependencies on supported
distributions and may require administrator access. The checks never invoke sudo.

Linux still runs the browser suite in WebKit. If a plain textarea in that browser has no working
resize handle, the Release info test checks the field's sizing and scrolling in WebKit and requires
a real mouse drag in Chromium. Setup uses `chromium` on the path or installs the Playwright headless
shell. For a manual setup without system Chromium, run `.venv/bin/playwright install --only-shell chromium`.
On a Mac the test always uses the original WebKit gesture.

### A Linux workspace without administrator access

On a minimal Debian 13 amd64 image with Python 3.13, uv, Node, ffmpeg, ALSA, JACK and GStreamer
already present, these commands prepare the additional libraries used in the cloud workspace.
Choose a writable directory **outside** the checkout. Keep the export for subsequent runs.

```sh
export LEADERTAPE_CHECKS_DIR="$(dirname "$PWD")/leadertape-checks"
scripts/checks/debian.sh
./checks.sh --setup
./checks.sh --local
```

The optional helper uses Debian's signed trixie package index and unpacks libraries and tools into
`$LEADERTAPE_CHECKS_DIR/debian`. It never installs packages into the OS. Run it again to refresh those
files. With those private libraries, the system library cache cannot tell Playwright what is installed.
The script launches WebKit and verifies playback of a silent MP3 directly. Linux browser runs always
do this before starting pytest. WebKit must be able to create temporary media files in `/var/tmp`
even if `TMPDIR` points elsewhere. Use a workspace with that access. For an existing Playwright cache,
set `PLAYWRIGHT_BROWSERS_PATH` to its directory. Playwright checks the revision it needs.

## Reading the results

- **Checks on Linux** reports the selected portable steps. Linux runs real WebKit, the Python engine,
  types, Vitest and the local site as selected by the [changed files](../AGENTS.md). The log shows
  pytest's skip reasons, including Core Audio, AppleScript, macOS file metadata and HEIC conversion.
  The release module currently requires Apple silicon. The app build, Swift tests and native window
  check remain on the Mac. Linux results are advisory.
- **Checks on a Mac** is the status required on `main`. It covers the checks selected for that PR,
  including native work when applicable. A change to `checks.sh`, its helpers, or a workflow selects
  every group. For a local run that includes `mac/check.sh`, unlock the screen and quit Leadertape
  first. The app is signed ad hoc. No release credentials are needed.

Both statuses refer to one commit. Push a change and run again. For the same PR, platform, commit,
comparison base and checks scripts, a repeat can reuse a passed step with the same command. Use
`--all` after changing installed tools or dependencies. Failures and interruptions need another run.
A Linux pass cannot satisfy the Mac requirement. Check the log for the first failing test, the counts
and any platform gaps. Differences in system codecs, time formatting and rendering may affect results.

Logs and successful-step records live under `~/Library/Logs/leadertape-checks` on Mac and
`$XDG_STATE_HOME/leadertape-checks` (normally `~/.local/state/leadertape-checks`) on Linux.
`LEADERTAPE_CHECKS_DIR` overrides the directory. On Linux, it also provides a writable cache root
unless you set your own cache paths. Temporary worktrees and test data are removed when the script exits.
Linux puts pytest's scratch files inside the run directory and frees passing tests' audio as it goes.

Linux limits numerical libraries to one thread per worker. The suite uses the smaller of the process
CPU allowance and the container quota, rounded down to at least one worker. Set
`LEADERTAPE_CHECK_WORKERS=2` to request two, or `0` for serial pytest.

## A hosted Mac

Under **Actions → Check a PR on a Mac → Run workflow**, select **main** and enter the open PR number.
Or run `gh workflow run pr-on-mac.yml --ref main -f pr=245`. This works once the workflow and script
are on the default branch. The PR introducing them needs the existing Mac check.

The workflow accepts a branch in this repository targeting main. It checks the head SHA, runs the
checks script from main against that commit on an Apple silicon runner, and links the status to the
Actions log. Only the jobs that resolve the PR and report the result can write statuses. Neither checks
out PR code. The Mac job has read-only repository permissions and no signing secrets. It uses the
app's ffmpeg and one pytest worker for the main suite. The native window check runs when selected.
If the runner cannot provide the required desktop, use `./checks.sh 245` on a Mac.

A cancelled run, unavailable runner or changed head cannot give the new head a pass. Dispatch again
on the latest commit. If a run is cancelled before it can update a pending status, another run on the
same commit replaces it. The separate **Checks** workflow for full branch and release checks is still
manual and does not publish the required PR status.
