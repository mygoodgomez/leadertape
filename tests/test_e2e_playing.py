"""Playing in the browser: the recording, the review's waveform and the files made."""

import re

import pytest

from e2e import AUDIO, AWAY, FRAMES_BY_TIMER, ON_A_RUNNER, RECORDING, analysed, choose, cursor, files_box, made, shoot, starting_rip


@pytest.mark.looks("Files.tsx", "Review.tsx", "ReviewTracks.tsx", "playhead.ts")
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
    assert cursor(page.get_by_role("button", name="Make 2 MP3s")) == "pointer"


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
    expect(page.get_by_role("heading", name="2 MP3s made")).to_be_visible()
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
    with starting_rip(page):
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


def test_a_click_as_the_recording_waveform_appears_in_the_browser(server, tmp_path, page):
    """The drawing arrives between pressing and releasing the mouse. The click still plays from there."""
    from urllib.parse import parse_qs, urlsplit
    from playwright.sync_api import expect
    held = []
    page.route("**/api/jobs/*/peaks", held.append)
    page.goto(server)
    expect(page.get_by_role("region", name="This rip will make")).to_be_visible()
    with page.expect_request("**/api/jobs/*/peaks"):
        choose(page, tmp_path / "inbox" / RECORDING)
    wave = page.get_by_test_id("recording-wave")
    drawing = wave.get_by_text("Drawing the waveform")
    expect(drawing).to_be_visible()
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_enabled()
    box = wave.bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + 20)
    page.mouse.down()
    assert wave.locator("canvas").evaluate("""el => {
        const b = el.parentElement.getBoundingClientRect();
        return document.elementFromPoint(b.x + b.width * 0.3, b.y + 20) === el;
    }""")
    for route in held:
        route.continue_()
    expect(drawing).to_have_count(0)
    with page.expect_response(lambda r: "/audio?" in r.url) as preview:
        page.mouse.up()
    assert preview.value.ok, preview.value.status
    start = parse_qs(urlsplit(preview.value.url).query)["start"][0]
    assert float(start) == pytest.approx(0.3 * 61, abs=0.1)
    line = wave.locator("[aria-hidden]").first
    expect(line).to_be_visible()
    x = line.bounding_box()["x"]
    page.wait_for_function("([line, x]) => line.getBoundingClientRect().x > x", arg=[line.element_handle(), x], timeout=10_000)


@pytest.mark.looks("player.ts", "playhead.ts", "RecordingBox.tsx", "Review.tsx", "ReviewTracks.tsx", "Waveform.tsx",
                   "wave.ts")
def test_a_click_on_the_waveform_plays_on_without_stopping_in_the_browser(server, tmp_path, page):
    """A click in a waveform plays from there, and it plays on: the playhead doesn't stop a moment after it starts and
    then carry on, in the Recording box nor in the review's zoomed view. (In WebKit, the engine of the Mac app's window,
    sound sent from an <audio> element into the page's audio graph stopped for a quarter of a second, a third of a
    second into each stretch.) A second click, on a stretch of its own, the same."""
    from playwright.sync_api import expect
    page.add_init_script(FRAMES_BY_TIMER)
    page.goto(server)
    with starting_rip(page):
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
    page.add_init_script(FRAMES_BY_TIMER)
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
