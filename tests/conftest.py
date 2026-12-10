import base64
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

import urllib.request

from vinylrip import events, paths, pipeline
from vinylrip.services import Services

SR = 48000

# Two 1×1 WebPs, as browsers use to see whether they can show them: this ffmpeg reads WebP but can't write it.
WEBP_LOSSY = base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA")
WEBP_LOSSLESS = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")


def make_recording(path, parts=((1, 0.0005, 0), (60, 0.3, 220), (3, 0.0005, 0), (45, 0.3, 330), (2, 0.0005, 0))):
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


@pytest.fixture(autouse=True)
def private_places(tmp_path_factory, monkeypatch):
    """Every place vinylrip keeps things (paths.py) is a fresh temporary folder in every test, so no test
    can read or change your rips, cache, or Discogs token."""
    root = tmp_path_factory.mktemp("places")
    for name in ("HOME", "CACHE"):
        monkeypatch.setenv(f"VINYLRIP_{name}", str(root / name.lower()))
    monkeypatch.setenv("VINYLRIP_ENV", str(root / ".env"))
    monkeypatch.delenv("DISCOGS_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch):
    """A backstop: tests pass their own services (`offline`), so reaching the network means a test forgot
    to, and it fails rather than making a real call."""
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("a test tried to go online"))


# Backstops for macOS: the Trash, notifications and the Finder, as `no_outside_calls` is for the network.
import threading  # noqa: E402
import traceback  # noqa: E402

from vinylrip import cli, inputs  # noqa: E402

# What each one really is, for the few tests that call it with its own insides (subprocess.run) replaced.
REAL_MACOS = {"trash": inputs.trash, "notify": pipeline.notify, "reveal": inputs.reveal}
_MACOS = {"vinylrip.inputs.trash": "put {} in the Trash", "vinylrip.pipeline.notify": "show the notification {}",
          "vinylrip.cli.notify": "show the notification {}", "vinylrip.inputs.reveal": "open {} in the Finder"}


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


def refuse_fetch(url: str) -> bytes:
    pytest.fail(f"a test tried to download {url}")


def offline(catalogs=()) -> Services:
    """Services for a test: only the catalogs given, no downloads."""
    return Services(catalogs=list(catalogs), fetch=refuse_fetch)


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
    tl.write_text("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n")
    with pytest.MonkeyPatch.context() as mp:
        for name in ("HOME", "CACHE"):
            mp.setenv(f"VINYLRIP_{name}", str(root / name.lower()))
        mp.setenv("VINYLRIP_ENV", str(root / ".env"))
        mp.delenv("DISCOGS_TOKEN", raising=False)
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
    tl.write_text("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n")
    return rec, tl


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
    (pipeline.analyse, pipeline.notify): it fails there, or notifies there."""
    for job in jobs.list():
        if job.status in ("queued", "analysing", "rendering"):
            jobs.cancel(job.id)
    jobs.stop()
    jobs.thread.join(30)
    assert not jobs.thread.is_alive(), "a rip didn't stop when cancelled"


# The page, built fresh once a run. The browser tests serve server/static/, and `vinylrip serve` (in
# test_serve.py) builds it if it's out of date, so it's built here, in the main process before any worker
# starts: then no test runs against yesterday's page, and none rebuilds it while another reads it. A build
# that can't be done is passed to the workers (they inherit the environment) as the browser tests' skip
# reason. With VINYLRIP_REQUIRE_E2E=1 it ends the run instead, as does a missing Playwright.
PAGE_PROBLEM = "VINYLRIP_PAGE_PROBLEM"


def pytest_configure(config):
    import importlib.util
    import os
    from vinylrip.server import webbuild

    if hasattr(config, "workerinput"):          # an xdist worker: the main process has done this already
        return
    problem = None
    if (webbuild.WEB / "package.json").exists() and not webbuild.up_to_date():
        problem = webbuild.build()
    if not problem and not (webbuild.STATIC / "index.html").exists():
        problem = "the page isn't built, and web/ isn't here to build it from"
    if problem:
        os.environ[PAGE_PROBLEM] = problem
    else:
        os.environ.pop(PAGE_PROBLEM, None)
    if os.environ.get("VINYLRIP_REQUIRE_E2E") == "1":
        if not importlib.util.find_spec("playwright"):
            problem = (problem + "\n" if problem else "") + "Playwright isn't installed: pip install -e '.[dev]'."
        if problem:
            pytest.exit(f"VINYLRIP_REQUIRE_E2E=1, and the browser tests can't run:\n{problem}", returncode=1)
