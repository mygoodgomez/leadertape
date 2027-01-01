"""What the browser tests share (test_e2e_*.py, a file for each screen): their servers, their pages, and getting a rip
to where a test starts. The web page in a real (headless) browser, on a synthetic recording, offline (no catalogs).

A pytest plugin, loaded by conftest.py: its fixtures are there for every browser test with nothing imported, and the
rest is imported from here. What only one file uses is in that file.

Screenshots of each screen, light and dark, at two window sizes, go to $LEADERTAPE_SHOTS if set.
What a failed test saw (a screenshot of each page, the console, a trace) goes to $LEADERTAPE_FAILURES if set,
or to failed/ in $LEADERTAPE_SHOTS.

The browser is WebKit, the engine of Safari and of the Mac app's window. $LEADERTAPE_E2E_BROWSER names another, by hand
(`chromium`, once Playwright has installed it): no check runs in one.

A test marked `looks(FILE, …)` checks how something looks or moves, or that playback never stands still, not what
Leadertape does. They all run on main and in a plain `pytest`; on a pull request, only those whose files (in web/src)
it changes, or that it changes themselves (conftest.py, LEADERTAPE_CHANGED_SINCE).
"""

import os
import re
import shutil
import signal
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from leadertape.server.app import STATIC, create_app
from leadertape.server.recorder import READY_S, STOP_S
from leadertape.server.shell import KEEP_ALIVE_S

from conftest import TWO_SIDES, make_recording, offline, stop_jobs

try:
    from playwright import sync_api as playwright
except ImportError:
    playwright = None


def pytest_collection_modifyitems(items):
    """Skips every browser test, in a file added later too, if there's no Playwright or no page. The page is built, and
    conftest.py says why it couldn't be (no Node, a failed build), after this module is imported and before the tests
    are collected. They skip then, rather than run against an older page left in static/."""
    why = os.environ.get("LEADERTAPE_PAGE_PROBLEM") or (not (STATIC / "index.html").exists() and "the page isn't built")
    if not playwright:
        why = "Playwright isn't installed: pip install -e '.[dev]'"
    for item in items:
        if why and item.path.match("test_e2e_*.py"):
            item.add_marker(pytest.mark.skip(reason=why))


# How long Record may take to answer, and so to open the rip's page: as long as the app lets the recorder take to
# start (a process of its own, which on a busy machine can take more than the 5 s an expect waits by default).
STARTS = READY_S * 1000
ENGINE = os.environ.get("LEADERTAPE_E2E_BROWSER") or "webkit"        # what the tests run in

# On one of GitHub's runners (checks.yml), where a test can take five times as long as on a Mac: the few limits on how
# long something may take that a runner can't keep to are longer there (issue #73). On a Mac they're what they were.
ON_A_RUNNER = os.environ.get("LEADERTAPE_E2E_ON_A_RUNNER") == "1"

# To the next control, and back. In Safari Tab stops only at fields unless a setting is on, and Option-Tab at everything.
TAB, BACK_TAB = ("Alt+Tab", "Alt+Shift+Tab") if ENGINE == "webkit" else ("Tab", "Shift+Tab")

# Nothing the pages play reaches the speakers. Chromium is started muted; WebKit can't be, so in every page the
# sound on its way to an audio context's output goes through a gain of 0 first: the recording plays through the
# page's context (player.ts), and the analysers its meters and spectrum read sit before the output, so they still
# see every sound. A made file plays on an <audio> element straight out, not through a context (Files.tsx): every
# element is muted as it's played, underneath, while the page reads and sets its `muted` as its own.
QUIET = """(() => {
  const connect = AudioNode.prototype.connect;
  const silent = new WeakMap();
  AudioNode.prototype.connect = function (to, ...rest) {
    if (!(to instanceof AudioDestinationNode)) return connect.call(this, to, ...rest);
    let gain = silent.get(to);
    if (!gain) {
      gain = to.context.createGain();
      gain.gain.value = 0;
      connect.call(gain, to);
      silent.set(to, gain);
    }
    connect.call(this, gain, ...rest);
    return to;
  };
  const muted = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, "muted");
  const wanted = new WeakMap();
  Object.defineProperty(HTMLMediaElement.prototype, "muted", { configurable: true, enumerable: true,
    get() { return wanted.has(this) ? wanted.get(this) : this.defaultMuted; },
    set(on) { wanted.set(this, !!on); muted.set.call(this, true); } });
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...args) {
    muted.set.call(this, true);
    return play.apply(this, args);
  };
})()"""

# The page's frames, by a timer, for a test of how something moves: page.add_init_script(FRAMES_BY_TIMER). What the page
# moves, it moves as the browser gives it a frame, and with the Mac busy WebKit can give it none for 0.2 to 0.4 s, while
# its timers run on time and any sound, and the sound's clock, go on. A playhead stands still then, and jumps to where
# the sound is, whatever the page does. By a timer, it stands still only if the page doesn't draw it, or what it's drawn
# from stands still. As in a real frame, everything asked for by then is called together; when the last one began is
# `frameAt`.
FRAMES_BY_TIMER = """(() => {
  const asked = new Map();
  let last = 0, due = false;
  const frame = () => {
    due = false;
    const now = window.frameAt = performance.now();
    for (const id of [...asked.keys()]) {
      const draw = asked.get(id);
      if (!asked.delete(id)) continue;          // (cancelled by one before it)
      try { draw(now); } catch (e) { reportError(e); }
    }
  };
  window.requestAnimationFrame = (draw) => {
    if (!due) { due = true; setTimeout(frame, 16); }
    asked.set(++last, draw);
    return last;
  };
  window.cancelAnimationFrame = (id) => { asked.delete(id); };
})()"""

# Copied from a Discogs page: the whole release, of which the recording has A1 and B1.
PAGE = """TEST Artist – TEST EP
Label:
TEST Label – TEST001
Style:
Tech House
Tracklist
A1\t\tFirst\t0:35
Written-By – TEST Person
A2\t\tLonger One\t2:40
B1\t\tSecond\t0:20
"""


def failures_folder() -> Path | None:
    """Where what a failed test saw is kept: $LEADERTAPE_FAILURES, or failed/ in $LEADERTAPE_SHOTS (none if neither)."""
    if os.environ.get("LEADERTAPE_FAILURES"):
        return Path(os.environ["LEADERTAPE_FAILURES"])
    if os.environ.get("LEADERTAPE_SHOTS"):
        return Path(os.environ["LEADERTAPE_SHOTS"]) / "failed"
    return None


def still_running(thing) -> bool:
    """Whether Playwright's own loop (a greenlet the sync API switches to while it waits) is still going. If it has
    died of an error, every Playwright call from then on waits for ever, and nothing stops it: pytest-timeout
    lets go of a test once it has failed, so its teardown has no time limit."""
    fiber = getattr(thing, "_dispatcher_fiber", None)
    return fiber is not None and not fiber.dead


@pytest.fixture
def browser_session():
    """A browser for each test, on a Playwright of its own, so nothing of one test's can reach the next. (One
    shared by a worker's tests was tried. An answer that came late for one test's page, closed by then, arrived
    during the next test and ended Playwright's loop there.) Started and stopped here, on the thread the tests run
    on, as Playwright's sync API must be. If the loop has died, they aren't asked to close, which would wait for
    ever: the driver's process is stopped instead, and the browser goes with it."""
    pw = playwright.sync_playwright().start()
    try:
        yield pw
    finally:
        if still_running(pw):
            pw.stop()                              # closes the browser too
        else:
            try:
                os.kill(pw._impl_obj._connection._transport._proc.pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001  (Playwright's insides, which may change: it goes when the run ends)
                pass


@pytest.fixture
def browser(browser_session):
    return getattr(browser_session, ENGINE).launch()


def timeouts_stop_the_test():
    """pytest-timeout stops a test that hangs with SIGALRM, raising its failure in whatever is running when the signal
    comes. In a browser test that's nearly always Playwright's own loop, a greenlet the sync API switches to while it
    waits: raised there, it ends the loop, and every Playwright call after it (new_context's, which keep what the test
    saw and close its contexts) waits for ever. So while a browser test runs, a failure raised in another greenlet is
    passed on to the test's own, and Playwright's loop carries on when it's next switched to."""
    alarm = getattr(signal, "SIGALRM", None)
    stop = signal.getsignal(alarm) if alarm else None
    if not callable(stop):                         # no timeout, or pytest-timeout's thread method
        return
    from greenlet import getcurrent

    def handler(signum, frame):
        here = test = getcurrent()
        while test.parent is not None:
            test = test.parent
        if here is test:
            return stop(signum, frame)
        try:
            stop(signum, frame)
        except BaseException as e:  # noqa: BLE001
            test.throw(e)

    signal.signal(alarm, handler)


@pytest.fixture
def new_context(browser, request):
    """Makes the test's browser contexts, each fresh (no storage or cookies from another test), with the options
    given, and silent (QUIET). Every page in them is watched: when the test is over, none may have thrown an error,
    whether or not the test remembered to check. (If the test failed, its page errors are shown with that failure.)
    If it failed, and there's a folder for it (failures_folder), what it saw is kept in <folder>/<test>/: a
    screenshot of each page, the console, and a trace of each context, which `playwright show-trace` opens. Traces
    are recorded only when there's a folder to keep them in: recording slows the browser tests by about a third."""
    timeouts_stop_the_test()
    folder = failures_folder()
    contexts, pages, errors, console = [], [], [], []

    def watch(page):
        pages.append(page)
        n = len(pages)

        def threw(e):
            errors.append(str(e))
            console.append(f"page {n} threw: {e}")
            request.node.add_report_section("call", "page error", f"page {n}: {e}")   # shown if the test fails

        page.on("pageerror", threw)
        page.on("console", lambda m: console.append(f"page {n} {m.type}: {m.text}"))

    def make(*, using=browser, **options):
        context = using.new_context(**options)
        context.add_init_script(QUIET)
        context.on("page", watch)
        if folder:
            context.tracing.start(screenshots=True, snapshots=True)
        contexts.append(context)
        return context

    yield make

    reports = (getattr(request.node, f"report_{when}", None) for when in ("setup", "call"))
    failed = any(r and r.failed for r in reports)
    keep = folder / re.sub(r"[^\w.-]+", "_", request.node.name) if folder and failed else None
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
    if not still_running(browser):                 # nothing more can be asked of the pages: see still_running
        console.append("(Playwright's loop had stopped, so there's no screenshot or trace)")
        pages, contexts = [], []
    if keep:
        for n, page in enumerate(pages, 1):
            if not page.is_closed():
                try:
                    page.screenshot(path=keep / f"screenshot-{n}.png", full_page=True, timeout=10_000)
                except Exception as e:  # noqa: BLE001  (the test's own failure comes first; say why there's none)
                    console.append(f"(no screenshot of page {n}: {e})")
    for n, context in enumerate(contexts, 1):
        try:
            if folder:
                context.tracing.stop(path=keep / f"trace-{n}.zip" if keep else None)
            context.close()
        except Exception as e:  # noqa: BLE001
            console.append(f"(context {n} didn't close cleanly: {e})")
    if keep:
        (keep / "console.txt").write_text("".join(line + "\n" for line in console))
    # A test that failed is reported as it failed, its page errors under it (above): not as a second failure here,
    # which pytest would list first.
    if not failed:
        assert not errors, errors


@pytest.fixture
def page(new_context):
    """A page of its own for the test, 1200 × 900, in light mode: see new_context."""
    return new_context(viewport={"width": 1200, "height": 900}).new_page()


@pytest.fixture
def server(offline_rip, tmp_path):
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / "TEST 1-Audio 0001 [2026-12-03 121950].aif")
    (tmp_path / "TEST tracklist.txt").write_text(PAGE)
    # New rip listens to the interface while it's open: a pretend one, playing the recording, never this Mac's.
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": str(rec), "speed": 1})
    yield from serve(app)


# --- a server with catalogs to search ---

class Brainz:
    """A TEST MusicBrainz: the EP of test_search.Ferric (the same pressing: its label and catalogue number), and a CD
    Discogs doesn't have."""
    name, label, searchable = "musicbrainz", "MusicBrainz", True

    def __init__(self):
        self.asked = []

    def find(self, *a):
        return None

    def read(self, url):
        return None

    def same_pressing(self, rel):
        return None

    def search(self, line, turn):
        from leadertape.catalogs.search import Hit
        self.asked.append(line)
        if "delmar" in line:
            return []
        return [Hit(source="musicbrainz", id=uid, link=f"https://musicbrainz.org/release/{uid}", artist="Halden Ross",
                    title="Night Shift EP", year="2019", date=date, label="Ferric Records", catno=catno, formats=formats,
                    vinyl=formats[0] == "Vinyl", tracks=2, album="musicbrainz:release-group:TEST")
                for uid, catno, formats, date in (("00000000-0000-0000-0000-000000000004", "FER004", ["Vinyl"], "2019-05-03"),
                                                  ("00000000-0000-0000-0000-0000000000cd", "FER004CD", ["CD"], "2019-05-03"))]


@pytest.fixture
def search_server(offline_rip, tmp_path):
    """A server whose catalogs are made up (test_search.Ferric and Brainz), with the recording in its Recordings
    folder, and a pretend interface that gives nothing."""
    from test_search import Ferric

    class Searched(Ferric):
        def __init__(self):
            super().__init__()
            self.asked = []

        def search(self, line, turn):
            self.asked.append(line)
            return [] if "delmar" in line else super().search(line, turn)
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / RECORDING)
    ferric, brainz = Searched(), Brainz()
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(catalogs=[ferric, brainz]), fake_input={"file": None})
    for url in serve(app):
        yield url, ferric, brainz


class NotAsked:
    """A catalog that fails the test if it's asked for anything."""
    name, label, searchable = "musicbrainz", "MusicBrainz", True

    def __init__(self):
        self.asked = []

    def _ask(self, *a):
        self.asked.append(a)

    find = read = same_pressing = _ask

    def search(self, line, turn):
        self._ask(line)
        return []


@pytest.fixture
def white_label_server(tmp_path):
    """A server with a recording of both sides of a record that isn't released (conftest.TWO_SIDES) in its Recordings folder,
    and a catalog that keeps what it's asked, which is to be nothing."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    make_recording(inbox / RECORDING, TWO_SIDES)
    catalog = NotAsked()
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(catalogs=[catalog]), fake_input={"file": None})
    for url in serve(app):
        yield url, catalog
    assert catalog.asked == []


served = {}        # each server's app, by its address, for a test that puts a rip where no button can


def live_jobs(server):
    """The rips of the server at `server` (an address `serve` gave), as the server has them."""
    return served[server].state.jobs


def serve(app):
    # Port 0: the system picks a free port as uvicorn binds it, so no other worker can take it in between.
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", timeout_keep_alive=KEEP_ALIVE_S))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            srv.should_exit = True                   # (should it start after all)
            pytest.fail("the server didn't start")
        time.sleep(0.05)
    port = srv.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    served[url] = app
    yield url
    served.pop(url, None)
    srv.should_exit = True
    thread.join(5)
    stop_jobs(app.state.jobs)


@pytest.fixture
def record_server(tmp_path, monkeypatch):
    """A server whose recorder records a synthetic side (with hum, and a clipped track) a few times faster than
    real time, instead of an audio interface. (The Trash is macOS's: a take thrown away is deleted.)"""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    import subprocess
    import takes as T
    x = T.take(T.up(6, hum=3e-3), T.thump(), T.groove(4, hum=3e-3), T.clipped_music(25, over=1.3), T.groove(4),
               T.music(120, peak=0.3))
    take = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=x.astype("float32").tobytes(), check=True)
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": str(take), "speed": 6})
    yield from serve(app)


def resize(page, width: int, height: int = 900) -> None:
    """Make the window `width` wide (and `height` tall) and wait for the page to settle there. Some of it is sized from JavaScript
    after a resize (the EQ watches its own width, and the Cleanup box beside it is as tall as it), so a fixed
    wait can be too short when the machine is busy. Settled: the window is that wide, and nothing that has an id,
    nor any canvas, has moved or changed size for three frames running."""
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_function("w => window.innerWidth === w", arg=width)
    page.evaluate("""() => new Promise((done, fail) => {
        const shape = () => JSON.stringify([...document.querySelectorAll('[id], canvas')].map((el) => {
          const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }));
        let last = shape(), still = 0, frames = 0;
        const tick = () => {
          const now = shape();
          still = now === last ? still + 1 : 0; last = now;
          if (still >= 3) done();
          else if (++frames > 600) fail(new Error("the page kept moving after the resize"));
          else requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    })""")


def at_rest(locator) -> dict:
    """Where what `locator` finds is, once it's been there for three frames running: what's just been drawn can still be
    moved by what's drawn after it."""
    return locator.evaluate("""(el) => new Promise((done, fail) => {
        const shape = () => { const { x, y, width, height } = el.getBoundingClientRect(); return { x, y, width, height }; };
        let last = JSON.stringify(shape()), still = 0, frames = 0;
        const tick = () => {
          const now = JSON.stringify(shape());
          still = now === last ? still + 1 : 0; last = now;
          if (still >= 3) done(shape());
          else if (++frames > 600) fail(new Error("it kept moving"));
          else requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    })""")


def shoot(page, name):
    folder = os.environ.get("LEADERTAPE_SHOTS")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        for width, height in ((1320, 840), (1100, 700)):        # as it's laid out, and the narrowest
            resize(page, width, height)
            page.screenshot(path=f"{folder}/{name}-{width}x{height}-{scheme}.png")
    page.set_viewport_size({"width": 1200, "height": 900})
    page.emulate_media(color_scheme="light")


LIGHT_INK, DARK_INK = (17, 17, 17), (236, 236, 234)     # --ink, light and dark (index.css)

# For each canvas, whether it has a pixel in light mode's ink and one in dark mode's.
INKS = """([light, dark]) => [...document.querySelectorAll('canvas')].map((c) => {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    const has = ([r, g, b]) => { for (let i = 0; i < d.length; i += 4)
      if (d[i + 3] === 255 && d[i] === r && d[i + 1] === g && d[i + 2] === b) return true; return false; };
    return { light: has(light), dark: has(dark) };
})"""


def two_lines(choice, *fields) -> bool:
    """Loudness's fields, together on one line, under the level choice."""
    top = choice.bounding_box()
    ys = {round(f.bounding_box()["y"]) for f in fields}
    return len(ys) == 1 and ys.pop() >= top["y"] + top["height"]


RECORDING = "TEST 1-Audio 0001 [2026-12-03 121950].aif"          # the recording in `server`'s Recordings folder
WAITING_FOR_RIP = "Next in line."                 # a rip waiting its turn behind another (progress.ts)


def choose(page, path) -> None:
    """New rip's “Choose a file”, and `path` chosen in the file dialog."""
    with page.expect_file_chooser() as dialog:
        page.get_by_role("button", name="Choose a file").click()
    dialog.value.set_files(path)


@contextmanager
def starting_rip(page):
    """Choosing a file hands it to the page. Wait for the upload to make a rip before checking its page."""
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/jobs")) as made:
        yield
    assert made.value.ok, made.value.text()


def until(page, server, job: str, status: str, timeout: float) -> None:
    """Wait, asking the API, until the rip is `status`. A rip that fails or stops on the way fails the test there."""
    deadline = time.monotonic() + timeout
    while (now := page.request.get(f"{server}api/jobs/{job}").json())["status"] != status:
        assert now["status"] not in ("failed", "cancelled", "interrupted"), now
        assert time.monotonic() < deadline, f"the rip is still {now['status']}, not {status}"
        page.wait_for_timeout(100)


def until_true(what, timeout: float = 15.0):
    """Until `what()` is true; its value."""
    deadline = time.monotonic() + timeout
    while not (got := what()):
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.1)
    return got


def found(page, server, token=None, **edit) -> tuple[str, dict]:
    """A rip of the recording, with PAGE as its tracklist, started and taken as far as review by the API, its plan
    then changed by `edit` (the body of PATCH /plan) if given. Returns the rip's id and the headers a change needs.
    The token is the one written into the page, or `token` (the Mac app's, which isn't)."""
    if token is None:
        token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    headers = {"x-leadertape-token": token}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text": PAGE})
    assert r.ok, r.text()
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    if edit:
        r = page.request.patch(f"{server}api/jobs/{job}/plan", headers=headers, data=edit)
        assert r.ok, r.text()
    return job, headers


def in_review(page):
    """The review's Tracks box, there once a rip is ready to review (the review has no header, so no chip)."""
    return page.get_by_role("main").get_by_role("heading", name="Tracks", exact=True)


def pick(page, box, option: str) -> None:
    """Choose `option` from a pop-up list (`Select`), as a person does: open it, click the option."""
    box.click()
    page.get_by_role("listbox").get_by_role("option", name=option, exact=True).click()


def analysed(page, server, **edit) -> str:
    """The page open on a rip ready to review, got to by the API (see `found`). Returns its plan's address."""
    from playwright.sync_api import expect
    job, _ = found(page, server, **edit)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    return f"{server}api/jobs/{job}/plan"


def made(page, server, token=None, **edit) -> str:
    """The page open on a rip whose MP3s are made, got to by the API (see `found`). Returns its plan's address."""
    from playwright.sync_api import expect
    job, headers = found(page, server, token, **edit)
    r = page.request.post(f"{server}api/jobs/{job}/render", headers=headers)
    assert r.ok, r.text()
    until(page, server, job, "done", timeout=120)
    page.goto(f"{server}#/rip/{job}")
    expect(files_box(page).get_by_role("listitem")).to_have_count(2)
    return f"{server}api/jobs/{job}/plan"


def made_seen(page, server, job):
    """Wait until the server has heard that the success screen of `job`, on the page, has been seen: the rip opens to
    its review after that, and to the success screen again before it."""
    deadline = time.monotonic() + 10
    while not live_jobs(server).get(job).made_seen:
        assert time.monotonic() < deadline, "the success screen wasn't said to be seen"
        page.wait_for_timeout(50)


def files_box(page):
    """Done's "Files" box: a row per file."""
    return page.locator("section", has=page.get_by_role("heading", name="Files", exact=True))


def shown_in_finder(page, shown, want):
    """Wait until the files shown in the Finder (by the stubbed `inputs.reveal`) are `want`."""
    deadline = time.monotonic() + 10
    while shown != want:
        assert time.monotonic() < deadline, shown
        page.wait_for_timeout(100)


AUDIO = "document.querySelector('audio[data-file]')"


@contextmanager
def preview_loaded(page, server):
    """Wait for the open rip's audio to arrive before checking what the player does with it."""
    job = page.url.split("/")[-1]
    audio = f"{server}api/jobs/{job}/audio?"
    with page.expect_response(lambda r: r.request.method == "GET" and r.url.startswith(audio)) as preview:
        yield
    assert preview.value.ok, preview.value.status
    assert preview.value.finished() is None


def cursor(button) -> str:
    """The pointer's shape over `button`, and over what's drawn in it."""
    over = button.evaluate("b => [b, ...b.querySelectorAll('*')].map((e) => getComputedStyle(e).cursor)")
    assert len(set(over)) == 1, over
    return over[0]


# Where the pointer can rest on no help balloon: the hairlines in the title bar, left of the name.
AWAY = (300, 18)


def notice_look(words) -> dict:
    """The notice (`Callout` in ui.tsx) these words are in, as it's drawn: its kind, whether it has hazard tape, the
    sign it has, and how many of its parts are filled with the accent."""
    return words.evaluate("""(w) => {
        const box = w.closest('[data-notice]'), parts = [box, ...box.querySelectorAll('*')];
        const probe = document.createElement('i');
        probe.style.color = 'var(--accent)';
        box.append(probe);
        const accent = getComputedStyle(probe).color;
        probe.remove();
        return { kind: box.dataset.notice, tape: !!box.querySelector('.tape'),
                 sign: box.querySelector('[data-sign]')?.dataset.sign ?? null,
                 orange: parts.filter((e) => getComputedStyle(e).backgroundColor === accent).length }; }""")


def tail_at(page) -> float:
    """Where the showing help balloon's tail points, across the window (px): its tip is the tail's left edge."""
    return page.get_by_role("tooltip").locator("svg").bounding_box()["x"]


def analysis_held(monkeypatch) -> threading.Event:
    """ID tracks held at its start until the event is set (or a minute has gone by, should the test fail first), so
    that what the page shows while it runs is there to be seen. Not held, on a slow machine the whole ID can be over
    before the page has shown it under way."""
    from leadertape import events
    from leadertape.rip import pipeline
    go_on = threading.Event()
    analyse = pipeline.analyse

    def held(*a, **k):
        deadline = time.monotonic() + 60
        while not go_on.wait(0.05) and time.monotonic() < deadline:
            events.checkpoint()
        return analyse(*a, **k)

    monkeypatch.setattr(pipeline, "analyse", held)
    return go_on


def held_at(monkeypatch, module, name: str) -> threading.Event:
    """ID tracks held where it calls `module.name`, until the event is set (or a minute has gone by), as
    `analysis_held` holds it at its start."""
    from leadertape import events
    go_on = threading.Event()
    real = getattr(module, name)

    def held(*a, **k):
        deadline = time.monotonic() + 60
        while not go_on.wait(0.05) and time.monotonic() < deadline:
            events.checkpoint()
        return real(*a, **k)

    monkeypatch.setattr(module, name, held)
    return go_on


@pytest.fixture
def own_folders(page, tmp_path, monkeypatch):
    """A server that isn't told its folders, as installed: they're the ones chosen in Settings, in a home folder of
    the test's own. (`page` first: Playwright looks for its browser in the real one.)"""
    home = tmp_path / "person"
    (home / "Music").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr("leadertape.paths._work", lambda: home / "Music" / "Leadertape")
    monkeypatch.setattr("leadertape.paths.recordings", lambda: home / "Music/Leadertape/Raw Recordings")
    monkeypatch.setattr("leadertape.paths.files", lambda: home / "Music/Leadertape/Processed Rips")
    app = create_app(home=tmp_path / "home", notify=False, services=lambda opts: offline(), fake_input={"file": None})
    for url in serve(app):
        yield url, home


@pytest.fixture
def fake_host_server(tmp_path):
    """`leadertape serve --fake-host`: the page with a pretend Mac app in place of the real one. No interface."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": None}, fake_host=True)
    yield from serve(app)


def record_phase(page, url) -> str:
    return page.request.get(url + "api/record").json()["phase"]


def until_phase(page, url, phases: tuple[str, ...], timeout: float) -> None:
    """Until the recorder is at one of `phases`."""
    deadline = time.monotonic() + timeout
    while (phase := record_phase(page, url)) not in phases:
        assert time.monotonic() < deadline, f"the recorder is still {phase}"
        time.sleep(0.1)


def until_listening(page, url) -> None:
    """Until the recorder listens to the interface, for as long as the app lets it take to start (STARTS): what the page
    then does is looked at from there, in the time anything on it has."""
    until_phase(page, url, ("checking",), READY_S)


def until_idle(page, url, timeout: float) -> None:
    """Until the recorder is idle, nothing listening and nothing recording: told to stop within `timeout` s, as leaving
    a page that listens does, and then stopped, for as long as the app lets it take to (STOP_S; past that it's killed)."""
    until_phase(page, url, ("stopping", "idle"), timeout)
    until_phase(page, url, ("idle",), STOP_S)


@pytest.fixture
def fake_host_rip_server(offline_rip, tmp_path):
    """`leadertape serve --fake-host`, with the test recording in its Recordings folder, as `server` has it."""
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / RECORDING)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": None}, fake_host=True)
    yield from serve(app)


@pytest.fixture
def fake_host_folders_server(tmp_path):
    """`leadertape serve --fake-host` with no folders given, so Settings › Files & Output has its fields."""
    app = create_app(home=tmp_path / "home", services=lambda opts: offline(), fake_input={"file": None}, fake_host=True)
    yield from serve(app)


def let_go(page, on, x, y):
    """Take what the mouse is dragging, which is on `on`, to (x, y) and let go of it there, with nothing drawn between the two:
    as on a busy Mac."""
    on.evaluate("""(el, [x, y]) => {
      for (const type of ["pointermove", "pointerup"])
        el.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: x, clientY: y, button: 0 }));
    }""", [x, y])
    page.mouse.up()


def host_calls(page, *names):
    """What the page has told the pretend app, in order: the messages named, or every one."""
    return [c for c in page.evaluate("window.leadertapeHostCalls") if not names or c["name"] in names]


def host_told(page, name, args=None):
    """Wait until the page has told the pretend app `name` (with `args`, if given)."""
    page.wait_for_function("""([name, args]) => window.leadertapeHostCalls.some((c) => c.name === name
        && (args === null || JSON.stringify(c.args) === JSON.stringify(args)))""", arg=[name, args], timeout=5_000)


def host_send(page, name, **detail):
    """Send the page one of the app's events, as the app would."""
    page.evaluate("([name, detail]) => window.leadertapeHost.send(name, detail)", [name, detail])


def their_recording(offline_rip, tmp_path, name="TEST side A.aif") -> Path:
    """The test recording, as a file of the person's own, outside the Recordings folder."""
    rec, _ = offline_rip
    folder = tmp_path / "TEST theirs"
    folder.mkdir(exist_ok=True)
    return Path(shutil.copy(rec, folder / name))


FLOURISHES = ("ripple", "burst", "groove", "pinwheel", "sparks",
              "shutter", "rosette", "patch-bay", "encore", "bloom", "stereo")

# Each flourish asked for (Paper.tsx's `flourish` events), with when.
FLOURISHES_ASKED = """window.flourishes = [];
window.addEventListener("flourish", (e) => window.flourishes.push({ ...e.detail, at: performance.now() }));"""
ASKED = "() => window.flourishes.filter((f) => f.kind)"
