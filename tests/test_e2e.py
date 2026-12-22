"""The web page in a real (headless) browser, on a synthetic recording, offline (no catalogs).

Screenshots of each screen, light and dark, at two window sizes, go to $LEADERTAPE_SHOTS if set.
What a failed test saw (a screenshot of each page, the console, a trace) goes to $LEADERTAPE_FAILURES if set,
or to failed/ in $LEADERTAPE_SHOTS.

The browser is WebKit, the engine of Safari and of the Mac app's window. $LEADERTAPE_E2E_BROWSER names another, by hand
(`chromium`, once Playwright has installed it): no check runs in one.

A test marked `looks(FILE, …)` checks how something looks or moves, or that playback never stands still, not what
Leadertape does. They all run on main and in a plain `pytest`; on a pull request, only those whose files (in web/src)
it changes, or that it changes themselves (conftest.py, LEADERTAPE_CHANGED_SINCE).
"""

import contextlib
import json
import os
import re
import shutil
import signal
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from leadertape.server.app import STATIC, create_app
from leadertape.server.recorder import READY_S

from conftest import make_recording, offline, stop_jobs

playwright = pytest.importorskip("playwright.sync_api", reason="Playwright isn't installed: pip install -e '.[dev]'")
# conftest.py builds the page before the run, and says here why it couldn't (no Node, a failed build). The tests
# skip then, rather than run against an older page left in static/.
page_problem = os.environ.get("LEADERTAPE_PAGE_PROBLEM") or (not (STATIC / "index.html").exists() and "the page isn't built")
pytestmark = pytest.mark.skipif(bool(page_problem), reason=page_problem or "")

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
def browser():
    """A browser for each test, on a Playwright of its own, so nothing of one test's can reach the next. (One
    shared by a worker's tests was tried. An answer that came late for one test's page, closed by then, arrived
    during the next test and ended Playwright's loop there.) Started and stopped here, on the thread the tests run
    on, as Playwright's sync API must be. If the loop has died, they aren't asked to close, which would wait for
    ever: the driver's process is stopped instead, and the browser goes with it."""
    pw = playwright.sync_playwright().start()
    try:
        yield getattr(pw, ENGINE).launch()
    finally:
        if still_running(pw):
            pw.stop()                              # closes the browser too
        else:
            try:
                os.kill(pw._impl_obj._connection._transport._proc.pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001  (Playwright's insides, which may change: it goes when the run ends)
                pass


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

    def make(**options):
        context = browser.new_context(**options)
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


served = {}        # each server's app, by its address, for a test that puts a rip where no button can


def live_jobs(server):
    """The rips of the server at `server` (an address `serve` gave), as the server has them."""
    return served[server].state.jobs


def serve(app):
    # Port 0: the system picks a free port as uvicorn binds it, so no other worker can take it in between.
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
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


@pytest.fixture
def unplugged_server(tmp_path):
    """A server whose recorder's input stops sending anything 10 s into the take, as when it's unplugged."""
    import subprocess
    import takes as T
    take = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=T.take(T.up(3), *T.side(music_secs=30)).astype("float32").tobytes(),
                   check=True)
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": str(take), "speed": 6, "stall_at": 10.0})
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


def canvas_inks(page):
    """For each canvas, whether it has a pixel in light mode's ink and one in dark mode's."""
    return page.evaluate(INKS, [LIGHT_INK, DARK_INK])


def two_lines(choice, *fields) -> bool:
    """Loudness's fields, together on one line, under the level choice."""
    top = choice.bounding_box()
    ys = {round(f.bounding_box()["y"]) for f in fields}
    return len(ys) == 1 and ys.pop() >= top["y"] + top["height"]


RECORDING = "TEST 1-Audio 0001 [2026-12-03 121950].aif"          # the recording in `server`'s Recordings folder
WAITING_FOR_RIP = "Waiting for the rip before it to finish…"    # a rip waiting its turn behind another (Files.tsx)


def choose(page, path) -> None:
    """New rip's “Choose a file”, and `path` chosen in the file dialog."""
    with page.expect_file_chooser() as dialog:
        page.get_by_role("button", name="Choose a file").click()
    dialog.value.set_files(path)


def until(page, server, job: str, status: str, timeout: float) -> None:
    """Wait, asking the API, until the rip is `status`. A rip that fails or stops on the way fails the test there."""
    deadline = time.monotonic() + timeout
    while (now := page.request.get(f"{server}api/jobs/{job}").json())["status"] != status:
        assert now["status"] not in ("failed", "cancelled", "interrupted"), now
        assert time.monotonic() < deadline, f"the rip is still {now['status']}, not {status}"
        page.wait_for_timeout(100)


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


def files_box(page):
    """Done's "Files" box: a row per file."""
    return page.locator("section", has=page.get_by_role("heading", name="Files", exact=True))


def test_rip_in_the_browser(server, tmp_path, page):
    """The whole way, by clicking: a recording ripped, its release info given, ID tracks, Make MP3s, the MP3s made.
    The tests after this one go through each part in detail, each starting where it needs to (got to by the API)."""
    from playwright.sync_api import expect
    page.goto(server)
    choose(page, tmp_path / "inbox" / RECORDING)              # (already in the Recordings folder: that one is used)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/tracklist") and r.request.method == "PUT"):
        page.get_by_label("Release info").fill(PAGE)
    page.get_by_role("button", name="ID tracks", exact=True).click()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    # The release's track that isn't on the recording is listed under it too, as not recorded.
    missing = page.locator('[data-tip="Not on the recording"]')
    expect(missing).to_have_count(1)
    expect(missing).to_contain_text(re.compile(r"Longer One.*2:40.*No"))
    box = missing.bounding_box()
    x = box["x"] + box["width"] * 0.6
    page.mouse.move(x, box["y"] + box["height"] / 2)
    expect(page.get_by_role("tooltip")).to_have_text("Not on the recording")
    assert abs(tail_at(page) - x) <= 2                          # under the pointer, not at the row's start
    page.mouse.move(*AWAY)
    page.get_by_role("button", name="Make MP3s").click()
    expect(files_box(page).get_by_text("TEST Artist - First.mp3")).to_be_visible(timeout=120_000)
    # Where they are is the way there: the folder line, not a "Show in Finder" button.
    expect(files_box(page).get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))).to_be_visible()
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)


def test_a_recording_is_copied_in_and_its_cue_sheet_goes_beside_it_in_the_browser(server, tmp_path, page):
    """New rip says where a file's copied to; the cue sheet, turned on in the review, goes beside that copy, and the
    page says so once the files are made. Deleting says what goes to the Trash: the copy does, a recording that was
    in the folder already doesn't."""
    from playwright.sync_api import expect
    recordings = tmp_path / "inbox"
    dropped = make_recording(tmp_path / "TEST side A.aif", ((1, 0.0005, 0), (35, 0.3, 247), (3, 0.0005, 0),
                                                            (20, 0.3, 370), (2, 0.0005, 0)))
    in_words = " › ".join(recordings.parts[1:])                      # (not in the home folder: the whole path)
    page.goto(server)
    expect(page.get_by_text(f"The file is copied into {in_words} and opens as a rip.")).to_be_visible()
    shoot(page, "f2-1-new-rip")
    page.get_by_label("Release info").fill(PAGE)
    choose(page, dropped)
    expect(in_review(page)).to_be_visible(timeout=60_000)
    assert (recordings / dropped.name).read_bytes() == dropped.read_bytes() and dropped.exists()

    page.get_by_role("switch", name="Cue sheet beside the recording").click()
    expect(page.get_by_text("Beside the recording, named after it.")).to_be_visible()
    shoot(page, "f2-2-cue-sheet")
    page.get_by_role("button", name="Make MP3s").click()
    expect(files_box(page).get_by_text("TEST Artist - First.mp3")).to_be_visible(timeout=120_000)
    expect(files_box(page).get_by_text(f"// cue sheet in {in_words}")).to_be_visible()
    shoot(page, "f2-3-done")
    assert sorted(p.name for p in recordings.iterdir()) == sorted(
        [RECORDING, dropped.name, "TEST side A.cue", "TEST side A - splits.json"])
    assert not list((tmp_path / "out").rglob("*.flac"))

    found(page, server)                                              # a rip of the one there already
    page.goto(server + "#/rips")
    rips = page.locator("section", has=page.get_by_role("heading", name="Rips", exact=True)).get_by_role("listitem")
    expect(rips).to_have_count(2)
    ask = page.get_by_role("dialog", name="Delete rip")
    for n, says in ((0, "The rip goes to the Trash. Your recording stays where it is."),
                    (1, "The rip and its recording go to the Trash.")):
        rips.nth(n).hover()
        rips.nth(n).get_by_role("button", name=re.compile("^Delete ")).click()
        expect(ask).to_contain_text(f"? {says} Any files made stay where they are.")
        shoot(page, f"f2-{4 + n}-delete-asks")
        ask.get_by_role("button", name="Cancel").click()


def test_the_tracklist_box_on_new_rip_in_the_browser(server, tmp_path, page):
    """New rip's two steps: the recording (made now, or a file) and its release info, for either. What the box reads
    from a .txt chosen, what it can't read, and its guide."""
    from playwright.sync_api import expect
    page.goto(server)

    # New rip: Record, or a file; then the release info. Empty, the box shows the three ways to give it.
    expect(page.get_by_role("heading", name="Recording // make one now, or use one you already have")).to_be_visible()
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    expect(page.get_by_text("Drop a recording you already have")).to_be_visible()
    expect(page.get_by_text("WAV, AIFF, FLAC or MP3. One at a time: each is a rip of its own.")).to_be_visible()
    expect(page.get_by_role("heading", name="Release info // Tell us what's in your recording")).to_be_visible()
    expect(page.get_by_text("A search", exact=True)).to_be_visible()
    expect(page.get_by_text("e.g. https://octoocta.bandcamp.com/album/resonant-body", exact=True)).to_be_visible()
    expect(page.get_by_text(re.compile(r"^e\.g\.\s+DJ Koze – Pick Up\s+A\s+Pick Up \(12\" Extended Disco Version\)\s+10:01"))).to_be_visible()
    expect(page.get_by_text(re.compile(
        r"^By default, makes MP3 \(320 kbps\) with no cleanup applied and peaks at −1 dB, in .+ › out\."))).to_be_visible()
    expect(page.get_by_text("At “Stop”, the rip asks for its release info.")).to_be_visible()
    shoot(page, "1-home-empty")
    # A .txt chosen (or dropped) goes in the box; filled, the box shows what it read and the tracks it lists.
    choose(page, tmp_path / "TEST tracklist.txt")
    box = page.get_by_label("Release info")
    expect(box).to_have_value(PAGE)
    expect(page.get_by_text("TEST EP", exact=True)).to_be_visible()                  # the release, in parts
    expect(page.get_by_text("TEST Artist", exact=True)).to_be_visible()
    expect(page.get_by_text("TEST Label // TEST001", exact=True)).to_be_visible()
    whole = "read as 3 tracks (the whole release; the recording shows which are on it)"
    expect(page.get_by_text(whole)).to_be_visible()
    expect(page.get_by_role("list", name="Tracks").get_by_role("listitem")).to_have_text(
        [re.compile(r"A1\s*First\s*0:35"), re.compile(r"A2\s*Longer One\s*2:40"), re.compile(r"B1\s*Second\s*0:20")])
    expect(page.get_by_text("A search", exact=True)).to_be_hidden()
    expect(page.get_by_text("When recording stops, the app will ID the tracks.")).to_be_visible()
    shoot(page, "1-home")
    # What it can't read, it says what to add.
    box.fill("1. First\n2. Second")
    expect(page.get_by_text("Line 1 has no artist")).to_be_visible()
    box.fill("https://www.discogs.com/release/123-TEST")
    link = page.get_by_text("Discogs release 123: the whole release; the recording shows which tracks are on it")
    expect(link).to_be_visible()
    # With no tracks listed, the line has the box's whole width (not the left of two columns), so it's on one line.
    assert abs(link.locator("..").bounding_box()["width"] - box.bounding_box()["width"]) <= 1
    assert link.evaluate("(el) => el.getClientRects().length") == 1
    box.fill("Artsit: TEST Artist\nAlbum: TEST EP\n\nA1  First  1:00\nA2  Second  0:45")
    expect(page.get_by_text("read as 2 tracks", exact=True)).to_be_visible()
    expect(page.get_by_text("TEST EP", exact=True)).to_be_visible()
    expect(page.get_by_text("TEST Artist", exact=True)).to_be_visible()
    expect(page.get_by_text("Read “Artsit” as Artist.")).to_be_visible()
    shoot(page, "1b-home-text")

    # By "Typed out", the guide to what Leadertape reads, in a modal over the page.
    box.fill("")
    page.get_by_role("button", name="Format", exact=True).click()
    guide = page.get_by_role("dialog", name="Release Info input")
    expect(guide.get_by_role("heading", name="Lines you can add")).to_be_visible()
    expect(guide.get_by_text("Tracks: A1, B2")).to_be_visible()
    shoot(page, "1b2-home-tracklist-guide")
    page.keyboard.press("Escape")
    expect(guide).to_be_hidden()
    expect(page.get_by_role("button", name="Format", exact=True)).to_be_focused()


@pytest.mark.cold_cache
def test_a_rip_with_no_tracklist_asks_what_it_was_in_the_browser(server, tmp_path, page, monkeypatch):
    """Ripped with the box empty, the rip asks for its tracklist, keeps it as it's typed, and finds the tracks.
    (Its cache starts empty, so that "Analysing the audio" is there to be seen.)"""
    from playwright.sync_api import expect
    page.goto(server)
    # A recording ripped with the box empty is a rip at once, asking what it was.
    choose(page, tmp_path / "inbox" / RECORDING)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    expect(page.get_by_role("main").get_by_text("Needs release info")).to_be_visible()
    stages = page.get_by_role("list", name="Stages")
    expect(stages.locator("[aria-current=step]")).to_have_text("Release info")
    expect(stages).not_to_contain_text("Record")                 # not recorded here
    # The recording, whole, in its own box: how long and what it is, and its waveform, which plays.
    recording = page.locator("section", has=page.get_by_role("heading", name="Recording", exact=True))
    expect(recording.get_by_role("heading")).to_have_text("Recording")
    expect(recording).to_contain_text(re.compile(r"1:01 // [\d.]+ kHz"))
    page.wait_for_function(f"(inks) => ({INKS})(inks).some((c) => c.light)", arg=[LIGHT_INK, DARK_INK], polling=100,
                           timeout=15_000)
    with page.expect_response(lambda r: "/audio?" in r.url and r.ok):
        recording.get_by_role("button", name="Play").click()
    expect(recording.get_by_role("button", name="Pause")).to_be_visible(timeout=15_000)
    recording.get_by_role("button", name="Pause").click()
    find = page.get_by_role("button", name="ID tracks", exact=True)
    expect(find).to_be_disabled()
    expect(page.get_by_text("Search for the release first, or paste its link, or type its tracks.")).to_be_visible()
    expect(page.get_by_role("button", name="Start again")).to_have_count(0)      # not recorded here: Delete instead
    expect(page.get_by_role("button", name="Delete rip")).to_be_visible()
    # What "ID tracks" does is said under the box, at its left, as New rip says what's made.
    what = page.get_by_text("“ID tracks” works out where each track starts and ends, and names the files.", exact=True)
    info = page.get_by_label("Release info").bounding_box()
    at = what.bounding_box()
    assert at["y"] > info["y"] + info["height"] and abs(at["x"] - info["x"]) < 40
    shoot(page, "1c-needs-release-info")
    # Delete rip asks first; Esc leaves the rip as it is.
    page.get_by_role("button", name="Delete rip").click()
    expect(page.get_by_role("dialog", name="Delete rip")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog", name="Delete rip")).to_be_hidden()
    expect(find).to_be_disabled()                                              # still the rip's page
    box = page.get_by_label("Release info")
    box.fill("1. First\n2. Second")
    expect(page.get_by_text("Line 1 has no artist")).to_be_visible()
    expect(page.get_by_text("Nothing starts until the release info reads cleanly.")).to_be_visible()
    expect(find).to_be_disabled()
    # A name on its own: it asks whether it's the artist or the album, showing the tracks as read so far.
    box.fill("TEST Name\nA1 First 0:35\nB1 Second 0:20")
    question = page.get_by_text("Is “TEST Name” the artist or the album?")
    expect(question).to_be_visible()
    expect(page.get_by_role("list", name="Tracks").get_by_role("listitem")).to_have_count(2)
    expect(find).to_be_disabled()
    expect(page.get_by_role("button", name="The album")).to_have_count(0)      # the tracks name no artist
    shoot(page, "1c2-release-info-asks")
    page.get_by_role("button", name="The artist").click()
    expect(box).to_have_value("Artist: TEST Name\nA1 First 0:35\nB1 Second 0:20")
    expect(question).to_be_hidden()
    expect(page.get_by_text("read as 2 tracks", exact=True)).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/tracklist") and r.request.method == "PUT"):
        box.fill(PAGE)                                            # saved a moment after it's typed
    expect(find).to_be_enabled()
    shoot(page, "1c-what-was-it")
    page.reload()                                                 # kept on the rip as it's typed
    expect(page.get_by_label("Release info")).to_have_value(PAGE)
    go_on = analysis_held(monkeypatch)
    page.get_by_role("button", name="ID tracks", exact=True).click()

    expect(page.get_by_text("Analysing the audio")).to_be_visible()
    go_on.set()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    expect(page.get_by_text("TEST Artist – TEST EP").first).to_be_visible()
    shoot(page, "2-review")


def test_cancel_while_waiting_to_id_in_the_browser(record_server, tmp_path, page):
    """While a record plays, a rip with its release info waits its turn: its page shows its recording and what
    it's waiting for. Cancel puts it back as it was before “ID tracks”, its release info kept, ready to start
    again."""
    from playwright.sync_api import expect
    html = page.request.get(record_server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(record_server + "api/record", headers=headers,
                          data={"device": "Test input", "hostapi": "Test"})
    assert r.ok, r.text()
    try:
        shutil.copy(tmp_path / "take.wav", tmp_path / "inbox" / "TEST other.wav")
        r = page.request.post(record_server + "api/jobs", headers=headers,
                              data={"recording": "TEST other.wav", "tracklist_text": PAGE})
        assert r.ok, r.text()
        job = r.json()["id"]
        assert r.json()["status"] == "queued"
        page.goto(f"{record_server}#/rip/{job}")
        expect(page.get_by_role("main").get_by_text("Waiting", exact=True).first).to_be_visible()
        expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
        # A warning: held up by the recording, and why (the amber Callout, found by its words: it has no role).
        expect(page.get_by_text("Waiting for the recording to stop", exact=True)).to_be_visible()
        expect(page.get_by_text("Nothing else runs while a record plays. “ID tracks” starts by itself when the "
                                "recording stops.", exact=True)).to_be_visible()
        expect(page.get_by_text(WAITING_FOR_RIP)).to_have_count(0)
        shoot(page, "1d-waiting")
        page.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("main").get_by_text("Recorded", exact=True)).to_be_visible()
        assert page.request.get(f"{record_server}api/jobs/{job}").json()["status"] == "recorded"
        expect(page.get_by_label("Release info")).to_have_value(PAGE)
        expect(page.get_by_role("button", name="ID tracks", exact=True)).to_be_enabled()
        shoot(page, "1e-recorded")
    finally:
        page.request.post(record_server + "api/record/discard", headers=headers)
        until_idle(page, record_server, 10)


def test_a_rip_waiting_for_the_rip_before_it_in_the_browser(server, tmp_path, page, monkeypatch):
    """A rip waiting its turn behind another rip is ordinary queueing, not a warning: its page says so in plain
    words, and that “ID tracks” starts by itself once it's done."""
    from playwright.sync_api import expect
    go_on = analysis_held(monkeypatch)
    try:
        token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
        headers = {"x-leadertape-token": token}
        r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text": PAGE})
        assert r.ok, r.text()
        shutil.copy(tmp_path / "inbox" / RECORDING, tmp_path / "inbox" / "TEST other.aif")
        r = page.request.post(server + "api/jobs", headers=headers,
                              data={"recording": "TEST other.aif", "tracklist_text": PAGE})
        assert r.ok, r.text()
        job = r.json()["id"]
        assert r.json()["status"] == "queued"
        page.goto(f"{server}#/rip/{job}")
        expect(page.get_by_text(WAITING_FOR_RIP)).to_be_visible()
        expect(page.get_by_text("“ID tracks” starts by itself once it's done.", exact=True)).to_be_visible()
        expect(page.get_by_text("Waiting for the recording to stop")).to_have_count(0)
        shoot(page, "1d2-waiting-for-the-rip-before")
        go_on.set()
        expect(page.get_by_text(WAITING_FOR_RIP)).to_be_hidden(timeout=60_000)
        until(page, server, job, "review", timeout=60)
    finally:
        go_on.set()


def test_a_make_waiting_for_the_recording_in_the_browser(server, page, monkeypatch):
    """Make MP3s pressed while a record plays: the "Making files" box warns that the make waits for the recording
    to stop, in place of its line under the bar and above the tracks. The warning goes by itself once the recording
    stops and the make starts. (The Trash is macOS's: the take thrown away is deleted.)"""
    from playwright.sync_api import expect
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    job, headers = found(page, server)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    r = page.request.post(server + "api/record", headers=headers, data={"device": "Test input", "hostapi": "Test"})
    assert r.ok, r.text()
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    title = making.get_by_text("Waiting for the recording to stop", exact=True)
    try:
        page.get_by_role("button", name="Make MP3s").click()
        expect(making.get_by_text("waiting", exact=True)).to_be_visible(timeout=10_000)
        # A warning: held up by the recording, and why (the amber Callout, found by its words: it has no role).
        expect(title).to_be_visible()
        expect(making.get_by_text("Nothing else runs while a record plays. Making the files starts by itself when "
                                  "the recording stops.", exact=True)).to_be_visible()
        expect(making.get_by_text(WAITING_FOR_RIP)).to_have_count(0)
        tracks = making.get_by_role("listitem")
        expect(tracks).to_have_count(2)
        assert title.bounding_box()["y"] < tracks.first.bounding_box()["y"]       # above the tracks
        shoot(page, "3x-waiting-for-the-recording")
    finally:
        page.request.post(server + "api/record/discard", headers=headers)
        until_idle(page, server, 10)
    expect(title).to_be_hidden(timeout=10_000)
    until(page, server, job, "done", timeout=120)


def test_a_rip_in_review_once_the_cache_is_emptied_in_the_browser(server, tmp_path, page):
    """macOS may empty ~/Library/Caches, and a Mac set up from a backup has none: a rip in review draws its waveform
    again, and takes a typed start. With its recording gone too, a typed start is refused and said, and the field
    goes back to what the rip has."""
    from playwright.sync_api import expect
    from leadertape import paths
    job, _ = found(page, server)
    plan_url = f"{server}api/jobs/{job}/plan"
    shutil.rmtree(paths.cache())
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    expect(page.get_by_label(re.compile("^Zoomed view"))).to_be_visible()      # drawn again

    before = page.request.get(plan_url).json()["tracks"][1]["starts_at"]
    page.get_by_role("button", name="Track 2: Second").click()
    start = page.get_by_label("Start", exact=True)
    typed = f"{int((before + 0.5) // 60)}:{(before + 0.5) % 60:06.3f}"
    start.fill(typed)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url) as answer:
        start.press("Enter")
    assert answer.value.ok
    assert page.request.get(plan_url).json()["tracks"][1]["starts_at"] == pytest.approx(before + 0.5, abs=0.002)
    row = page.locator("#track-1")
    expect(row.get_by_text("Set by hand", exact=True)).to_be_visible()

    shutil.rmtree(paths.cache())
    (tmp_path / "inbox" / RECORDING).unlink()
    start.fill(f"{int((before + 1) // 60)}:{(before + 1) % 60:06.3f}")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url) as answer:
        start.press("Enter")
    assert answer.value.status == 400
    expect(page.get_by_role("alert")).to_have_text(f"Can't find “{RECORDING}”.")
    expect(start).to_have_value(typed)                     # what the rip has, not what was typed
    assert page.request.get(plan_url).json()["tracks"][1]["starts_at"] == pytest.approx(before + 0.5, abs=0.002)


def test_review_by_keyboard_in_the_browser(server, page):
    """The canvases follow the system into dark; Play and Space; a nudge and ⌘Z, also before the nudge is sent and
    while its save is on its way; J and K go through the in and out points."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    first = lambda: page.request.get(plan_url).json()["tracks"][0]
    before = first()["starts_at"]

    # The canvases draw in the page's colours, so they redraw when the system goes dark with the page open.
    # (Opened on a rip already found, the waveform is drawn once its peaks arrive: wait for that first.)
    page.wait_for_function(f"(inks) => ({INKS})(inks).some((c) => c.light)", arg=[LIGHT_INK, DARK_INK], polling=100,
                           timeout=10_000)
    drawn = [c for c in canvas_inks(page) if c["light"]]
    assert drawn and not any(c["dark"] for c in drawn)
    page.emulate_media(color_scheme="dark")
    redrawn = lambda: all(c["dark"] and not c["light"] for c in canvas_inks(page) if c["light"] or c["dark"])
    page.wait_for_function(f"""(inks) => ({INKS})(inks).filter((c) => c.light || c.dark).every((c) => c.dark && !c.light)""",
                           arg=[LIGHT_INK, DARK_INK], polling=100, timeout=5_000)
    assert redrawn()
    page.emulate_media(color_scheme="light")

    # With no track change to check, it opens on the first track's in point, 20 seconds around it and
    # selected: play there, nudge it with the keyboard, then undo the nudge.
    expect(page.locator('[data-tip="Seconds in view"]')).to_have_text("20s")
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    page.keyboard.press("Shift+ArrowLeft")
    # After ⌘Z, wait for the undo's answer, then for the title bar to show there's nothing left to undo (the
    # recording's length and rate again, in place of "Saved · Undo with ⌘Z"). (The title bar alone can't say the
    # undo is done: "Saved · Undo with ⌘Z" goes while a slow save says "Saving", and the page can redraw the bar
    # with the history empty while the undo is still on its way.)
    saved = page.get_by_text("Saved · Undo with ⌘Z")
    idle = page.get_by_text(re.compile(r"^\d+:\d\d // [\d.]+ kHz$"))
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    answered = 20_000 if ON_A_RUNNER else 5_000          # how long a save or an undo may take to be answered

    def undo(timeout):
        with page.expect_response(is_edit, timeout=timeout) as answer:
            page.keyboard.press("Meta+z")
        answer.value.finished()
        expect(idle).to_be_visible(timeout=timeout)

    expect(saved).to_be_visible(timeout=10_000)
    assert first()["starts_at"] == pytest.approx(before - 0.1, abs=0.002) and first()["start_set"]
    undo(10_000)
    assert first()["starts_at"] == pytest.approx(before, abs=0.002) and not first()["start_set"]

    # ⌘Z straight after a nudge, before it has been sent to be saved, takes the nudge back: nothing is saved.
    edits = []
    sent = lambda r: r.method == "PATCH" and r.url == plan_url
    page.on("request", lambda r: edits.append(r) if sent(r) else None)
    page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Meta+z")
    page.wait_for_timeout(1_000)                        # a nudge is sent half a second after the last one
    assert not edits and not first()["start_set"]
    expect(idle).to_be_visible()

    # And ⌘Z while the save is on its way waits for its answer, then undoes it. Saves are held up here so
    # that the ⌘Z is sure to come first.
    page.evaluate("""() => {
        const real = window.fetch;
        window.unhurried = () => { window.fetch = real; };
        window.fetch = async (...args) => {
            const answer = await real(...args);
            if (args[1]?.method === "PATCH") await new Promise((later) => setTimeout(later, 400));
            return answer;
        };
    }""")
    with page.expect_response(is_edit, timeout=answered):
        page.keyboard.press("Shift+ArrowLeft")
    assert first()["start_set"]                         # the server has it, and the page doesn't know yet
    undo(answered)
    assert len(edits) == 2
    page.evaluate("() => window.unhurried()")
    assert first()["starts_at"] == pytest.approx(before, abs=0.002) and not first()["start_set"]

    # J and K go through the in and out points in order: track 1's out point, track 2's in point, then back
    # (and no further back than track 1's in point). Each is nudged, to see it's the one selected, and undone.
    tracks = lambda: page.request.get(plan_url).json()["tracks"]

    def nudged(key, track, edge):
        page.keyboard.press(key)
        page.keyboard.press("Shift+ArrowRight" if edge == "start" else "Shift+ArrowLeft")
        expect(saved).to_be_visible(timeout=answered)
        got = tracks()
        assert got[track][f"{edge}_set"], (key, track, edge)
        assert sum(t["start_set"] + t["end_set"] for t in got) == 1          # that one only
        undo(answered)
        assert not any(t["start_set"] or t["end_set"] for t in tracks())

    nudged("k", 0, "end")
    nudged("k", 1, "start")
    nudged("j", 0, "end")
    page.keyboard.press("j")
    nudged("j", 0, "start")


def test_cleanup_in_the_browser(server, page):
    """Click repair and what it removes, hiss reduction, and a switch of what to hear while a stretch is loading."""
    from playwright.sync_api import expect
    analysed(page, server)
    # Cleanup: with none yet there's only the original to hear; turn on click repair, hear what it
    # removes, then add hiss reduction.
    removed = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Removed")
    expect(removed).to_be_disabled()
    pick(page, page.get_by_role("combobox", name="Click repair"), "Normal")
    expect(removed).to_be_enabled(timeout=10_000)
    removed.click()
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=30_000)
    page.keyboard.press("Space")
    hiss = page.get_by_role("combobox", name="Hiss reduction")
    pick(page, hiss, "6 dB")
    expect(hiss).to_have_text("6 dB", timeout=10_000)
    # Switching while a stretch is still loading plays the one asked for last, not the one loading.
    what = page.get_by_role("radiogroup", name="What to hear")
    what.get_by_role("radio", name="Original").click()
    held = []
    cleaned = lambda url: "/audio?" in url and "variant=cleaned" in url
    page.route(cleaned, lambda route: held.append(route))
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    what.get_by_role("radio", name="Cleaned").click()
    page.wait_for_function("() => document.body.textContent.includes('Cleaning this stretch')", timeout=5_000)
    with page.expect_request(lambda r: "/audio?" in r.url and "variant=original" in r.url, timeout=5_000):
        what.get_by_role("radio", name="Original").click()
    page.unroute(cleaned)
    for route in held:
        try:
            route.continue_()
        except Exception:  # noqa: BLE001  (the page gave up on it)
            pass
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    expect(what.get_by_role("radio", name="Original")).to_have_attribute("aria-checked", "true")
    page.keyboard.press("Space")
    # Whether a track is cleaned is in the track, opened under its row.
    page.get_by_role("button", name="Track 1: First").click()
    expect(page.get_by_role("switch", name="Clean “First”")).to_have_attribute("aria-checked", "true")
    shoot(page, "2c-review-cleanup")


def test_the_wow_switch_in_the_browser(server, page):
    """Wow can't be turned on, and its switch says why, until a side wobbles enough to need it; its name says what it
    does, either way. Then it can, and with it alone on, Cleaned can be heard (the stretch with the wow corrected)."""
    from playwright.sync_api import expect
    from leadertape.wow import LAPS, WowReading
    plan_url = analysed(page, server)
    switch = page.get_by_role("switch", name="Wow", exact=True)
    cleaned = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Cleaned")
    expect(switch).to_be_disabled()
    expect(switch.locator("..")).to_have_attribute("aria-description", "No side of this recording wobbles enough to need correction.")
    name = page.locator("[data-tip]", has_text=re.compile(r"^Wow$"))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects off-centre wow: "))
    expect(cleaned).to_be_disabled()
    # The TEST recording's tones are steady: the rip is given a side that wobbles ±1%, as if it had been measured.
    job_id = plan_url.split("/")[-2]
    jobs = live_jobs(server)
    plan = jobs.plan(job_id)
    plan.wow = [WowReading("", "33⅓", LAPS["33⅓"], [0.01] + [0.0] * 11, (0.0, plan.info["duration"]), (0.01, 0.01),
                           17.2, 20.0, True, True)]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    page.reload()
    expect(switch).to_be_enabled()
    expect(switch.locator("..")).to_have_attribute("aria-description", re.compile(r"^Corrects the wow on the record\."))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects off-centre wow: "))
    expect(switch).to_have_attribute("aria-checked", "false")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true", timeout=10_000)
    assert page.request.get(plan_url).json()["settings"]["wow"]["on"]
    expect(cleaned).to_be_enabled()
    cleaned.click()
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=30_000)
    page.keyboard.press("Space")
    # Switched off again, there's nothing but the original to hear.
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false", timeout=10_000)
    expect(cleaned).to_be_disabled()
    expect(page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Original")).to_have_attribute(
        "aria-checked", "true")


def test_the_speed_switch_in_the_browser(server, page):
    """Turntable speed can't be turned on, and its switch says why, with no locked groove measured; its name says what
    it does, either way. Given a reading 0.42% fast it can, and says by how much; and the thing to check that the
    reading makes leads to it."""
    from playwright.sync_api import expect
    from leadertape import speed as S
    plan_url = analysed(page, server)
    switch = page.get_by_role("switch", name="Turntable speed", exact=True)
    expect(switch).to_be_disabled()
    expect(switch.locator("..")).to_have_attribute("aria-description", re.compile(r"^No locked groove was recorded"))
    name = page.locator("[data-tip]", has_text=re.compile(r"^Turntable speed"))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects a turntable that ran a little fast or slow\. "))
    # The TEST recording has no locked groove: the rip is given a reading, as if one had been measured.
    job_id = plan_url.split("/")[-2]
    jobs = live_jobs(server)
    plan = jobs.plan(job_id)
    r = S.SpeedReading("", "33⅓", S.TURNS["33⅓"] / 1.0042, 1.0042, 12, 0.00001, (56.0, 58.0), "Second",
                       (0.0, plan.info["duration"]))
    plan.speed_readings = [r]
    plan.report.warn(S.warning(r), "speed")
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    page.reload()
    expect(switch).to_be_enabled()
    expect(page.get_by_text("Turntable speed (+0.42%)", exact=True)).to_be_visible()
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects a turntable that ran a little fast or slow\. "))
    expect(switch.locator("..")).to_have_attribute("aria-description",
                                                   "Makes each file 0.42% slower based on the measured turntable speed.")
    expect(page.get_by_text(re.compile(r"^The turntable ran 0\.42% fast at 33⅓ rpm"))).to_be_visible()
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true", timeout=10_000)
    assert page.request.get(plan_url).json()["settings"]["speed"]["on"]
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false", timeout=10_000)


@pytest.mark.looks("Cleanup.tsx", "Review.tsx", "Eq.tsx")
def test_the_cleanup_box_at_every_width_in_the_browser(server, page):
    """The Cleanup box is in the inspector, 300 px wide whatever the window: Loudness's fields stay inside it, on
    one line under the choice, and nothing in the inspector is wider than it, at each width. The box keeps its
    height and the EQ under it stays put, whichever volume is chosen."""
    from playwright.sync_api import expect
    analysed(page, server)
    cleanup = page.locator("#cleanup")
    inspector = page.get_by_role("complementary", name="Inspector")
    expect(cleanup).to_be_visible()
    # A quick save doesn't blink the waveform's title bar to "Saving" and back. (The chip `analysed` waits for can
    # come before the waveform's box, so the box is waited for too: the script needs its heading.)
    expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
    page.evaluate("""() => { window.barSaw = [];
      const bar = [...document.querySelectorAll('h2')].find((h) => h.textContent === 'Recording').parentElement;
      new MutationObserver(() => window.barSaw.push(bar.textContent)).observe(bar, { subtree: true, childList: true, characterData: true }); }""")
    volume = cleanup.get_by_role("combobox", name="Volume")
    # Where the EQ's box is in the inspector, however far the inspector is scrolled.
    eq_at = lambda: page.locator("#eq").evaluate(
        "(el) => el.getBoundingClientRect().top - el.closest('aside').getBoundingClientRect().top + el.closest('aside').scrollTop")
    widths, tall, eq_y = (1024, 1100, 1200, 1320, 1440, 1920), {}, {}
    for width in widths:
        resize(page, width)
        tall[width], eq_y[width] = cleanup.bounding_box()["height"], eq_at()
    pick(page, volume, "Loudness")
    lufs = cleanup.get_by_label("LUFS")
    expect(lufs).to_be_visible(timeout=10_000)
    assert not [t for t in page.evaluate("window.barSaw") if "Saving" in t]
    for width in widths:
        resize(page, width)
        assert inspector.bounding_box()["width"] == 300, width
        box, field = cleanup.bounding_box(), cleanup.get_by_label("Max limit dB").bounding_box()
        assert field["x"] + field["width"] <= box["x"] + box["width"], width
        assert two_lines(volume, lufs, cleanup.get_by_label("Max limit dB")), width
        assert inspector.evaluate("(el) => el.scrollWidth <= el.clientWidth"), width
        # Choosing Loudness doesn't move the page: the box is as tall, and the EQ where it was.
        assert box["height"] == tall[width] == tall[widths[0]], width
        assert eq_at() == eq_y[width], width
    page.set_viewport_size({"width": 1200, "height": 900})
    shoot(page, "2d-review-loudness")
    # Back to Peak −1 dB, the box is as it was at every width: the inspector is the same width at each.
    pick(page, volume, "Peak −1 dB")
    expect(lufs).to_be_hidden(timeout=10_000)
    for width in widths:
        resize(page, width)
        assert cleanup.bounding_box()["height"] == tall[width] == tall[widths[0]], width
        assert eq_at() == eq_y[width], width
    page.set_viewport_size({"width": 1200, "height": 900})


def test_the_output_box_and_a_corrected_title_in_the_browser(server, page):
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    making = lambda: page.request.get(plan_url).json()["making"]
    # Output, in the inspector, edited in place: one format, what goes with it, and what the names make.
    out = page.locator("#output")
    expect(out.get_by_text("Output", exact=True)).to_be_visible()
    fmt = out.get_by_role("combobox", name="Format")
    expect(fmt).to_have_text("MP3")
    expect(out).to_contain_text("Makes: MP3 (320 kbps)")
    expect(out).to_contain_text(re.compile(r"First file: .+ › out › TEST Artist - TEST EP › TEST Artist - First\.mp3"))
    back = out.get_by_role("button", name="Back to the defaults")
    expect(back).to_have_count(0)                    # at the defaults: nothing to go back to
    shoot(page, "2e-review-output")
    # Each choice is saved, and comes back in the plan: what it makes says so once it has.
    pick(page, fmt, "AIFF")
    expect(out).to_contain_text("Makes: AIFF (24-bit, the recording's rate)")
    expect(fmt).to_have_text("AIFF")
    expect(out).to_contain_text("TEST Artist - First.aiff")
    expect(back).to_be_visible()
    expect(out.get_by_role("combobox", name="Bit depth")).to_have_text("24-bit")
    assert making() == "AIFF (24-bit, the recording's rate)"
    mp3 = out.get_by_role("combobox", name="MP3 quality")
    expect(mp3).to_have_count(0)                     # only for MP3s
    shoot(page, "2f-review-output-open")
    pick(page, fmt, "MP3")
    pick(page, mp3, "192 kbps")
    expect(out).to_contain_text("Makes: MP3 (192 kbps)")
    expect(mp3).to_have_text("192 kbps")
    assert making() == "MP3 (192 kbps)"
    pick(page, mp3, "320 kbps")
    expect(out).to_contain_text("Makes: MP3 (320 kbps)")
    expect(mp3).to_have_text("320 kbps")
    expect(out.get_by_role("combobox", name="Bit depth")).to_have_count(0)
    expect(back).to_have_count(0)                    # back at the defaults by hand
    # Away from them again, and back with the button, which goes once it's there.
    pick(page, mp3, "V0")
    expect(back).to_be_visible()
    back.click()
    expect(mp3).to_have_text("320 kbps")
    assert making() == "MP3 (320 kbps)"
    expect(back).to_have_count(0)

    # Correct a title; the MP3 is named after it.
    page.get_by_role("button", name="Track 2: Second").click()
    page.get_by_label("Title").fill("Second (Edit)")
    page.get_by_label("Title").press("Enter")
    expect(page.get_by_text("edited")).to_be_visible(timeout=10_000)
    shoot(page, "2b-review-editing")


# How much a text stands out from the background behind it (WCAG's contrast ratio, 1 to 21), from their computed
# colours: [text, background] → ratio.
CONTRAST = """([text, back]) => {
    const rgb = (el, prop) => getComputedStyle(el)[prop].match(/[\\d.]+/g).slice(0, 3).map(Number);
    const lum = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
        .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
    const [a, b] = [lum(rgb(text, "color")), lum(rgb(back, "backgroundColor"))];
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}"""


def test_a_release_length_that_differs_reads_on_the_selected_row_in_the_browser(server, page):
    """A track much longer or shorter than the release says is in orange, in its Release column: on the row the
    review is on, which is ink (black in light mode, near white in dark), in the orange the page has for text on ink:
    dark mode's orange for text in light mode, light mode's in dark. As the track's number is when it has something
    to check. Light mode's reads as text does (4.5:1); dark mode's is the darkest orange the page has."""
    from playwright.sync_api import expect
    job, headers = found(page, server)
    first = page.request.get(f"{server}api/jobs/{job}/plan").json()["tracks"][0]
    r = page.request.patch(f"{server}api/jobs/{job}/plan", headers=headers,
                           data={"trims": {"0": {"end": round(first["starts_at"] + 20, 3)}}})     # 15 s short of 0:35
    assert r.ok, r.text()
    page.set_viewport_size({"width": 1320, "height": 840})          # wide enough for the Release column
    page.goto(f"{server}#/rip/{job}")
    row = page.get_by_role("button", name="Track 1: First")
    row.click()
    expect(row).to_have_attribute("aria-expanded", "true")
    release = row.get_by_text("0:35", exact=True)
    expect(release).to_be_visible()
    page.mouse.move(*AWAY)
    for scheme, colour, least in (("light", "rgb(255, 123, 71)", 4.5), ("dark", "rgb(214, 60, 0)", 3.9)):
        page.emulate_media(color_scheme=scheme)
        expect(release).to_have_css("color", colour)
        assert page.evaluate(CONTRAST, [release.element_handle(), row.element_handle()]) >= least, scheme
    page.emulate_media(color_scheme="light")


def test_eq_off_and_on_and_a_track_s_start_typed_in_the_browser(server, page):
    """The EQ's switch sends no EQ when off, and its bands again when on, even after a reload; a track's start typed
    in its row is set there, said to be set by hand, and Auto (that edge) or Revert (both) puts it back where
    Leadertape had it."""
    from playwright.sync_api import expect
    bands = {"bell_hz": 1000, "bell_db": 2, "high_shelf_hz": 9000, "high_shelf_db": -3}
    # Once the inspector's names have their example (asked for a moment after they're shown): the reload below
    # would cut that off, which WebKit reports as an error in the page.
    with page.expect_response(lambda r: r.url.endswith("/api/names/example")):
        plan_url = analysed(page, server, eq=bands)
    plan = lambda: page.request.get(plan_url).json()
    on = page.get_by_role("switch", name="EQ", exact=True)
    expect(on).to_have_attribute("aria-checked", "true")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        on.click()
    expect(on).to_have_attribute("aria-checked", "false")
    assert plan()["settings"]["eq"] is None
    page.reload()
    expect(in_review(page)).to_be_visible()
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        on.click()
    expect(on).to_have_attribute("aria-checked", "true")
    eq = plan()["settings"]["eq"]
    assert {k: eq[k] for k in bands} == bands

    # A start typed in the track's row; Revert takes it back.
    before = plan()["tracks"][1]["starts_at"]
    page.get_by_role("button", name="Track 2: Second").click()
    start = page.get_by_label("Start", exact=True)
    expect(start).to_have_value(re.compile(r"^\d+:\d\d\.\d{3}$"))
    start.fill(f"{int((before + 0.5) // 60)}:{(before + 0.5) % 60:06.3f}")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        start.press("Enter")
    track = plan()["tracks"][1]
    assert track["start_set"] and track["starts_at"] == pytest.approx(before + 0.5, abs=0.002)
    row = page.locator("#track-1")
    expect(row.get_by_text("Set by hand", exact=True)).to_be_visible()     # the start; the end is auto-detected
    expect(row.get_by_text("Auto-detected", exact=True)).to_be_visible()
    shoot(page, "2g-review-a-track-open")
    # Auto puts the one edge back on its own; Revert puts both back.
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        row.get_by_role("button", name="Start: back to auto-detected").click()
    expect(row.get_by_text("Set by hand", exact=True)).to_have_count(0)
    track = plan()["tracks"][1]
    assert not track["start_set"] and track["starts_at"] == pytest.approx(before, abs=0.002)
    start.fill(f"{int((before + 0.5) // 60)}:{(before + 0.5) % 60:06.3f}")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        start.press("Enter")
    assert plan()["tracks"][1]["start_set"]
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        page.get_by_role("button", name="Revert", exact=True).click()
    expect(page.get_by_role("button", name="Revert", exact=True)).to_be_hidden()
    track = plan()["tracks"][1]
    assert not track["start_set"] and track["starts_at"] == pytest.approx(before, abs=0.002)


def test_making_the_files_in_the_browser(server, page):
    """A row per track while they're made, then Done, the success screen: the files, played from there. Its review
    says they were made and nothing about them; Make MP3s there asks before replacing them. Got to with the cleanup
    and the corrected title the tests before this one leave the rip with: the cleanup also keeps the make going
    long enough to see the rows."""
    from playwright.sync_api import expect
    analysed(page, server, cleanup={"declick": "normal", "dehiss": 6}, tags={1: {"title": "Second (Edit)"}})
    page.get_by_role("button", name="Make MP3s").click()
    # While they're made, a row per track, made a track at a time (each cleaned first); recording waits.
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    expect(making.get_by_role("listitem").filter(has_text="Second (Edit)")).to_be_visible(timeout=10_000)
    expect(page.get_by_text("Recording waits while the files are made.")).to_be_visible()
    files = files_box(page)
    expect(files.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))).to_be_visible(timeout=120_000)
    expect(files.get_by_role("listitem")).to_have_count(2)
    expect(files.get_by_role("listitem").last).to_contain_text("TEST Artist - Second (Edit).mp3")
    expect(files.get_by_role("listitem").last).to_contain_text("LUFS")
    expect(files.get_by_text(re.compile(r"› out › TEST Artist - TEST EP$"))).to_be_visible()
    expect(page.get_by_role("button", name="New rip")).to_have_count(0)     # not in the bar at the bottom (the sidebar's is a link)
    # The files play from Done.
    files.get_by_role("button", name="Play “First”").click()
    page.wait_for_function("() => document.querySelector('audio[data-file]').currentTime > 0.2", timeout=10_000)
    files.get_by_role("button", name="Pause “First”").click()
    shoot(page, "3-done")
    # Its review, which stays editable: that they were made, and nothing about the files as they are now (the
    # files made are exports, the person's own). No playing them from the track list, no way back to them.
    page.get_by_role("button", name="Back to review").click()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    expect(page.get_by_text(re.compile("made in|out of date"))).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile(r"^(Play|Pause) MP3"))).to_have_count(0)
    expect(page.locator("audio[data-mp3]")).to_have_count(0)
    expect(page.get_by_role("button", name="Back to the files")).to_have_count(0)
    shoot(page, "3-review-made")
    # Make MP3s (never "again") asks before replacing the ones there, the tracks (not the report, which is written
    # anew with them): Cancel leaves everything as it was.
    page.get_by_role("button", name="Make MP3s").click()
    ask = page.get_by_role("dialog", name="Replace files")
    expect(ask).to_contain_text("2 files with these names are already in")
    expect(ask.get_by_role("listitem")).to_have_text(["TEST Artist - First.mp3", "TEST Artist - Second (Edit).mp3"])
    shoot(page, "3-replace")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    page.get_by_role("button", name="Make MP3s").click()
    ask.get_by_role("button", name="Replace").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)


def shown_in_finder(page, shown, want):
    """Wait until the files shown in the Finder (by the stubbed `inputs.reveal`) are `want`."""
    deadline = time.monotonic() + 10
    while shown != want:
        assert time.monotonic() < deadline, shown
        page.wait_for_timeout(100)


def test_showing_the_files_in_the_finder_in_the_browser(server, page, monkeypatch):
    """The path is the control: on Done, the folder line shows the first file in the Finder, selected; each
    file's "More" menu, by its button, the keyboard or a right-click on the row, shows that one. "Show in Finder"
    is only ever a menu item, and a page open on another device offers none of it."""
    from playwright.sync_api import expect
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append(", ".join(Path(f).name for f in p)))
    made(page, server)
    files = files_box(page)
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)

    # The folder line: the path from the home folder down (here, from the top: the test's folder isn't in it),
    # with the whole path in its balloon.
    folder = files.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))
    expect(folder).not_to_contain_text("/")
    expect(folder).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/out/TEST Artist - TEST EP$"))
    folder.click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])

    # The second row's More, shown under the pointer: its menu's one item, focused, shows that file.
    rows = files.get_by_role("listitem")
    more = rows.nth(1).get_by_role("button", name="More for “Second”")
    expect(rows.nth(1).get_by_role("button", name="More for “Second”", include_hidden=True)).to_be_hidden()
    rows.nth(1).hover()
    expect(more).to_have_attribute("aria-haspopup", "menu")
    more.click()
    menu = page.get_by_role("menu", name="“Second”")
    expect(menu.get_by_role("menuitem")).to_have_text(["Show in Finder"])
    expect(menu.get_by_role("menuitem", name="Show in Finder")).to_be_focused()
    expect(more).to_have_attribute("aria-expanded", "true")
    menu.get_by_role("menuitem", name="Show in Finder").click()
    expect(page.get_by_role("menu")).to_have_count(0)
    shown_in_finder(page, shown, ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"])
    expect(more).to_be_focused()

    # By the keyboard: from the row's play button, Tab to More; Escape closes the menu, showing nothing, and the
    # focus is back on More; the arrow keys stay on the one item; Enter shows the file.
    page.mouse.move(0, 0)
    rows.first.get_by_role("button", name="Play “First”").focus()
    page.keyboard.press(TAB)
    first_more = rows.first.get_by_role("button", name="More for “First”")
    expect(first_more).to_be_focused()
    page.keyboard.press("Enter")
    item = page.get_by_role("menu", name="“First”").get_by_role("menuitem", name="Show in Finder")
    expect(item).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    expect(first_more).to_be_focused()
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowDown")
    expect(item).to_be_focused()
    page.keyboard.press("Enter")
    shown_in_finder(page, shown, ["TEST Artist - First.mp3", "TEST Artist - Second.mp3", "TEST Artist - First.mp3"])

    # A right-click on a row opens the same menu, where the pointer is; a click outside closes it.
    rows.nth(1).click(button="right")
    menu = page.get_by_role("menu", name="“Second”")
    expect(menu).to_be_visible()
    page.mouse.click(5, 5)
    expect(page.get_by_role("menu")).to_have_count(0)
    rows.nth(1).click(button="right")
    menu.get_by_role("menuitem", name="Show in Finder").click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3", "TEST Artist - Second.mp3", "TEST Artist - First.mp3",
                                  "TEST Artist - Second.mp3"])

    # On the review, the "Made" line's folder shows it with the files selected, both of them.
    page.get_by_role("button", name="Back to review").click()
    made_in = page.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))
    expect(made_in).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/out/TEST Artist - TEST EP$"))
    shown.clear()
    made_in.click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3, TEST Artist - Second.mp3"])

    # Asked before replacing them: the folder and each file listed show it in the Finder, and the question stays. One
    # moved away meanwhile says so, in the dialog. (The report isn't listed: it's written anew without asking.)
    page.get_by_role("button", name="Make MP3s").click()
    ask = page.get_by_role("dialog", name="Replace files")
    shown.clear()
    ask.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$")).click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])
    second = ask.get_by_role("button", name="TEST Artist - Second.mp3")
    expect(second).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/TEST Artist - Second\.mp3$"))
    second.click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"])
    expect(ask.get_by_role("listitem")).to_have_count(2)
    report = live_jobs(server).plan(page.url.rsplit("/", 1)[1]).report_file
    assert report.exists()
    (report.parent / "TEST Artist - Second.mp3").unlink()
    second.click()
    expect(ask.get_by_role("alert")).to_have_text("“TEST Artist - Second.mp3” isn't there any more.")
    shoot(page, "3-replace-shown")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()


AUDIO = "document.querySelector('audio[data-file]')"


def cursor(button) -> str:
    """The pointer's shape over `button`, and over what's drawn in it."""
    over = button.evaluate("b => [b, ...b.querySelectorAll('*')].map((e) => getComputedStyle(e).cursor)")
    assert len(set(over)) == 1, over
    return over[0]


@pytest.mark.looks("Files.tsx", "Review.tsx")
def test_play_and_pause_have_the_pointing_hand_in_the_browser(server, page):
    """Over a play or pause button the pointer's a hand, whichever it is now: on Done and in the review; as over any
    other button."""
    from playwright.sync_api import expect
    made(page, server)
    files = files_box(page)
    play = files.get_by_role("button", name="Play “First”")
    assert cursor(play) == "pointer"
    play.click()
    pause = files.get_by_role("button", name="Pause “First”")
    expect(pause).to_be_visible()
    assert cursor(pause) == "pointer"
    page.get_by_role("button", name="Back to review").click()
    play = page.get_by_role("button", name="Play", exact=True)
    assert cursor(play) == "pointer"
    play.click()
    assert cursor(page.get_by_role("button", name="Pause", exact=True)) == "pointer"
    assert cursor(page.get_by_role("button", name="Make MP3s")) == "pointer"


@pytest.mark.looks("ui.tsx", "index.css", "Review.tsx", "Record.tsx", "Shell.tsx")
def test_the_pointer_says_what_a_click_does_in_the_browser(server, page):
    """The pointing hand over whatever a click acts on, whatever kind it is; "not allowed" over a disabled button. And
    only what's drawn answers a click: a bracketed button, [ like this ], on its brackets and what's between them, not
    on the room around them."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(server)
    record = page.get_by_role("button", name="Record", exact=True)
    expect(record).to_be_enabled()
    for clickable in (record, page.get_by_role("button", name="Choose a file"), page.get_by_role("link", name="Rips"),
                      page.get_by_role("combobox", name="Interface"), page.get_by_role("button", name="Format", exact=True)):
        assert cursor(clickable) == "pointer", clickable
    page.get_by_label("Release info").fill("1. First 1:00\n")                   # a list that can't be read
    expect(record).to_be_disabled()
    assert cursor(record) == "not-allowed"
    analysed(page, server)
    edit = page.locator("#release-0").get_by_role("button", name="Edit release info")
    for clickable in (edit, page.get_by_role("button", name="Make MP3s"), page.get_by_role("switch").first,
                      page.get_by_role("button", name=re.compile(r"^Track 1: ")), page.locator("summary")):
        assert cursor(clickable) == "pointer", clickable
    # Just outside the brackets, still inside the button's own box: nothing.
    drawn, room = edit.locator("[data-brackets]").bounding_box(), edit.bounding_box()
    assert room["x"] < drawn["x"] - 3
    page.mouse.click(drawn["x"] - 3, drawn["y"] + drawn["height"] / 2)
    expect(edit).to_have_attribute("aria-expanded", "false")
    page.mouse.click(drawn["x"] + drawn["width"] / 2, drawn["y"] + drawn["height"] / 2)
    expect(page.get_by_role("button", name="Done", exact=True)).to_have_attribute("aria-expanded", "true")


def test_record_waits_for_the_level_check_without_a_flicker_in_the_browser(server, page):
    """As New rip opens, Record is greyed out until the level check listens, then pressable: never pressable for a
    moment first, before the check starts."""
    from playwright.sync_api import expect
    page.add_init_script("""
      window.recordWas = [];
      new MutationObserver(() => {
        const b = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Record');
        const was = window.recordWas, now = b && (b.disabled ? 'greyed' : 'pressable');
        if (now && was[was.length - 1] !== now) was.push(now);
      }).observe(document, { subtree: true, childList: true, attributes: true });
    """)
    page.goto(server)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)   # the check listening
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_enabled()
    assert page.evaluate("window.recordWas") == ["greyed", "pressable"]


def test_playing_a_made_file_in_the_browser(server, page):
    """Done: playing a file opens its row on the file's waveform, where a click or a drag moves it; Space pauses and
    plays it; playing another file closes it; and it stops at the end of the file, not going on to the next."""
    from playwright.sync_api import expect
    made(page, server)
    files = files_box(page)
    expect(files.get_by_role("slider")).to_have_count(0)
    files.get_by_role("button", name="Play “First”").click()
    wave = files.get_by_role("slider", name="Position in “First”")
    expect(wave).to_be_visible()
    expect(files.get_by_role("heading", name="Files").locator("..")).to_contain_text("2 files")
    expect(files.get_by_text("drag in the waveform to move")).to_have_count(0)
    page.wait_for_function(f"() => {AUDIO}.currentTime > 0.2", timeout=10_000)
    # The file's waveform, drawn from its peaks.
    page.wait_for_function("""() => { const c = document.querySelector('[role=slider] canvas');
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }""", timeout=10_000)
    # A click three quarters of the way along plays from there.
    box = wave.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.click(box["x"] + box["width"] * 0.75, y)
    page.wait_for_function(f"() => {AUDIO}.currentTime > {AUDIO}.duration * 0.7", timeout=10_000)
    expect(wave).to_have_attribute("aria-valuetext", re.compile(r"^0:(2[4-9]|3\d) of 0:3\d$"))
    shoot(page, "3-done-a-file-playing")
    # A drag back to near its start.
    page.mouse.move(box["x"] + box["width"] * 0.5, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.25, y, steps=4)
    page.mouse.move(box["x"] + 2, y, steps=4)
    page.mouse.up()
    page.wait_for_function(f"() => {AUDIO}.currentTime < {AUDIO}.duration * 0.2", timeout=10_000)
    # Space pauses it, and plays it again from there.
    page.keyboard.press("Space")
    expect(files.get_by_role("button", name="Play “First”")).to_be_visible()
    assert page.evaluate(f"{AUDIO}.paused")
    expect(wave).to_be_visible()                     # the row stays open while paused
    page.keyboard.press("Space")
    expect(files.get_by_role("button", name="Pause “First”")).to_be_visible()
    page.wait_for_function(f"() => !{AUDIO}.paused", timeout=10_000)
    # Another file: its row opens, and the first one's closes.
    files.get_by_role("button", name="Play “Second”").click()
    expect(files.get_by_role("slider")).to_have_count(1)
    second = files.get_by_role("slider", name="Position in “Second”")
    expect(second).to_be_visible()
    expect(files.get_by_role("button", name="Play “First”")).to_be_visible()
    # Moved to just before its end, it stops there.
    page.wait_for_function(f"() => {AUDIO}.currentTime > 0.2", timeout=10_000)
    box = second.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.98, box["y"] + box["height"] / 2)
    expect(files.get_by_role("button", name="Play “Second”")).to_be_visible(timeout=10_000)
    assert page.evaluate(f"{AUDIO}.ended")
    expect(second.locator("[data-playhead]")).to_be_hidden()          # played out: no line left at its end
    expect(files.get_by_role("button", name="Pause “First”")).to_have_count(0)


LEVELS = "[...document.querySelectorAll('[data-meter] [data-level]')].map((b) => +b.dataset.level)"


@pytest.mark.looks("Files.tsx", "listening.ts", "player.ts")
def test_a_playing_file_s_button_is_a_meter_in_the_browser(server, page):
    """Done: while a file plays, its play button shows three bars, low, mid and high, from what's playing; under
    the pointer it shows the pause it is. It's still the same button. No bars while it's paused, when the page is
    hidden, or when motion is reduced (the pause is shown, as before)."""
    from playwright.sync_api import expect
    made(page, server)
    files = files_box(page)
    play = files.get_by_role("button", name="Play “First”")
    expect(play.locator("[data-meter]")).to_have_count(0)
    play.click()
    button = files.get_by_role("button", name="Pause “First”")
    meter = button.locator("[data-meter]")
    expect(meter).to_be_attached(timeout=10_000)
    expect(meter).to_be_hidden()                     # the pointer's still on it, from the click: the pause
    page.mouse.move(0, 0)
    expect(meter).to_be_visible()
    expect(meter.locator("[data-level]")).to_have_count(3)
    expect(files.locator("[data-meter]")).to_have_count(1)            # only the row that's playing
    # The bars follow the sound: up in every band while the file plays, and down to nothing once it's silent.
    page.wait_for_function(f"() => {LEVELS}.every((l) => l >= 1)", timeout=10_000)
    page.evaluate(f"{AUDIO}.muted = true")
    page.wait_for_function(f"() => {LEVELS}.every((l) => l === 0)", timeout=10_000)
    page.evaluate(f"{AUDIO}.muted = false")
    page.wait_for_function(f"() => {LEVELS}.every((l) => l >= 1)", timeout=10_000)
    # Under the pointer, the pause.
    button.hover()
    expect(meter).to_be_hidden()
    expect(button.locator("svg")).to_be_visible()
    page.mouse.move(0, 0)
    expect(meter).to_be_visible()
    # Motion reduced: the pause, and no bars.
    page.emulate_media(reduced_motion="reduce")
    expect(meter).to_have_count(0)
    expect(button.locator("svg")).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    expect(meter).to_be_visible()
    # The page hidden: nothing to draw, so no bars (and nothing running to move them).
    page.evaluate("""() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    expect(meter).to_have_count(0)
    page.evaluate("""() => { Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    expect(meter).to_be_visible()
    # Paused: the play button it was.
    button.click()
    expect(files.get_by_role("button", name="Play “First”")).to_be_visible()
    expect(files.locator("[data-meter]")).to_have_count(0)
    assert page.evaluate(f"{AUDIO}.paused")


@pytest.mark.looks("RecordingBox.tsx", "listening.ts", "player.ts")
def test_the_recording_s_play_button_is_a_meter_in_the_browser(server, tmp_path, page):
    """A rip with no tracklist yet: while its recording plays, the Recording box's play button shows the three bars,
    as a made file's does; under the pointer, the pause it is. No bars with motion reduced, or once it's paused."""
    from playwright.sync_api import expect
    page.goto(server)
    choose(page, tmp_path / "inbox" / RECORDING)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    recording = page.locator("section", has=page.get_by_role("heading", name="Recording", exact=True))
    play = recording.get_by_role("button", name="Play")
    expect(play).to_be_enabled(timeout=15_000)
    expect(recording.locator("[data-meter]")).to_have_count(0)
    play.click()
    pause = recording.get_by_role("button", name="Pause")
    meter = pause.locator("[data-meter]")
    expect(meter).to_be_attached(timeout=15_000)
    expect(meter).to_be_hidden()                     # the pointer's still on it, from the click: the pause
    page.mouse.move(*AWAY)
    expect(meter).to_be_visible()
    expect(meter.locator("[data-level]")).to_have_count(3)
    page.wait_for_function(f"() => {LEVELS}.every((l) => l >= 1)", timeout=10_000)     # from the sound
    pause.hover()
    expect(meter).to_be_hidden()
    expect(pause.locator("svg")).to_be_visible()
    page.mouse.move(*AWAY)
    page.emulate_media(reduced_motion="reduce")
    expect(meter).to_have_count(0)
    expect(pause.locator("svg")).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    expect(meter).to_be_visible()
    pause.click()
    expect(recording.get_by_role("button", name="Play")).to_be_visible()
    expect(recording.locator("[data-meter]")).to_have_count(0)


# Where the playhead is, sampled every 50 ms by the page's clock for 3 s from when it first moves (10 s at most for
# that; showing up where the click was isn't moving): [ms, x]. `where` is a function, as JavaScript source, giving the
# playhead's x now (null while there's none).
PLAYHEAD_RUN = """(where) => new Promise((done, fail) => {
  const at = (0, eval)(where);
  const t0 = performance.now(), out = [];
  let moved = null, last = at();
  const tick = () => {
    const now = performance.now(), x = at();
    if (moved === null && x !== null && last !== null && x !== last) moved = now;
    else if (moved === null && now - t0 > 10000) return fail(new Error("the playhead didn't move"));
    last = x;
    if (moved !== null) out.push([now - moved, x]);
    if (moved !== null && now - moved > 3000) return done(out);
    setTimeout(tick, 50);
  };
  tick();
})"""


def plays_on(page, where: str) -> None:
    """Once the playhead moves, it keeps moving: in no 150 ms of the next 3 s does it stand still."""
    run = page.evaluate(PLAYHEAD_RUN, where)
    stood = [(round(t), x) for i, (t, x) in enumerate(run)
             for later in [next(((u, y) for u, y in run[i:] if u - t >= 150), None)]
             if later and not later[1] > x]
    assert not stood, f"the playhead stood still from {stood[0]} ms (of {len(run)} samples: {run})"


@pytest.mark.looks("player.ts", "RecordingBox.tsx", "Review.tsx", "Waveform.tsx")
def test_a_click_on_the_waveform_plays_on_without_stopping_in_the_browser(server, tmp_path, page):
    """A click in a waveform plays from there, and it plays on: the playhead doesn't stop a moment after it starts and
    then carry on, in the Recording box nor in the review's zoomed view. (In WebKit, the engine of the Mac app's window,
    sound sent from an <audio> element into the page's audio graph stopped for a quarter of a second, a third of a
    second into each stretch.) A second click, on a stretch of its own, the same."""
    from playwright.sync_api import expect
    page.goto(server)
    choose(page, tmp_path / "inbox" / RECORDING)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(page.get_by_role("button", name="Play")).to_be_enabled(timeout=15_000)
    wave = page.get_by_test_id("recording-wave")
    box = wave.bounding_box()
    line = """() => { const l = document.querySelector('[data-testid=recording-wave] > [aria-hidden]');
                      return getComputedStyle(l).display === 'none' ? null : l.getBoundingClientRect().x; }"""
    for at in (0.3, 0.6):
        # Clicked once there's no playhead: one still where it was drawn last would jump to the click, not move.
        page.wait_for_function(f"() => ({line})() === null")
        page.mouse.click(box["x"] + box["width"] * at, box["y"] + 20)
        plays_on(page, line)
        page.get_by_role("button", name="Pause").click()
        expect(page.get_by_role("button", name="Play")).to_be_visible()

    analysed(page, server)
    zoomed = page.get_by_label(re.compile(r"^Zoomed view"))
    box = zoomed.bounding_box()
    # The zoomed view's playhead, drawn on its canvas of its own: the first column with anything in it.
    head = """() => { const c = document.querySelectorAll('[aria-label^="Zoomed view"] canvas')[1];
                      const px = c.getContext('2d').getImageData(0, 0, c.width, 1).data;
                      for (let x = 0; x < c.width; x++) if (px[x * 4 + 3]) return x;
                      return null; }"""
    for at in (0.15, 0.55):
        page.wait_for_function(f"() => ({head})() === null")
        page.mouse.click(box["x"] + box["width"] * at, box["y"] + 60)
        plays_on(page, head)
        page.get_by_role("button", name="Pause", exact=True).click()
        expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()


# WHY THIS SKIP: on GitHub's runners this test fails for reasons that have nothing to do with Leadertape, so it runs on
# a Mac only. It checks timing: that the playhead never stands still for 150 ms in 3 s, sampled every 50 ms. On a
# runner, in WebKit, the <audio> element reports where it's got to (currentTime) in jumps for its first second or so:
# still for 0.4–0.7 s, then on by the time that went by. The sound doesn't stop, only the reporting, and it failed
# every time there (with Apple's virtual sound device as the output, and with BlackHole), never on a Mac, even with
# every core busy. In Chromium it passed there twice, then failed: the runner was so starved that the page's own
# 50 ms timer fired every 60–100 ms. Making the page guess the time between reports would hide a real stand-still,
# which is what this test is for. So it runs on a Mac. Only .github/workflows/checks.yml sets
# LEADERTAPE_E2E_ON_A_RUNNER. The test before (the recording, played through Web Audio, not an <audio> element) still
# runs on the runners.
@pytest.mark.looks("Files.tsx")
@pytest.mark.skipif(ON_A_RUNNER,
                    reason="its timing can't be met on GitHub's runners (see the note above it): run it on a Mac")
def test_a_made_file_plays_on_without_stopping_in_the_browser(server, page):
    """Done: a file played from its play button plays on: where it's got to doesn't stop a moment after it starts and
    then carry on. Nor in the next file played. (In WebKit, an <audio> element sent into the page's audio graph stood
    still for a quarter of a second, a third of a second after it started: see the test before. A made file plays
    straight out.)"""
    from playwright.sync_api import expect
    made(page, server)
    files = files_box(page)

    def line(title: str) -> str:
        """The open file's playhead, the accent line in its waveform: how far along the waveform it is, in px (null
        while there's none). From the waveform's own edge, so the row settling as it opens isn't taken for moving."""
        return f"""() => {{ const w = document.querySelector('[aria-label="Position in “{title}”"]');
                            const l = w && w.querySelector('[data-playhead]');
                            return !l || l.hidden ? null : l.getBoundingClientRect().x - w.getBoundingClientRect().x; }}"""

    for title in ("First", "Second"):
        files.get_by_role("button", name=f"Play “{title}”").click()
        plays_on(page, line(title))
        files.get_by_role("button", name=f"Pause “{title}”").click()
        expect(files.get_by_role("button", name=f"Play “{title}”")).to_be_visible()


def test_stopping_the_make_half_way_in_the_browser(server, page, monkeypatch):
    """Stopped while the second track is made: where it got to, the first track made with its loudness and
    clicks; then made again. And the same rip as if Leadertape had been quit there, or the make had failed."""
    import threading
    from playwright.sync_api import expect
    from leadertape import events, pipeline
    # The second track waits to be made until the make is stopped (or a while has gone by), so it's stopped there.
    go_on = threading.Event()
    encode = pipeline.encode_track

    def held(it, *a, **k):
        if it.out_title == "Second":
            deadline = time.monotonic() + 60           # (should the test fail before it lets go)
            while not go_on.wait(0.05) and time.monotonic() < deadline:
                events.checkpoint()
        return encode(it, *a, **k)

    monkeypatch.setattr(pipeline, "encode_track", held)
    plan_url = analysed(page, server, cleanup={"declick": "normal"})
    job = plan_url.split("/")[-2]
    page.get_by_role("button", name="Make MP3s").click()
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    first, second = making.get_by_role("listitem").first, making.get_by_role("listitem").nth(1)
    expect(first).to_contain_text("Made", timeout=60_000)
    expect(first).to_contain_text(re.compile(r"LUFS // \d+ clicks? repaired"))
    # Held while it's made (after it's cleaned, which can take a while on a busy machine): ask the server when.
    deadline = time.monotonic() + 60
    while (now := page.request.get(f"{server}api/jobs/{job}").json())["step"] != "encode" or now["track"] != 2:
        assert now["status"] == "rendering" and time.monotonic() < deadline, now
        page.wait_for_timeout(100)
    expect(second).to_contain_text("Making")
    expect(making.get_by_text("Track 2 of 2")).to_be_visible()
    play = first.get_by_role("button", name="Play “First”").bounding_box()
    chip = first.locator("span.border", has_text="Made").bounding_box()
    assert play["height"] == play["width"] == chip["height"] and play["y"] == chip["y"]      # the button as tall as the chip
    shoot(page, "3m-making")
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(page.get_by_text("You stopped the file creation.")).to_be_visible(timeout=10_000)
    got = page.locator("section", has=page.get_by_role("heading", name="Where it got to"))
    expect(got.get_by_text("1 of 2 made")).to_be_visible()
    expect(got.get_by_role("listitem").first).to_contain_text(re.compile(r"LUFS // \d+ clicks? repaired"))
    expect(got.get_by_role("listitem").nth(1)).to_contain_text("not made")
    expect(page.get_by_role("button", name="Delete rip")).to_be_visible()
    shoot(page, "3s-stopped")
    # “Back to review” shows the review, and back.
    page.get_by_role("button", name="Back to review").click()
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    page.get_by_role("button", name="Back to where it got to").click()
    expect(got).to_be_visible()

    # As if Leadertape had been quit there (as it marks such a rip when it starts again): “Carry on”.
    now = page.request.get(f"{server}api/jobs/{job}").json()
    assert now["status"] == "cancelled" and now["track"] == 2
    jobs = live_jobs(server)
    jobs.update(job, status="interrupted", error="Leadertape stopped while this was running.")
    page.reload()
    expect(page.get_by_text("Leadertape was quit while the files were being made.")).to_be_visible()
    expect(page.get_by_text("1 of 2 were finished. “Carry on” picks up where things left off.")).to_be_visible()
    shoot(page, "3i-interrupted")
    # And as if it had failed there.
    jobs.update(job, status="failed", error="the disk filled up")
    page.reload()
    expect(page.get_by_text("Making the files failed: the disk filled up")).to_be_visible()
    expect(page.get_by_role("button", name="Hide details")).to_be_visible()          # the log, open
    box = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    expect(box.get_by_text("stopped at 1 of 2")).to_be_visible()
    shoot(page, "3f-failed")

    # The track the make had finished, changed since (tagged again, say), is the person's: “Try again” asks before
    # replacing it (and not about a file at the report's name, whoever wrote it: that's Leadertape's). Cancel
    # leaves it.
    jobs.plan(job).report_file.write_text("the person's own")
    theirs = jobs.would_write(jobs.plan_to_make(job))[0][0][0]           # the first track's MP3
    with theirs.open("ab") as f:
        f.write(b"the person's own")
    kept = theirs.read_bytes()
    page.get_by_role("button", name="Try again").click()
    ask = page.get_by_role("dialog", name="Replace file")
    expect(ask).to_contain_text("1 file with this name is already in")
    expect(ask.get_by_role("listitem")).to_have_text([theirs.name])
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(box.get_by_text("stopped at 1 of 2")).to_be_visible()
    assert theirs.read_bytes() == kept

    # Made again, this time to the end.
    go_on.set()
    page.get_by_role("button", name="Try again").click()
    ask.get_by_role("button", name="Replace").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)


# The progress bar's box, its row of ticks and the ticks lit, in px, relative to the inside of the box.
TICKS = """(bar) => {
  const box = bar.getBoundingClientRect(), row = bar.firstElementChild, lit = row.firstElementChild;
  const r = row.getBoundingClientRect(), l = lit.getBoundingClientRect();
  return { inside: box.width - 4, row: r.width, start: r.left - (box.left + 2), lit: l.width, litStart: l.left - r.left,
           now: Number(bar.getAttribute("aria-valuenow")) };
}"""


def ticks_lit(f: float, n: int) -> int:
    """How many of a bar's `n` ticks `f` lights: rounded down, but one once it has started and all only at 1."""
    import math
    return 0 if f <= 0 else n if f >= 1 else max(1, min(n - 1, math.floor(f * n)))


@pytest.mark.looks("ticks.ts")
def test_a_progress_bar_fills_a_whole_tick_at_a_time_in_the_browser(server, page):
    """The striped bar (here a make's, grey, as when it failed) shows each 4 px tick whole or not at all: as many as
    fit in the box (n take 6n − 2 px), centred; lit, the fraction of them rounded down, but one as soon as it has
    started and all only once it's done; at whichever width the window is (once it has caught up: the next test).
    aria-valuenow is the true percentage."""
    import math
    from playwright.sync_api import expect
    job, _ = found(page, server)
    jobs = live_jobs(server)
    jobs.update(job, status="failed", stage="render", error="the disk filled up")
    bar = page.get_by_role("progressbar", name="Files made")
    near = lambda a, b: abs(a - b) < 0.02         # noqa: E731  (layout's own fractions of a pixel)
    spares = set()
    page.goto(f"{server}#/rip/{job}")
    for f in (0, 0.0004, 0.0043, 0.371, 0.5, 0.913, 0.9961, 1):   # (f × n a whole number only at 0.5, exactly)
        jobs.update(job, overall=f)
        page.reload()
        expect(bar).to_have_attribute("aria-valuenow", str(round(f * 100)))
        for width in (1320, 1100, 1013, 1209):
            resize(page, width)
            deadline = time.monotonic() + 10
            while True:             # caught up (at once on coming, and at a new width if it had caught up before)
                got = bar.evaluate(TICKS)
                n = math.floor((got["inside"] + 2) / 6)
                lit = ticks_lit(f, n)
                if near(got["lit"], max(0, 6 * lit - 2)) or time.monotonic() > deadline:
                    break
                page.wait_for_timeout(50)
            assert n > 15 and near(got["row"], 6 * n - 2), (f, width, got)
            spare = got["inside"] - got["row"]
            spares.add(round(spare))
            assert near(got["start"], math.floor(spare / 2)), (f, width, got)       # centred, to the pixel
            assert lit < n or f == 1, (f, width, got)
            assert near(got["litStart"], 0) and near(got["lit"], max(0, 6 * lit - 2)), (f, width, lit, got)
    assert len(spares) > 1, spares          # the row was fitted to the box at more than one width


# Every count of ticks lit, in order, as the page changes it (each change's old value and the new: none missed even
# if two came together) and as each frame is drawn, with the time (ms) of each.
WATCH_TICKS = """(bar) => {
  const lit = bar.firstElementChild.firstElementChild;
  const count = (style) => { const w = parseFloat(/width:\\s*([\\d.]+)px/.exec(style || "")?.[1] ?? "0");
                             return w > 0 ? Math.round((w + 2) / 6) : 0; };
  const log = window.ticksSeen = { changes: [[count(lit.getAttribute("style")), performance.now()]], frames: [] };
  new MutationObserver((records) => {
    for (const r of records) log.changes.push([count(r.oldValue), performance.now()]);
    log.changes.push([count(lit.getAttribute("style")), performance.now()]);
  }).observe(lit, { attributes: true, attributeFilter: ["style"], attributeOldValue: true });
  const frame = (t) => { log.frames.push([Math.round((lit.getBoundingClientRect().width + 2) / 6), t]);
                         requestAnimationFrame(frame); };
  requestAnimationFrame(frame);
}"""


@pytest.mark.looks("ticks.ts")
def test_a_progress_bar_catches_up_a_tick_at_a_time_in_the_browser(server, page):
    """How far a make has got comes in jumps, but the bar never lights more than one tick at once: it catches up a
    tick at a time, spread over a third of the wait for the next report (judged from how far apart they've come); a
    report that comes before it has caught up sets a new target, and it goes on from where it is; done, it steps the
    rest in quickly, still one at a time; a new run (less far) is shown at once. aria-valuenow is the true percentage
    at once, whatever the bar shows."""
    jobs = live_jobs(server)
    job, _ = found(page, server)
    jobs.update(job, status="rendering", stage="render", overall=0.1)
    resize(page, 1320)
    page.goto(f"{server}#/rip/{job}")
    bar = page.get_by_role("progressbar", name="Files made")
    n = round((bar.evaluate("b => b.firstElementChild.getBoundingClientRect().width") + 2) / 6)
    assert n > 100, n
    lit = lambda: bar.evaluate(TICKS)["lit"]        # noqa: E731

    def shows(f: float, timeout: float = 15) -> None:
        """Waits for the bar to have caught up on `f`."""
        want = max(0, 6 * ticks_lit(f, n) - 2)
        deadline = time.monotonic() + timeout
        while abs(lit() - want) > 0.02:
            assert time.monotonic() < deadline, (f, ticks_lit(f, n), lit())
            page.wait_for_timeout(20)

    def report(f: float):
        """`f` reported, and as soon as the page has it (aria-valuenow, at once), the ticks it shows."""
        jobs.update(job, overall=f)
        return page.wait_for_function(
            f"""(bar) => bar.getAttribute("aria-valuenow") === "{round(f * 100)}" &&
                         {{ lit: bar.firstElementChild.firstElementChild.getBoundingClientRect().width }}""",
            arg=bar.element_handle()).json_value()["lit"]

    shows(0.1)                                      # a bar that comes shows how far it has got
    bar.evaluate(WATCH_TICKS)
    # Reports about a second apart, a tick or less each; then a jump of 4 ticks: spread over a third of the wait, not at
    # once.
    for f in (0.105, 0.11):
        page.wait_for_timeout(1000)
        report(f)
        shows(f)
    page.wait_for_timeout(1000)
    small = (ticks_lit(0.11, n) + 4.5) / n
    report(small)
    shows(small)
    changes = page.evaluate("window.ticksSeen.changes")
    steps = [t for (k, t), (j, _) in zip(changes[1:], changes) if k == j + 1][-4:]
    assert steps[-1] - steps[0] > 200, steps        # 4 ticks over a third of the wait (3 × 30 ms, had they raced)
    # A jump of many: caught up a tick at a time, nowhere near there as the page has it.
    k = ticks_lit(small, n)
    assert ticks_lit(0.6, n) - k > 50
    jumped = report(0.6)
    assert 6 * k - 2 - 0.02 <= jumped <= 6 * (k + 3) - 2 + 0.02, (jumped, k, n)
    # Another before it has caught up: it goes on from where it is.
    on = report(0.75)
    assert on < 6 * ticks_lit(0.6, n) - 2, (on, n)
    shows(0.75)
    # Done: the rest quickly, still one at a time.
    report(1)
    shows(1, timeout=n * 0.03 + 10)
    seen = page.evaluate("window.ticksSeen")
    # A new run: less far, shown at once.
    report(0.02)
    shows(0.02, timeout=2)
    after = page.evaluate("window.ticksSeen.changes")[len(seen["changes"]):]
    assert after and all(k == ticks_lit(0.02, n) for k, _ in after if k != n), after

    counts = [k for k, _ in seen["changes"]]
    assert counts[0] == ticks_lit(0.1, n) and counts[-1] == n, (counts[0], counts[-1], n)
    rises = [b - a for a, b in zip(counts, counts[1:]) if b != a]
    assert rises and set(rises) == {1}, sorted(set(rises))         # each change one tick more
    assert len(rises) == n - ticks_lit(0.1, n)
    frames = [k for k, _ in seen["frames"]]
    assert all(0 <= b - a <= 1 for a, b in zip(frames, frames[1:])), [(a, b) for a, b in zip(frames, frames[1:]) if not 0 <= b - a <= 1]
    times = [t for (k, t), (j, _) in zip(seen["changes"][1:], seen["changes"]) if k != j]
    assert all(b - a >= 25 for a, b in zip(times, times[1:])), min(b - a for a, b in zip(times, times[1:]))
    assert bar.evaluate(TICKS)["now"] == 2


def test_a_make_waiting_its_turn_in_the_browser(server, page):
    """Made again, but waiting its turn (here, as while a record plays): none of its tracks is made yet, whatever
    the last make made; stopped then, none were; and as if Leadertape had been quit then, none were finished."""
    from playwright.sync_api import expect
    plan_url = made(page, server)
    job = plan_url.split("/")[-2]
    jobs = live_jobs(server)
    jobs.hold = lambda: True
    try:
        page.get_by_role("button", name="Back to review").click()
        page.locator("#release-0").get_by_role("button", name="Edit release info").click()
        page.get_by_label("Genre").fill("Techno")
        page.get_by_label("Genre").press("Enter")
        # Not even for a moment, as the page goes from the last make to this one.
        page.evaluate("""() => { window.sawMade = false;
          new MutationObserver(() => { window.sawMade ||= [...document.querySelectorAll('section')].some((s) =>
            s.querySelector('h2')?.textContent === 'Making files'
            && [...s.querySelectorAll('li span')].some((x) => x.textContent === 'Made')); })
            .observe(document.body, { subtree: true, childList: true, characterData: true }); }""")
        page.get_by_role("button", name="Make MP3s").click()
        page.get_by_role("dialog", name="Replace files").get_by_role("button", name="Replace").click()
        making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
        expect(making.get_by_text("waiting", exact=True)).to_be_visible(timeout=10_000)
        expect(making.get_by_role("listitem")).to_have_count(2)
        expect(making.get_by_role("listitem").filter(has_text="Waiting")).to_have_count(2)
        expect(making.get_by_text("Made", exact=True)).to_have_count(0)
        assert not page.evaluate("window.sawMade")
        expect(making.get_by_role("button", name=re.compile("^Play"))).to_have_count(0)
        expect(page.get_by_text("Recording waits while the files are made.")).to_be_hidden()
        expect(page.get_by_text("You can close this page. It keeps going")).to_be_visible()
        shoot(page, "3w-waiting")
        page.get_by_role("button", name="Stop", exact=True).click()
        expect(page.get_by_text("You stopped the file creation.")).to_be_visible(timeout=10_000)
        got = page.locator("section", has=page.get_by_role("heading", name="Where it got to"))
        expect(got.get_by_text("0 of 2 made")).to_be_visible()
        expect(got.get_by_text("Made", exact=True)).to_have_count(0)
        jobs.update(job, status="interrupted", error="Leadertape stopped while this was running.")
        page.reload()
        expect(page.get_by_text("0 of 2 were finished.", exact=False)).to_be_visible()
    finally:
        jobs.hold = lambda: False


def test_stopped_while_iding_in_the_browser(server, page):
    """ID'ing that was stopped, or that Leadertape was quit in the middle of, says so in its own words, over the
    release info to try again with."""
    from playwright.sync_api import expect
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING})
    assert r.ok, r.text()
    job = r.json()["id"]
    jobs = live_jobs(server)
    jobs.update(job, status="cancelled", stage="analyse")
    page.goto(f"{server}#/rip/{job}")
    expect(page.get_by_text("You stopped the ID'ing. The recording and its release info are kept.")).to_be_visible()
    expect(page.get_by_role("button", name="Try again")).to_be_visible()
    jobs.update(job, status="interrupted", error="Leadertape stopped while this was running.")
    page.reload()
    quit_ = "Leadertape was quit while the tracks were being ID'd. “Carry on” starts that again."
    expect(page.get_by_text(quit_)).to_be_visible()
    expect(page.get_by_role("button", name="Carry on")).to_be_visible()
    expect(page.get_by_role("button", name="Delete rip")).to_be_visible()


def test_a_made_rip_stays_made_in_the_browser(server, page):
    """The success screen is shown once after a make: the rip opens to its review after that, and stays made
    whatever's changed (the files made are exports). Make MP3s from there, with nothing of the same names left,
    asks nothing."""
    from playwright.sync_api import expect
    plan_url = made(page, server)
    job = plan_url.split("/")[-2]
    # Seen once (once the page has said so: leaving before then, it'd be shown again), away and back, it's the
    # review, with the quiet line and the report.
    until_seen = time.monotonic() + 10
    while not live_jobs(server).get(job).made_seen:
        assert time.monotonic() < until_seen, "the success screen wasn't said to be seen"
        page.wait_for_timeout(50)
    # Away for real before coming back: a goto that only changes the hash returns before the page has heard of
    # it, and on a busy machine both hashchanges can be handled after the second, each reading the rip's hash.
    # Then the page never leaves, and rightly keeps the success screen it's showing.
    page.goto(f"{server}#/rips")
    expect(page.get_by_role("heading", name="Rips", exact=True)).to_be_visible()
    page.goto(f"{server}#/rip/{job}")
    expect(page.get_by_text("Made", exact=True)).to_be_visible(timeout=10_000)
    expect(files_box(page)).to_have_count(0)
    page.get_by_role("button", name="View report").click()
    expect(page.get_by_role("dialog", name="Report")).to_be_visible()
    page.keyboard.press("Escape")
    # A change after the make: still made, with nothing said about the files.
    page.locator("#release-0").get_by_role("button", name="Edit release info").click()   # on its heading in the tracks
    page.get_by_label("Genre").fill("Techno")          # it was House, from the page's Tech House style
    with page.expect_response(lambda r: r.url.endswith("/plan") and r.request.method == "PATCH"):
        page.get_by_label("Genre").press("Enter")
    expect(page.get_by_text(re.compile("out of date"))).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile("Undo changes since"))).to_have_count(0)
    assert live_jobs(server).get(job).status == "done"
    page.reload()
    expect(page.get_by_text("Made", exact=True)).to_be_visible(timeout=10_000)
    # The person moved the files away: Make MP3s asks nothing, and shows the success screen again.
    out = live_jobs(server).plan(job).out_dir
    for f in list(out.iterdir()):
        f.unlink()
    page.get_by_role("button", name="Make MP3s").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)
    expect(page.get_by_role("dialog", name="Replace files")).to_have_count(0)


def test_the_browser_stopping_the_sound_in_the_browser(server, page):
    """Safari's two ways of stopping the sound. It won't play without a click first: the play button's a play button
    again, not loading for ever. And the Mac sleeping, or another app taking the sound, leaves it "interrupted": the
    next play wakes it."""
    from playwright.sync_api import expect
    # Not yet allowed: the page's audio context stays suspended, and asking it to start is refused, as Safari does
    # before a click. (The review plays through the context, not an <audio> element.)
    page.add_init_script("""() => {
        const resume = AudioContext.prototype.resume;
        const state = Object.getOwnPropertyDescriptor(BaseAudioContext.prototype, "state").get;
        window.refuse = true; window.woken = 0;
        Object.defineProperty(AudioContext.prototype, "state", { configurable: true,
          get() { return window.refuse ? "suspended" : state.call(this); } });
        AudioContext.prototype.resume = function () {
          window.woken++;
          return window.refuse ? Promise.reject(new DOMException("not yet", "NotAllowedError")) : resume.call(this); };
    }""".strip().removeprefix("() => {").removesuffix("}"))
    analysed(page, server)
    play = page.get_by_role("button", name="Play", exact=True)
    play.click()
    expect(page.get_by_role("main").get_by_role("status")).to_have_count(0)
    expect(play).to_be_visible()
    page.evaluate("() => { window.refuse = false; }")
    play.click()
    pause = page.get_by_role("button", name="Pause", exact=True)
    expect(pause).to_be_visible(timeout=15_000)
    pause.click()
    page.evaluate("""() => { window.woken = 0;
        Object.defineProperty(AudioContext.prototype, "state", { configurable: true, get: () => "interrupted" }); }""")
    play.click()
    page.wait_for_function("() => window.woken > 0")


def test_the_report_in_the_browser(server, page):
    """The report opens over the page: its keys, a click outside it, the download, and a phone's width."""
    from playwright.sync_api import expect
    made(page, server, tags={1: {"title": "Second (Edit)"}})
    # On Done, from the bar at the bottom, and from the note on what the report has to check.
    report = page.get_by_role("dialog", name="Report")
    note = page.get_by_text(re.compile(r"^\d+ things? in the report:"))
    expect(note).to_be_visible()
    shoot(page, "3-done-a-note")
    expect(page.get_by_role("button", name="View report")).to_have_count(2)       # the note's, and the bar's
    for n, opener in enumerate(page.get_by_role("button", name="View report").all()):
        opener.click()
        expect(report.get_by_role("heading", name="Tracks", exact=True)).to_be_visible()
        assert page.evaluate("() => !document.activeElement.matches(':focus-visible')")     # a click's: no focus ring
        if not n:
            shoot(page, "3a-report")
        page.keyboard.press("Escape")
        expect(report).to_be_hidden()
        expect(opener).to_be_focused()
    # And in the review, on the line that says they were made, with the review behind it.
    page.get_by_role("button", name="Back to review").click()
    # The report opens over the page, laid out, rather than as Markdown in a new tab.
    view = page.get_by_role("button", name="View report")
    view.click()
    report = page.get_by_role("dialog", name="Report")
    expect(report.get_by_role("heading", name="Tracks", exact=True)).to_be_visible()
    expect(report.get_by_text("TEST Artist - Second (Edit)").first).to_be_visible()
    expect(report.get_by_text("Made as MP3 (320 kbps).")).to_be_visible()
    assert len(page.context.pages) == 1
    # Its keys are its own: Space presses its button, rather than playing the recording behind it.
    report.get_by_role("button", name="Close").last.focus()
    page.keyboard.press(" ")
    expect(report).to_be_hidden()
    expect(view).to_be_focused()                    # back to what opened it
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    view.click()
    page.keyboard.press("Escape")
    expect(report).to_be_hidden()
    expect(view).to_be_focused()
    # A click on the page around it closes it; one inside, or selecting text inside, doesn't.
    view.click()
    report.get_by_role("heading", name="Tracks", exact=True).click()
    box = report.get_by_role("heading", name="Tracks", exact=True).bounding_box()
    page.mouse.move(box["x"] + 2, box["y"] + 2)
    page.mouse.down()
    page.mouse.move(5, 5)
    page.mouse.up()
    expect(report).to_be_visible()
    page.mouse.click(5, 5)
    expect(report).to_be_hidden()
    # The Markdown is a download, named as it is in the output folder.
    view.click()
    with page.expect_download() as download:
        report.get_by_role("link", name="Download Markdown").click()
    assert download.value.suggested_filename == "TEST Artist - TEST EP - Leadertape report.md"
    assert "| TEST Artist - Second (Edit).mp3 |" in Path(download.value.path()).read_text()
    # On a phone it fills the screen, and the tables scroll inside it.
    resize(page, 390, 800)
    assert report.bounding_box()["width"] == 390
    assert page.evaluate("() => document.documentElement.scrollWidth") <= 390
    page.set_viewport_size({"width": 1200, "height": 900})
    report.get_by_role("button", name="Close").last.click()
    expect(report).to_be_hidden()
    page.keyboard.press("?")
    expect(page.get_by_text("Previous or next start or end")).to_be_visible()


# Where the pointer can rest on no help balloon: the hairlines in the title bar, left of the name.
AWAY = (300, 18)

# Times, by the page's clock, when the pointer came onto a label with a help balloon and when a balloon opened.
BALLOON_TIMES = """() => { window.balloonTimes = {};
    document.addEventListener('pointerenter', (e) => {
      if (e.target.hasAttribute?.('data-tip')) window.balloonTimes.entered = performance.now(); }, true);
    document.addEventListener('toggle', (e) => {
      if (e.newState === 'open') window.balloonTimes.opened = performance.now(); }, true); }"""


def test_help_balloons_in_the_browser(server, page):
    """A label's explanation comes up in a help balloon, not the browser's tooltip: a moment after the pointer
    stops on it, at once when it's tabbed to. It goes on leaving, Escape or a scroll; it sits below the label,
    or above it at the window's foot; and screen readers have it as the label's description all along."""
    from playwright.sync_api import expect
    resize(page, 1200, 700)
    analysed(page, server)
    balloon = page.get_by_role("tooltip")                     # only one showing: hidden ones aren't counted
    rumble = page.get_by_text("Rumble filter", exact=True)
    assert rumble.get_attribute("title") is None
    expect(rumble).to_have_accessible_description(re.compile(r"^Cuts everything below 20 Hz: the low rumble"))
    expect(balloon).to_have_count(0)
    expect(page.locator("[title]")).to_have_count(0)            # no browser tooltip anywhere on the page
    # Pointed at, after a moment (by the page's clock, so a busy machine can't make it look early).
    page.evaluate(BALLOON_TIMES)
    rumble.hover()
    expect(balloon).to_have_text(re.compile(r"^Cuts everything below 20 Hz: the low rumble"))
    page.wait_for_function("() => window.balloonTimes.opened")
    assert page.evaluate("() => window.balloonTimes.opened - window.balloonTimes.entered") >= 290
    # Below the label, in the window, over the inspector's edge rather than clipped by it.
    at, box = rumble.bounding_box(), balloon.bounding_box()
    assert box["y"] >= at["y"] + at["height"]
    assert box["x"] >= 0 and box["x"] + box["width"] <= 1200
    page.mouse.move(*AWAY)
    expect(balloon).to_have_count(0)
    # By the keyboard: at once, one at a time, and Escape puts it away, leaving the focus where it was.
    clicks = page.get_by_text("Clicks", exact=True)
    clicks.focus()
    expect(balloon).to_have_text(re.compile(r"^Repairs clicks and pops"))
    page.keyboard.press(TAB)                                  # to its control
    expect(balloon).to_have_count(0)
    page.keyboard.press(TAB)
    crackle = page.get_by_text("Crackle", exact=True)
    expect(crackle).to_be_focused()
    expect(balloon).to_have_text(re.compile(r"^Repairs the many small ticks of crackle"))
    page.keyboard.press("Escape")
    expect(balloon).to_have_count(0)
    expect(crackle).to_be_focused()
    # A scroll puts it away: the label moves from under it.
    page.keyboard.press(BACK_TAB)
    page.keyboard.press(TAB)
    expect(balloon).to_have_count(1)
    crackle.evaluate("""(el) => { let box = el.parentElement;
        while (box.scrollHeight <= box.clientHeight) box = box.parentElement;
        box.scrollBy(0, 40); }""")
    expect(balloon).to_have_count(0)
    # At the window's foot, above the label instead.
    folder = page.get_by_text("Folder", exact=True)
    folder.evaluate("(el) => el.scrollIntoView({ block: 'end' })")
    folder.hover()
    expect(balloon).to_have_text(re.compile(r"^Fields:"))
    at, box = folder.bounding_box(), balloon.bounding_box()
    assert box["y"] + box["height"] <= at["y"]
    assert box["y"] >= 0


def test_help_balloons_in_a_modal_in_the_browser(server, page):
    """A help balloon in a modal shows over it (the report's columns), and Escape there puts the balloon away
    before the modal, when it came up from the keyboard."""
    from playwright.sync_api import expect
    made(page, server)
    expect(page.locator("[title]")).to_have_count(0)            # the Done page: no browser tooltip anywhere
    page.get_by_role("button", name="View report").first.click()
    report = page.get_by_role("dialog", name="Report")
    expect(page.locator("[title]")).to_have_count(0)
    balloon = page.get_by_role("tooltip")
    starts = report.get_by_text("Starts at", exact=True)
    starts.hover()
    expect(balloon).to_have_text("Where the track starts in the recording")
    assert balloon.evaluate("(el) => el.matches(':popover-open') && !!el.closest('dialog')")
    page.mouse.move(*AWAY)
    expect(balloon).to_have_count(0)
    expect(report).to_be_visible()
    starts.focus()
    expect(balloon).to_have_count(1)
    page.keyboard.press("Escape")
    expect(balloon).to_have_count(0)
    expect(report).to_be_visible()
    page.keyboard.press("Escape")
    expect(report).to_be_hidden()


@pytest.mark.looks("Record.tsx", "Settings.tsx")
def test_every_explanation_is_a_help_balloon_in_the_browser(server, page):
    """What was the browser's tooltip is a help balloon everywhere, not only a label's. A button's comes up later
    than a label's, so moving to a button to press it doesn't bring one up on the way; just after one has gone the
    next comes up at once, so a row of them can be read along; a press puts it away; and a greyed-out button's says
    why, though the button itself can't be pointed at in every browser."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(server)
    balloon = page.get_by_role("tooltip")
    record = page.get_by_role("button", name="Record", exact=True)
    expect(record).to_be_enabled()
    expect(page.locator("[title]")).to_have_count(0)
    # Greyed out by release info that can't be read: its wrapper says why, after a button's wait. (A typed list: one
    # line alone would be a search.)
    page.get_by_label("Release info").fill("1. First 1:00\n")
    expect(record).to_be_disabled()
    # Once the input's level has been said, a second or two in: it goes over two lines, which moves Record down, out
    # from under a pointer that's there already, and the balloon (rightly) doesn't come.
    expect(page.get_by_text("The level's right")).to_be_visible(timeout=15_000)
    page.evaluate(BALLOON_TIMES)
    page.locator("[data-tip]", has=record).hover()
    expect(balloon).to_have_text("The release info can't be read: fix it, or empty the box.")
    page.wait_for_function("() => window.balloonTimes.opened")
    assert page.evaluate("() => window.balloonTimes.opened - window.balloonTimes.entered") >= 890
    # Straight on to another: at once, as one has only just gone.
    page.evaluate("() => { window.balloonTimes = {}; }")
    refresh = page.get_by_role("button", name="Refresh the list")
    refresh.hover()
    expect(balloon).to_have_text("List the interfaces again (one just plugged in)")
    page.wait_for_function("() => window.balloonTimes.opened")
    assert page.evaluate("() => window.balloonTimes.opened - window.balloonTimes.entered") < 890
    # Pressed, it goes, and stays gone while the pointer's still on it.
    refresh.click()
    expect(balloon).to_have_count(0)
    page.wait_for_timeout(1200)
    expect(balloon).to_have_count(0)
    # Settings too: a switch's explanation comes up as a label's does, sooner than a button's.
    page.goto(server + "#/settings/files-and-output")
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    expect(page.locator("[title]")).to_have_count(0)
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Cleanup").click()
    expect(page.get_by_role("heading", name="Default Cleanup Settings")).to_be_visible()
    expect(page.locator("[title]")).to_have_count(0)
    page.mouse.move(*AWAY)
    page.wait_for_timeout(600)                                  # long after the last balloon went: no hurry
    page.evaluate("() => { window.balloonTimes = {}; }")
    page.get_by_text("Rumble filter", exact=True).hover()
    expect(balloon).to_have_text(re.compile(r"^Cuts everything below 20 Hz: the turntable's rumble"))
    page.wait_for_function("() => window.balloonTimes.opened")
    assert 290 <= page.evaluate("() => window.balloonTimes.opened - window.balloonTimes.entered") < 890


def tail_at(page) -> float:
    """Where the showing help balloon's tail points, across the window (px): its tip is the tail's left edge."""
    return page.get_by_role("tooltip").locator("svg").bounding_box()["x"]


@pytest.mark.looks("Record.tsx")
def test_a_balloon_points_where_it_was_asked_in_the_browser(record_server, page):
    """On something wide, a balloon's tail points where the pointer is, not at its start, and a button in a line
    of advice brings up no balloon of the line's: the advice explains itself, the buttons are only buttons."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(record_server)                                   # (it listens by itself)
    balloon = page.get_by_role("tooltip")
    advice = page.get_by_text("It clipped: turn the input gain down by about 11 dB")
    expect(advice).to_be_visible(timeout=15_000)
    for name in ("Measure again",):
        page.mouse.move(*AWAY)
        page.get_by_role("button", name=name).hover()
        page.wait_for_timeout(1200)
        expect(balloon).to_have_count(0)
    page.mouse.move(*AWAY)
    page.wait_for_timeout(600)
    # Its first line (it may wrap onto a second).
    line = advice.evaluate("(el) => { const r = el.getClientRects()[0]; return { x: r.left, y: r.top, width: r.width, height: r.height }; }")
    x = line["x"] + line["width"] * 0.7
    page.mouse.move(x, line["y"] + line["height"] / 2)
    expect(balloon).to_have_text("Leadertape can't change the interface's gain: turn its knob by about that much.")
    assert abs(tail_at(page) - x) <= 2
    assert balloon.bounding_box()["y"] >= line["y"] + line["height"]           # under that line
    box = advice.bounding_box()
    # From the keyboard, there's no pointer: it points at the start.
    page.mouse.move(*AWAY)
    expect(balloon).to_have_count(0)
    advice.focus()
    expect(balloon).to_have_count(1)
    assert box["x"] <= tail_at(page) <= box["x"] + 12


def test_the_sidebar_and_the_rips_page_in_the_browser(server, page):
    from playwright.sync_api import expect
    made(page, server)
    # The rip is under Recent, with its chip, and counted; it's done, so it doesn't wait on you.
    sidebar = page.get_by_role("navigation", name="Sidebar")
    recent = sidebar.get_by_role("list", name="Recent").get_by_role("link",
                                                                   name=re.compile(r"^TEST Artist – TEST EP"))
    expect(recent).to_contain_text("Done")
    expect(recent).to_have_attribute("aria-current", "page")                  # the rip on screen
    expect(sidebar.get_by_role("link", name=re.compile(r"^Rips"))).to_have_text(re.compile(r"Rips\s*1$"))
    expect(sidebar.get_by_role("link", name=re.compile(r"^To review"))).to_have_text(re.compile(r"To review\s*0$"))
    sidebar.get_by_role("link", name=re.compile(r"^Rips")).click()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    expect(page.get_by_role("main").get_by_text("Done", exact=True)).to_be_visible()
    expect(sidebar.get_by_role("link", name=re.compile(r"^Rips"))).to_have_attribute("aria-current", "page")
    shoot(page, "4-rips")
    # To review lists only what waits on you: nothing here.
    sidebar.get_by_role("link", name=re.compile(r"^To review")).click()
    expect(page.get_by_role("heading", name="To review")).to_be_visible()
    expect(page.get_by_text("Nothing needs you.")).to_be_visible()
    # New rip starts afresh.
    sidebar.get_by_role("link", name="New rip").click()
    expect(page.get_by_text("Drop a recording you already have")).to_be_visible()
    expect(page.get_by_label("Release info")).to_have_value("")
    # Recent opens the rip.
    recent.click()
    # (Made, and its success screen seen: its review, which says it was made.)
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Make MP3s")).to_be_visible()
    # Collapsed, the recent rips are their covers, each named after its rip, and open it.
    page.get_by_role("banner").get_by_role("button", name="Sidebar").click()
    expect(sidebar).to_have_attribute("data-state", "collapsed")
    cover = sidebar.get_by_role("list", name="Recent").get_by_role("link", name="TEST Artist – TEST EP")
    expect(cover).to_have_attribute("aria-current", "page")
    expect(cover.locator("img, svg").first).to_be_visible()         # its cover, or the record drawn for none
    sidebar.get_by_role("link", name="New rip").click()
    expect(page.get_by_text("Drop a recording you already have")).to_be_visible()
    cover.click()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="TEST Artist – TEST EP", level=1)).to_have_count(0)
    shoot(page, "4-sidebar-collapsed-a-rip")


def test_the_sidebar_toggle_in_the_browser(server, page):
    """The toggle (or ⌃⌘S) collapses the sidebar to a strip of icons 30 px wide and makes it full again, and a reload
    keeps it as it was left. Under 1100 px it's the strip, and the toggle opens it full over the page until a link in
    it is followed."""
    from playwright.sync_api import expect
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server)
    sidebar = page.get_by_role("navigation", name="Sidebar")
    toggle = page.get_by_role("banner").get_by_role("button", name="Sidebar")
    main = page.get_by_role("main")
    full = lambda: expect(sidebar).to_have_attribute("data-state", "full")
    collapsed = lambda: expect(sidebar).to_have_attribute("data-state", "collapsed")
    expect(sidebar).to_be_visible()
    full()
    assert sidebar.bounding_box()["width"] == 250
    expect(toggle).to_have_attribute("aria-pressed", "true")
    assert toggle.bounding_box()["x"] == 0                    # in a browser, no room kept for a window's buttons
    # The mark is in the middle of the window.
    mark = page.get_by_role("banner").get_by_role("link", name="Leadertape").bounding_box()
    assert abs(mark["x"] + mark["width"] / 2 - 660) <= 1
    toggle.click()
    collapsed()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    # Collapsed: 30 px of icons, each a square link by its name; no interface; the page takes the rest.
    assert sidebar.bounding_box()["width"] == 31             # (and its border)
    for name in ("New rip", "Rips", "To review", "Settings"):
        box = sidebar.get_by_role("link", name=name, exact=True).bounding_box()
        assert (box["width"], box["height"]) == (30, 31), name   # (and the line under it)
    expect(sidebar.get_by_text("Interface")).to_have_count(0)
    assert main.bounding_box()["x"] == 31
    sidebar.get_by_role("link", name="Rips", exact=True).click()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    expect(sidebar.get_by_role("link", name="Rips", exact=True)).to_have_attribute("aria-current", "page")
    shoot(page, "4-sidebar-collapsed")
    page.reload()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    collapsed()
    page.keyboard.press("Control+Meta+s")
    full()
    page.reload()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    full()
    page.goto(server)
    # Narrow: the strip, opened full over the page (which stays where it is), and closed again by following a link.
    page.set_viewport_size({"width": 1000, "height": 700})
    collapsed()
    assert main.bounding_box()["x"] == 31
    toggle.click()
    full()
    assert sidebar.bounding_box()["width"] == 250 and main.bounding_box()["x"] == 31
    sidebar.get_by_role("link", name="Settings").click()
    expect(page.get_by_role("heading", name="Appearance")).to_be_visible()
    collapsed()
    # The keyboard is on the page, not left in the sidebar.
    expect(page.get_by_role("main")).to_be_focused()
    # A click beside it closes it; so does a link to the page already open, and Escape, back to the toggle.
    toggle.click()
    full()
    page.mouse.click(900, 400)
    collapsed()
    toggle.click()
    sidebar.get_by_role("link", name="Settings").click()
    collapsed()
    toggle.click()
    sidebar.get_by_role("link", name="New rip").focus()
    page.keyboard.press("Escape")
    collapsed()
    expect(toggle).to_be_focused()
    # ⌘, opens Settings from anywhere.
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server + "#/rips")
    page.keyboard.press("Meta+Comma")
    expect(page).to_have_url(re.compile(r"#/settings$"))


def test_the_sidebar_counts_follow_a_rip_in_the_browser(server, page):
    """A rip with no release info waits on you; so does one ready to review; one being made or done doesn't."""
    from playwright.sync_api import expect
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    page.goto(server + "#/rips")
    sidebar = page.get_by_role("navigation", name="Sidebar")
    to_review = sidebar.get_by_role("link", name=re.compile(r"^To review"))
    rips = sidebar.get_by_role("link", name=re.compile(r"^Rips"))
    expect(rips).to_have_text(re.compile(r"Rips\s*0$"))
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING})
    assert r.ok, r.text()
    job = r.json()["id"]
    recent = sidebar.get_by_role("list", name="Recent").get_by_role("listitem")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("Needs release info")
    expect(rips).to_have_text(re.compile(r"Rips\s*1$"))
    expect(to_review).to_have_text(re.compile(r"To review\s*1$"))
    sidebar.get_by_role("link", name=re.compile(r"^To review")).click()
    # Named by when it was recorded (the time in its file's name), not when its rip was made.
    expect(page.get_by_role("main").get_by_role("link", name=re.compile(r"Recording, .* at 12:19"))).to_be_visible()
    r = page.request.put(f"{server}api/jobs/{job}/tracklist", headers=headers, data={"text": PAGE})
    assert r.ok, r.text()
    r = page.request.post(f"{server}api/jobs/{job}/find", headers=headers)
    assert r.ok, r.text()
    until(page, server, job, "review", timeout=60)
    expect(recent).to_contain_text("Ready to review")
    expect(to_review).to_have_text(re.compile(r"To review\s*1$"))
    r = page.request.post(f"{server}api/jobs/{job}/render", headers=headers)
    assert r.ok, r.text()
    until(page, server, job, "done", timeout=120)
    expect(recent).to_contain_text("Done")
    expect(to_review).to_have_text(re.compile(r"To review\s*0$"))
    expect(page.get_by_text("Nothing needs you.")).to_be_visible()


# Watches the sidebar's chips (see test_a_chip_s_new_words_decode_in_the_browser): each time a chip's words are
# drawn over with noise, the words, the noise, the chip's width, and how wide the noise's cells are beside the words.
# And whether braille ever got into the page's text, where only the noise's pseudo-elements may have it.
WATCH_DECODES = """() => {
    window.decodes = [];
    window.brailleInText = false;
    const sidebar = document.querySelector('nav[aria-label=Sidebar]');
    const look = () => {
      if (/[\u2800-\u28ff]/.test(document.body.textContent)) window.brailleInText = true;
      for (const noise of sidebar.querySelectorAll('.decode')) {
        const words = noise.previousElementSibling, chip = noise.parentElement.parentElement, cells = noise.children;
        window.decodes.push({
          words: words.textContent,
          noise: [...cells].map((c) => c.dataset.c).join(''),
          chip: chip.getBoundingClientRect().width,
          wordsWidth: words.getBoundingClientRect().width,
          cellsWidth: cells[cells.length - 1].getBoundingClientRect().right - cells[0].getBoundingClientRect().left,
          ariaHidden: noise.getAttribute('aria-hidden'),
          see_through: getComputedStyle(words).color,
        });
        window.lastChip = chip;
      }
    };
    new MutationObserver(look).observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
}"""


@pytest.mark.looks("RipStages.tsx", "Shell.tsx", "Rips.tsx")
def test_a_chip_s_new_words_decode_in_the_browser(server, page, new_context):
    """A chip whose words change shows the new ones coming out of braille noise, its width held, the real words in the
    page throughout. Not a chip that's just been put on screen, and not for anyone who'd rather nothing moved."""
    from playwright.sync_api import expect
    still = new_context(viewport={"width": 1200, "height": 900}, reduced_motion="reduce").new_page()
    for p in (page, still):
        p.goto(server + "#/rips")
        expect(p.get_by_role("heading", name="Rips")).to_be_visible()
        p.evaluate(WATCH_DECODES)
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING})
    assert r.ok, r.text()
    job = r.json()["id"]
    recent = [p.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent").get_by_role("listitem")
              for p in (page, still)]
    for rip in recent:
        expect(rip).to_contain_text("Needs release info")
    r = page.request.put(f"{server}api/jobs/{job}/tracklist", headers=headers, data={"text": PAGE})
    assert r.ok, r.text()
    r = page.request.post(f"{server}api/jobs/{job}/find", headers=headers)
    assert r.ok, r.text()
    until(page, server, job, "review", timeout=60)
    for rip in recent:
        expect(rip).to_contain_text("Ready to review")
    # The sidebar asked again twice since, and drew the same words: they don't decode again.
    for _ in range(2):
        with page.expect_response(lambda r: "/api/activity" in r.url):
            pass
    # Done decoding: the noise has gone, and the chip is no wider or narrower than it was while it went.
    expect(recent[0].locator(".decode")).to_have_count(0)
    decodes = page.evaluate("window.decodes")
    final = page.evaluate("window.lastChip.getBoundingClientRect().width")

    # The new words decoded, out of braille, left to right, with spaces kept; the words it came on screen with didn't.
    words = {d["words"] for d in decodes}
    assert "Ready to review" in words and "Needs release info" not in words, words
    ready = [d for d in decodes if d["words"] == "Ready to review"]
    assert ready[0]["noise"].replace(" ", "") and all("\u2801" <= c <= "\u28ff" for c in ready[0]["noise"].replace(" ", "")), ready[0]
    assert all(len(d["noise"]) == len(d["words"]) and [i for i, c in enumerate(d["noise"]) if c == " "]
               == [i for i, c in enumerate(d["words"]) if c == " "] for d in decodes), decodes
    locked = [next((i for i, (a, b) in enumerate(zip(d["noise"], d["words"])) if a != b), len(d["words"]))
              for d in ready]
    assert any(0 < n < len("Ready to review") for n in locked), ready      # some letters in, others still noise
    assert len({d["noise"] for d, n in zip(ready, locked) if n == 0}) == 1, ready     # one start: it decoded once
    # The noise is decoration over the real words, which are in the page throughout, see-through meanwhile.
    assert not page.evaluate("window.brailleInText")
    assert all(d["ariaHidden"] == "true" and d["see_through"] == "rgba(0, 0, 0, 0)" for d in decodes), decodes
    # The chip holds its width, and the noise's cells line up with the letters under them.
    assert {d["chip"] for d in ready} == {final}, (ready, final)
    assert all(abs(d["cellsWidth"] - d["wordsWidth"]) < 0.5 for d in decodes), decodes

    # Asked for less motion, the words just change.
    assert still.evaluate("window.decodes") == [] and not still.evaluate("window.brailleInText")


@pytest.mark.looks("Ticker.tsx", "Shell.tsx")
def test_a_long_name_in_the_sidebar_scrolls_in_the_browser(server, page):
    """A recent rip's name too long for the sidebar scrolls, a character a step, while its row is pointed at or has
    the keyboard's focus, and snaps back to its ellipsis after. One that fits never moves. Nothing else in the row
    moves, and the row is named and read out as before. With reduced motion, nothing scrolls."""
    from playwright.sync_api import expect
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server + "#/rips")
    for data in ({"recording": RECORDING}, {"recording": RECORDING, "tracklist_text": PAGE}):
        r = page.request.post(server + "api/jobs", headers=headers, data=data)
        assert r.ok, r.text()
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent")
    long = recent.get_by_role("link", name=re.compile(r"^Recording, "))
    short = recent.get_by_role("link", name=re.compile(r"^TEST Artist – TEST EP"))
    expect(short).to_be_visible()            # first: until its release info is read, it's a “Recording, …” too
    expect(long).to_be_visible()
    ticker, fits = long.locator("[data-ticker]"), short.locator("[data-ticker]")
    expect(ticker).to_have_attribute("data-ticker", "cut")          # measured: too long for the row
    expect(fits).to_have_attribute("data-ticker", "fits")
    # The whole name, as the ticker has it: the row has no help balloon saying it, as the name scrolls instead.
    name, title = long.evaluate("a => a.textContent"), ticker.evaluate("el => el.textContent")
    assert title.startswith("Recording, ") and name == title + "Needs release info"
    assert long.get_attribute("title") is None and long.get_attribute("data-tip") is None
    accessible = re.compile(re.escape(title) + r"\s*Needs release info$")
    expect(long).to_have_accessible_name(accessible)
    row, chip = long.bounding_box(), long.get_by_text("Needs release info").bounding_box()

    # Pointed at, after a moment it moves, leftwards and a whole character at a time; nothing else in the row does.
    long.hover()
    expect(ticker).to_have_attribute("data-ticker", "moving")
    expect(long.locator("[aria-hidden]").filter(has_text="//")).to_have_count(1)   # the copy that closes the loop
    page.wait_for_function("""el => {
        const strip = el.querySelector('.ticker');
        const x = new DOMMatrix(getComputedStyle(strip).transform).m41;
        return x < 0; }""", arg=ticker.element_handle())
    lap, steps, move, hold, x = ticker.evaluate("""el => {
        const strip = el.querySelector('.ticker'), [a] = strip.getAnimations(), k = a.effect.getKeyframes();
        const duration = a.effect.getComputedTiming().duration, move = duration * k[1].offset;
        return [-new DOMMatrix(k[1].transform).m41, parseInt(k[0].easing.match(/\\d+/)[0]), move, duration - move,
                new DOMMatrix(getComputedStyle(strip).transform).m41]; }""")
    assert steps == len(title) + 4                                 # the name and " // "
    assert abs(move - steps / 6.5 * 1000) < 1                      # 6.5 characters a second...
    assert abs(hold - 1000) < 1                                    # ...then held a second back at the start
    cell = ticker.evaluate("el => el.querySelector('.ticker').firstChild.getBoundingClientRect().width") / len(title)
    assert abs(lap - steps * cell) < 0.5, (lap, steps, cell)      # a lap is that many characters
    step = lap / steps
    assert abs(-x / step - round(-x / step)) < 0.01, (x, step)      # a whole number of characters along
    # Where a lap ends: one character short just before, then a lap along (which looks as it started) and held
    # there through the second, then round again. By the animation's own clock, so a busy machine can't blur it.
    held = ticker.evaluate("""(el, move) => {
        const strip = el.querySelector('.ticker'), [a] = strip.getAnimations();
        const x = (t) => { a.currentTime = t; return new DOMMatrix(getComputedStyle(strip).transform).m41; };
        a.pause();
        const at = [x(move - 1), x(move + 1), x(move + 990), x(move + 1000 + 1)];
        a.play();
        return at; }""", move)
    assert abs(held[0] + lap - step) < 0.01, (held, lap, step)
    assert abs(held[1] + lap) < 0.01 and abs(held[2] + lap) < 0.01, (held, lap)
    assert abs(held[3]) < 0.01, held
    assert long.bounding_box() == row
    assert long.get_by_text("Needs release info").bounding_box() == chip
    expect(long).to_have_accessible_name(accessible)
    expect(page.get_by_role("tooltip")).to_have_count(0)            # no balloon saying the name again over it
    # Away, it's cut short again at once.
    page.mouse.move(800, 400)
    expect(ticker).to_have_attribute("data-ticker", "cut")
    assert long.evaluate("a => a.textContent") == name
    # The one that fits stays as it is, pointed at well past the pause.
    short.hover()
    page.wait_for_timeout(1500)
    expect(fits).to_have_attribute("data-ticker", "fits")
    expect(short.locator("[aria-hidden]").filter(has_text="//")).to_have_count(0)

    # The keyboard's focus moves it too; a click's doesn't, once the pointer has gone.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^To review")).focus()
    for _ in range(5):
        page.keyboard.press(TAB)
        if long.evaluate("a => a === document.activeElement"):
            break
    expect(long).to_be_focused()
    expect(ticker).to_have_attribute("data-ticker", "moving")
    page.keyboard.press(BACK_TAB)
    expect(ticker).to_have_attribute("data-ticker", "cut")
    long.click()
    expect(page.get_by_role("heading", name=title, level=1)).to_be_visible()
    page.mouse.move(800, 400)
    expect(ticker).to_have_attribute("data-ticker", "cut")

    # With reduced motion: cut short, however long it's pointed at, and the whole name in a help balloon.
    page.emulate_media(reduced_motion="reduce")
    long.hover()
    page.wait_for_timeout(1500)
    expect(ticker).to_have_attribute("data-ticker", "cut")
    expect(long.locator("[aria-hidden]").filter(has_text="//")).to_have_count(0)
    expect(long).to_have_attribute("data-tip", title)
    expect(page.get_by_role("tooltip")).to_have_text(title)


def test_the_rips_pages_in_the_browser(server, page, tmp_path, monkeypatch):
    """Rips before the first one; then every rip, the newest waiting on you at the top; To review, each with its
    next step; deleting from either, which puts the rip, and a recording copied in, in the Trash."""
    from playwright.sync_api import expect
    trash = tmp_path / "Trash"
    trash.mkdir()
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.rename(trash / p.name))
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server + "#/rips")
    main = page.get_by_role("main")
    expect(main.get_by_role("heading", name="No rips yet")).to_be_visible()
    expect(main.get_by_text("Put a record on and press “Record”.")).to_be_visible()
    shoot(page, "5.3-rips-before-the-first-one")
    main.get_by_role("button", name="New rip").click()
    expect(page).to_have_url(re.compile(r"#/$"))

    # One rip ready to review, then a recording with no release info: the newer, so it's the one at the top.
    reviewed, headers = found(page, server)
    other = "TEST 1-Audio 0002 [2026-12-03 124400].aif"
    dropped = make_recording(tmp_path / other, ((20, 0.3, 247), (2, 0.0005, 0)))
    r = page.request.post(server + "api/inbox", headers=headers, multipart={
        "files": {"name": other, "mimeType": "audio/aiff", "buffer": dropped.read_bytes()}})
    assert r.json() == {"saved": [other], "already": []}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": other})
    assert r.ok, r.text()
    unnamed = r.json()["id"]
    page.goto(server + "#/rips")
    turn = page.locator("section", has=page.get_by_role("heading", name="Your turn", exact=True))
    expect(turn.get_by_role("heading", name=re.compile(r"^Recording, .* at 12:44"))).to_be_visible()
    expect(turn.get_by_text("Needs release info")).to_be_visible()
    expect(turn.get_by_text(re.compile(r"\d+ (seconds|minutes?) recorded"))).to_be_visible()
    expect(turn.get_by_role("button", name="Listen")).to_be_hidden()         # nothing ID'd to listen to yet
    rips = page.locator("section", has=page.get_by_role("heading", name="Rips", exact=True)).get_by_role("listitem")
    expect(rips).to_have_count(2)
    expect(rips.nth(0)).to_contain_text("Needs release info")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("TEST EP")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("TEST Artist")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("Ready to review")
    bar = page.locator("main + div")                                         # the action bar, under the page
    expect(bar.get_by_text("2 rips", exact=True)).to_be_visible()
    shoot(page, "5.1-rips")
    # No "Show in Finder" in the bar: a made file is shown in the Finder from its rip's Done.
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)

    # To review: both, each with its next step.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^To review")).click()
    expect(page.get_by_role("heading", name="To review")).to_be_visible()
    review = page.locator("section", has=page.get_by_role("heading", name="To review", exact=True))
    rows = review.get_by_role("listitem")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).get_by_role("button", name="Add release info")).to_be_visible()
    expect(rows.nth(1).get_by_role("button", name="Review")).to_be_visible()
    expect(rows.nth(1)).to_contain_text("2 tracks ID'd")
    expect(main.get_by_text("Everything else is done, or working by itself.")).to_be_visible()
    expect(bar.get_by_text("2 of 2 rips need you")).to_be_visible()
    shoot(page, "5.2-rips-to-review")

    # Deleted from the list, once it's been asked: Cancel keeps it; Delete puts the rip and its recording in the
    # Trash, and the other is at the top now.
    rows.nth(0).hover()
    rows.nth(0).get_by_role("button", name=re.compile(r"^Delete Recording, ")).click()
    ask = page.get_by_role("dialog", name="Delete rip")
    expect(ask.get_by_text(re.compile(r"^Delete Recording, .*\? The rip and its recording go to the Trash"))).to_be_visible()
    shoot(page, "5.2b-delete-asks")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(rows).to_have_count(2)
    assert not any(trash.iterdir())
    rows.nth(0).hover()
    rows.nth(0).get_by_role("button", name=re.compile(r"^Delete Recording, ")).click()
    ask.get_by_role("button", name="Delete", exact=True).click()
    expect(rows).to_have_count(1)
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other])
    expect(turn.get_by_role("heading", name="TEST EP")).to_be_visible()
    expect(turn.get_by_text("TEST Artist", exact=True)).to_be_visible()
    turn.get_by_role("button", name="Listen").click()
    expect(turn.get_by_role("button", name="Pause")).to_be_visible()
    turn.get_by_role("button", name="Pause").click()
    expect(turn.get_by_role("button", name="Listen")).to_be_visible()
    turn.get_by_role("button", name="Review").click()
    expect(page).to_have_url(re.compile(rf"#/rip/{reviewed}$"))

    # Deleted from the grid: no rips again.
    page.goto(server + "#/rips")
    tile = page.locator("section", has=page.get_by_role("heading", name="Rips", exact=True)).get_by_role("listitem")
    tile.hover()
    tile.get_by_role("button", name="Delete TEST Artist – TEST EP").click()
    page.get_by_role("dialog", name="Delete rip").get_by_role("button", name="Delete", exact=True).click()
    expect(main.get_by_role("heading", name="No rips yet")).to_be_visible()
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other, reviewed])
    assert (tmp_path / "inbox" / RECORDING).exists()                          # put in the folder by hand: it stays


def analysis_held(monkeypatch) -> threading.Event:
    """ID tracks held at its start until the event is set (or a minute has gone by, should the test fail first), so
    that what the page shows while it runs is there to be seen. Not held, on a slow machine the whole ID can be over
    before the page has shown it under way."""
    from leadertape import events, pipeline
    go_on = threading.Event()
    analyse = pipeline.analyse

    def held(*a, **k):
        deadline = time.monotonic() + 60
        while not go_on.wait(0.05) and time.monotonic() < deadline:
            events.checkpoint()
        return analyse(*a, **k)

    monkeypatch.setattr(pipeline, "analyse", held)
    return go_on


@pytest.mark.cold_cache
def test_cover_in_the_browser(server, tmp_path, page, monkeypatch):
    """The cover on a release's heading in the tracks opens Edit release info, where a cover is chosen with the
    file dialog or by dropping it; ⌘Z and Revert put the release's own back. With two releases, each cover opens
    its own."""
    import base64
    import subprocess
    from playwright.sync_api import expect

    def image(name, w, h):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=red:s={w}x{h}", "-frames:v", "1",
                        str(path)], check=True)
        return path

    page.goto(server)
    choose(page, tmp_path / "TEST tracklist.txt")
    expect(page.get_by_label("Release info")).to_have_value(PAGE)
    go_on = analysis_held(monkeypatch)
    choose(page, tmp_path / "inbox" / RECORDING)
    expect(page.get_by_text("Analysing the audio")).to_be_visible()
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    expect(header).to_have_count(0)                     # nothing to open yet
    go_on.set()
    expect(in_review(page)).to_be_visible(timeout=60_000)

    release = page.locator("#release-0")
    expect(page.get_by_label("Choose a cover image")).to_have_count(0)     # its details closed
    header.click()
    expect(release.get_by_role("button", name="Done")).to_be_visible()
    expect(release.get_by_text("None yet")).to_be_visible()
    expect(release.get_by_role("button", name="Revert", exact=True)).to_be_hidden()
    page.get_by_label("Choose a cover image").set_input_files(image("TEST sleeve.png", 300, 200))
    expect(release.get_by_text("300 × 200")).to_be_visible(timeout=10_000)
    thumb = header.locator("img")
    expect(thumb).to_have_attribute("src", re.compile(r"/art/0\?v="))
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=thumb.element_handle())
    shoot(page, "8-cover")
    # ⌘Z: the release's own again (none, here).
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Meta+z")
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    expect(header.locator("img")).to_have_count(0)

    # Dropped on it: a JPEG, square this time.
    b64 = base64.b64encode(image("TEST dropped.jpg", 64, 64).read_bytes()).decode()
    page.evaluate("""(b64) => {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const dt = new DataTransfer();
        dt.items.add(new File([bytes], "TEST dropped.jpg", { type: "image/jpeg" }));
        const box = document.querySelector("[data-testid=cover-drop]");
        for (const type of ["dragover", "drop"]) box.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
    }""", b64)
    expect(release.get_by_text("64 × 64")).to_be_visible(timeout=10_000)
    release.get_by_role("button", name="Revert", exact=True).click()
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    # Any image will do: a GIF is made into a PNG, at its own size.
    from test_covers import other_image
    page.get_by_label("Choose a cover image").set_input_files(other_image(tmp_path / "TEST art.gif"))
    expect(release.get_by_text("96 × 64")).to_be_visible(timeout=10_000)
    release.get_by_role("button", name="Revert", exact=True).click()
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    # What isn't an image is refused, and says why.
    notes = tmp_path / "TEST notes.jpg"
    notes.write_text("Artist: TEST Artist")
    page.get_by_label("Choose a cover image").set_input_files(notes)
    expect(release.get_by_text("TEST notes.jpg isn't an image Leadertape can read")).to_be_visible(timeout=10_000)

    # Two releases: each one's cover, on its heading, opens its own.
    token = page.evaluate("document.querySelector('meta[name=leadertape-token]').content")
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={
        "recording": "TEST 1-Audio 0001 [2026-12-03 121950].aif",
        "tracklist_text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\n\n"
                          "Artist: TEST Other\nAlbum: TEST LP\n\nB1  Second  0:20\n"})
    assert r.ok, r.text()
    page.goto(f"{server}#/rip/{r.json()['id']}")
    expect(in_review(page)).to_be_visible(timeout=60_000)
    page.get_by_role("button", name="Edit the cover of TEST Other – TEST LP").click()
    expect(page.locator("#release-1").get_by_role("button", name="Done")).to_be_visible()
    expect(page.locator("#release-0").get_by_role("button", name="Edit release info")).to_be_visible()


def two_colour_cover(path: Path) -> Path:
    """A cover red on the left and blue on the right."""
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xc02020:s=100x200",
                    "-f", "lavfi", "-i", "color=c=0x2040c0:s=100x200", "-filter_complex", "hstack", "-frames:v", "1",
                    str(path)], check=True)
    return path


# Every stage a cover (ui.tsx's Cover) shows, in the order shown, from the page's first moment.
COVER_STAGES = """window.coverStages = [];
new MutationObserver((records) => {
    for (const r of records) {
        const els = r.type === "attributes" ? [r.target]
            : [...r.addedNodes].flatMap((n) => n.querySelectorAll ? [n, ...n.querySelectorAll("[data-dither]")] : []);
        for (const el of els) if (el.dataset?.dither) window.coverStages.push(el.dataset.dither);
    }
}).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-dither"] });"""

# Each cover's canvas: the size it's drawn at, the size it's shown at, inside the cover's border, its colours, and
# the colour most of its left and right quarters are.
COVER_CANVASES = """(covers) => covers.map((cover) => {
    const c = cover.querySelector("canvas");
    const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const at = (x, y) => { const i = (y * c.width + x) * 4; return `${d[i]},${d[i + 1]},${d[i + 2]}`; };
    const most = (x0, x1) => {
        const n = {};
        for (let y = 0; y < c.height; y++) for (let x = x0; x < x1; x++) n[at(x, y)] = (n[at(x, y)] || 0) + 1;
        return Object.entries(n).sort((a, b) => b[1] - a[1])[0][0].split(",").map(Number);
    };
    const colours = new Set();
    for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) colours.add(at(x, y));
    const q = Math.floor(c.width / 4);
    // How far the canvas's centre is from the cover's (its borders, if any, are the same each side), and where the
    // canvas and the image under it are (CSS pixels, from the window's top left), and the screen's pixels to one.
    const cr = c.getBoundingClientRect(), br = cover.getBoundingClientRect(), ir = cover.querySelector("img").getBoundingClientRect();
    const off = [((cr.left - br.left) + (cr.right - br.right)) / 2, ((cr.top - br.top) + (cr.bottom - br.bottom)) / 2];
    return { width: c.width, height: c.height, shown: parseFloat(c.style.width), inside: cover.clientWidth,
             exact: br.width, off, colours: [...colours], left: most(0, q), right: most(c.width - q, c.width),
             canvas: [cr.x, cr.y, cr.width, cr.height], img: [ir.x, ir.y, ir.width, ir.height], dpr: devicePixelRatio };
})"""


def lined_up(c) -> None:
    """A cover's dither and its image, as COVER_CANVASES measured them, line up: the image is exactly where the
    canvas is, the same size, and the canvas is centred on the cover to within half a screen pixel."""
    assert c["img"] == c["canvas"], c
    assert max(abs(o) * c["dpr"] for o in c["off"]) <= 0.5, c


# Each step a cover takes on its way to its image when pointed at, or back to its dither on leaving: the step
# ("dither" for its dither), its canvas's width, and when (the page's clock).
REVEAL_STEPS = """(cover) => { window.revealSteps = []; window.revealWatch?.disconnect();
    window.revealWatch = new MutationObserver(() => { const step = cover.dataset.reveal ?? "dither";
        window.revealSteps.push({ step, width: cover.querySelector('canvas')?.width, at: performance.now() });
    });
    window.revealWatch.observe(cover, { attributes: true, attributeFilter: ['data-reveal'] }); }"""


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx")
def test_a_cover_safari_hasnt_decoded_yet_in_the_browser(server, tmp_path, new_context):
    """Safari can say an image has loaded before its pixels can be read: drawn then, it's black. The cover's dither is
    made from a bitmap of it instead, so here, where every image drawn straight onto a canvas is black, it's still
    the cover's own colours."""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script("""{ const draw = CanvasRenderingContext2D.prototype.drawImage;
        CanvasRenderingContext2D.prototype.drawImage = function (img, ...rest) {
          draw.call(this, img, ...rest);
          if (img instanceof HTMLImageElement) { this.fillStyle = "#000"; this.fillRect(0, 0, this.canvas.width, this.canvas.height); }
        }; }""")
    page = context.new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)
    page.goto(f"{server}#/rip/{r.json()['id']}")
    cover = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").locator(".cover")
    expect(cover).to_have_attribute("data-dither", "done")
    expect(cover.locator("canvas")).to_have_count(1)       # (drawn once the cover knows its size: can be after done)
    [small] = page.evaluate(COVER_CANVASES, [cover.element_handle()])
    red, blue = small["left"], small["right"]
    assert red[0] > 150 and red[1] < 90 and red[2] < 90, small
    assert blue[2] > 150 and blue[0] < 90, small


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx", "Rips.tsx")
def test_covers_are_dithered_in_the_browser(server, tmp_path, new_context):
    """A cover is shown as a dither of itself in four of its own colours, made at the size it's shown, over the
    image itself, which shows instead when the cover is pointed at or focused with the keyboard. One that was there
    when the page drew it comes up as it is, without developing."""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script(COVER_STAGES)
    page = context.new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)

    page.goto(f"{server}#/rip/{r.json()['id']}")
    expect(in_review(page)).to_be_visible(timeout=60_000)
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    cover = header.locator(".cover")
    expect(cover).to_have_attribute("data-dither", "done")
    # The image is still there, under its dither, as it was: a copy of the cover for the page, its own text none.
    expect(header.locator("img")).to_have_attribute("src", re.compile(r"/art/0\?v="))
    expect(header.locator("img")).to_have_attribute("alt", "")
    expect(header.locator("canvas")).to_have_attribute("aria-hidden", "true")
    [small] = page.evaluate(COVER_CANVASES, [cover.element_handle()])
    # A cell to each CSS pixel at this size (a 9-unit square), the canvas as big as the cover or a part of a cell over,
    # and centred on it (to the screen's pixel), so the dither sits where the image does.
    assert small["shown"] == small["width"] and 0 <= small["width"] - small["inside"] < 1, small
    lined_up(small)
    assert len(small["colours"]) <= 4, small
    red, blue = small["left"], small["right"]
    assert red[0] > 150 and red[1] < 90 and red[2] < 90, small
    assert blue[2] > 150 and blue[0] < 90, small

    # Pointed at: up to the image in steps, each finer or in more colours than the last, then the image itself,
    # all in well under a second (by the page's clock); and back down the same steps when the pointer leaves.
    at_most = 3000 if ON_A_RUNNER else 1000
    visibility = "(el) => getComputedStyle(el).visibility"
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    cover.hover()
    expect(cover).to_have_attribute("data-reveal", "image")
    assert header.locator("img").evaluate(visibility) == "visible"
    assert header.locator("canvas").evaluate(visibility) == "hidden"
    steps = page.evaluate("() => window.revealSteps")
    assert [s["step"] for s in steps] == ["1", "2", "3", "image"], steps
    assert steps[0]["width"] == small["width"] and steps[1]["width"] == steps[2]["width"] == 2 * small["width"], steps
    assert 3 * 85 <= steps[-1]["at"] - steps[0]["at"] < at_most, steps
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    page.mouse.move(600, 10)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert header.locator("canvas").evaluate(visibility) == "visible"
    steps = page.evaluate("() => window.revealSteps")
    assert [s["step"] for s in steps] == ["3", "2", "1", "dither"], steps
    assert [s["width"] for s in steps] == [2 * small["width"], 2 * small["width"], small["width"], small["width"]], steps
    assert 3 * 85 <= steps[-1]["at"] - steps[0]["at"] < at_most, steps
    # With reduced motion, straight to the image and straight back.
    page.emulate_media(reduced_motion="reduce")
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    cover.hover()
    expect(cover).to_have_attribute("data-reveal", "image")
    page.mouse.move(600, 10)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert [s["step"] for s in page.evaluate("() => window.revealSteps")] == ["image", "dither"]
    page.emulate_media(reduced_motion="no-preference")
    # Focused with the keyboard: the image too.
    page.locator("#release-0").get_by_role("button", name="Edit release info").focus()
    page.keyboard.press(BACK_TAB)
    expect(header).to_be_focused()
    assert header.evaluate("(el) => el.matches(':focus-visible')")
    expect(cover).to_have_attribute("data-reveal", "image")
    assert header.locator("canvas").evaluate(visibility) == "hidden"
    page.keyboard.press(TAB)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert header.locator("canvas").evaluate(visibility) == "visible"

    # In the grid of rips the cover is big: a cell is two CSS pixels. Every copy of it, at whatever size, has the same
    # four colours (or fewer).
    page.goto(f"{server}#/rips")
    covers = page.locator(".cover")
    expect(page.get_by_role("main").locator(".cover[data-dither=done]").first).to_be_visible()
    expect(page.locator(".cover:not([data-dither=done])")).to_have_count(0)
    expect(page.locator(".cover:not(:has(canvas))")).to_have_count(0)    # (each drawn once it knows its size)
    shown = page.evaluate(COVER_CANVASES, covers.element_handles())
    big = [c for c in shown if c["inside"] >= 96]
    assert big and len(big) < len(shown), shown
    for c in shown:
        cell = 2 if c["inside"] >= 96 else 1
        assert c["shown"] == c["width"] * cell and 0 <= c["width"] * cell - c["inside"] < cell, c
        lined_up(c)
    assert len({colour for c in shown for colour in c["colours"]}) <= 4, shown
    # None of them developed: they were there when the page drew them.
    stages = page.evaluate("window.coverStages")
    assert "done" in stages and not {"placeholder", "coarse", "finer"} & set(stages), stages


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx", "Rips.tsx")
@pytest.mark.parametrize("dpr", [1, 2, 1.5])
def test_a_cover_s_image_is_where_its_dither_is_in_the_browser(server, tmp_path, new_context, dpr):
    """Pointed at, a cover's image shows exactly where its dither was, at every size a cover is shown, on a screen of
    1, 2 or 1.5 pixels to a CSS pixel, in a window whose width puts the grid's covers between pixels. (The dither is
    whole cells, a little bigger than the cover; the image filled the cover alone, so the two were different sizes,
    a pixel apart at an edge.)"""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    page = new_context(viewport={"width": 1203, "height": 900}, device_scale_factor=dpr).new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)
    for where in (f"#/rip/{r.json()['id']}", "#/rips"):
        page.goto(server + where)
        covers = page.locator(".cover")
        expect(page.get_by_role("main").locator(".cover[data-dither=done]").first).to_be_visible()
        expect(page.locator(".cover:not([data-dither=done])")).to_have_count(0)
        expect(page.locator(".cover:not(:has(canvas))")).to_have_count(0)
        shown = page.evaluate(COVER_CANVASES, covers.element_handles())
        assert any(c["exact"] % 1 for c in shown), shown          # (some of them a fraction of a pixel in size)
        for c in shown:
            lined_up(c)


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx")
@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_a_cover_develops_when_it_arrives(server, tmp_path, new_context, motion):
    """Art that arrives where there was none develops: the drawn record, a coarse dither, a finer one, the cover's
    own. Not for those who'd rather nothing moved: for them, its dither at once."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, reduced_motion=motion)
    context.add_init_script(COVER_STAGES)
    page = context.new_page()
    analysed(page, server)
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    header.click()
    release = page.locator("#release-0")
    expect(release.get_by_text("None yet")).to_be_visible()
    expect(header.locator(".cover")).to_have_count(0)
    page.evaluate("window.coverStages = []")
    page.get_by_label("Choose a cover image").set_input_files(two_colour_cover(tmp_path / "TEST cover.png"))
    expect(header.locator(".cover")).to_have_attribute("data-dither", "done", timeout=10_000)
    stages = page.evaluate("window.coverStages")
    seen = [s for i, s in enumerate(stages) if i == 0 or s != stages[i - 1]]
    if motion == "reduce":
        assert not {"placeholder", "coarse", "finer"} & set(stages), stages
    else:
        steps = iter(seen)
        assert all(s in steps for s in ("placeholder", "coarse", "finer", "done")), seen     # in that order
    # Where a cover is chosen, it's shown as it is.
    expect(page.get_by_test_id("cover-drop").locator("canvas")).to_have_count(0)
    expect(page.get_by_test_id("cover-drop").get_by_role("img")).to_be_visible()


def test_settings_and_offline(server, page):
    from playwright.sync_api import expect
    page.goto(server)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    tabs = page.get_by_role("navigation", name="Settings")
    expect(tabs.get_by_role("link", name="General")).to_have_attribute("aria-current", "page")
    tabs.get_by_role("link", name="Cleanup").click()
    expect(page).to_have_url(re.compile(r"#/settings/cleanup$"))
    expect(page.get_by_role("heading", name="Default Cleanup Settings")).to_be_visible()
    page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    # Loudness's target and limit go on a line of their own, under the choice.
    level = page.get_by_role("radiogroup", name="Default volume")
    level.get_by_role("radio", name="Loudness").click()
    expect(page.get_by_label("Target LUFS")).to_be_visible()
    assert two_lines(level, page.get_by_label("Target LUFS"), page.get_by_label("Max limiting dB"))
    level.get_by_role("radio", name="Peak −1 dB").click()
    expect(page.get_by_label("Target LUFS")).to_be_hidden()
    shoot(page, "5-settings-cleanup")
    tabs.get_by_role("link", name="Files & Output").click()
    expect(page).to_have_url(re.compile(r"#/settings/files-and-output$"))
    expect(page.get_by_role("heading", name="Output Format")).to_be_visible()
    # One format at a time: choosing one replaces the other.
    fmt = page.get_by_role("radiogroup", name="Format")
    fmt.get_by_role("radio", name="AIFF").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "true")
    expect(fmt.get_by_role("radio", name="MP3")).to_have_attribute("aria-checked", "false")
    fmt.get_by_role("radio", name="MP3").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "false")
    shoot(page, "5-settings")
    expect(page.get_by_label("File name template")).to_be_visible()             # (on the same pane, Files & Output)

    # The folders given to `leadertape serve` are shown, on the same pane, and not to be typed over.
    main = page.get_by_role("main")
    expect(main.get_by_text(re.compile(r"› inbox // set by “leadertape serve”$"))).to_be_visible()
    expect(main.get_by_text(re.compile(r"› out // set by “leadertape serve”$"))).to_be_visible()
    expect(page.get_by_label("Recordings folder")).to_have_count(0)

    # Auto-stop, on the Recording pane: off to start with, its time greyed out until it's on.
    tabs.get_by_role("link", name="Recording").click()
    auto = page.get_by_role("switch", name="Auto-stop recording when the record ends")
    after = page.get_by_role("combobox", name="Auto-stop after")
    expect(auto).to_have_attribute("aria-checked", "false")
    expect(after).to_have_text("1 minute")
    expect(after).to_be_disabled()
    after.scroll_into_view_if_needed()
    shoot(page, "5-settings-auto-stop-off")
    auto.click()
    expect(auto).to_have_attribute("aria-checked", "true")
    after.click()
    # 30 seconds is the shortest: a quiet passage can be taken for the run-out.
    expect(page.get_by_role("listbox", name="Auto-stop after").get_by_role("option")).to_have_text(
        ["30 seconds", "1 minute", "2 minutes", "5 minutes"])
    page.get_by_role("option", name="30 seconds").click()
    expect(after).to_have_text("30 seconds")
    page.reload()
    expect(page.get_by_role("combobox", name="Auto-stop after")).to_have_text("30 seconds")
    shoot(page, "5-settings-recording")

    # New rips start with the saved default. Auto-stop is in Settings only, not ticked on New rip.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(page.get_by_text("with normal cleanup applied and peaks at −1 dB")).to_be_visible()
    expect(page.get_by_role("main").get_by_role("link", name="Settings")).to_have_attribute(
        "href", "#/settings/files-and-output")
    expect(page.get_by_text("Stop by itself when the record ends")).to_have_count(0)

    # With the server unreachable, a banner says so; it goes when the server answers again.
    page.route("**/api/**", lambda route: route.abort())
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Cleanup").click()
    expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_visible(timeout=10_000)
    shoot(page, "6-offline")
    expect(page.get_by_text("Leadertape isn't running")).to_have_count(1)   # the banner, not the page too
    page.unroute("**/api/**")
    expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_hidden(timeout=10_000)
    expect(page.get_by_role("radiogroup", name="Default cleanup")).to_be_visible()   # loaded once back


@pytest.fixture
def notifying_server(offline_rip, tmp_path, monkeypatch):
    """A server that sends notifications, into `.sent` instead of macOS."""
    sent: list[str] = []
    monkeypatch.setattr("leadertape.pipeline.notify", sent.append)
    here = tmp_path / "notifying"                  # (beside `server`'s, which a test may want too)
    app = create_app(here / "inbox", here / "out", home=here / "home", services=lambda opts: offline(),
                     fake_input={"file": None})        # (no interface: see `server`)
    for url in serve(app):
        yield url, sent


def test_notifications_in_the_browser(notifying_server, server, page):
    from playwright.sync_api import expect
    url, sent = notifying_server
    page.goto(url)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Notifications").click()
    expect(page.get_by_role("heading", name="Notifications")).to_be_visible()
    # Switched off, the notifications to choose from go; back on, they're as they were.
    show = page.get_by_role("switch", name="Show system notifications")
    expect(show).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("Leadertape is in front")).to_have_count(0)      # (the app's: a browser has none of it)
    made = page.get_by_role("switch", name="Files made")
    expect(made).to_have_attribute("aria-checked", "true")
    made.click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("switch", name="Files made")).to_have_attribute("aria-checked", "false")
    expect(page.get_by_role("switch", name="Ready to review")).to_have_attribute("aria-checked", "true")
    show.click()
    expect(page.get_by_text("Off: Leadertape shows no system notifications")).to_be_visible()
    expect(page.get_by_role("switch", name="Ready to review")).to_have_count(0)
    expect(page.get_by_role("button", name="Send a test notification")).to_have_count(0)
    show.click()
    expect(page.get_by_role("switch", name="Files made")).to_have_attribute("aria-checked", "false")
    # The test is sent whichever are switched on.
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_text("Sent. If nothing appeared")).to_be_visible()
    assert sent == ["Leadertape notifications are working"]
    shoot(page, "7-notifications")

    # Started with --no-notify: the switches can't be changed, and it says why.
    page.goto(server)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Notifications").click()
    expect(page.get_by_text("Off: Leadertape was started with")).to_be_visible()
    expect(page.get_by_role("switch", name="Show system notifications")).to_be_disabled()
    expect(page.get_by_role("switch", name="Ready to review")).to_have_count(0)


def test_theme_in_the_browser(server, new_context):
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, color_scheme="light")
    page = context.new_page()
    theme = lambda: page.evaluate("document.documentElement.dataset.theme")
    paper = lambda: page.evaluate("getComputedStyle(document.documentElement).backgroundColor")
    page.goto(server + "#/settings")
    group = page.get_by_role("radiogroup", name="Theme")

    # System, to start with: it follows the OS, as it changes, with the page open.
    expect(group.get_by_role("radio", name="System")).to_have_attribute("aria-checked", "true")
    assert theme() == "light" and paper() == "rgb(242, 242, 240)"
    expect(page.get_by_text("Light now, as the system is.", exact=True)).to_be_visible()
    page.emulate_media(color_scheme="dark")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert paper() == "rgb(11, 11, 11)"
    expect(page.get_by_text("Dark now, as the system is.", exact=True)).to_be_visible()
    shoot(page, "7-settings-theme")

    # Light or Dark wins over the OS.
    group.get_by_role("radio", name="Light").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    assert paper() == "rgb(242, 242, 240)"
    page.emulate_media(color_scheme="light")
    # Switching snaps every control to the other theme, rather than those with a hover fade fading into it
    # while the page snaps: System, unchosen throughout, is in dark's --ink-2 by the next frame.
    assert page.evaluate("""async () => {
        const radio = (name) => [...document.querySelectorAll('[role=radiogroup][aria-label=Theme] button')]
          .find((b) => b.textContent === name);
        radio('Dark').click();
        await new Promise((r) => requestAnimationFrame(r));
        return getComputedStyle(radio('System')).color;
    }""") == "rgb(194, 194, 192)"
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert page.evaluate("document.querySelector('meta[name=color-scheme]').content") == "dark"

    # It's kept, and set before the app's script runs, so the page never shows light first: with the
    # script held back, the page is already dark.
    page.route("**/assets/*.js", lambda route: route.abort())
    page.reload()
    assert theme() == "dark" and paper() == "rgb(11, 11, 11)"
    page.unroute("**/assets/*.js")
    page.reload()
    expect(page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="Dark")).to_have_attribute(
        "aria-checked", "true")

    # Kept in this browser only: another still follows its own system.
    other = new_context(color_scheme="light").new_page()
    other.goto(server)
    expect(other.locator("html")).to_have_attribute("data-theme", "light")

    # A choice made in one tab reaches the others in the same browser.
    tab = context.new_page()
    tab.goto(server)
    expect(tab.locator("html")).to_have_attribute("data-theme", "dark")
    page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="System").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    expect(tab.locator("html")).to_have_attribute("data-theme", "light")
    assert page.evaluate("localStorage.getItem('leadertape-theme')") is None   # System is no choice kept


def test_what_the_browser_kept_under_the_old_name_in_the_browser(server, page):
    """The app was called vinylrip until December 2026. What a browser kept then (the theme, the sidebar, a rip's EQ)
    is carried over the first time the page opens, before it's drawn; and the page has its new name."""
    from playwright.sync_api import expect
    page.goto(server)
    expect(page).to_have_title("Leadertape: rip vinyl into tagged tracks")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    page.evaluate("""() => { localStorage.clear();
        for (const [k, v] of [["vinylrip-theme", "dark"], ["vinylrip.sidebar", "collapsed"], ["vinylrip.eq.TEST", "{}"],
                              ["another-app", "vinylrip-theme"]]) localStorage.setItem(k, v); }""")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(page.get_by_role("button", name="Sidebar", exact=True)).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("() => Object.fromEntries(Object.entries(localStorage))") == {
        "leadertape-theme": "dark", "leadertape.sidebar": "collapsed", "leadertape.eq.TEST": "{}",
        "another-app": "vinylrip-theme"}


@pytest.mark.looks("Settings.tsx", "Record.tsx")
def test_settings_recording_grows_with_the_pane_in_the_browser(server, page):
    """Settings › Recording: the interface's fields, its meters and their words are as wide as the pane, up to a
    width that reads well (56 rem for the fields, 100 characters for a hint), not a narrow column with room beside
    it."""
    from playwright.sync_api import expect
    page.goto(server + "#/settings/recording")
    interface = page.get_by_role("combobox", name="Interface")
    expect(interface).to_have_text("Test input")
    refresh = page.get_by_role("main").get_by_role("button", name="Refresh the list")
    hint = page.get_by_text("What “Record” records from:")
    level = page.get_by_text("Leadertape can't change the interface's gain: turn its knob.")
    column = hint.locator("..")                        # the row's, beside its name
    fields = lambda: refresh.locator("..").bounding_box()["width"]       # noqa: E731  (the pickers and the refresh)
    char = page.evaluate("""() => { const s = document.createElement("span"); s.className = "text-xs";
        s.textContent = "0".repeat(100); document.body.append(s); const w = s.getBoundingClientRect().width; s.remove();
        return w / 100; }""")
    rem = page.evaluate("() => parseFloat(getComputedStyle(document.documentElement).fontSize)")
    for width in (1100, 1600, 2400):
        resize(page, width)
        room = column.bounding_box()["width"]
        assert abs(fields() - min(room, 56 * rem)) <= 1, (width, fields(), room)
        for words in (hint, level):
            assert abs(words.bounding_box()["width"] - min(room, 100 * char)) <= 1, (width, words.bounding_box(), room)
    assert fields() == 56 * rem and room > 56 * rem            # at 2400 px, as wide as they go, with room to spare


def test_settings_panes_in_the_browser(server, page):
    """Settings opens on the pane its address names (General when it names none, or one there isn't); the
    sidebar's interface opens Recording. The Mac app's own switches never show in a browser. The rumble filter
    follows the cleanup preset until it's changed; mono bass is 100 Hz when on."""
    from playwright.sync_api import expect
    tabs = page.get_by_role("navigation", name="Settings")
    page.goto(server + "#/settings/recording")
    expect(tabs.get_by_role("link", name="Recording")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("heading", name="The end of the record")).to_be_visible()
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)   # it listens, kept or not
    page.goto(server + "#/settings/nothing-here")
    expect(tabs.get_by_role("link", name="General")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("radiogroup", name="Theme")).to_be_visible()
    expect(page.get_by_role("heading", name="The app")).to_have_count(0)
    expect(page.get_by_text("Show the recording in the menu bar")).to_have_count(0)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 0         # no room for the window's buttons
    tabs.get_by_role("link", name="Files & Output").click()
    expect(page.get_by_role("heading", name="Folders")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^Change"))).to_have_count(0)   # the app's folder panel
    # Files and Output were two panes, and are one: their old addresses open it, at its own address.
    expect(tabs.get_by_role("link")).to_have_text(
        ["General", "Recording", "Cleanup", "Files & Output", "Notifications", "Discogs"])
    for old in ("files", "output"):
        page.goto(server + f"#/settings/{old}")
        expect(page).to_have_url(re.compile(r"#/settings/files-and-output$"))
        expect(tabs.get_by_role("link", name="Files & Output")).to_have_attribute("aria-current", "page")
        expect(page.get_by_role("main").get_by_role("heading", level=2)).to_have_text(
            ["Output format", "Folders", "Names"], ignore_case=True)      # what's made first, then where, then names
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Interface")).click()
    expect(page).to_have_url(re.compile(r"#/settings/recording$"))
    expect(tabs.get_by_role("link", name="Recording")).to_have_attribute("aria-current", "page")

    tabs.get_by_role("link", name="Cleanup").click()
    cleanup = page.get_by_role("radiogroup", name="Default cleanup")
    rumble = page.get_by_role("switch", name="Rumble filter")
    mono = page.get_by_role("switch", name="Mono bass", exact=True)
    saved = lambda: page.request.get(server + "api/settings").json()
    expect(cleanup.get_by_role("radio", name="Off")).to_have_attribute("aria-checked", "true")
    expect(rumble).to_have_attribute("aria-checked", "false")
    cleanup.get_by_role("radio", name="Gentle").click()
    expect(rumble).to_have_attribute("aria-checked", "true")                # as the preset says
    assert saved()["derumble"] is None
    rumble.click()
    expect(rumble).to_have_attribute("aria-checked", "false")
    cleanup.get_by_role("radio", name="Strong").click()
    expect(cleanup.get_by_role("radio", name="Strong")).to_have_attribute("aria-checked", "true")
    expect(rumble).to_have_attribute("aria-checked", "false")               # changed, it stays as it was left
    assert saved()["derumble"] is False
    expect(mono).to_have_attribute("aria-checked", "false")
    mono.click()
    expect(mono).to_have_attribute("aria-checked", "true")
    assert saved()["mono_bass"] == 100
    mono.click()
    expect(mono).to_have_attribute("aria-checked", "false")
    assert saved()["mono_bass"] is None
    shoot(page, "5-settings-cleanup-low-end")
    tabs.get_by_role("link", name="Discogs").click()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    shoot(page, "5-settings-discogs")


def test_discogs_is_suggested_only_where_it_can_be_asked(server, page, tmp_path, monkeypatch):
    """Run from source, with no app key and no token, the release info box suggests no Discogs link (it couldn't be
    read), only a copied Discogs page; a token saved in Settings brings Discogs back without a reload, and removing it
    takes it away. With Leadertape's own key, as the app has, Settings has no Discogs pane, unless Discogs turns the
    key away: then it's back, asking for a token. The notice Discogs asks for is in the pane (issue vinylrip#83)."""
    from playwright.sync_api import expect

    from leadertape import discogs
    hint = lambda: page.get_by_text(re.compile(r"^Bandcamp.*: brings the tracks"))          # noqa: E731
    page.goto(server)
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    expect(page.get_by_text("A search", exact=True)).to_be_visible()
    page.goto(server + "#/settings/discogs")
    expect(page.get_by_text("Without it, paste the release's Discogs page instead of its link.")).to_be_visible()
    expect(page.get_by_text("isn't affiliated with, sponsored or endorsed by Discogs", exact=False)).to_be_visible()
    page.get_by_label("Discogs token").fill("TEST-token")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved", exact=True).first).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp, Discogs or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    page.goto(server + "#/settings/discogs")
    page.get_by_role("button", name="Remove").click()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    # The app's own key: Discogs is there, and Settings has no Discogs pane, as there's nothing in it to set. Its
    # address opens General.
    (tmp_path / "discogs-app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "discogs-app.json"))
    tabs = page.get_by_role("navigation", name="Settings")
    page.goto(server + "#/settings/discogs")
    expect(page).to_have_url(re.compile(r"#/settings/general$"))
    expect(tabs.get_by_role("link")).to_have_text(["General", "Recording", "Cleanup", "Files & Output", "Notifications"])
    expect(page.get_by_label("Discogs token")).to_have_count(0)
    shoot(page, "83-settings-own-key")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp, Discogs or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    # Discogs turns the key away: a token is asked for, and its links aren't suggested.
    monkeypatch.setattr(discogs, "_turned_away", True)
    page.goto(server + "#/settings/general")
    tabs.get_by_role("link", name="Discogs").click()
    expect(page.get_by_text("Discogs has stopped accepting Leadertape's own key", exact=False)).to_be_visible()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    shoot(page, "83-settings-discogs-key-turned-away")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")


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


def test_the_files_pane_in_the_browser(own_folders, page):
    """Where recordings and files go, and what they're called: a folder reads as the page writes one, and is typed
    over as a path; it's checked as you leave the field. The example's the whole path, as the names are typed."""
    from playwright.sync_api import expect
    server, home = own_folders
    saved = lambda: page.request.get(server + "api/settings").json()                # noqa: E731
    page.goto(server + "#/settings/files-and-output")
    recordings, files = page.get_by_label("Recordings folder"), page.get_by_label("Processed files folder")
    expect(recordings).to_have_value("Music › Leadertape › Raw Recordings")
    expect(recordings).to_have_attribute("aria-description", str(home / "Music/Leadertape/Raw Recordings"))
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    main = page.get_by_role("main")
    example = "For example: Music › Leadertape › Processed Rips › Artist - Album EP › Artist - Title (Original Mix).mp3"
    expect(main.get_by_text(example)).to_be_visible()
    shoot(page, "f3-1-files-pane")

    # In the field it's a path, to type over. Left as it was, nothing's saved, nor with Esc.
    files.focus()
    expect(files).to_have_value("~/Music/Leadertape/Processed Rips")
    files.blur()
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    files.focus()
    files.fill("~/Elsewhere")
    files.press("Escape")
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    assert saved()["files_folder"] == str(home / "Music/Leadertape/Processed Rips") and not (home / "Elsewhere").exists()

    # One that can't be used: why, with what was typed still there to put right.
    files.focus()
    files.fill("~/Nowhere/Rips")
    files.press("Enter")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    expect(files).to_have_value("~/Nowhere/Rips")
    shoot(page, "f3-2-folder-refused")
    # Checked again: the same answer while it's still so; once what it's to be made in is there, it's made and saved.
    again = main.get_by_role("button", name="Check the folder again")
    again.click()
    expect(main.get_by_role("alert")).to_have_text("Checking…")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    (home / "Nowhere").mkdir()
    again.click()
    expect(files).to_have_value("Nowhere › Rips")
    expect(again).to_have_count(0)
    assert (home / "Nowhere/Rips").is_dir() and saved()["files_folder"] == str(home / "Nowhere/Rips")
    files.focus()
    files.fill("~/Music/Rips")
    files.press("Enter")
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    expect(files).to_have_value("Music › Rips")
    expect(main.get_by_role("alert")).to_have_count(0)
    assert (home / "Music/Rips").is_dir() and saved()["files_folder"] == str(home / "Music/Rips")
    # The example follows the folder, and the names as they're typed.
    expect(main.get_by_text("For example: Music › Rips › Artist - Album EP › Artist - Title (Original Mix).mp3")).to_be_visible()
    page.get_by_label("Folder name template").fill("{label}/{album}")
    expect(main.get_by_text("For example: Music › Rips › Label › Album EP › Artist - Title (Original Mix).mp3")).to_be_visible()
    page.get_by_label("Folder name template").blur()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    assert saved()["output"]["folder"] == "{label}/{album}"
    # Emptied, it's the folder it started as.
    files.focus()
    files.fill("")
    files.press("Enter")
    expect(files).to_have_value("Music › Leadertape › Processed Rips")

    # One iCloud Drive syncs is said, more quietly, and used all the same (issue vinylrip#144).
    (home / "Library/Mobile Documents/com~apple~CloudDocs").mkdir(parents=True)
    recordings.focus()
    recordings.fill("~/Library/Mobile Documents/com~apple~CloudDocs/Vinyl")
    recordings.press("Enter")
    expect(recordings).to_have_value("Library › Mobile Documents › com~apple~CloudDocs › Vinyl")
    synced = main.get_by_text("This is an iCloud Drive, which uploads each recording as it's made", exact=False)
    expect(synced).to_be_visible()
    expect(main.get_by_role("alert")).to_have_count(0)
    shoot(page, "f3-2b-folder-synced")
    recordings.focus()
    recordings.fill("")
    recordings.press("Enter")
    expect(recordings).to_have_value("Music › Leadertape › Raw Recordings")
    expect(synced).to_have_count(0)

    # New rip says where its recording and its files go.
    page.goto(server)
    expect(page.get_by_text("The file is copied into Music › Leadertape › Raw Recordings and opens as a rip.")).to_be_visible()
    expect(page.get_by_text("peaks at −1 dB, in Music › Leadertape › Processed Rips.")).to_be_visible()
    shoot(page, "f3-3-new-rip")


def test_two_releases_have_a_folder_each_in_the_browser(server, page, monkeypatch):
    """A recording with two releases on it: Done lists both folders, and plays two files of one name. Its review's
    "Made" line has the folder they share, which shows them in the Finder with both selected. (And the success
    screen's flourish, not fixed here, is one of the five.)"""
    from playwright.sync_api import expect
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append(", ".join(Path(f).name for f in p)))
    page.add_init_script(FLOURISHES_ASKED)
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\nArtist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n"})
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    assert page.request.post(f"{server}api/jobs/{job}/render", headers=headers).ok
    until(page, server, job, "done", timeout=120)
    page.goto(f"{server}#/rip/{job}")
    files = files_box(page)
    expect(files.get_by_role("listitem")).to_have_count(2)
    for album in ("TEST EP", "TEST LP"):
        expect(files.get_by_role("button", name=re.compile(rf"› out › TEST Artist - {album}$"))).to_be_visible()
    expect(files.get_by_role("listitem").last).to_contain_text("TEST Artist - TEST LP › TEST Artist - Same.mp3")
    play = files.get_by_role("listitem").last.get_by_role("button", name="Play “Same”")
    with page.expect_response(lambda r: "/files/" in r.url and "/peaks" not in r.url) as got:
        play.click()
    assert got.value.ok
    page.wait_for_function(f"() => ({ASKED})().length > 0")
    assert page.evaluate(ASKED)[0]["kind"] in ("ripple", "burst", "groove", "pinwheel", "sparks")
    shoot(page, "f3-4-two-releases")
    page.get_by_role("button", name="Back to review").click()
    made_in = page.get_by_role("button", name=re.compile(r"› out$"))
    expect(made_in).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/out$"))
    made_in.click()
    shown_in_finder(page, shown, ["TEST Artist - TEST EP, TEST Artist - TEST LP"])
    shoot(page, "f3-4-two-releases-made")


def test_settings_in_the_mac_app(server, new_context):
    """Inside the Mac app (which says so before the page loads), General has the app's own switches."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, color_scheme="light")
    context.add_init_script("window.leadertapeHost = {}")
    page = context.new_page()
    page.goto(server + "#/settings")
    expect(page.get_by_role("heading", name="The app")).to_be_visible()
    for name in ("Show the recording in the menu bar", "Show progress on the Dock icon", "Check for updates automatically"):
        expect(page.get_by_role("switch", name=name)).to_have_attribute("aria-checked", "true")
    dock = page.get_by_role("switch", name="Show progress on the Dock icon")
    dock.click()
    expect(dock).to_have_attribute("aria-checked", "false")
    shoot(page, "5-settings-general-in-the-app")


SHELL_TOKEN = "TEST-token-the-shell-made"
# What the Mac app's shell puts in the page before it loads (`pageScript`, mac/Sources/Leadertape/WebView.swift): its
# token among the rest, and `post`, kept here where the app hands it to WebKit.
SHELL_SCRIPT = """window.leadertapeHostCalls = [];
window.leadertapeHost = {version: "TEST", switches: {}, microphone: "allowed", token: %s,
  post: (message) => window.leadertapeHostCalls.push(message)};"""


@pytest.fixture
def shell_server(offline_rip, tmp_path):
    """The engine as the Mac app starts it (`leadertape serve --app`), with the shell's token: `server`'s recording,
    and a pretend interface playing it."""
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / RECORDING)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=SHELL_TOKEN, app_shell=True,
                     services=lambda opts: offline(), fake_input={"file": str(rec), "speed": 1})
    yield from serve(app)


def test_the_page_in_the_app_is_given_the_token_by_the_shell_in_the_browser(shell_server, new_context, tmp_path):
    """In the Mac app the engine asks every request for its token, and the page isn't written with it (issue vinylrip#141).
    The shell gives the page it (`window.leadertapeHost.token`), for the header of what the page sends itself, and puts
    it in the web view's cookies before the page loads, for everything else: the page and its scripts, the event
    streams, the recording played through the page's audio, a made file on an <audio> element, a cover, a download.
    Here the browser is the app's window: the cookie added to it as the shell adds it, and the script before the page."""
    import subprocess
    from playwright.sync_api import expect
    server = shell_server
    # Anything else on the Mac that reaches the engine is refused, the page and all.
    stranger = new_context().new_page()
    r = stranger.goto(server)
    assert r.status == 403 and SHELL_TOKEN not in r.text()
    expect(stranger.locator("body")).to_have_text("Leadertape's engine answers only the Leadertape app.")

    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_cookies([{"name": "leadertape_token", "value": SHELL_TOKEN, "url": server, "httpOnly": True,
                          "sameSite": "Strict"}])
    context.add_init_script(SHELL_SCRIPT % json.dumps(SHELL_TOKEN))
    page = context.new_page()
    seen: list[tuple[str, int, str]] = []
    page.on("response", lambda r: seen.append((r.request.resource_type, r.status, r.url)))
    with page.expect_response(lambda r: r.url.endswith("/api/record/events"), timeout=STARTS) as listening:
        page.goto(server)                                       # New rip, which listens to the interface
    assert listening.value.status == 200
    assert SHELL_TOKEN not in page.content() and page.evaluate("document.cookie") == ""       # (HttpOnly)
    # A change the page makes itself: a setting.
    page.goto(server + "#/settings/cleanup")
    page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()

    # A rip, made, by the API with the shell's token; then a made file played, on its <audio> element.
    made(page, server, token=SHELL_TOKEN)
    files = files_box(page)
    files.get_by_role("button", name="Play “First”").click()
    page.wait_for_function(f"() => {AUDIO}.currentTime > 0.2", timeout=10_000)
    files.get_by_role("button", name="Pause “First”").click()
    # The report, downloaded.
    page.get_by_role("button", name="View report").first.click()
    report = page.get_by_role("dialog", name="Report")
    with page.expect_download() as download:
        report.get_by_role("link", name="Download Markdown").click()
    assert "| TEST Artist - First.mp3 |" in Path(download.value.path()).read_text()
    page.keyboard.press("Escape")
    # The recording, played through the page's audio, and a cover chosen and shown.
    page.get_by_role("button", name="Back to review").click()
    play = page.get_by_role("button", name="Play", exact=True)
    play.click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.keyboard.press("Space")
    cover = tmp_path / "TEST sleeve.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=300x200", "-frames:v", "1",
                    str(cover)], check=True)
    page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").click()
    page.get_by_label("Choose a cover image").set_input_files(cover)
    thumb = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").locator("img")
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=thumb.element_handle(timeout=10_000))

    assert [x for x in seen if x[1] == 403] == []
    kinds = {kind for kind, _, _ in seen}
    assert {"document", "script", "stylesheet", "fetch", "eventsource", "image"} <= kinds, kinds
    # The made file's own request (WebKit calls it `other`, Chromium `media`): played above, so let through.
    assert any(re.search(r"/files/[^/]+\.mp3$", url) and status < 300 for _, status, url in seen), seen


@pytest.fixture
def fake_host_server(tmp_path):
    """`leadertape serve --fake-host`: the page with a pretend Mac app in place of the real one. No interface."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": None}, fake_host=True)
    yield from serve(app)


def test_the_pretend_app_in_the_browser(fake_host_server, page):
    """Under `--fake-host` the page is as the Mac app shows it: room for the window's buttons in the title bar, and
    the app's own switches in Settings, which the pretend app keeps. Every message to it is kept, in order; it
    answers a folder or a file with a path typed into a box, and sends the page what the app would."""
    from playwright.sync_api import expect
    # (The page also tells the app things of its own accord: that it has drawn, the theme, where the title bar is.
    # Those are the bridge's, tested below; here, only what this test makes it say.)
    calls = lambda *names: [c for c in page.evaluate("window.leadertapeHostCalls") if c["name"] in names]
    page.goto(fake_host_server + "#/settings")
    expect(page.get_by_role("heading", name="The app")).to_be_visible()
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 78         # the window's buttons go before it

    dock = page.get_by_role("switch", name="Show progress on the Dock icon")
    menu_bar = page.get_by_role("switch", name="Show the recording in the menu bar")
    expect(dock).to_have_attribute("aria-checked", "true")
    expect(menu_bar).to_have_attribute("aria-checked", "true")
    dock.click()
    menu_bar.click()
    expect(dock).to_have_attribute("aria-checked", "false")
    expect(menu_bar).to_have_attribute("aria-checked", "false")
    assert calls("setAppSwitch") == [{"name": "setAppSwitch", "args": ["dock_progress", False]},
                                     {"name": "setAppSwitch", "args": ["menu_bar", False]}]
    assert page.evaluate("window.leadertapeHost.switches") == {"menu_bar": False, "dock_progress": False,
                                                               "check_for_updates": True}
    shoot(page, "a4-settings-in-the-pretend-app")
    page.goto(fake_host_server + "#/")                    # Settings again: the switches as they were left
    page.goto(fake_host_server + "#/settings")
    expect(dock).to_have_attribute("aria-checked", "false")
    expect(menu_bar).to_have_attribute("aria-checked", "false")

    # What the app would send the page.
    page.evaluate("""() => { window.heard = [];
        addEventListener("leadertape:host", (e) => window.heard.push(e.detail)); }""")
    page.evaluate("""window.leadertapeHost.send("navigate", {hash: "#/rips"})""")
    assert page.evaluate("window.heard") == [{"name": "navigate", "hash": "#/rips"}]

    # A folder, answered with what's typed; a file, not answered (Esc).
    page.evaluate("""window.leadertapeHost.post({name: "chooseFolder", args: ["/Volumes/Records"], id: 1})""")
    panel = page.get_by_role("dialog", name="Choose a folder")
    path = panel.get_by_role("textbox", name="Path")
    expect(path).to_have_value("/Volumes/Records")
    expect(path).to_be_focused()
    shoot(page, "a4-the-pretend-folder-panel")
    path.fill("~/Music/Vinyl")
    panel.get_by_role("button", name="Choose").click()
    expect(panel).to_have_count(0)
    page.evaluate("""window.leadertapeHost.post({name: "chooseFile", args: ["locate"], id: 2})""")
    panel = page.get_by_role("dialog", name="Locate the recording")
    expect(panel.get_by_role("button", name="Choose")).to_be_disabled()      # nothing typed yet
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)     # gone, not only hidden: it answers as it closes, just after
    assert page.evaluate("window.heard")[1:] == [{"name": "answer", "id": 1, "value": "~/Music/Vinyl"},
                                                 {"name": "answer", "id": 2, "value": None}]
    assert [c["name"] for c in calls("chooseFolder", "chooseFile")] == ["chooseFolder", "chooseFile"]


def test_settings_listens_to_the_kept_interface_in_the_browser(record_server, page):
    """The Recording pane's meter is New rip's: it listens without being asked while the pane is open, and stops
    when another pane is chosen."""
    from playwright.sync_api import expect
    token = page.request.get(record_server).text()
    token = re.search(r'name="leadertape-token" content="([^"]+)"', token)[1]
    r = page.request.put(record_server + "api/settings", headers={"x-leadertape-token": token},
                         data={"record_device": "Test input", "record_hostapi": "Test"})
    assert r.ok, r.text()
    page.goto(record_server + "#/settings/recording")
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    expect(page.get_by_label("L clip light: clipped")).to_be_visible()
    assert record_phase(page, record_server) == "checking"
    shoot(page, "5-settings-recording-listening")
    # Another pane: it stops. Back: it listens again, until another pane is chosen again.
    tabs = page.get_by_role("navigation", name="Settings")
    tabs.get_by_role("link", name="Cleanup").click()
    expect(page.get_by_role("radiogroup", name="Default cleanup")).to_be_visible()
    until_idle(page, record_server, 4)
    tabs.get_by_role("link", name="Recording").click()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    tabs.get_by_role("link", name="Cleanup").click()
    until_idle(page, record_server, 4)


def test_keeping_the_macs_default_interface_in_the_browser(record_server, page):
    """With no interface kept, Settings and New rip show the Mac's default, and listen to it; choosing that one,
    though it's already shown, keeps it."""
    from playwright.sync_api import expect
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(record_server).text())[1]
    kept = lambda: page.request.get(record_server + "api/settings").json()["record_device"]
    for where in ("#/settings/recording", "#/"):
        r = page.request.put(record_server + "api/settings", headers={"x-leadertape-token": token},
                             data={"record_device": None, "record_hostapi": None})
        assert r.ok, r.text()
        page.goto(record_server + where)
        expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
        expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
        assert kept() is None
        page.get_by_role("combobox", name="Interface").click()
        page.get_by_role("option", name=re.compile(r"^Test input"), selected=True).click()
        expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
        assert kept() == "Test input"
        page.goto(record_server + "#/rips")                       # left: it stops
        until_idle(page, record_server, 4)


def record_phase(page, url) -> str:
    return page.request.get(url + "api/record").json()["phase"]


def until_idle(page, url, timeout: float) -> None:
    """Until the recorder is idle: nothing listening, nothing recording."""
    deadline = time.monotonic() + timeout
    while (phase := record_phase(page, url)) != "idle":
        assert time.monotonic() < deadline, f"the recorder is still {phase}"
        time.sleep(0.1)


def test_record_in_the_browser(record_server, page):
    """New rip's meter, record (on the rip's own page at once), see the meters, what's happening and the advice,
    stop: the rip asks what it was. Start again keeps the rip, waiting for another take, its meter listening."""
    from playwright.sync_api import expect
    page.goto(record_server)                                          # New rip: recording starts here
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    expect(page.get_by_text("isn't allowed to record")).to_have_count(0)     # the app's microphone: not in a browser
    # The rate the interface is set to, to read, not to choose: Leadertape doesn't set it.
    expect(page.get_by_label("Sample rate")).to_have_text("48 kHz")
    expect(page.get_by_role("combobox", name="Sample rate")).to_have_count(0)
    # No interface has been chosen yet, so New rip has fallen back to the Mac's default: it listens to that.
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    expect(page.get_by_label("L clip light: clipped")).to_be_visible()
    shoot(page, "7b-record-check")
    # Its list of interfaces: the one chosen ticked, the Mac's default input said so.
    page.get_by_role("combobox", name="Interface").click()
    expect(page.get_by_role("option", name="Test input // the Mac's default input", selected=True)).to_be_visible()
    shoot(page, "7c-record-interfaces")
    page.keyboard.press("Escape")
    expect(page.get_by_role("listbox", name="Interface")).to_be_hidden()
    expect(page.get_by_role("combobox", name="Interface")).to_be_focused()
    expect(page.get_by_role("button", name="Stop listening")).to_have_count(0)    # it listens all the time
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)   # the rip exists from Record
    expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
    banner = page.get_by_role("banner")
    expect(banner.get_by_text("REC", exact=True)).to_be_visible()                # what's running, on every page
    sidebar = page.get_by_role("navigation", name="Sidebar")
    expect(sidebar.get_by_role("list", name="Recent").get_by_role("link", name=re.compile(r"^Recording, Today at "))
           ).to_contain_text("Recording")                                         # its chip, under Recent
    expect(page.get_by_text("Start the side again", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text(re.compile(r"Clipped [\d,]+ times, first at 0:1"))).to_be_visible()
    expect(page.get_by_text("It's there with the needle up, so it's the setup")).to_be_visible()
    expect(page.get_by_text("Playing", exact=True)).to_be_visible(timeout=20_000)
    shoot(page, "8-recording")
    page.get_by_role("button", name="Dismiss").first.click()
    expect(page.get_by_text("Start the side again", exact=True)).to_be_hidden(timeout=5_000)
    # Release info takes 70% of the width, Notes 30%; what happens next is said in the bar at the
    # bottom (when the rip was started is in the title bar and the sidebar), once there's release info to go on.
    section = lambda name: page.get_by_role("heading", name=name, exact=True).locator("xpath=ancestor::section[1]")  # noqa: E731
    info, notes = section("Release info").bounding_box(), section("Notes").bounding_box()
    assert 0.28 < notes["width"] / (info["width"] + notes["width"]) < 0.32
    next_step = page.get_by_text("When recording stops, the app will ID the tracks.")
    expect(next_step).to_have_count(0)
    expect(page.get_by_text(re.compile(r"^Recording // ", re.I))).to_have_count(0)
    page.get_by_label("Release info").fill(PAGE)
    expect(next_step).to_be_visible()
    expect(page.get_by_text("TEST EP", exact=True)).to_be_visible()
    expect(next_step.locator("xpath=..").get_by_role("button", name="Stop", exact=True)).to_be_visible()   # in the bar
    page.get_by_label("Release info").fill("")
    page.wait_for_timeout(1500)                       # (emptied on the rip too, so Stop asks for it as before)

    # One take at a time: New rip waits for it.
    sidebar.get_by_role("link", name="New rip").click()
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_disabled()
    page.get_by_role("link", name="open it").click()
    page.get_by_role("button", name="Stop", exact=True).click()

    # (The recording has its own Release info box, so the rip asking for it is told by the stage it's at.)
    stages = page.get_by_role("list", name="Stages")
    expect(stages.locator("[aria-current=step]")).to_have_text("Release info", timeout=20_000)
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="ID tracks", exact=True)).to_be_disabled()
    shoot(page, "9-rip-after-recording")

    page.get_by_role("button", name="Start again").click()          # the take to the Trash; the rip stays
    expect(page.get_by_text("Waiting for its recording")).to_be_visible()
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_enabled()
    expect(stages.locator("[aria-current=step]")).to_have_text("Record")
    # Waiting for its take, the rip's own Record box listens, as New rip does, with the same line under its meter.
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible()
    expect(page.get_by_role("button", name="Check level")).to_have_count(0)
    expect(page.get_by_role("button", name="Stop checking")).to_have_count(0)
    shoot(page, "9b-rip-record-box-listening")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    until_idle(page, record_server, 5)                         # left: it stops


# What the waveform's canvas shows, in its own pixels: the Now line (the column in light mode's accent, near the top),
# the rightmost column with audio in it (light mode's ink; -1: none), how many columns have audio, and the scale.
DRAWN = """([c, [r, g, b], [ar, ag, ab]]) => {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    const at = (x, y) => 4 * (y * c.width + x);
    let now = -1, right = -1, columns = 0;
    for (let x = 0; x < c.width; x++) {
      const i = at(x, 2);
      if (now < 0 && d[i] === ar && d[i + 1] === ag && d[i + 2] === ab) now = x;
      for (let y = 0; y < c.height; y++) {
        const k = at(x, y);
        if (d[k + 3] === 255 && d[k] === r && d[k + 1] === g && d[k + 2] === b) { right = x; columns++; break; }
      }
    }
    return { now, right, columns, width: c.width, dpr: c.width / c.clientWidth };
}"""
LIGHT_ACCENT = (255, 79, 0)                              # --accent, light (index.css)


def test_the_recording_is_drawn_up_to_now_in_the_browser(record_server, page):
    """While it records, the waveform shows the last six minutes: a Now line 84% of the way across, where it's seen
    (the line drawn, and its label), the newest audio drawn just left of it and nothing right of it; and it slides
    left, from a Start marker that moves with it, until six minutes have passed."""
    from playwright.sync_api import expect
    page.goto(record_server)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    expect(page.get_by_text("Playing", exact=True)).to_be_visible(timeout=20_000)
    wave = page.get_by_label("The recording's waveform")
    pressed = wave.locator("xpath=..").get_by_text("Start", exact=True)
    now_label = page.get_by_text("Now", exact=True)
    expect(pressed).to_be_visible()
    seen = []
    for _ in range(3):                                   # as it slides left, a few times over
        page.wait_for_timeout(700)
        drawn = page.evaluate(DRAWN, [wave.element_handle(), list(LIGHT_INK), list(LIGHT_ACCENT)])
        box, label = wave.bounding_box(), now_label.bounding_box()
        assert abs(drawn["now"] - 0.84 * drawn["width"]) <= 2, drawn                 # the line, where it's drawn
        assert abs(box["x"] + drawn["now"] / drawn["dpr"] - label["x"]) <= 2         # and its label beside it
        assert drawn["now"] - 4 <= drawn["right"] < drawn["now"], drawn               # audio up to Now, none past it
        seen.append((pressed.bounding_box()["x"], drawn["columns"]))
    assert seen[0][0] > seen[1][0] > seen[2][0], seen    # Start slides left with the audio...
    assert seen[0][1] < seen[1][1] < seen[2][1], seen    # ...and there's more audio drawn each time
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(page.get_by_role("button", name="ID tracks", exact=True)).to_be_visible(timeout=20_000)


# How a turning record turns: each running animation's name, length (ms), steps (a CSS animation's timing function
# is its keyframes') and how many times it goes round.
TURNS = """els => els.map((el) => el.getAnimations().map((a) => {
    const t = a.effect.getComputedTiming();
    return [a.animationName, a.playState, t.duration, a.effect.getKeyframes()[0].easing, t.iterations];
}))"""


# Each record's turn: whether it's running, how far it's got (ms), and the angle it's drawn at. Read once a pause
# has taken effect (a CSS pause lands on the next frame, and the turn's time runs on until it does).
WHERE = """els => Promise.all(els.map(async (el) => { const [a] = el.getAnimations(); await a.ready;
    return [a.playState, a.currentTime, getComputedStyle(el).transform]; }))"""


@pytest.mark.looks("ReleaseCover.tsx", "Record.tsx", "Rips.tsx", "Shell.tsx")
def test_the_disc_turns_while_it_records_in_the_browser(record_server, page):
    """While a rip records, its drawn record turns, at 33⅓ rpm (a turn in 1.8 s) in twelve steps: in the sidebar,
    in its page's header and on Rips. Not for those who'd rather nothing moved, and not once it's stopped: then it
    stays at the angle it reached, not jumping back to the start."""
    from playwright.sync_api import expect
    page.goto(record_server)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    rip_page = page.url
    turning = page.locator(".disc-turn")
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent")
    expect(recent.get_by_role("link").first.locator(".disc-turn")).to_have_count(1)     # the sidebar's
    expect(turning).to_have_count(2)                                                       # and the header's
    one_turn = [["disc-turn", "running", 1800, "steps(12)", float("inf")]]
    assert turning.evaluate_all(TURNS) == [one_turn, one_turn]
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    expect(page.get_by_role("main").get_by_role("listitem").locator(".disc-turn")).to_have_count(1)  # its tile on Rips
    expect(turning).to_have_count(2)
    assert turning.evaluate_all(TURNS) == [one_turn, one_turn]
    page.emulate_media(reduced_motion="reduce")
    assert turning.evaluate_all(TURNS) == [[], []]                                         # still
    page.emulate_media(reduced_motion="no-preference")

    page.goto(rip_page)
    expect(turning).to_have_count(2)
    page.wait_for_timeout(400)                           # a few steps round
    page.get_by_role("button", name="Stop", exact=True).click()
    # Dead still at Stop, while it saves and after, where it got to: its turn paused, not gone (which would put it
    # back at the start), and not moving on.
    stopped = turning.and_(page.locator(".disc-stopped"))
    expect(stopped).to_have_count(2)
    where = stopped.evaluate_all(WHERE)
    assert all(state == "paused" and at > 0 for state, at, _ in where), where
    page.wait_for_timeout(400)
    assert stopped.evaluate_all(WHERE) == where
    expect(page.get_by_role("button", name="ID tracks", exact=True)).to_be_visible(timeout=20_000)
    assert all(state == "paused" for state, _, _ in turning.evaluate_all(WHERE))


def test_new_rip_listens_to_the_kept_interface_by_itself_in_the_browser(record_server, page):
    """With the interface Settings keeps plugged in (or not: see test_keeping_the_macs_default_interface), New rip
    listens without being asked, and stops when it's left."""
    from playwright.sync_api import expect
    page.goto(record_server)
    token = page.evaluate("document.querySelector('meta[name=leadertape-token]').content")
    r = page.request.put(record_server + "api/settings", headers={"x-leadertape-token": token},
                         data={"record_device": "Test input", "record_hostapi": "Test"})
    assert r.ok, r.text()
    page.reload()
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    assert record_phase(page, record_server) == "checking"
    # Left, it stops listening.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    until_idle(page, record_server, 4)
    # Back, it listens again; a second window on New rip shares the check, and neither says anything's wrong.
    page.go_back()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    other = page.context.new_page()
    other.goto(record_server)
    expect(other.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    for p in (page, other):
        expect(p.get_by_text("Leadertape is already checking the level")).to_have_count(0)
    other.close()


@pytest.mark.looks("Record.tsx", "Shell.tsx")
def test_nothing_jumps_as_the_interfaces_are_listed_in_the_browser(record_server, page):
    """The Mac takes a moment to list its interfaces as the app opens: until then New rip's "Record it now" and the
    sidebar's Interface are as tall as they'll be with one, so nothing under or over them moves as it's found."""
    from playwright.sync_api import expect
    held, listed = [], []
    page.route("**/api/record/inputs*", lambda route: route.continue_() if listed else held.append(route))
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(record_server)
    foot = page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile("^Interface"))
    record = page.get_by_role("button", name="Record", exact=True)
    expect(page.get_by_text("Loading interfaces")).to_have_count(2)
    expect(page.get_by_text("of disk space")).to_be_visible()
    places = lambda: (foot.bounding_box()["height"], record.bounding_box()["y"])  # noqa: E731
    waiting = places()
    listed.append(True)
    for route in held:
        route.continue_()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    expect(foot).to_contain_text("Test input")
    assert places() == pytest.approx(waiting, abs=0.5)
    expect(foot).to_have_attribute("aria-description",
                                   "The interface used to record from. Change it in Settings or on a “New rip”.")


def test_the_monitor_button_in_the_browser(record_server, page):
    """Monitor, beside the meters on New rip, Settings › Recording, a rip's own Record box and while it records: off
    until first turned on, then as it was left, the same on every page (and no row for it among the settings).
    Killed partway through a take, it turns off for that take, saying why; the next starts with it on. (The pretend
    interface's monitor plays to a null output.)"""
    from playwright.sync_api import expect
    page.goto(record_server)
    monitor = page.get_by_role("button", name="Monitor", exact=True)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    expect(monitor).to_have_attribute("aria-pressed", "false")
    expect(monitor.locator("xpath=..")).to_have_attribute("aria-description", re.compile(r"direct monitoring"))
    page.mouse.move(*AWAY)
    shoot(page, "7d-record-monitor-off")
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "true")
    recorder = served[record_server].state.recorder
    until_true(lambda: page.request.get(record_server + "api/record").json()["monitor_output"] == "Pretend output")
    page.mouse.move(*AWAY)
    shoot(page, "7e-record-monitor-on")
    # Settings › Recording: on there too, with no row of its own; turned off there, it's off on New rip.
    page.goto(record_server + "#/settings/recording")
    expect(monitor).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_text("Monitor", exact=True)).to_have_count(1)                # only the button
    expect(page.get_by_role("switch", name=re.compile("Monitor"))).to_have_count(0)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    page.mouse.move(*AWAY)
    shoot(page, "5b-settings-recording-monitor")
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "false")
    page.goto(record_server)
    expect(monitor).to_have_attribute("aria-pressed", "false")
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "true")
    # Another window shows it as it is, and pressed there, it's off here too.
    other = page.context.new_page()
    other.goto(record_server + "#/settings/recording")
    there = other.get_by_role("button", name="Monitor", exact=True)
    expect(there).to_have_attribute("aria-pressed", "true")
    there.click()
    expect(monitor).to_have_attribute("aria-pressed", "false")
    other.close()
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "true")
    # Recording: on, as it was left; killed, it turns off for the take and says why; on again for the next.
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    expect(monitor).to_have_attribute("aria-pressed", "true")
    until_true(lambda: recorder.mode == "record" and recorder.monitor_proc is not None
          and page.request.get(record_server + "api/record").json()["monitor_output"])
    page.mouse.move(*AWAY)
    shoot(page, "8c-recording-monitor-on")
    os.kill(recorder.monitor_proc.pid, signal.SIGKILL)
    expect(monitor).to_have_attribute("aria-pressed", "false", timeout=10_000)
    expect(page.get_by_text("Monitoring stopped unexpectedly.")).to_be_visible()
    page.mouse.move(*AWAY)
    shoot(page, "8d-recording-monitor-stopped")
    page.get_by_role("button", name="Start again").click()
    expect(page.get_by_text("Waiting for its recording")).to_be_visible()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    expect(monitor).to_have_attribute("aria-pressed", "true")                      # the next starts with it on
    expect(page.get_by_text("Monitoring stopped unexpectedly.")).to_have_count(0)
    page.mouse.move(*AWAY)
    shoot(page, "9c-rip-record-box-monitor")
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "false")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    until_idle(page, record_server, 5)


def until_true(what, timeout: float = 15.0):
    """Until `what()` is true; its value."""
    deadline = time.monotonic() + timeout
    while not (got := what()):
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.1)
    return got


@pytest.fixture
def microphone_server(tmp_path):
    """A server whose pretend interface is the Mac's own microphone."""
    import subprocess
    import takes as T
    take = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=T.take(T.up(3), T.music(60, peak=0.3)).astype("float32").tobytes(),
                   check=True)
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(),
                     fake_input={"file": str(take), "speed": 1, "name": "MacBook Pro Microphone", "microphone": True})
    yield from serve(app)


def test_the_monitor_is_greyed_out_for_the_macs_microphone_in_the_browser(microphone_server, page):
    """It listens to the Mac's own microphone, as to anything selected, but never plays it: the button is greyed out,
    saying why, and the server refuses to start the monitor."""
    from playwright.sync_api import expect
    server = microphone_server
    page.goto(server)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    monitor = page.get_by_role("button", name="Monitor", exact=True)
    expect(monitor).to_be_disabled()
    expect(monitor).to_have_attribute("aria-pressed", "false")
    expect(monitor.locator("xpath=..")).to_have_attribute(
        "aria-description", "Leadertape doesn't play a microphone (the Mac's, a display's, a phone's or headphones'), so "
        "it can't feed back through the speakers or play the room into headphones.")
    page.mouse.move(*AWAY)
    shoot(page, "7f-record-monitor-microphone")
    token = page.evaluate("document.querySelector('meta[name=leadertape-token]').content")
    r = page.request.post(server + "api/record/monitor/on", headers={"x-leadertape-token": token})
    assert r.status == 400 and "doesn't play a microphone" in r.json()["detail"]
    assert served[server].state.recorder.monitor_proc is None
    page.goto(server + "#/settings/recording")
    expect(monitor).to_be_disabled()
    page.goto(server + "#/rips")
    until_idle(page, server, 5)


@pytest.fixture
def fake_input_server(tmp_path):
    """make(**fake): a server whose pretend interface is `fake` (record_worker.FakeInput), playing a quiet side."""
    import subprocess
    import takes as T
    take = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=T.take(T.up(3), T.music(60, peak=0.3)).astype("float32").tobytes(),
                   check=True)
    running = []

    def make(**fake):
        here = tmp_path / f"server-{len(running)}"
        app = create_app(here / "inbox", here / "out", home=here / "home", notify=False,
                         services=lambda opts: offline(), fake_input={"file": str(take), **fake})
        running.append(serve(app))
        return next(running[-1])
    yield make
    for server in running:
        next(server, None)


def checks_started(url) -> list:
    """Each check the server at `url` is asked to start, from now on."""
    recorder = served[url].state.recorder
    asked, start = [], recorder.start

    def counted(mode, **kw):
        if mode == "check":
            asked.append(time.monotonic())
        return start(mode, **kw)
    recorder.start = counted
    return asked


def test_a_check_that_stops_by_itself_starts_again_in_the_browser(fake_input_server, page):
    """With no button to start it, a check that stops by itself (the interface unplugged, here a pretend one that
    stops sending anything) starts again by itself."""
    from playwright.sync_api import expect
    server = fake_input_server(speed=2, stall_at=8.0)
    asked = checks_started(server)
    page.goto(server)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    until_true(lambda: len(asked) >= 2, timeout=30)             # (8 s at twice the speed, then 3 s with nothing)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    page.goto(server + "#/rips")
    until_idle(page, server, 5)


def test_a_check_that_cant_listen_says_why_and_tries_again_in_the_browser(fake_input_server, page):
    """One that stops by itself straight away (here the pretend interface is gone from the start) isn't started
    again in a loop: the line under the meter says why, and it's tried again when the window comes back to the
    front."""
    from playwright.sync_api import expect
    server = fake_input_server(speed=1, gone_at=0.0)
    asked = checks_started(server)
    page.goto(server)
    why = page.get_by_text(re.compile(r"^The interface, “Test input”, stopped at 0:0\d: was it unplugged"))
    expect(why).to_be_visible(timeout=15_000)
    page.mouse.move(*AWAY)
    shoot(page, "7g-record-cant-listen")
    page.wait_for_timeout(3000)
    assert len(asked) == 1                                  # not again by itself
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    until_true(lambda: len(asked) == 2)
    expect(why).to_be_visible(timeout=15_000)
    page.goto(server + "#/rips")
    until_idle(page, server, 5)


def test_the_interface_unplugged_while_recording_in_the_browser(unplugged_server, page):
    """The take stops by itself, and its rip says why, keeping what was recorded."""
    from playwright.sync_api import expect
    page.goto(unplugged_server + "#/record")                        # (the old address: New rip)
    page.get_by_label("Release info").fill("TEST Artist – TEST EP\nA1  First  0:30\n")
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    expect(page.get_by_text("What was recorded is kept.")).to_be_visible(timeout=30_000)
    expect(page.get_by_role("main").get_by_text("Check the recording")).to_be_visible()
    expect(page.get_by_label("Release info")).to_have_value("TEST Artist – TEST EP\nA1  First  0:30\n")
    expect(page.get_by_role("button", name="ID tracks anyway", exact=True)).to_be_enabled()   # not started: look first
    shoot(page, "8b-record-unplugged")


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


# Whether the title's font was there as the page told the pretend app it's ready.
WATCH_READY = """(() => {
  let calls;
  Object.defineProperty(window, "leadertapeHostCalls", { get: () => calls, set: (list) => {
    calls = list;
    list.push = (call) => {
      if (call.name === "ready") window.fontAtReady = document.fonts.check('700 1rem "JetBrains Mono Variable"', "Leadertape");
      return Array.prototype.push.call(list, call);
    };
  } });
})()"""


@pytest.mark.parametrize("font", ["slow", "missing"])
def test_the_page_is_ready_once_its_title_is_in_its_font_in_the_browser(fake_host_server, page, font):
    """The app's launch screen lands its name on the page's own title as the page says it's ready: so not before the
    title's font has loaded, however slowly it comes. One that can't be had doesn't hold the page up."""
    page.add_init_script(WATCH_READY)

    def serve_font(route):
        if font == "missing":
            return route.abort()
        time.sleep(0.4)
        route.continue_()
    page.route("**/jetbrains-mono-latin-wght-normal-*.woff2", serve_font)
    page.goto(fake_host_server)
    host_told(page, "ready")
    assert len(host_calls(page, "ready")) == 1
    if font == "slow":
        assert page.evaluate("window.fontAtReady") is True


def test_the_page_tells_the_app_in_the_browser(fake_host_server, page):
    """Of its own accord, the page tells the app the theme and that it has drawn, once, and where its title bar is
    and the things to click in it (the app drags the window by the rest), again whenever they move. It obeys the
    app's events: going to a page, the sidebar, full screen (no room for the window's buttons). ⌘, and ⌃⌘S are the
    app's menus' keys there, so the page leaves them to the app."""
    from playwright.sync_api import expect
    page.goto(fake_host_server + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    host_told(page, "ready")
    host_told(page, "titleBar")
    assert host_calls(page, "themeChanged", "ready") == [{"name": "themeChanged", "args": ["system"]},
                                                         {"name": "ready", "args": []}]

    # The title bar: 38px, with the sidebar toggle to click, and nothing where the window's buttons are. The title,
    # "Leadertape" in the middle, is the window's: no link, and in no hole, so a press there moves the window and a
    # double-click zooms it, as on the rest of the bar.
    place = host_calls(page, "titleBar")[-1]["args"][0]
    # (Each hole in whole pixels, as the page rounds them: within a pixel of the box Playwright measures.)
    near = lambda el, holes: any(all(abs(h - v) <= 1 for h, v in zip(hole, (el["x"], el["y"], el["width"], el["height"])))
                                 for hole in holes)
    inside = lambda x, y, holes: any(h[0] <= x <= h[0] + h[2] and h[1] <= y <= h[1] + h[3] for h in holes)  # noqa: E731
    assert place["height"] == 38
    assert near(page.locator("#sidebar-toggle").bounding_box(), place["holes"])
    assert all(h[0] >= 78 for h in place["holes"])
    banner = page.get_by_role("banner")
    expect(banner.get_by_role("link", name="Leadertape")).to_have_count(0)
    title = banner.locator("[data-window-title]")
    expect(title).to_have_text("Leadertape")
    for width in (1200, 1300):
        page.set_viewport_size({"width": width, "height": 900})
        box = title.bounding_box()
        assert abs(box["x"] + box["width"] / 2 - width / 2) <= 1                     # in the middle of the window
        holes = host_calls(page, "titleBar")[-1]["args"][0]["holes"]
        for x in (box["x"] + 1, box["x"] + box["width"] / 2, box["x"] + box["width"] - 1):
            assert not inside(x, box["y"] + box["height"] / 2, holes), (x, holes)
    # Told again whenever what's to click moves: in full screen, the toggle goes to the window's edge.
    told = len(host_calls(page, "titleBar"))
    host_send(page, "window", fullscreen=True)
    page.wait_for_function(f"window.leadertapeHostCalls.filter((c) => c.name === 'titleBar').length > {told}")
    assert near(page.locator("#sidebar-toggle").bounding_box(), host_calls(page, "titleBar")[-1]["args"][0]["holes"])
    host_send(page, "window", fullscreen=False)
    expect(page.locator("[data-window-buttons]")).to_have_count(1)

    # The theme, as it's chosen.
    page.goto(fake_host_server + "#/settings")
    page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="Dark").click()
    host_told(page, "themeChanged", ["dark"])

    # ⌘, and ⌃⌘S do nothing on the page: the app's menus have them...
    page.goto(fake_host_server + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    sidebar = page.get_by_role("navigation", name="Sidebar")
    expect(sidebar).to_have_attribute("data-state", "full")
    page.keyboard.press("Control+Meta+s")
    page.keyboard.press("Meta+Comma")
    page.wait_for_timeout(300)
    expect(page).to_have_url(re.compile(r"#/rips$"))
    expect(sidebar).to_have_attribute("data-state", "full")
    # ...and send the page their events.
    host_send(page, "toggleSidebar")
    expect(sidebar).to_have_attribute("data-state", "collapsed")
    host_send(page, "toggleSidebar")
    expect(sidebar).to_have_attribute("data-state", "full")
    host_send(page, "navigate", hash="#/settings/notifications")
    expect(page.get_by_role("heading", name="Notifications")).to_be_visible()
    host_send(page, "navigate", hash="https://example.com/")      # only the page's own addresses
    page.wait_for_timeout(300)
    expect(page).to_have_url(re.compile(r"#/settings/notifications$"))

    # Full screen: the window's buttons are gone, and so is their room. Back from it, it's back.
    host_send(page, "window", fullscreen=True)
    expect(page.locator("[data-window-buttons]")).to_have_count(0)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 0
    host_send(page, "window", fullscreen=False)
    expect(page.locator("[data-window-buttons]")).to_have_count(1)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 78


def test_settings_asks_the_app_in_the_browser(fake_host_folders_server, page, tmp_path):
    """In the app, Settings shows the app's version; a folder can be chosen with the Mac's panel ("Change…"),
    checked and saved as a typed one is; and when macOS doesn't let Leadertape notify, Notifications says so, with
    the way to System Settings."""
    from playwright.sync_api import expect
    server = fake_host_folders_server
    page.goto(server + "#/settings")
    expect(page.get_by_text("Leadertape 0.0.0 (pretend app)")).to_be_visible()

    # A folder, chosen: the panel opens at the folder that's set.
    page.goto(server + "#/settings/files-and-output")
    field = page.get_by_role("textbox", name="Recordings folder")
    expect(field).to_be_visible()
    before = page.request.get(server + "api/settings").json()["recordings_folder"]
    page.get_by_role("button", name="Change the recordings folder").click()
    panel = page.get_by_role("dialog", name="Choose a folder")
    path = panel.get_by_role("textbox", name="Path")
    expect(path).to_have_value(before)
    assert [c["args"] for c in host_calls(page, "chooseFolder")] == [[before]]
    chosen = tmp_path / "Chosen recordings"
    path.fill(str(chosen))
    panel.get_by_role("button", name="Choose").click()
    expect(panel).to_have_count(0)
    expect(field).to_have_attribute("aria-description", str(chosen))     # saved: the whole path in its balloon
    assert page.request.get(server + "api/settings").json()["recordings_folder"] == str(chosen)
    assert chosen.is_dir()                                                 # made, as a typed one is
    shoot(page, "a5-files-in-the-app")
    # Cancelled, nothing changes.
    page.get_by_role("button", name="Change the recordings folder").click()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    expect(field).to_have_attribute("aria-description", str(chosen))

    # Notifications allowed: nothing to say.
    page.goto(server + "#/settings/notifications")
    expect(page.get_by_role("switch", name="Show system notifications")).to_be_visible()
    # In the app, none while Leadertape is in front (the test notification all the same): it says so.
    expect(page.get_by_text("None while Leadertape is in front, with its window on the screen")).to_be_visible()
    expect(page.get_by_text("even with Leadertape in front")).to_be_visible()
    host_told(page, "notifications")
    off = page.get_by_text("Notifications are switched off for Leadertape in System Settings › Notifications.")
    expect(off).to_have_count(0)
    # Switched off in System Settings meanwhile: said when the window comes back to the front.
    page.evaluate("window.leadertapeHost.answers.notifications = 'denied'")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(off).to_be_visible()
    shoot(page, "a5-notifications-switched-off-in-system-settings")
    page.get_by_role("button", name="Open System Settings").click()
    assert host_calls(page, "openNotificationSettings") == [{"name": "openNotificationSettings", "args": []}]


def test_the_microphone_refused_in_the_browser(fake_host_server, page):
    """In the app, when macOS doesn't let Leadertape record (its Microphone permission covers the interface too, and
    refused, a recording is silent), New rip says so where Record is, with “Ask for permission again”, as macOS won't
    ask by itself. The line goes by itself once it's allowed. The app says what macOS allows as the page loads, when New
    rip asks as it opens, and whenever it changes (the app checks as it comes to the front)."""
    from playwright.sync_api import expect
    page.goto(fake_host_server + "#/")
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_visible()
    host_told(page, "microphone")
    refused = page.get_by_text("Leadertape isn't allowed to record from your interface.")
    again = page.get_by_role("button", name="Ask for permission again")
    expect(refused).to_have_count(0)                                  # allowed: nothing to say
    page.evaluate("""() => { window.heard = [];
        addEventListener("leadertape:host", (e) => e.detail.name === "microphone" && window.heard.push(e.detail.allowed)); }""")

    # Refused in System Settings meanwhile: said as the app comes back to the front.
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    expect(refused).to_be_visible()
    expect(again).to_be_visible()
    shoot(page, "b2-microphone-refused")
    # “Ask for permission again”, and refused again: still said.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'denied'")
    again.click()
    host_told(page, "askForMicrophone")
    page.wait_for_function("window.heard.length === 2")
    assert page.evaluate("window.heard") == ["denied", "denied"]
    expect(refused).to_be_visible()
    # Allowed this time: the line goes by itself.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'allowed'")
    again.click()
    expect(refused).to_have_count(0)
    assert page.evaluate("window.heard")[-1] == "allowed"
    assert len(host_calls(page, "askForMicrophone")) == 2

    # Refused while New rip wasn't showing: it asks as it opens.
    page.evaluate("window.leadertapeHost.answers.microphone = 'denied'")
    page.goto(fake_host_server + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    asked = len(host_calls(page, "microphone"))
    page.goto(fake_host_server + "#/")
    expect(refused).to_be_visible()
    assert len(host_calls(page, "microphone")) == asked + 1
    # Not the person's to allow (`restricted`): said, without a button. Being asked (`unasked`): nothing.
    page.evaluate("window.leadertapeHost.refuseMicrophone('restricted')")
    expect(page.get_by_text("This Mac's administrator decides that.")).to_be_visible()
    expect(refused).to_be_visible()
    expect(again).to_have_count(0)
    host_send(page, "microphone", allowed="unasked")
    expect(refused).to_have_count(0)
    # Where macOS asks again only once Leadertape opens again (macOS 14, issue #52): “Ask for permission again”
    # forgets the refusal, and the line says so, with “Open Leadertape again” in place of the button.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'reopen'")
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    again.click()
    expect(page.get_by_text("macOS will ask when Leadertape opens again.")).to_be_visible()
    expect(refused).to_be_visible()
    expect(again).to_have_count(0)
    page.get_by_role("button", name="Open Leadertape again").click()
    host_told(page, "openAgain")


def test_the_app_switches_in_the_browser(fake_host_server, page):
    """In the app, Settings › General › The app has three switches: the menu bar, the Dock's progress and checking for
    updates by itself (on until switched off), each told to the app as it's switched. No “Open Leadertape at login”:
    taken out by decision."""
    from playwright.sync_api import expect
    page.goto(fake_host_server + "#/settings")
    expect(page.get_by_role("switch")).to_have_count(3)
    switches = {name: page.get_by_role("switch", name=name) for name in (
        "Show the recording in the menu bar", "Show progress on the Dock icon", "Check for updates automatically")}
    for switch in switches.values():
        expect(switch).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("at login", exact=False)).to_have_count(0)
    expect(page.get_by_text("Once a day, and as Leadertape opens.", exact=False)).to_be_visible()
    updates = switches["Check for updates automatically"]
    updates.click()
    expect(updates).to_have_attribute("aria-checked", "false")
    assert host_calls(page, "setAppSwitch") == [{"name": "setAppSwitch", "args": ["check_for_updates", False]}]
    assert page.evaluate("window.leadertapeHost.switches.check_for_updates") is False
    page.goto(fake_host_server + "#/")                    # Settings again: as it was left
    page.goto(fake_host_server + "#/settings")
    expect(updates).to_have_attribute("aria-checked", "false")
    # Set by the app itself, as Sparkle's question answered does (issue #16): shown at once, Settings still open, and
    # as it was left when Settings is shown again. Only the switch named.
    host_send(page, "appSwitch", switch="check_for_updates", on=True)
    expect(updates).to_have_attribute("aria-checked", "true")
    host_send(page, "appSwitch", switch="check_for_updates", on=False)
    expect(updates).to_have_attribute("aria-checked", "false")
    expect(switches["Show the recording in the menu bar"]).to_have_attribute("aria-checked", "true")
    page.goto(fake_host_server + "#/")
    page.goto(fake_host_server + "#/settings")
    expect(updates).to_have_attribute("aria-checked", "false")
    assert host_calls(page, "setAppSwitch") == [{"name": "setAppSwitch", "args": ["check_for_updates", False]}]


def test_notifications_are_asked_for_when_switched_on_in_the_browser(fake_host_folders_server, page):
    """In the app, macOS asks the person whether Leadertape may notify only when Show system notifications is
    switched on (or a notification is first sent: the app's own), never as Settings opens; and once they've said no,
    Notifications says so at once."""
    from playwright.sync_api import expect
    page.goto(fake_host_folders_server + "#/settings/notifications")
    show = page.get_by_role("switch", name="Show system notifications")
    expect(show).to_have_attribute("aria-checked", "true")
    host_told(page, "notifications", [])
    page.evaluate("Object.assign(window.leadertapeHost.answers, {notifications: 'unasked', whenAsked: 'denied'})")
    page.evaluate("dispatchEvent(new Event('focus'))")           # asked again, as the window comes to the front
    page.wait_for_function("window.leadertapeHostCalls.filter((c) => c.name === 'notifications').length >= 2")
    show.click()                                                 # off: nothing to ask
    expect(page.get_by_text("Off: Leadertape shows no system notifications")).to_be_visible()
    assert all(c["args"] == [] for c in host_calls(page, "notifications"))
    show.click()                                                 # on: macOS asks, and the person says no
    host_told(page, "notifications", ["ask"])
    expect(page.get_by_text("Notifications are switched off for Leadertape in System Settings › Notifications.")).to_be_visible()
    assert len(host_calls(page, "notifications")) == 3 and host_calls(page, "notifications")[-1]["args"] == ["ask"]


def test_a_menu_leaves_the_field_first_in_the_browser(fake_host_folders_server, page, tmp_path):
    """A menu that goes to another page (Settings…, New Rip, Rips) leaves the field being typed in first, as ⌘, does in
    a browser: a field that saves as it's left is saved, not taken away with what was typed."""
    from playwright.sync_api import expect
    server = fake_host_folders_server
    page.goto(server + "#/settings/files-and-output")
    field = page.get_by_role("textbox", name="Recordings folder")
    typed = tmp_path / "Typed recordings"
    field.focus()
    field.fill(str(typed))
    with page.expect_response(lambda r: r.request.method != "GET" and r.url == server + "api/settings") as saved:
        host_send(page, "navigate", hash="#/rips")
    assert saved.value.ok, saved.value.text()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    assert page.request.get(server + "api/settings").json()["recordings_folder"] == str(typed)


def test_choosing_a_recording_asks_the_app_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """In the app, New rip's "Choose a file" is the Mac's file panel, not the browser's file box, and the recording
    chosen is a rip where it is: not copied into the Recordings folder."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    boxes = []
    page.on("filechooser", lambda box: boxes.append(box))
    page.goto(server)
    page.get_by_role("button", name="Choose a file").click()
    panel = page.get_by_role("dialog", name="Choose a recording")
    expect(panel).to_be_visible()
    assert host_calls(page, "chooseFile")[0]["args"] == ["open"]
    page.keyboard.press("Escape")                                          # cancelled: nothing
    expect(page.locator("dialog")).to_have_count(0)
    expect(page.get_by_role("alert")).to_have_count(0)
    page.get_by_role("button", name="Choose a file").click()
    panel.get_by_role("textbox", name="Path").fill(str(tmp_path / "TEST theirs" / "side-a.wav"))
    panel.get_by_role("button", name="Choose").click()
    expect(page.get_by_text("There's no recording “side-a.wav”")).to_be_visible()
    page.get_by_role("button", name="Choose a file").click()
    panel.get_by_role("textbox", name="Path").fill(str(side))
    panel.get_by_role("button", name="Choose").click()
    page.wait_for_url(re.compile(r"#/rip/"))
    rip = page.url.rsplit("/", 1)[1]
    job = page.request.get(f"{server}api/jobs/{rip}").json()
    assert job["recording"] == str(side) and not job["ours"]
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [RECORDING]          # no copy
    assert not boxes


def test_a_recording_dropped_in_the_app_is_used_where_it_is_in_the_browser(fake_host_rip_server, offline_rip, tmp_path,
                                                                           page):
    """In the app, a recording dropped on New rip is a rip where it is: the page gets the file's bytes, and asks
    the app where it was dropped from. Nothing is uploaded or copied. If the app can't say, the page says so."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if "/api/upload" in r.url else None)
    page.goto(server)
    expect(page.get_by_text("The file stays where it is and opens as a rip.")).to_be_visible()

    def drop(name):
        page.evaluate("""(name) => {
            const dt = new DataTransfer();
            dt.items.add(new File(["TEST"], name, { type: "audio/aiff" }));
            for (const type of ["dragover", "drop"])
                window.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
        }""", name)
    # The app has nothing for it (no path, or another file's).
    page.evaluate("window.leadertapeHost.answers.dropped = null")
    drop(side.name)
    expect(page.get_by_text(f"Leadertape couldn't tell where “{side.name}” was dropped from. Use “Choose a file” instead.")
           ).to_be_visible()
    assert host_calls(page, "dropped") == [{"name": "dropped", "args": [], "id": host_calls(page, "dropped")[0]["id"]}]
    page.get_by_role("button", name="Dismiss").click()
    expect(page.get_by_text(f"couldn't tell where “{side.name}”")).to_have_count(0)
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(tmp_path / "TEST elsewhere.aif"))
    drop(side.name)
    expect(page.get_by_text(f"couldn't tell where “{side.name}”")).to_be_visible()
    assert len(host_calls(page, "dropped")) == 2
    # The app says where: a rip of it there, with the release info in the box.
    page.get_by_label("Release info").fill(PAGE)
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(side))
    drop(side.name)
    page.wait_for_url(re.compile(r"#/rip/"))
    rip = page.url.rsplit("/", 1)[1]
    job = page.request.get(f"{server}api/jobs/{rip}").json()
    assert job["recording"] == str(side) and not job["ours"] and job["tracklist"]
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [RECORDING]          # no copy
    assert not uploads


def their_recording(offline_rip, tmp_path, name="TEST side A.aif") -> Path:
    """The test recording, as a file of the person's own, outside the Recordings folder."""
    rec, _ = offline_rip
    folder = tmp_path / "TEST theirs"
    folder.mkdir(exist_ok=True)
    return Path(shutil.copy(rec, folder / name))


def checksum_read(page, server, rip):
    """Until the rip's recording's checksum has been read (in the background, as the rip is made)."""
    deadline = time.monotonic() + 30
    while page.request.get(f"{server}api/jobs/{rip}").json()["checksum"] is None:
        assert time.monotonic() < deadline, "the checksum wasn't read"
        page.wait_for_timeout(50)


def test_a_moved_recording_is_located_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """A rip whose recording has been moved says it can't find it, and where it was. In the app, “Locate…” opens
    the file panel at that folder; a different recording is refused, and the same one, where it is now, is taken."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    page.goto(server)
    token = page.locator('meta[name="leadertape-token"]').get_attribute("content")
    r = page.request.post(f"{server}api/inbox/local", headers={"x-leadertape-token": token}, data={"path": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    checksum_read(page, server, rip)
    moved = tmp_path / "TEST moved" / "TEST renamed.aif"
    moved.parent.mkdir()
    side.rename(moved)
    other = their_recording(offline_rip, tmp_path, "TEST side B.aif")
    with open(other, "r+b") as f:                                           # the same length, another recording
        f.seek(-4, os.SEEK_END)
        f.write(b"TEST")

    page.goto(f"{server}#/rip/{rip}")
    missing = page.get_by_text("Can't find “TEST side A.aif”.")
    expect(missing).to_be_visible()
    page.get_by_role("button", name="Locate…").click()
    panel = page.get_by_role("dialog", name="Locate the recording")
    expect(panel).to_be_visible()
    assert host_calls(page, "chooseFile")[-1]["args"] == ["locate", str(side.parent)]
    expect(panel.get_by_role("textbox", name="Path")).to_have_value(str(side.parent) + "/")
    panel.get_by_role("textbox", name="Path").fill(str(other))
    panel.get_by_role("button", name="Choose").click()
    expect(page.get_by_role("alert").filter(has_text="That's a different recording.")).to_be_visible()
    expect(missing).to_be_visible()
    shoot(page, "6-rip-recording-missing-in-the-app")

    page.get_by_role("button", name="Locate…").click()
    panel.get_by_role("textbox", name="Path").fill(str(moved))
    panel.get_by_role("button", name="Choose").click()
    expect(missing).to_have_count(0)
    assert page.request.get(f"{server}api/jobs/{rip}").json()["recording"] == str(moved)


def test_a_missing_recording_in_a_browser(server, offline_rip, tmp_path, page):
    """In a browser the rip says the same, but can't offer “Locate…”: a browser can't hand over a file's path. Put
    back, the rip finds it again by itself."""
    from playwright.sync_api import expect
    side = their_recording(offline_rip, tmp_path)
    page.goto(server)
    token = page.locator('meta[name="leadertape-token"]').get_attribute("content")
    r = page.request.post(f"{server}api/jobs", headers={"x-leadertape-token": token}, data={"recording": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    away = side.rename(tmp_path / "TEST away.aif")
    page.goto(f"{server}#/rip/{rip}")
    missing = page.get_by_text("Can't find “TEST side A.aif”.")
    expect(missing).to_be_visible()
    expect(page.get_by_text("Put it back there")).to_be_visible()
    expect(page.get_by_role("button", name="Locate…")).to_have_count(0)
    away.rename(side)                                                       # put back: seen as the page asks again
    expect(missing).to_have_count(0, timeout=15_000)


@pytest.fixture
def underscore_server(tmp_path):
    """A server whose token starts with "__", as the placeholder in index.html that it's written over does. A token is
    random: one in 4096 starts so."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), token="__TEST" + "x" * 26)
    yield from serve(app)


def test_a_token_that_starts_like_the_placeholder_is_still_sent_in_the_browser(underscore_server, page):
    """The page sends the token written into it even when it starts with "__": a change is kept, not refused."""
    from playwright.sync_api import expect
    page.goto(f"{underscore_server}#/settings/cleanup")
    cleanup = page.get_by_role("radiogroup", name="Default cleanup")
    with page.expect_response(lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT") as put:
        cleanup.get_by_role("radio", name="Gentle").click()
    assert put.value.status == 200
    page.reload()
    expect(cleanup.get_by_role("radio", name="Gentle")).to_be_checked()


def test_what_a_newer_leadertape_saved_in_the_browser(server, tmp_path, page):
    """Settings and rips a newer Leadertape saved are said, under the title bar, on every page; a change in Settings
    is refused, and a rip of them opened by its address says why it can't be (as does one whose plan is newer).
    Settings that can't be read are said too, until a change starts new ones. (See test_migrate.py.)"""
    from playwright.sync_api import expect
    from leadertape import migrate
    from test_migrate import NEWER_SETTINGS, SAID, fixture, newer, put_rip
    home = tmp_path / "home"
    current = fixture(f"job-v{migrate.JOB_VERSION}.json")
    put_rip(home, "NEWER-1", newer(current))
    recording = next((tmp_path / "inbox").iterdir())
    put_rip(home, "NOW-1", {**current, "status": "review", "recording": str(recording), "title": "TEST Newer Plan"},
            newer(fixture(f"plan-v{migrate.PLAN_VERSION}.json")))
    settings = home / "settings.json"
    settings.write_text(json.dumps(newer({"version": migrate.SETTINGS_VERSION, "clean": "light"})))
    page.goto(server)
    said = page.get_by_role("status").filter(has_text="newer version of Leadertape")
    expect(said).to_contain_text(NEWER_SETTINGS)
    expect(said).to_contain_text("A rip was saved by a newer version of Leadertape, so this one leaves it out. Update "
                                 "Leadertape to open it.")
    shoot(page, "newer-data")
    page.goto(f"{server}#/settings/cleanup")
    expect(said).to_be_visible()
    cleanup = page.get_by_role("radiogroup", name="Default cleanup")
    expect(cleanup.get_by_role("radio", name="Off")).to_be_checked()                    # (the defaults)
    cleanup.get_by_role("radio", name="Gentle").click()
    expect(page.get_by_text("Settings were saved by a newer version of Leadertape, so this one can't change them. "
                            "Update Leadertape to change them.")).to_be_visible()
    expect(cleanup.get_by_role("radio", name="Off")).to_be_checked()
    page.goto(f"{server}#/rip/NEWER-1")
    expect(page.get_by_role("main").get_by_text(SAID)).to_be_visible()
    page.goto(f"{server}#/rip/NOW-1")
    expect(page.get_by_role("main").get_by_text(SAID)).to_be_visible()
    # Settings that can't be read: said, and kept, until a change starts new ones.
    settings.write_text('{"clean": "lig')
    expect(said).not_to_contain_text(NEWER_SETTINGS, timeout=10_000)
    unreadable = page.get_by_role("status").filter(has_text="can't read its settings")
    expect(unreadable).to_contain_text("Changing a setting starts new ones, with the old file kept beside them as "
                                       "“settings (unreadable).json”.")
    page.goto(f"{server}#/settings/cleanup")
    cleanup.get_by_role("radio", name="Gentle").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    expect(unreadable).to_have_count(0, timeout=10_000)
    assert (home / "settings (unreadable).json").read_text() == '{"clean": "lig'


def test_a_rip_from_before_the_first_release_in_the_browser(server, tmp_path, page):
    """A rip from before the first release is said under the title bar, and one opened by its address says why it can't
    be, as does one whose plan alone is that old. (See test_migrate.py.)"""
    from playwright.sync_api import expect
    from test_migrate import TOO_OLD, fixture, older, put_rip
    home = tmp_path / "home"
    put_rip(home, "OLDER-1", older(fixture("job-v7.json"), 6))
    recording = next((tmp_path / "inbox").iterdir())
    put_rip(home, "NOW-1", {**fixture("job-v7.json"), "recording": str(recording), "title": "TEST Older Plan"},
            older(fixture("plan-v3.json"), 2))
    page.goto(server)
    expect(page.get_by_role("status").filter(has_text="Leadertape 0.5.0")).to_contain_text(
        "A rip was saved before Leadertape 0.5.0, the first release, so this version leaves it out. Leadertape 1.2.0 can "
        "still open it.")
    shoot(page, "older-rip")
    for rip in ("OLDER-1", "NOW-1"):
        page.goto(f"{server}#/rip/{rip}")
        expect(page.get_by_role("main").get_by_text(TOO_OLD)).to_be_visible()


def test_a_rip_that_cant_be_read_in_the_browser(server, tmp_path, page):
    """A rip whose job.json can't be read is said under the title bar, with where its recording is, rather than
    passed over; opened by its address, it says why it can't be. One whose tracks can't be read is listed, and its
    page says so in place of the rip. (See test_migrate.py.)"""
    from playwright.sync_api import expect
    from leadertape import folders, migrate
    from test_migrate import cut_short, fixture, job_text, put_rip, tracks_said, unreadable_rip_said
    home = tmp_path / "home"
    recording = next((tmp_path / "inbox").iterdir())
    broken = home / "jobs" / "BROKEN-1"
    broken.mkdir(parents=True)
    (broken / "job.json").write_text(cut_short(job_text(recording)))
    folder = put_rip(home, "NOW-1", {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "status": "review",
                                     "recording": str(recording), "title": "TEST Unreadable Tracks"})
    (folder / "plan.json").write_text("")
    page.goto(server)
    said = page.get_by_role("status").filter(has_text="Leadertape can't read")
    expect(said).to_contain_text(unreadable_rip_said(broken, recording))
    expect(said).to_contain_text(f"“{recording.name}”, is in {folders.shown(recording.parent)}: drop it on New rip")
    expect(said).to_contain_text(tracks_said(folder / "plan.json", "TEST Unreadable Tracks"))
    shoot(page, "unreadable-rip")
    page.goto(f"{server}#/rip/BROKEN-1")
    expect(page.get_by_role("main").get_by_text(unreadable_rip_said(broken, recording, this=True))).to_be_visible()
    page.goto(f"{server}#/rip/NOW-1")
    expect(page.get_by_role("main").get_by_text(tracks_said(folder / "plan.json"))).to_be_visible()
    expect(said).to_be_visible()                                       # (on every page)


def test_the_app_menus_on_a_rip_in_the_browser(fake_host_rip_server, page, monkeypatch):
    """The success screen tells the app File › Show in Finder can be used while it's up, and does what the folder
    line does when it's chosen; gone, it tells the app so. Edit › Undo undoes the review's last edit, as ⌘Z
    does, and Help › Keyboard Shortcuts shows the review's, as ? does."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p).name))
    plan_url = made(page, server)
    host_told(page, "menus", [{"showInFinder": True}])
    host_send(page, "showInFinder")
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])
    host_send(page, "navigate", hash="#/rips")
    host_told(page, "menus", [{"showInFinder": False}])
    assert [c["args"][0]["showInFinder"] for c in host_calls(page, "menus")][-2:] == [True, False]

    # Edit › Undo, on the review: the nudge undone.
    page.goto(plan_url.replace("api/jobs/", "#/rip/").removesuffix("/plan"))
    expect(in_review(page)).to_be_visible()
    first = lambda: page.request.get(plan_url).json()["tracks"][0]
    before = first()["starts_at"]
    page.keyboard.press("Shift+ArrowLeft")
    expect(page.get_by_text("Saved · Undo with ⌘Z")).to_be_visible(timeout=10_000)
    assert first()["starts_at"] == pytest.approx(before - 0.1, abs=0.002)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url) as answer:
        host_send(page, "undo")
    answer.value.finished()
    assert first()["starts_at"] == pytest.approx(before, abs=0.002) and not first()["start_set"]

    shortcuts = page.get_by_role("dialog", name="Keyboard shortcuts")
    expect(shortcuts).to_have_count(0)
    host_send(page, "shortcuts")
    expect(shortcuts).to_be_visible()


# --- a folder Leadertape isn't allowed to use -------------------------------------------------------------------
# macOS refusing a folder it guards can't be had here without its question on the screen: the folder's permissions
# refuse instead (see test_refused.py), put back as each test ends.

FILES_AND_FOLDERS = "Allow it in System Settings › Privacy & Security › Files & Folders"   # (macOS 27: conftest.MACOS)


@contextlib.contextmanager
def refusing(folder: Path, mode: int = 0o000):
    """`folder` refusing Leadertape, as one macOS guards does once the person has said no; as it was after."""
    before = folder.stat().st_mode & 0o777
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(before)


def token_of(page, server) -> dict:
    html = page.request.get(server).text()
    return {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_folder_leadertape_isnt_allowed_to_use_in_the_browser(own_folders, page):
    """Settings › Files & Output says it of the folder that's set as the pane opens, and of one typed; in a browser
    without System Settings, as it isn't Leadertape that macOS asks there. Allowed again, it says nothing once the page
    comes back to the front."""
    from playwright.sync_api import expect
    server, home = own_folders
    vinyl, elsewhere = home / "Music" / "Vinyl", home / "Music" / "Elsewhere"
    vinyl.mkdir()
    elsewhere.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    main = page.get_by_role("main")
    refused = main.get_by_role("alert").filter(has_text="Vinyl")
    with refusing(vinyl, 0o500):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text("Leadertape isn't allowed to use Music › Vinyl. Choose another folder.")
        expect(main.get_by_role("button", name="Open System Settings")).to_have_count(0)
        expect(page.get_by_label("Recordings folder")).to_have_value("Music › Vinyl")       # still the one set
        files = page.get_by_label("Processed files folder")
        with refusing(elsewhere, 0o500):
            files.focus()
            files.fill("~/Music/Elsewhere")
            files.press("Enter")
            expect(main.get_by_role("alert").filter(has_text="Elsewhere")).to_have_text(
                "Leadertape isn't allowed to use Music › Elsewhere. Choose another folder.")
        assert page.request.get(server + "api/settings").json()["files_folder"] != str(elsewhere)
        shoot(page, "b8-folder-not-allowed-in-a-browser")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(refused).to_have_count(0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_folder_macos_refused_in_the_app_in_the_browser(fake_host_folders_server, page, tmp_path):
    """In the app, where macOS allows it, and "Open System Settings" there (Files and Folders); for one chosen with
    the Mac's panel too, which isn't set."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    server = fake_host_folders_server
    vinyl, chosen = tmp_path / "Vinyl", tmp_path / "Chosen"
    vinyl.mkdir()
    chosen.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    main = page.get_by_role("main")
    refused = main.get_by_role("alert").filter(has_text=shown(vinyl))
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(f"Leadertape isn't allowed to use {shown(vinyl)}. {FILES_AND_FOLDERS}, or choose "
                                     "another folder.")
        shoot(page, "b8-folder-refused-in-the-app")
        main.get_by_role("button", name="Open System Settings").click()
        assert host_calls(page, "openFilesAndFoldersSettings") == [{"name": "openFilesAndFoldersSettings", "args": []}]
        with refusing(chosen, 0o500):
            page.get_by_role("button", name="Change the processed files folder").click()
            panel = page.get_by_role("dialog", name="Choose a folder")
            panel.get_by_role("textbox", name="Path").fill(str(chosen))
            panel.get_by_role("button", name="Choose").click()
            expect(main.get_by_role("alert").filter(has_text=shown(chosen))).to_have_text(
                f"Leadertape isn't allowed to use {shown(chosen)}. {FILES_AND_FOLDERS}, or choose another folder.")
        expect(main.get_by_role("button", name="Open System Settings")).to_have_count(2)
        assert page.request.get(server + "api/settings").json()["files_folder"] != str(chosen)
    page.evaluate("dispatchEvent(new Event('focus'))")                   # back from System Settings, allowed
    expect(refused).to_have_count(0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_system_settings_in_the_words_of_the_macs_macos_in_the_browser(fake_host_folders_server, page, tmp_path,
                                                                       monkeypatch):
    """Apple renames System Settings' panes between versions (issue vinylrip#148), so the page says them as the macOS of the
    Mac Leadertape runs on does: the pretend app on macOS 14 has "Files and Folders", on 15 and later "Files & Folders"
    (the engine's sentence), and its Microphone and Notifications. On a computer that isn't a Mac, nothing of System
    Settings. (The pretend app goes by LEADERTAPE_MACOS, as the engine in the app goes by the Mac's, from the shell.)"""
    from playwright.sync_api import expect
    from leadertape import macos
    from leadertape.folders import shown
    monkeypatch.setattr("leadertape.pipeline.notify", lambda text: None)     # (the test notification)
    server = fake_host_folders_server
    vinyl = tmp_path / "Vinyl"
    vinyl.mkdir()
    r = page.request.put(server + "api/settings", headers=token_of(page, server), data={"recordings_folder": str(vinyl)})
    assert r.ok, r.text()
    refused = page.get_by_role("main").get_by_role("alert").filter(has_text=shown(vinyl))
    sentence = ("Leadertape isn't allowed to use " + shown(vinyl) + ". Allow it in System Settings › Privacy & Security "
                "› {}, or choose another folder.")
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(sentence.format("Files & Folders"))          # (macOS 27: conftest.MACOS)
        for version, row in [("14.6", "Files and Folders"), ("15.7.2", "Files & Folders"), ("14.0", "Files and Folders"),
                             ("40.1", "Files & Folders")]:
            monkeypatch.setenv("LEADERTAPE_MACOS", version)
            page.reload()
            expect(refused).to_have_text(sentence.format(row))
    page.goto(server + "#/settings/notifications")
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_text("Sent. If nothing appeared, look in System Settings › Notifications › Leadertape.")).to_be_visible()
    page.goto(server + "#/")
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    expect(page.get_by_role("button", name="Ask for permission again")).to_have_attribute(
        "aria-description", "macOS asks again whether Leadertape may record. Where it can't, System Settings opens at "
                            "Privacy & Security › Microphone.")

    # Not a Mac: no System Settings in what's said.
    monkeypatch.delenv("LEADERTAPE_MACOS")
    monkeypatch.setattr(macos, "_own", lambda: None)
    assert page.request.get(server + "api/system").json()["macos"] is None
    with refusing(vinyl):
        page.goto(server + "#/settings/files-and-output")
        expect(refused).to_have_text(f"Leadertape isn't allowed to use {shown(vinyl)}. Choose another folder.")
    page.reload()                                         # (the page asks the engine once a load)
    expect(page.get_by_role("textbox", name="Recordings folder")).to_be_visible()
    page.goto(server + "#/settings/notifications")
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_role("main").get_by_text("Sent.", exact=True)).to_be_visible()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_a_rip_whose_recording_macos_refused_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """Not "Can't find": the rip says Leadertape isn't allowed to read its recording there, with System Settings in
    the app, and goes on by itself once it's allowed."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    r = page.request.post(f"{server}api/jobs", headers=token_of(page, server), data={"recording": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    box = page.get_by_text(f"Leadertape isn't allowed to use {shown(side.parent)}. {FILES_AND_FOLDERS}.")
    with refusing(side.parent):
        page.goto(f"{server}#/rip/{rip}")
        expect(box).to_be_visible()
        expect(page.get_by_text("Can't find “TEST side A.aif”.")).to_have_count(0)
        shoot(page, "b8-recording-refused-in-the-app")
        page.get_by_role("main").get_by_role("button", name="Open System Settings").click()
        host_told(page, "openFilesAndFoldersSettings")
    expect(box).to_have_count(0, timeout=15_000)                            # allowed: seen as the page asks again


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_making_files_where_leadertape_isnt_allowed_in_the_browser(server, tmp_path, page):
    """Make MP3s says why it can't start, in the sentence, on the rip (in a browser, without System Settings)."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    job, _ = found(page, server)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    with refusing(out, 0o500):
        page.get_by_role("button", name="Make MP3s").click()
        expect(page.get_by_text(f"Leadertape isn't allowed to use {shown(out)}.", exact=True)).to_be_visible()
    shoot(page, "b8-make-refused-in-a-browser")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any folder")
def test_recording_where_leadertape_isnt_allowed_in_the_browser(record_server, tmp_path, page):
    """Record says why it can't start, in the sentence, and starts nothing."""
    from playwright.sync_api import expect
    from leadertape.folders import shown
    inbox = tmp_path / "inbox"
    page.goto(record_server)
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    with refusing(inbox, 0o500):
        page.get_by_role("button", name="Record", exact=True).click()
        expect(page.get_by_text(f"Leadertape isn't allowed to use {shown(inbox)}.", exact=True)).to_be_visible()
    assert served[record_server].state.recorder.order.get("mode") != "record"       # (the page listens, as ever)
    shoot(page, "b8-record-refused-in-a-browser")


# The moving dots behind the page (Paper.tsx): whether they're moving (the loud dots on <html>, with nothing hiding
# what's over them), whether the CSS's still dots are on <body>, and the canvas over the loud dots that dims them, a
# pixel a dot: whether it covers the window, the colour it's in (the paper's), and a fingerprint of its alphas, to
# see that it moves.
PAPER = """() => {
    const c = document.querySelector('canvas.paper');
    const html = getComputedStyle(document.documentElement);
    const moving = html.backgroundImage.includes('radial-gradient') && c && getComputedStyle(c).visibility === 'visible';
    const still = getComputedStyle(document.body).backgroundImage.includes('radial-gradient');
    if (!c) return { canvas: false, moving: false, still };
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    let print = 0, red = 0;
    for (let i = 0; i < d.length; i += 4) { print = (Math.imul(print, 31) + d[i + 3]) | 0; red += d[i]; }
    const r = c.getBoundingClientRect();
    return { canvas: true, moving, still, print, red: red / (d.length / 4),
             covers: r.left <= 0 && r.top <= 0 && r.right >= innerWidth && r.bottom >= innerHeight,
             hidden: c.getAttribute('aria-hidden') };
}"""


@pytest.mark.looks("Paper.tsx", "moving-paper.js", "moving-paper.css")
def test_the_dots_behind_the_page_move_and_are_still_under_reduce_motion_in_the_browser(server, page):
    """The page's dots move: the CSS's dots at their brightest, under a canvas in the paper's colour, light and dark,
    that covers the window and changes, in place of the CSS's still dots, not over them. While the window isn't the
    one in use, they're the same, still moving. Under Reduce motion, switched on and off with the page open, there's no
    canvas and the still dots are back."""
    from playwright.sync_api import expect
    page.goto(server)
    expect(page.get_by_role("heading", name="Record it now")).to_be_visible()
    page.wait_for_function(f"({PAPER})().moving")
    first = page.evaluate(PAPER)
    assert first["covers"] and first["hidden"] == "true" and not first["still"], first
    assert first["red"] > 200, first                            # light mode's paper
    page.wait_for_function(f"(was) => ({PAPER})().print !== was", arg=first["print"])

    page.emulate_media(color_scheme="dark")
    page.wait_for_function(f"() => ({PAPER})().red < 40")       # dark mode's
    page.emulate_media(color_scheme="light")

    page.evaluate("window.dispatchEvent(new Event('blur'))")       # another window in front
    behind = page.evaluate(PAPER)
    assert behind["moving"] and not behind["still"], behind
    page.wait_for_function(f"(was) => ({PAPER})().print !== was", arg=behind["print"])
    page.evaluate("window.dispatchEvent(new Event('focus'))")      # and back

    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function(f"() => !({PAPER})().canvas")
    assert page.evaluate(PAPER)["still"]
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_function(f"() => {{ const p = ({PAPER})(); return p.moving && !p.still; }}")

    # The window resized (its edge dragged): the canvas is sized and drawn again at once, so no dot is left at its
    # brightest, undimmed (a pixel with no alpha), until the next frame; and the same grid isn't drawn again.
    undimmed = page.evaluate("""() => {
        const c = document.querySelector('canvas.paper'), width = c.width;
        const own = Object.getOwnPropertyDescriptor(window, 'innerWidth');
        Object.defineProperty(window, 'innerWidth', { value: innerWidth + 64, configurable: true });
        window.dispatchEvent(new Event('resize'));
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        let none = 0;
        for (let i = 3; i < d.length; i += 4) if (d[i] === 0) none++;
        const wider = c.width - width;
        Object.defineProperty(window, 'innerWidth', own);
        window.dispatchEvent(new Event('resize'));
        return { wider, none };
    }""")
    assert undimmed == {"wider": 4, "none": 0}, undimmed


STATIC = "() => [...document.querySelectorAll('.paper-static > span')].filter((s) => !s.hidden).length"


@pytest.mark.looks("Paper.tsx", "moving-paper.js")
def test_the_dots_turn_into_characters_only_on_rips_and_to_review_in_the_browser(server, page):
    """The static (dots that turn into characters for a moment) is on Rips and To review, and not on New rip, where
    the haze alone moves: it's there at once on going to Rips, and gone at once on going back."""
    from playwright.sync_api import expect
    page.goto(server + "#/rips")
    page.wait_for_function(f"({PAPER})().moving")
    page.wait_for_function(f"({STATIC})() > 0")
    page.goto(server + "#/rips/review")
    page.wait_for_function(f"({STATIC})() > 0")

    page.goto(server + "#/")
    expect(page.get_by_role("heading", name="Record it now")).to_be_visible()
    page.wait_for_function(f"({STATIC})() === 0")
    first = page.evaluate(PAPER)["print"]
    for _ in range(6):                                          # a second's worth of slots: never a character
        page.wait_for_timeout(1000 / 6)
        assert page.evaluate(STATIC) == 0
    assert page.evaluate(PAPER)["print"] != first               # while the haze moves


# Each flourish asked for (Paper.tsx's `flourish` events), with when.
FLOURISHES_ASKED = """window.flourishes = [];
window.addEventListener("flourish", (e) => window.flourishes.push({ ...e.detail, at: performance.now() }));"""
ASKED = "() => window.flourishes.filter((f) => f.kind)"
CHECK_CENTRE = """(h) => { const r = h.parentElement.previousElementSibling.getBoundingClientRect();
    return [r.left + r.width / 2, r.top + r.height / 2]; }"""


@pytest.mark.looks("Paper.tsx", "moving-paper.js")
def test_each_flourish_runs_and_ends_in_the_browser(server, page):
    """Each of the five flourishes runs out across the dots as characters, and ends, leaving the dots as they were
    (New rip has no characters of its own); none throws (a page error fails the test)."""
    from playwright.sync_api import expect
    page.goto(server)
    expect(page.get_by_role("heading", name="Record it now")).to_be_visible()
    page.wait_for_function(f"({PAPER})().moving")
    for kind in ("ripple", "burst", "groove", "pinwheel", "sparks"):
        page.evaluate("(kind) => window.dispatchEvent(new CustomEvent('flourish', { detail: { kind, x: 400, y: 300 } }))", kind)
        page.wait_for_function(f"({STATIC})() > 0")
        page.wait_for_function(f"({STATIC})() === 0")
    assert page.evaluate(PAPER)["moving"]


@pytest.mark.looks("Paper.tsx", "moving-paper.js", "Files.tsx")
def test_the_success_screen_runs_a_flourish_from_its_check_in_the_browser(server, new_context):
    """The success screen has a check and "MP3s made" over the files, and a flourish runs out across the dots from
    the check: the one picked when the screen appeared (here fixed, Groove), asked for then, and again five seconds
    later as the same one, while a file plays. None under Reduce motion, and the same one again once it's off; none
    once the screen goes."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script("window.leadertapeFlourish = 'groove';" + FLOURISHES_ASKED)
    page = context.new_page()
    made(page, server)
    heading = page.get_by_role("heading", name="MP3s made")
    expect(heading).to_be_visible()
    expect(page.get_by_text(re.compile(r"^2 MP3s // 0:56 // \d+ (KB|MB)$"))).to_be_visible()
    page.wait_for_function(f"() => ({ASKED})().length === 1")
    first = page.evaluate(ASKED)[0]
    assert first["kind"] == "groove", first
    assert [first["x"], first["y"]] == pytest.approx(heading.evaluate(CHECK_CENTRE), abs=1)
    page.wait_for_function(f"({STATIC})() > 0")               # on the dots (a rip's page has none of its own)
    files_box(page).get_by_role("button", name="Play “First”").click()
    page.wait_for_function(f"({STATIC})() === 0")             # it ends
    page.wait_for_function(f"() => ({ASKED})().length === 2", timeout=10_000)
    second = page.evaluate(ASKED)[1]
    assert second["kind"] == "groove" and 4900 <= second["at"] - first["at"] <= 6000, (first, second)
    page.wait_for_function(f"({STATIC})() > 0")
    expect(files_box(page).get_by_role("button", name="Pause “First”")).to_be_visible()

    # Reduce motion: no dots, and none asked for, the check and heading as they were. Off again: the same one.
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function(f"() => !({PAPER})().canvas")
    page.wait_for_timeout(5500)
    assert len(page.evaluate(ASKED)) == 2
    expect(heading).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_function(f"() => ({ASKED})().length === 3")
    assert page.evaluate(ASKED)[2]["kind"] == "groove"

    # The screen gone: the one running ends there, and no more are asked for.
    page.get_by_role("button", name="Back to review").click()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    page.wait_for_function("() => window.flourishes.at(-1).kind === null")
    page.wait_for_function(f"({STATIC})() === 0")
    page.wait_for_timeout(5500)
    assert len(page.evaluate(ASKED)) == 3


# --- searching for the release from the release info box (issue #31) ----------------------------------------------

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
        from leadertape.search import Hit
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


def test_pressings_that_look_alike_are_told_apart_or_are_one_row_in_the_browser(server, page):
    """A catalog can list an album's pressings with the same label, catalogue number, year and country: each row
    leaves out the format words every pressing of the album shares (12", Album) and those of nearly every LP (33 ⅓
    RPM, Stereo), and puts first what's written beside them (Clear), so what tells them apart shows. Pressings that
    would still look the same (told apart only by their run-outs) are one row: the first, the one most people have."""
    import json
    from playwright.sync_api import expect

    def pressing(n, year, formats):
        return {"link": f"https://www.discogs.com/release/{n}-Halden-Ross-Night-Shift", "discogs": f"https://www.discogs.com/release/{n}",
                "musicbrainz": "", "artist": "Halden Ross", "title": "Night Shift", "year": year, "country": "UK",
                "label": "Ferric", "catno": "FER001", "formats": ["Vinyl", '12"', "33 ⅓ RPM", "Album", *formats],
                "vinyl": True, "tracks": None, "cover": None}
    pressings = [pressing(1, "2007", ["Test Pressing"]), pressing(2, "2007", ["Misprint", "Repress", "Stereo"]),
                 pressing(3, "2007", ["Misprint", "Repress"]), pressing(4, "2007", ["Misprint", "Repress"]),
                 pressing(5, "2020", ["Clear", "Limited Edition", "Numbered", "Reissue", "Repress"])]
    answer = {"line": "halden ross night shift", "waiting": [], "failed": [], "asked": ["Discogs"],
              "albums": [{"artist": "Halden Ross", "title": "Night Shift", "pressings": pressings, "albums": []}]}
    page.route("**/api/search", lambda route: route.fulfill(status=200, content_type="application/json",
                                                             body=json.dumps(answer)))
    resize(page, 1320, 840)
    page.goto(server)
    page.get_by_label("Release info").fill("halden ross night shift")
    album = page.get_by_role("region", name="Night Shift // Halden Ross")
    rows = album.get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(album.get_by_text("Ferric, 2007 // 3 pressings")).to_be_visible()
    assert [r.get_by_role("button").inner_text().split("\n")[-1] for r in rows.all()] == [
        "Test Pressing", "Misprint, Repress", "Clear, Limited Edition, Numbered, Reissue, Repress"]
    for words in ('12"', "Album", "33 ⅓ RPM", "Stereo"):
        expect(album.get_by_text(words, exact=False)).to_have_count(0)
    shoot(page, "31-pressings-alike")


def test_a_pick_shows_at_once_and_says_nothing_wrong_meanwhile_in_the_browser(search_server, page):
    """A pick's card shows at once; what was made of the search's words ("No tracks or release link found") isn't
    said meanwhile, while its link is read."""
    import time
    from playwright.sync_api import expect
    server, ferric, brainz = search_server

    def slowly(route):
        if b"discogs.com" in (route.request.post_data_buffer or b""):
            time.sleep(1.5)                          # its link read slowly: what's shown meanwhile can be seen
        route.continue_()
    page.route("**/api/tracklist/check", slowly)
    page.goto(server)
    box = page.get_by_label("Release info")
    box.fill("halden ross night shift")
    rows = page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(page.get_by_text("No tracks or release link found", exact=False)).to_have_count(0)
    page.evaluate("""() => { window.said = false;
      new MutationObserver(() => { if (document.body.innerText.includes("No tracks or release link found")) window.said = true; })
        .observe(document.body, {subtree: true, childList: true, characterData: true}); }""")
    rows.nth(0).get_by_role("button").click()
    expect(page.get_by_role("button", name="Back to the results")).to_be_visible(timeout=1000)
    expect(page.get_by_text("Its tracks come with it.", exact=True)).to_be_visible(timeout=1000)   # (no cover)
    page.wait_for_timeout(2500)                  # (its link read meanwhile)
    expect(page.get_by_text("Its tracks come with it.", exact=True)).to_be_visible()
    assert page.evaluate("window.said") is False


def test_the_release_info_box_is_dragged_no_shorter_than_one_line_in_the_browser(server, page):
    """The box's corner dragged up as far as it goes, empty or with three lines in it: it stays a line tall at least,
    as it is empty, and dragged down again it grows."""
    page.goto(server)
    box = page.get_by_label("Release info")
    one = box.bounding_box()["height"]
    line = box.evaluate("b => parseFloat(getComputedStyle(b).lineHeight)")

    def drag(by):
        at = box.bounding_box()
        page.mouse.move(at["x"] + at["width"] - 3, at["y"] + at["height"] - 3)      # the resize corner
        page.mouse.down()
        page.mouse.move(at["x"] + at["width"] - 3, at["y"] + at["height"] - 3 + by, steps=10)
        page.mouse.up()
        return box.bounding_box()["height"]

    assert drag(3 * line) > one + 2 * line                     # (the corner is where it's dragged from)
    assert abs(drag(-6 * line) - one) < 1
    box.fill("one\ntwo\nthree")
    assert abs(drag(-6 * line) - one) < 1
    assert box.evaluate("b => b.scrollHeight > b.clientHeight")    # (the rest scrolls)


def test_searching_for_the_release_on_new_rip_in_the_browser(search_server, page):
    """One line that isn't a link is a search, asked a second after typing stops: the pressings found, by album, both
    catalogs' in one list; a pick puts its link in the box, and "Back to the results" brings them back, asking nothing.
    A typed list shows the release ID tracks will look up, and another can be picked for it."""
    from playwright.sync_api import expect
    from test_search import EP, TEST_PRESSING
    server, ferric, brainz = search_server
    page.goto(server)
    box = page.get_by_label("Release info")
    expect(page.get_by_text("Search for the release, or paste its link, or type its tracks")).to_be_visible()
    # A search box: one line at first, growing with what's typed to 6 lines at most, then scrolling.
    one = box.bounding_box()["height"]
    line = box.evaluate("b => parseFloat(getComputedStyle(b).lineHeight)")
    lines = lambda: (box.bounding_box()["height"] - one) / line + 1           # noqa: E731  (how many lines it shows)
    assert one < 2 * line
    glass, at = page.locator('[data-icon="search"]').bounding_box(), box.bounding_box()
    assert abs(glass["y"] + glass["height"] / 2 - (at["y"] + at["height"] / 2)) < 1      # the magnifier, centred on it
    box.fill("\n".join(f"line {i}" for i in range(3)))
    assert round(lines(), 1) == 3
    box.fill("\n".join(f"line {i}" for i in range(10)))
    assert round(lines(), 1) == 6 and box.evaluate("b => b.scrollHeight > b.clientHeight")
    box.fill("")
    page.wait_for_function("([b, one]) => Math.abs(b.getBoundingClientRect().height - one) < 1", arg=[box.element_handle(), one])
    box.fill("hal")
    expect(page.get_by_text("Keep typing to search: 4 characters or more.")).to_be_visible()
    box.fill("halden ross night shift")
    expect(page.get_by_text("Searches when you stop typing. Return starts a typed list instead.")).to_be_visible()
    found = page.get_by_text(re.compile(r"^4 found$", re.I))
    expect(found).to_be_visible()
    assert ferric.asked == ["halden ross night shift"] and brainz.asked == ["halden ross night shift"]
    ep = page.get_by_role("region", name="Night Shift EP // Halden Ross")
    remixes = page.get_by_role("region", name="Night Shift (Remixes) // Halden Ross")
    expect(remixes).to_be_visible()
    # An album found as one pressing is one row, with the album's title and artist.
    expect(remixes.get_by_role("listitem")).to_have_count(1)
    expect(remixes.get_by_role("button")).to_contain_text(re.compile(r"Night Shift \(Remixes\) // Halden Ross\s*FER007 · Ferric Records"))
    # The same pressing in both catalogs is one row, credited to both, and first (on the same year, before one
    # catalog's alone); vinyl first, so the CD only MusicBrainz has is last.
    rows = ep.get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(rows.nth(0).get_by_text("FER004", exact=True)).to_be_visible()
    expect(rows.nth(1).get_by_text("FER004TP", exact=True)).to_be_visible()
    expect(rows.nth(0).get_by_role("link", name="Discogs", exact=True)).to_have_attribute("href", EP)
    expect(rows.nth(0).get_by_role("link", name="MusicBrainz")).to_have_attribute(
        "href", "https://musicbrainz.org/release/00000000-0000-0000-0000-000000000004")
    expect(rows.nth(0)).to_contain_text("2 tracks")
    expect(rows.nth(2).get_by_text("FER004CD", exact=True)).to_be_visible()
    expect(rows.nth(2).get_by_role("link", name="Discogs", exact=True)).to_have_count(0)
    # Discogs's credit, "Data provided by Discogs", said once under what's found, not on each row.
    expect(page.get_by_role("link", name="Data provided by Discogs")).to_have_count(1)
    # A row is picked by a click anywhere on it: the pointing hand says so, over all of it.
    assert cursor(rows.nth(0).get_by_role("button")) == "pointer"
    assert cursor(remixes.get_by_role("button")) == "pointer"
    box.evaluate("(el) => el.scrollIntoView()")                 # (for the screenshots)
    shoot(page, "31-search-results")

    # A pick: its link in the box, which lets go of the focus, and the pressing picked.
    rows.nth(0).get_by_role("button").click()
    expect(box).to_have_value(EP)
    expect(box).not_to_be_focused()
    expect(page.get_by_text("Its tracks come with it.", exact=True)).to_be_visible()      # (TEST releases have no cover)
    expect(page.get_by_text("Ferric Records // FER004 // 2019")).to_be_visible()
    expect(page.get_by_text("“ID tracks” will start by itself when the recording is in.")).to_be_visible()
    box.evaluate("(el) => el.scrollIntoView()")                 # (for the screenshots)
    shoot(page, "31-search-picked")
    page.get_by_role("button", name="Back to the results").click()
    expect(box).to_have_value("halden ross night shift")
    expect(found).to_be_visible()
    page.wait_for_timeout(1500)                                  # (a search would have been asked by now)
    assert ferric.asked == ["halden ross night shift"]
    # Editing the link takes the pick away: what's left is read like anything typed.
    rows.nth(1).get_by_role("button").click()
    expect(box).to_have_value(TEST_PRESSING)
    box.fill(TEST_PRESSING + "-x")
    expect(page.get_by_role("button", name="Back to the results")).to_have_count(0)

    # Nothing found says what to try instead.
    box.fill("delmar quist velvet static")
    expect(page.get_by_text("Nothing found for “delmar quist velvet static”")).to_be_visible()
    expect(page.get_by_text(re.compile(r"Try fewer words, or the catalogue number on the spine\."))).to_be_visible()

    # Return makes it a typed list: the release ID tracks will look up shows, and "Not this one?" the others.
    box.fill("Halden Ross – Night Shift EP\nA1  Track 1\nA2  Track 2")
    will = page.get_by_text(re.compile(r"^ID tracks will use$", re.I))
    expect(will).to_be_visible()
    expect(page.get_by_text("Ferric Records // FER004 // 2019")).to_be_visible()
    page.get_by_role("button", name=re.compile(r"Not this one\?")).click()
    others = page.get_by_role("region", name="Night Shift EP // Halden Ross")
    expect(others.get_by_role("listitem")).to_have_count(3)
    box.evaluate("(el) => el.scrollIntoView()")                 # (for the screenshots)
    shoot(page, "31-lookup-others")
    others.get_by_role("listitem").nth(1).get_by_role("button").click()
    expect(box).to_have_value(f"Halden Ross – Night Shift EP\nLink: {TEST_PRESSING}\nA1  Track 1\nA2  Track 2")
    assert ferric.found == 1


def test_a_pick_stays_as_it_is_in_the_box_on_a_rip_in_the_browser(search_server, page):
    """The rip's release info is asked for again every 5 s (another window's change shows), and the server keeps it as
    a file, ending in a newline: a pick stays one line in the box, not two a moment later, and a change from elsewhere
    still shows."""
    from playwright.sync_api import expect
    server, ferric, brainz = search_server
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING})
    assert r.ok, r.text()
    job = r.json()["id"]
    page.goto(f"{server}#/rip/{job}")
    box = page.get_by_label("Release info")
    box.fill("FER004")
    rows = page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem")
    expect(rows).to_have_count(3)
    rows.nth(0).get_by_role("button").click()
    link = "https://www.discogs.com/release/1-Halden-Ross-Night-Shift-EP"
    expect(box).to_have_value(link)
    height = box.bounding_box()["height"]
    page.wait_for_timeout(7_000)                                  # past the next time it's asked for
    expect(box).to_have_value(link)
    assert box.bounding_box()["height"] == height
    # Changed elsewhere (another window): it shows here.
    r = page.request.put(f"{server}api/jobs/{job}/tracklist", headers={"x-leadertape-token": token},
                         data={"text": "Halden Ross – Night Shift EP\nA1. First 1:00\nA2. Second 1:00"})
    assert r.ok, r.text()
    expect(box).to_have_value(re.compile(r"^Halden Ross – Night Shift EP\nA1\. First 1:00\nA2\. Second 1:00\n?$"), timeout=10_000)


def test_a_pick_is_checked_against_the_recording_in_the_browser(search_server, page):
    """On a rip whose recording is in, the release picked is checked against it: one that doesn't fit says so, names a
    pressing that does, and holds "ID tracks" until another is picked or it's kept."""
    from playwright.sync_api import expect
    server, ferric, brainz = search_server
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING})
    assert r.ok, r.text()
    page.goto(f"{server}#/rip/{r.json()['id']}")
    box = page.get_by_label("Release info")
    box.fill("FER004")
    rows = page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem")
    expect(rows).to_have_count(3)
    test_pressing, ep = rows.nth(1), rows.nth(0)
    expect(test_pressing.get_by_text("FER004TP", exact=True)).to_be_visible()
    test_pressing.get_by_role("button").click()                  # two tracks listed as one
    warning = page.get_by_text("This pressing may not be the one you recorded")
    expect(warning).to_be_visible(timeout=20_000)
    expect(page.get_by_text("FER004TP lists 1 track; FER004, which fits, lists 2.", exact=False)).to_be_visible()
    find = page.get_by_role("button", name="ID tracks", exact=True)
    expect(find).to_be_disabled()
    shoot(page, "31-check-warning")
    # Back to the results, and the pressing that fits.
    page.get_by_role("button", name="Back to the results").first.click()
    expect(box).to_have_value("FER004")
    ep.get_by_role("button").click()
    expect(page.get_by_text("Fits the recording: its tracks line up with the gaps in it.")).to_be_visible(timeout=20_000)
    expect(warning).to_be_hidden()
    expect(find).to_be_enabled()
    shoot(page, "31-check-fits")
    # The test pressing again, kept: "ID tracks" can start.
    page.get_by_role("button", name="Back to the results").click()
    test_pressing.get_by_role("button").click()
    expect(warning).to_be_visible(timeout=20_000)
    page.get_by_role("button", name="Keep it").click()
    expect(page.get_by_text("Kept, though it may not fit the recording.")).to_be_visible()
    expect(find).to_be_enabled()


def test_a_click_marked_by_hand_in_the_browser(server, page):
    """C marks a click: while playing, in the stretch just heard, and while stopped, at the playhead; ⌘Z takes it off,
    and so does its ×. It's listed under Clicks, cleaned only while Clicks is on (Only marked too). C outside
    every track marks nothing."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    plan = lambda: page.request.get(plan_url).json()
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    listed = page.get_by_role("button", name=re.compile(r"^\d+ marked by hand$"))
    zoomed = page.get_by_label(re.compile(r"^Zoomed view"))
    box = zoomed.bounding_box()

    # Playing from 12 s or so into the first track (the view opens on its start, 20 s around it, from 0), C marks
    # the stretch just heard: from 0.6 s before to 0.1 s after.
    page.mouse.click(box["x"] + box["width"] * 0.6, box["y"] + 60)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    with page.expect_response(is_edit, timeout=10_000):
        page.keyboard.press("c")
    expect(listed).to_have_accessible_name("1 marked by hand")
    [m] = plan()["marks"]
    assert m["search"][1] - m["search"][0] == pytest.approx(0.7, abs=0.002) and 11 < m["at"] < 16
    assert m["search"][0] < m["at"] < m["search"][1]
    page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    with page.expect_response(is_edit, timeout=10_000):
        page.keyboard.press("Meta+z")
    expect(listed).to_have_count(0)
    assert plan()["marks"] == []

    # Stopped, C marks 50 ms either side of the playhead. With Clicks off it's kept, to be cleaned once it's on.
    with page.expect_response(is_edit, timeout=10_000):
        page.keyboard.press("c")
    expect(listed).to_have_accessible_name("1 marked by hand")
    [m] = plan()["marks"]
    assert m["search"][1] - m["search"][0] == pytest.approx(0.1, abs=0.002)
    waiting = page.get_by_role("img", name="Cleaned when Clicks is on")      # a hazard sign; the words in its balloon
    expect(waiting).to_be_visible()
    listed.click()
    remove = page.get_by_role("button", name=re.compile(r"^Remove the mark at \d+:\d\d\.\d\d$"))
    expect(remove).to_be_visible()
    pick(page, page.get_by_role("combobox", name="Click repair"), "Only marked")
    expect(waiting).to_have_count(0, timeout=10_000)
    got = plan()
    assert got["settings"]["clean"]["declick"] == "marked" and len(got["marks"]) == 1
    assert got["cleanup"] == ["Click repair (only the clicks marked by hand)"]
    with page.expect_response(is_edit, timeout=10_000):
        remove.click()
    expect(listed).to_have_count(0)
    assert plan()["marks"] == []

    # Between the tracks: K brings the first track's end to the middle of the view; play from 1.5 s after it.
    page.keyboard.press("k")
    end = plan()["tracks"][0]["ends_at"]
    assert plan()["tracks"][1]["starts_at"] - end > 2
    page.mouse.click(box["x"] + box["width"] * (0.5 + 1.5 / 20), box["y"] + 60)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    edits = []
    page.on("request", lambda r: edits.append(r) if r.method == "PATCH" else None)
    page.keyboard.press("c")
    page.wait_for_timeout(1_000)
    assert not edits and plan()["marks"] == [] and listed.count() == 0

    # A right-click in a track offers to clean a click there; a click anywhere else closes the menu, marking
    # nothing: in the sidebar, or anywhere in the page's main part, which has the focus (and so held it open).
    for elsewhere in [(5, 5), (box["x"] + box["width"] * 0.8, box["y"] + 60)]:
        page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
        menu = page.get_by_role("menu", name="Click")
        expect(menu.get_by_role("menuitem")).to_have_text([re.compile(r"^Clean a click at \d+:\d\d\.\d\d$")])
        page.mouse.click(*elsewhere)
        expect(page.get_by_role("menu")).to_have_count(0)
    page.keyboard.press("Space")
    assert not edits and plan()["marks"] == []

    # Space with the right-click menu open closes it and plays, as Space does on the page: it doesn't mark.
    page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
    expect(page.get_by_role("menu", name="Click").get_by_role("menuitem")).to_have_text([re.compile(r"^Clean a click at \d+:\d\d\.\d\d$")])
    page.keyboard.press("Space")
    expect(page.get_by_role("menu")).to_have_count(0)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    assert plan()["marks"] == [] and listed.count() == 0

    # A CLICK flag shows an × beside it while the pointer is on it, which removes the mark. (The view is 20 s around
    # the first track's end; the flag starts at the click, along the bottom of the zoomed view, 180 px high.)
    page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
    with page.expect_response(is_edit, timeout=10_000):
        page.get_by_role("menu", name="Click").get_by_role("menuitem").click()
    expect(listed).to_have_accessible_name("1 marked by hand")
    [m] = plan()["marks"]
    x = box["x"] + box["width"] * ((m["found"] if m["found"] is not None else m["at"]) - (end - 10)) / 20
    remove = page.get_by_role("button", name="Remove this mark")
    expect(remove).to_have_count(0)
    page.mouse.move(x + 20, box["y"] + 172)
    expect(remove).to_be_visible()
    with page.expect_response(is_edit, timeout=10_000):
        remove.click()
    expect(listed).to_have_count(0)
    assert plan()["marks"] == []

    # ⌘-scrolling zooms around the pointer; past the closest it goes (2 s), the view stays where it is.
    seconds = page.locator('[data-tip="Seconds in view"]')
    drawn = lambda: page.evaluate("document.querySelector('[aria-label^=\"Zoomed view\"] canvas').toDataURL()")
    page.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + 60)
    page.keyboard.down("Meta")
    for _ in range(40):
        page.mouse.wheel(0, -100)
        if seconds.inner_text() == "2s":
            break
    expect(seconds).to_have_text("2s")
    page.wait_for_timeout(300)
    before = drawn()
    for _ in range(5):
        page.mouse.wheel(0, -100)
    page.wait_for_timeout(300)
    page.keyboard.up("Meta")
    assert drawn() == before


    # A right-click's mark, with playback stopped, plays the click once it's found, and leaves the view where it is
    # (here 2 s). (This recording has no click to find: the answer is made to say one was found where it was marked.)
    def found_there(route):
        answer = route.fetch()
        body = answer.json()
        body["marks"] = [{**m, "found": m["at"]} if m["found"] is None else m for m in body["marks"]]
        route.fulfill(response=answer, json=body)
    page.route(plan_url, lambda route: found_there(route) if route.request.method == "PATCH" else route.continue_())
    page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
    with page.expect_response(is_edit, timeout=10_000):
        page.get_by_role("menu", name="Click").get_by_role("menuitem").click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    expect(seconds).to_have_text("2s")
    page.keyboard.press("Space")
    page.unroute(plan_url)
