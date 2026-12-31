import ast
import base64
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

# One thread for numpy's maths in each of the test workers, set before numpy is first imported. On Linux its library
# (OpenBLAS) starts one a core in every worker, and they get in each other's way: a clicks test took 57 s in a whole
# run, and 6 s so. A Mac's numpy uses Accelerate, which this doesn't change. A value that's already set is kept.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np
import pytest

import urllib.request

from leadertape import events, paths
from leadertape.catalogs import discogs
from leadertape.catalogs.services import Services
from leadertape.rip import pipeline

# What the browser tests share, and what the tests of the web app's API do: fixtures, found by name, with nothing imported.
pytest_plugins = ["e2e", "api_client"]

SR = 48000

# Two 1×1 WebPs, as browsers use to see whether they can show them: this ffmpeg reads WebP but can't write it.
WEBP_LOSSY = base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA")
WEBP_LOSSLESS = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")
# And a 16×16 AVIF, for the app's ffmpeg, which reads AVIF but can't write it (test_release.py).
AVIF = base64.b64decode(
    "AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAAD5bWV0YQAAAAAAAAAvaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAFBpY3R1"
    "cmVIYW5kbGVyAAAAAA5waXRtAAAAAAABAAAAHmlsb2MAAAAARAAAAQABAAAAAQAAASEAAACcAAAAKGlpbmYAAAAAAAEAAAAaaW5mZQIAAAAA"
    "AQAAYXYwMUNvbG9yAAAAAGppcHJwAAAAS2lwY28AAAAUaXNwZQAAAAAAAAAQAAAAEAAAABBwaXhpAAAAAAMICAgAAAAMYXYxQ4EADAAAAAAT"
    "Y29scm5jbHgAAgACAAIAAAAAF2lwbWEAAAAAAAAAAQABBAECgwQAAACkbWRhdAoKAgAABUz/xq+QBDKNARAAvYBJIggJ95CLcP6mcpXwRSHS"
    "gWM4MQmWHozoaIpjPET6IeYLq/JKRro/nNDja5VkFyZGxxUYY1ZynuHHBvvdwWQ/te7R2CDs0q6Aoqy/HXzO60FXJdlcLXpGJgKXdhRDjR8e"
    "816CJ6HjStWZaTBclT6TGasOzsnag2eeVI2YodubdhZrAkYcqi6uwA==")


# The synthetic recording's pieces: tracks of 0:35 and 0:20, as short as they can usefully be, since most of a
# rip's time goes in proportion to the audio. The last track can't be much shorter: the split after a track is
# looked for up to 20 s past where it should end, and with less after it than that, the noise after the last
# track can be taken for the split. Nor the first: the cleanup's listening spots want 20 s of music 5 s inside a
# track. (Measured 10 December 2026 on 4 cores: the tests add up to about 120 s less than with 1:00 and 0:45.)
TRACKS = ((1, 0.0005, 0), (35, 0.3, 220), (3, 0.0005, 0), (20, 0.3, 330), (2, 0.0005, 0))
# The same with tracks of 1:00 and 0:45, as it was, for the few tests that need longer tracks (each says why).
# Two sides of a record with nothing to look up, two tracks on each: music at 7–47, 50–90 | 126–166, 169–204 s. The needle's
# up before each side, and the first got to its run-out.
UP, GROOVE = (0.00005, 0), (0.001, 0)
TWO_SIDES = ((3, *UP), (4, *GROOVE), (40, 0.3, 220), (3, *GROOVE), (40, 0.3, 330), (23, *GROOVE), (8, *UP), (5, *GROOVE),
             (40, 0.3, 440), (3, *GROOVE), (35, 0.3, 550), (22, *GROOVE), (2, *UP))
LONGER = ((1, 0.0005, 0), (60, 0.3, 220), (3, 0.0005, 0), (45, 0.3, 330), (2, 0.0005, 0))


def make_recording(path, parts=TRACKS):
    """A TEST recording: (seconds, level, tone Hz) pieces; a tone of 0 Hz is surface noise."""
    rng = np.random.default_rng(0)
    out = []
    for secs, level, freq in parts:
        t = np.arange(int(secs * SR)) / SR
        tone = level * np.sin(2 * np.pi * freq * t) if freq else 0
        out.append(tone + rng.normal(0, level / 4 if freq else level, len(t)))
    x = np.concatenate(out).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", "pcm_s24be", str(path)], input=x.tobytes(), check=True)
    return path


REAL_WORK = paths._work      # what it really is, for the test of the places themselves


@pytest.fixture(autouse=True)
def private_places(tmp_path_factory, monkeypatch):
    """Every place Leadertape keeps things (paths.py) is a fresh temporary folder in every test, so no test
    can read or change your rips, cache, Discogs token, recordings or made files. Nor does any use Leadertape's own
    Discogs key (discogs-app.json), so none asks Discogs."""
    root = tmp_path_factory.mktemp("places")
    monkeypatch.setattr(paths, "_work", lambda: root / "work")
    for name in ("HOME", "CACHE"):
        monkeypatch.setenv(f"LEADERTAPE_{name}", str(root / name.lower()))
    monkeypatch.setenv("LEADERTAPE_ENV", str(root / ".env"))
    monkeypatch.delenv("DISCOGS_TOKEN", raising=False)
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(root / "no-discogs-app.json"))    # no app key: tests give one
    monkeypatch.setattr(discogs, "_turned_away", False)                                 # nor one Discogs refused


# The macOS every test goes by (macos.py), whatever this Mac's is, so System Settings' words don't change with it. A
# test of another sets LEADERTAPE_MACOS itself, or takes it away to go by the Mac's own.
MACOS = "27.2"


@pytest.fixture(autouse=True)
def one_macos(monkeypatch):
    monkeypatch.setenv("LEADERTAPE_MACOS", MACOS)


@pytest.fixture
def regional_clock(monkeypatch):
    """Use the native formatter on macOS. Elsewhere use Node's Intl for the same individual
    date and time fragments. The app still chooses the templates and assembles the name."""
    from leadertape import clock

    def written(d, template):
        options = {clock.TIME: "hour: 'numeric', minute: '2-digit'",
                   clock.DAY: "day: 'numeric', month: 'short'",
                   clock.DAY_AND_YEAR: "day: 'numeric', month: 'short', year: 'numeric'"}
        script = f"""
            const [locale, iso] = process.argv.slice(1);
            const format = new Intl.DateTimeFormat(locale, {{ {options[template]} }});
            process.stdout.write(format.format(new Date(iso)));
        """
        return subprocess.check_output(["node", "-e", script, clock.region().replace("_", "-"), d.isoformat()],
                                       text=True).replace("\u202f", " ")

    if sys.platform != "darwin":
        monkeypatch.setattr(clock, "written", written)


@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch):
    """A backstop: tests pass their own services (`offline`), so reaching the network means a test forgot
    to, and it fails rather than making a real call."""
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("a test tried to go online"))


# Backstops for macOS: the Trash, notifications and the Finder, as `no_outside_calls` is for the network.
import threading  # noqa: E402
import traceback  # noqa: E402

from leadertape import inputs  # noqa: E402

# What each one really is, for the few tests that call it with its own insides (subprocess.run) replaced.
REAL_MACOS = {"trash": inputs.trash, "notify": inputs.notify, "reveal": inputs.reveal}
_MACOS = {"leadertape.inputs.trash": "put {} in the Trash", "leadertape.inputs.notify": "show the notification {}",
          "leadertape.inputs.reveal": "open {} in the Finder"}


@pytest.fixture(autouse=True)
def nothing_reaches_macos(monkeypatch):
    """A backstop: a test that expects a file to go to the Trash, a notification, or a folder opened in the
    Finder replaces that function itself (a later monkeypatch.setattr wins). Any other call is a test that
    forgot. It's written down, answered as a machine without osascript or `open` would answer it (an OSError,
    so the code goes on as it does on Linux), and fails the test when the test is over. Not in the call: some
    come from a server's worker thread, or from code that lets a failed notification go (server/notices.py),
    and a pytest.fail there would be caught or lost. This teardown runs after the test's other fixtures', so
    after a test server's rips have been stopped (stop_jobs)."""
    tried: list[str] = []

    def backstop(what: str):
        def refuse(arg, *args, **kwargs):
            caller = traceback.extract_stack()[-2]
            tried.append(f"{what.format(repr(str(arg)))} (from {Path(caller.filename).name}:{caller.lineno}, "
                         f"thread {threading.current_thread().name})")
            raise OSError("a test tried to reach macOS")
        return refuse

    for target, what in _MACOS.items():
        monkeypatch.setattr(target, backstop(what))
    yield
    if tried:
        pytest.fail("a test tried to " + "; and to ".join(tried), pytrace=False)


# How each part of a test went (report_setup, report_call, report_teardown, on the test's item), so that a fixture
# can tell, when it ends, whether its test failed: e2e.py's new_context keeps what the page showed if it did.
@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    setattr(item, f"report_{report.when}", report)
    return report


def offline(catalogs=()) -> Services:
    """Services for a test: only the catalogs given."""
    return Services(catalogs=list(catalogs))


@pytest.fixture(scope="session")
def recording_made_once(tmp_path_factory):
    """The synthetic recording, made once for the whole run: every test that wants it gets its own copy."""
    return make_recording(tmp_path_factory.mktemp("recording") / "TEST recording.aif")


@pytest.fixture(scope="session")
def recording_scanned_once(recording_made_once, tmp_path_factory):
    """A cache folder holding the synthetic recording's scan (what `pipeline.analyse` keeps: its analysis copy,
    waveform peaks and levels), made once a run (once a worker). `offline_rip` copies it into the test's own
    cache, so a test of what comes after the scan doesn't wait 2 s for it again. A test whose point is a
    first analysis (the scan itself, its progress, a cancel or failure during it) is marked `cold_cache`,
    and its cache starts empty. A session fixture is set up before `private_places`, so it keeps its own."""
    root = tmp_path_factory.mktemp("scanned")
    tl = root / "tracklist.txt"
    tl.write_text("First | TEST Artist | TEST EP | 0:35\nSecond | TEST Artist | TEST EP | 0:20\n")
    with pytest.MonkeyPatch.context() as mp:
        for name in ("HOME", "CACHE"):
            mp.setenv(f"LEADERTAPE_{name}", str(root / name.lower()))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        mp.delenv("DISCOGS_TOKEN", raising=False)
        mp.setenv("LEADERTAPE_DISCOGS_APP", str(root / "no-discogs-app.json"))
        with events.listening(lambda e: None):
            pipeline.analyse(pipeline.Options(audio=recording_made_once, tracklist_file=tl, notify=False,
                                              out_root=root / "out"), offline())
    return root / "cache"


@pytest.fixture
def offline_rip(tmp_path, recording_made_once, request):
    """A synthetic two-track recording and its tracklist file, with the recording already scanned in the
    test's cache (`recording_scanned_once`) unless the test is marked `cold_cache`."""
    if not request.node.get_closest_marker("cold_cache"):
        shutil.copytree(request.getfixturevalue("recording_scanned_once"), paths.cache(), dirs_exist_ok=True)
    rec = Path(shutil.copy(recording_made_once, tmp_path / "TEST recording.aif"))
    tl = tmp_path / "tracklist.txt"
    tl.write_text("First | TEST Artist | TEST EP | 0:35\nSecond | TEST Artist | TEST EP | 0:20\n")
    return rec, tl


def longer(job):
    """Make the job's recording the one with longer tracks (LONGER), and its tracklist say so."""
    make_recording(job.audio, LONGER)
    job.tracklist_file.write_text("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n")


@pytest.fixture
def job(offline_rip, tmp_path):
    """Options for ripping the synthetic recording, made in a folder of the test's own."""
    rec, tl = offline_rip
    return pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out")


def recorded(recorder, seconds: float, timeout: float = 20.0) -> None:
    """Wait until the take being recorded is at least `seconds` long."""
    deadline = time.monotonic() + timeout
    while recorder.status()["seconds"] < seconds:
        assert time.monotonic() < deadline, f"only {recorder.status()['seconds']} s recorded"
        time.sleep(0.02)


def stop_jobs(jobs) -> None:
    """End a test server's job worker: cancel the rips queued or running, and wait for it to stop. Otherwise
    one carries on after its test, into the next one in that process, which may have swapped out what it calls
    (pipeline.analyse, inputs.notify): it fails there, or notifies there."""
    for job in jobs.list():
        if job.status in ("queued", "analysing", "rendering"):
            jobs.cancel(job.id)
    jobs.stop()
    jobs.thread.join(30)
    assert not jobs.thread.is_alive(), "a rip didn't stop when cancelled"


# The page, built fresh once a run. The browser tests serve server/static/, and `leadertape serve` (in
# test_serve.py) builds it if it's out of date, so it's built here, in the main process before any worker
# starts: then no test runs against yesterday's page, and none rebuilds it while another reads it. A build
# that can't be done is passed to the workers (they inherit the environment) as the browser tests' skip
# reason. With LEADERTAPE_REQUIRE_E2E=1 it ends the run instead, as does a missing Playwright.
PAGE_PROBLEM = "LEADERTAPE_PAGE_PROBLEM"


def pytest_configure(config):
    import importlib.util
    import os
    from leadertape.server import webbuild

    if hasattr(config, "workerinput"):          # an xdist worker: the main process has done this already
        return
    # A shell starts what it runs in the background (`pytest &`, a step beside another in checks.sh) with Ctrl-C ignored,
    # and everything started from there inherits that: a `leadertape serve` sent Ctrl-C would then not stop by it.
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    problem = None
    if (webbuild.WEB / "package.json").exists() and not webbuild.up_to_date():
        problem = webbuild.build()
    if not problem and not (webbuild.STATIC / "index.html").exists():
        problem = "the page isn't built, and web/ isn't here to build it from"
    if problem:
        os.environ[PAGE_PROBLEM] = problem
    else:
        os.environ.pop(PAGE_PROBLEM, None)
    if os.environ.get("LEADERTAPE_REQUIRE_E2E") == "1":
        if not importlib.util.find_spec("playwright"):
            problem = (problem + "\n" if problem else "") + "Playwright isn't installed: pip install -e '.[dev]'."
        if problem:
            pytest.exit(f"LEADERTAPE_REQUIRE_E2E=1, and the browser tests can't run:\n{problem}", returncode=1)


# The quick run, for while you work: `pytest -m "not slow"`. A test is slow when it uses a fixture that rips,
# serves or records, since those are what take the time, and marking by fixture keeps itself up to date as
# tests are added. The two lists are the exceptions `--durations=0` found (10 December 2026): tests over about
# a second that use none of those fixtures, because they make audio of their own (minutes of a synthetic take,
# a recording to clean) or start a Leadertape process; and tests under half a second that use one but never get
# as far as a rip. Parametrized tests are named once, for all their cases. To check the quick run is still
# quick: `pytest -m "not slow" --durations=20` should show nothing much over a second.
SLOW_FIXTURES = {"offline_rip", "job", "cleaned_plan", "client", "server", "record_server", "unplugged_server",
                 "notifying_server", "fake_host_server", "fake_host_rip_server", "fake_host_folders_server", "app_client", "stuck",
                 "recordings", "rip"}
SLOW_WITHOUT_THEM = {
    "test_clean.py": {"test_decrackle_repairs_crackle_and_leaves_the_rest",
                      "test_derumble_removes_rumble_and_leaves_the_kick",
                      "test_targeted_pass_keeps_length_and_alignment"},
    "test_crackle.py": {"test_kick_attacks_are_left_alone", "test_dense_crackle_is_repaired_and_the_hats_left_alone",
                        "test_dense_crackle_at_96_khz_as_at_48", "test_buzzy_synths_keep_their_highs"},
    "test_levels.py": {"test_bass_peaks_that_nearly_reach_the_top_arent_clipping",
                       "test_a_clipped_track_is_a_thing_to_check", "test_a_quiet_recording_is_a_thing_to_check"},
    "test_live.py": {"test_a_side_is_told_apart", "test_steady_music_isnt_taken_for_the_groove",
                     "test_a_fade_doesnt_flicker_between_playing_and_between_tracks",
                     "test_clipping_is_said_but_not_a_needle_drop_that_clips",
                     "test_too_quiet_after_the_first_track_change", "test_too_quiet_without_a_phono_preamp",
                     "test_quiet_where_nothing_is_wrong", "test_a_quiet_intro_that_goes_away_with_louder_music",
                     "test_the_run_out_and_the_needle_up_a_long_time",
                     "test_hum_as_loud_as_the_groove_still_lets_the_music_be_found", "test_channel_faults",
                     "test_unbalanced_channels_take_a_few_minutes", "test_the_input_going_silent_mid_take",
                     "test_music_first_isnt_taken_for_the_needle_up"},
    "test_record.py": {"test_the_take_is_saved_when_the_server_goes_away"},
    "test_release.py": {"test_the_ad_hoc_disk_image_and_a_version_released_before",
                        "test_installing_into_a_folder_of_the_tests_own"},
    "test_rig.py": {"test_wrong_speed_in_a_rip", "test_setup_checks_in_a_rip"},
    "test_speed.py": {"test_a_rip_reads_the_speed_and_corrects_it", "test_the_wrong_speed_altogether_isnt_corrected",
                      "test_with_no_locked_groove_the_length_note_says_to_record_one",
                      "test_a_speed_given_by_hand_is_corrected_without_a_reading"},
    "test_serve.py": {"test_ctrl_c_stops_it_with_the_record_page_open",
                      "test_the_app_is_told_its_ready_and_uses_its_own_token",
                      "test_the_app_closing_stdin_stops_it_keeping_the_recording",
                      "test_it_stops_at_once_after_a_recording_has_stopped",
                      "test_the_app_is_handed_the_notifications_and_osascript_isnt_run",
                      "test_the_app_and_lan_dont_go_together_and_it_needs_its_token"},
}
QUICK_WITH_THEM = {
    "test_notifications.py": {"test_the_switches_are_kept_one_at_a_time",
                              "test_settings_from_before_have_every_notification_on",
                              "test_the_test_notification_is_sent_with_every_switch_off"},
    "test_plan.py": {"test_cancel_stops_the_run", "test_a_tracklist_that_cant_be_read_says_what_to_add"},
    "test_record.py": {"test_a_tracklist_that_cant_be_read_is_said_before_recording"},
    "test_server_mac_app.py": {"test_guards"},
    "test_server_new_rip.py": {"test_upload", "test_upload_of_a_file_already_there", "test_tracklist_check"},
    "test_server_rips.py": {"test_interrupted_jobs_are_marked"},
    "test_server_settings.py": {"test_settings"},
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        name = getattr(item, "originalname", item.name)
        if SLOW_FIXTURES & set(item.fixturenames):
            slow = name not in QUICK_WITH_THEM.get(item.path.name, ())
        else:
            slow = name in SLOW_WITHOUT_THEM.get(item.path.name, ())
        if slow:
            item.add_marker(pytest.mark.slow)
    leave_out_looks(config, items)
    shard(config, items)


# What every page is made with (in web/src) or tested by: changed, every `looks` test runs.
EVERY_PAGE = ("main.tsx", "index.css", "ui.tsx", "Balloons.tsx", "Cover.tsx", "Menu.tsx", "Modal.tsx", "Select.tsx", "StatusChip.tsx",
              "canvas.ts", "format.ts")
ALL_LOOKS = re.compile(rf"web/src/({'|'.join(map(re.escape, EVERY_PAGE))})|web/[^/]+"
                       r"|tests/(conftest|e2e)\.py|pyproject\.toml|checks\.sh|scripts/checks/.*|\.github/.*")


def leave_out_looks(config, items):
    """For a pull request's checks (checks.sh): with LEADERTAPE_CHANGED_SINCE=<commit>, the tests marked `looks` run only
    if one of their files in web/src has changed since it, or they have themselves. Unset, they all run, as before a release."""
    import os
    since = os.environ.get("LEADERTAPE_CHANGED_SINCE")
    if not since:
        return
    root = Path(__file__).parents[1]

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout

    changed = set(git("diff", "--name-only", since).splitlines())
    if any(ALL_LOOKS.fullmatch(f) for f in changed):
        return
    sources: dict[Path, tuple[dict, dict]] = {}              # each test file's tests, as they are and as they were

    def changed_itself(item) -> bool:
        name = item.path.relative_to(root).as_posix()
        if name not in changed:
            return False
        if item.path not in sources:
            try:
                before = tests_in(git("show", f"{since}:{name}"))
            except subprocess.CalledProcessError:            # a new file
                before = {}
            sources[item.path] = (tests_in(item.path.read_text()), before)
        now, before = sources[item.path]
        return now[item.originalname] != before.get(item.originalname)

    out = [item for item in items if (mark := item.get_closest_marker("looks"))
           and not changed & {f"web/src/{f}" for f in mark.args} and not changed_itself(item)]
    config.hook.pytest_deselected(items=out)
    gone = set(out)
    items[:] = [item for item in items if item not in gone]


def tests_in(source: str) -> dict[str, str]:
    """Each test in a file, by name: its code, with its decorators and without its comments."""
    return {node.name: ast.dump(node) for node in ast.parse(source).body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")}


def shard(config, items):
    """A share of the tests, for a CI job split over runners: with LEADERTAPE_SHARD=2/3, the second of every three, in
    the order they're collected (.github/workflows/checks.yml). Unset, every test."""
    import os
    share = os.environ.get("LEADERTAPE_SHARD")
    if not share:
        return
    n, of = (int(x) for x in share.split("/"))
    assert 1 <= n <= of, f"LEADERTAPE_SHARD={share}: not one of n/of"
    keep = items[n - 1::of]
    config.hook.pytest_deselected(items=[item for i, item in enumerate(items) if i % of != n - 1])
    items[:] = keep
