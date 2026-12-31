"""Recording in the browser: the interface and its meters, Record, the monitor, and the recording as it's made."""

import os
import re
import signal
import threading
import time

import pytest

from leadertape.server.app import create_app

from conftest import offline
from e2e import (AWAY, LIGHT_INK, PAGE, STARTS, live_jobs, notice_look, record_phase, resize, serve, served, shoot, until_idle,
                 until_listening, until_true)

TODAY = re.compile(r"^Today, \d{1,2}:\d\d [AP]M")       # what a rip with no release info is called: when it was started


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
    until_listening(page, server)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)   # the check listening
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_enabled()
    assert page.evaluate("window.recordWas") == ["greyed", "pressable"]


def test_keeping_the_macs_default_interface_in_the_browser(record_server, page):
    """With no interface kept, Settings and New rip show the Mac's default, and listen to it; choosing that one,
    though it's already shown, keeps it."""
    from playwright.sync_api import expect
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(record_server).text())[1]
    kept = lambda: page.request.get(record_server + "api/settings").json()["record_device"]
    checks = []

    def started(request):
        if request.url == record_server + "api/record" and request.method == "POST" and request.post_data_json["mode"] == "check":
            checks.append(request.post_data_json)

    page.on("request", started)
    for where in ("#/settings/recording", "#/"):
        checks.clear()
        r = page.request.put(record_server + "api/settings", headers={"x-leadertape-token": token},
                             data={"record_device": None, "record_hostapi": None})
        assert r.ok, r.text()
        page.goto(record_server + where)
        expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
        expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
        assert kept() is None
        page.get_by_role("combobox", name="Interface").click()
        # Kept once the page's save is answered. ("Measure again" is there from before the choice: no sign of it.)
        with page.expect_response(lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT") as put:
            page.get_by_role("option", name=re.compile(r"^Test input"), selected=True).click()
        assert put.value.ok, put.value.text()
        assert kept() == "Test input"
        expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)   # still listening
        page.goto(record_server + "#/rips")                       # left: it stops
        until_idle(page, record_server, 4)
        assert len(checks) == 1, checks                          # saving didn't restart it


def test_a_recording_makes_what_was_chosen_for_it_in_the_browser(record_server, page):
    """WAV chosen on New rip, then Record: the rip makes WAVs, and Settings still says MP3."""
    from playwright.sync_api import expect
    page.goto(record_server)
    makes = page.get_by_role("region", name="This rip will make").get_by_role("combobox", name="Audio Format")
    expect(makes).to_have_text("Audio FormatMP3, 320 kbps")
    makes.click()
    page.get_by_role("option", name="WAV, 24-bit").click()
    expect(makes).to_have_text("Audio FormatWAV, 24-bit")
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    job = page.request.get(f"{record_server}api/jobs/{page.url.split('/')[-1]}").json()
    assert job["settings"]["output"]["formats"] == ["wav"]
    assert page.request.get(record_server + "api/settings").json()["output"]["formats"] == ["mp3"]
    page.get_by_role("button", name="Start again").click()          # (its own meter listens from then on)
    expect(page.get_by_role("list", name="Stages").locator("[aria-current=step]")).to_have_text("Recording")
    page.goto(record_server + "#/rips")
    until_idle(page, record_server, 10)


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
    # Under Recent: when it was started, and its label. How much there is of it isn't known until it stops.
    expect(sidebar.get_by_role("list", name="Recent").get_by_role("link", name=TODAY)).to_have_text(
        re.compile(TODAY.pattern + "Recording$"))
    bar = page.get_by_test_id("rip-bar")
    expect(bar.get_by_role("heading", name=TODAY, level=1)).to_be_visible()
    expect(bar.get_by_text("No release info yet", exact=True)).to_be_visible()
    expect(bar.locator("[aria-current=step]")).to_have_text("Recording")
    # Too loud: at the top, in few enough words to read from the turntable, with the button that starts the side again
    # in it, and Carry on. When it first clipped is in its balloon.
    again = page.get_by_text(re.compile(r"^Too loud: it clipped [\d,]+ times\.$"))
    expect(again).to_be_visible(timeout=20_000)
    look = notice_look(again)
    assert (look["kind"], look["sign"]) == ("look", "look")
    warning = again.locator("xpath=ancestor::*[@data-notice][1]")
    expect(warning.get_by_role("listitem")).to_have_text(re.compile(r"times\.\s*Turn the gain down about \d+ dB, then start this side again\.$"))
    expect(warning.get_by_role("button")).to_have_text(["Start the side again", "[Carry on]"])
    expect(warning.locator(".tape")).to_have_count(1)                      # only the button's, which throws the side away
    expect(warning.get_by_role("button", name="Start the side again").locator(".tape")).to_have_count(1)
    expect(warning.get_by_role("listitem")).to_have_attribute("aria-description", re.compile(r"^Clipped [\d,]+ times, first at 0:1"))
    # The sign runs down the whole side of the notice, and only it is orange: the words beside it are ink.
    sign = again.locator("xpath=ancestor::*[@data-notice][1]/*[@data-sign]")
    box, notice = sign.bounding_box(), sign.locator("xpath=..").bounding_box()
    assert box["width"] == 40 and box["height"] == notice["height"] - 1                   # to the line under it
    expect(again).to_have_css("color", "rgb(17, 17, 17)")
    expect(page.get_by_text("It's there with the needle up, so it's the setup")).to_be_visible()
    expect(page.get_by_text("To fix before the next record")).to_have_count(0)               # (once this one's over)
    expect(page.get_by_text("Playing", exact=True)).to_be_visible(timeout=20_000)
    shoot(page, "8-recording")
    expect(page.get_by_text("Release info would say which track, and how long is left.")).to_be_visible()
    warning.get_by_role("button", name="Carry on").click()
    expect(again).to_be_hidden(timeout=5_000)
    # Release info takes two thirds of the width, Notes a third; what happens next is said in the bar at the bottom.
    section = lambda name: page.get_by_role("heading", name=name, exact=True).locator("xpath=ancestor::section[1]")  # noqa: E731
    info, notes = section("Release info").bounding_box(), section("Notes").bounding_box()
    assert 0.32 < notes["width"] / (info["width"] + notes["width"]) < 0.35
    expect(section("Notes").get_by_role("link", name="Auto-stop settings")).to_have_attribute("href", "#/settings/recording")
    # “Stop” is alone at the right, with what it'll do; “Start again” is at the other end.
    asks = page.get_by_text("At “Stop”, the rip asks for its release info.")
    stop, start_again = page.get_by_role("button", name="Stop", exact=True), page.get_by_role("button", name="Start again")
    expect(asks.locator("xpath=..").get_by_role("button")).to_have_text(["Stop"])
    assert start_again.bounding_box()["x"] + 300 < asks.bounding_box()["x"] < stop.bounding_box()["x"]
    next_step = page.get_by_text("When recording stops, the app will ID the tracks.")
    expect(next_step).to_have_count(0)
    expect(page.get_by_text(re.compile(r"^Recording // ", re.I))).to_have_count(0)
    page.get_by_label("Release info").fill(PAGE)
    expect(next_step).to_be_visible()
    expect(asks).to_have_count(0)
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
    expect(stages.locator("[aria-current=step]")).to_have_text("Recording")
    until_listening(page, record_server)
    expect(page.get_by_role("button", name="Record", exact=True)).to_be_enabled()
    # Waiting for its take, the rip has New rip's own Record box: the orange button, and it listens, with the same line
    # under its meter.
    expect(page.get_by_role("button", name="Record", exact=True)).to_have_css("background-color", "rgb(255, 79, 0)")
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible()
    expect(page.get_by_role("button", name="Check level")).to_have_count(0)
    expect(page.get_by_role("button", name="Stop checking")).to_have_count(0)
    shoot(page, "9b-rip-record-box-listening")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    until_idle(page, record_server, 5)                         # left: it stops


@pytest.fixture
def two_sides_server(tmp_path, monkeypatch):
    """A server whose recorder records a made-up record with two tracks a side, eight times faster than real time: each
    side ends in a locked groove, and the needle's lifted, and dropped on the other side."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    import subprocess
    import takes as T
    side = lambda one, two, seed: [T.thump(), T.groove(5, seed=seed), T.music(one, seed=seed + 1), T.groove(5, seed=seed + 2),  # noqa: E731
                                   T.music(two, seed=seed + 3), T.locked(56, seed=seed + 4)]
    x = T.take(T.up(6), *side(40, 60, 20), T.up(28), *side(45, 50, 40))
    take = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(take)], input=x.astype("float32").tobytes(), check=True)
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": str(take), "speed": 8})
    yield from serve(app)


LONG = "Long Way Round (The Extended Version, As It Was Played On The Night, With An Intro)"      # over 80 letters
TWO_SIDES = f"""Halden Ross – Night Shift EP
A1  Tannoy  0:40
A2  {LONG}  1:00
B1  Quiet Hours  0:45
B2  Night Shift  0:50
"""


def test_what_the_record_is_doing_side_by_side_in_the_browser(two_sides_server, page):
    """With release info, the Recording page says which track is playing and about how long is left of the side; that a
    side has ended, the panel turned over, and to flip it; what's next, on side B; and at the last side's end that it's
    the whole record. A long title is cut short, never how long is left, and nothing on the page moves as what's
    happening changes."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(two_sides_server)
    page.get_by_label("Release info").fill(TWO_SIDES)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    box = page.get_by_role("heading", name="Recording", exact=True).locator("xpath=ancestor::section[1]")
    says = lambda words: expect(box.get_by_text(words, exact=True))                                # noqa: E731
    strip = lambda side: box.get_by_role("list", name=f"Side {side}'s tracks")                     # noqa: E731
    says("Drop the needle").to_be_visible(timeout=STARTS)
    says("On the smooth edge, before the music starts.").to_be_visible()
    expect(strip("A").get_by_role("listitem")).to_have_text([re.compile(r"^A1Tannoy0:40$"), re.compile(r"^A2Long Way.*1:00$")])
    places = lambda: [box.bounding_box(), box.get_by_label("The recording's waveform").bounding_box(),      # noqa: E731
                      box.get_by_role("button", name="Monitor").bounding_box(), box.get_by_text(re.compile(r"^\d\d:\d\d$")).bounding_box()]
    at = places()

    says("Playing").to_be_visible(timeout=20_000)
    says("A1 Tannoy").to_be_visible()
    says(", about 2 min left on side A").to_be_visible()
    expect(strip("A").locator("[aria-current]")).to_have_text(re.compile("^A1"))
    assert places() == at
    title, left = box.get_by_text(f"A2 {LONG}", exact=True), box.get_by_text(re.compile(r"^, .+ left on side A$"))
    expect(title).to_be_visible(timeout=20_000)
    expect(strip("A").locator("[aria-current]")).to_have_text(re.compile("^A2"))
    # The title's cut short, and how long is left is whole, beside it on its one line.
    assert title.evaluate("(t) => t.scrollWidth > t.clientWidth") and left.evaluate("(l) => l.scrollWidth <= l.clientWidth")
    assert left.bounding_box()["x"] >= title.bounding_box()["x"] + title.bounding_box()["width"] - 1
    assert left.bounding_box()["height"] == title.bounding_box()["height"] == 20
    assert places() == at

    says("That was the last track on side A.").to_be_visible(timeout=20_000)
    says("Side A has ended").to_be_visible(timeout=20_000)
    says("Flip the record. It keeps recording, so there's nothing to press.").to_be_visible()
    expect(box.get_by_text("Next, side B", exact=True)).to_be_visible()
    expect(strip("B").get_by_role("listitem")).to_have_count(2)
    panel = box.locator("[data-turned]")
    expect(panel).to_have_css("background-color", "rgb(18, 18, 18)")
    expect(panel.get_by_text("Side A has ended")).to_have_css("color", "rgb(236, 236, 234)")
    assert places() == at
    expect(page.get_by_text("Flip the record when this side ends.")).to_have_count(0)             # (in Notes: it has)
    stop = page.get_by_role("button", name="Stop", exact=True)
    expect(stop).to_have_css("outline-style", "none")
    says("Needle's up").to_be_visible(timeout=20_000)
    says("Drop it on side B.").to_be_visible()

    says("B1 Quiet Hours").to_be_visible(timeout=30_000)
    expect(panel).to_have_count(0)
    says("Side B has ended").to_be_visible(timeout=40_000)
    says("That's the whole record. Press “Stop”.").to_be_visible()
    expect(stop).to_have_css("outline-style", "solid")                                             # the one to press now
    expect(page.get_by_text("The record has ended")).to_have_count(0)
    assert places() == at
    shoot(page, "8-recording-side-b-ended")
    stop.click()
    expect(page.get_by_role("list", name="Stages").locator("[aria-current=step]")).not_to_have_text("Recording", timeout=20_000)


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


def test_setting_splits_while_it_records_in_the_browser(record_server, page):
    """Set track split and S each leave a flag, said under the waveform; Undo split takes back the last, and is there only
    once there's one. S in the release info box types an s. Start again is alone at the left of the bar."""
    from playwright.sync_api import expect
    page.goto(record_server)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    split, undo = page.get_by_role("button", name="Set track split"), page.get_by_role("button", name="Undo split")
    wave = page.get_by_label("The recording's waveform")
    flags = lambda n: expect(wave).to_have_attribute("aria-label", re.compile(                     # noqa: E731
        r"^The recording's waveform" + (r", split at " + ", ".join([r"\d+:\d\d"] * n) if n else "") + "$"))
    expect(split).to_be_enabled(timeout=20_000)
    expect(split).to_have_text("Set track split S")                             # (its key, always there)
    expect(page.get_by_text("To help ID tracks, set a split as each track starts.", exact=True)).to_be_visible()
    expect(undo).to_have_count(0)
    flags(0)
    expect(page.get_by_text("Playing", exact=True)).to_be_visible(timeout=20_000)
    split.click()
    flags(1)
    expect(page.get_by_text(re.compile(r"^1 split set, at \d+:\d\d$"))).to_be_visible()
    page.wait_for_timeout(700)
    page.keyboard.press("s")
    flags(2)
    expect(page.get_by_text(re.compile(r"^2 splits set, the last at \d+:\d\d$"))).to_be_visible()
    info = page.get_by_label("Release info")
    info.click()
    page.keyboard.type("tests")
    expect(info).to_have_value("tests")
    info.fill("")
    page.get_by_role("heading", name="Recording", exact=True).click()                # (out of the box again)
    page.keyboard.press("Meta+s")                                                  # (and no other shortcut with S in it)
    page.wait_for_timeout(700)
    page.keyboard.press("S")
    flags(3)
    shoot(page, "8c-recording-splits")
    undo.click()
    flags(2)
    stop, again = page.get_by_role("button", name="Stop", exact=True), page.get_by_role("button", name="Start again", exact=True)
    assert again.bounding_box()["x"] < split.bounding_box()["x"] < stop.bounding_box()["x"] + stop.bounding_box()["width"]
    assert split.bounding_box()["y"] + split.bounding_box()["height"] < stop.bounding_box()["y"]        # (not beside Stop)
    rip = live_jobs(record_server).get(page.url.split("/")[-1])
    assert len(rip.recordings[0].splits) == 2
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(page.get_by_role("button", name="ID tracks", exact=True)).to_be_visible(timeout=20_000)


# How a turning record turns: each running animation's name, length (ms), steps (a CSS animation's timing function
# is its keyframes') and how many times it goes round.
TURNS = """els => Promise.all(els.map(el => Promise.all(el.getAnimations().map(async a => {
    await a.ready;    // The tile can be present before WebKit has resolved the keyframes.
    const t = a.effect.getComputedTiming();
    return [a.animationName, a.playState, t.duration, a.effect.getKeyframes()[0].easing, t.iterations];
}))))"""

# Each record's turn: whether it's running, how far it's got (ms), and the angle it's drawn at. Read once a pause
# has taken effect (a CSS pause lands on the next frame, and the turn's time runs on until it does).
WHERE = """els => Promise.all(els.map(async (el) => { const [a] = el.getAnimations(); await a.ready;
    return [a.playState, a.currentTime, getComputedStyle(el).transform]; }))"""


@pytest.mark.looks("ReleaseCover.tsx", "RecordingStage.tsx", "Rips.tsx", "Shell.tsx")
def test_the_disc_turns_while_it_records_in_the_browser(record_server, page):
    """While a rip records, its drawn record turns, at 33⅓ rpm (a turn in 1.8 s) in twelve steps: in the sidebar
    and on Rips. Not for those who'd rather nothing moved, and not once it's stopped: then it
    stays at the angle it reached, not jumping back to the start."""
    from playwright.sync_api import expect
    page.goto(record_server)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    rip_page = page.url
    turning = page.locator(".disc-turn")
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent")
    expect(recent.get_by_role("link").first.locator(".disc-turn")).to_have_count(1)     # the sidebar's
    expect(turning).to_have_count(1)                                                       # and no other on its page
    one_turn = [["disc-turn", "running", 1800, "steps(12)", float("inf")]]
    assert turning.evaluate_all(TURNS) == [one_turn]
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    expect(page.get_by_role("main").get_by_role("listitem").locator(".disc-turn")).to_have_count(1)  # its tile on Rips
    expect(turning).to_have_count(2)
    assert turning.evaluate_all(TURNS) == [one_turn, one_turn]
    page.emulate_media(reduced_motion="reduce")
    assert turning.evaluate_all(TURNS) == [[], []]                                         # still
    page.emulate_media(reduced_motion="no-preference")

    page.goto(rip_page)
    expect(turning).to_have_count(1)
    page.wait_for_timeout(400)                           # a few steps round
    page.get_by_role("button", name="Stop", exact=True).click()
    # Dead still at Stop, while it saves and after, where it got to: its turn paused, not gone (which would put it
    # back at the start), and not moving on.
    stopped = turning.and_(page.locator(".disc-stopped"))
    expect(stopped).to_have_count(1)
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


@pytest.mark.looks("Record.tsx", "RecordParts.tsx", "Shell.tsx")
def test_nothing_jumps_as_the_interfaces_are_listed_in_the_browser(record_server, page):
    """The Mac takes a moment to list its interfaces as the app opens: until then New rip's "Record it now" and the
    sidebar's Interface are as tall as they'll be with one, so nothing under or over them moves as it's found. Nor as
    the advice under the meter changes with the level, the longest of it included."""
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
    resize(page, 1100, 700)
    narrow = places()
    resize(page, 1320, 840)
    waiting = places()
    listed.append(True)
    for route in held:
        route.continue_()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    expect(foot).to_contain_text("Test input")
    assert places() == pytest.approx(waiting, abs=0.5)
    expect(foot).to_have_attribute("aria-description",
                                   "The interface used to record from. Change it in Settings or on a “New rip”.")
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    assert places() == pytest.approx(waiting, abs=0.5)
    resize(page, 1100, 700)
    assert places() == pytest.approx(narrow, abs=0.5)
    page.mouse.move(*AWAY)
    shoot(page, "2-new-rip-longest-advice")


def test_the_monitor_button_in_the_browser(record_server, page):
    """Monitor, beside the meters on New rip, Settings › Recording, a rip's own Record box and while it records: off
    until first turned on, then as it was left, the same on every page (and no row for it among the settings).
    Killed partway through a take, it turns off for that take, saying why; the next starts with it on. (The pretend
    interface's monitor plays to a null output.)"""
    from playwright.sync_api import expect
    page.goto(record_server)
    monitor = page.get_by_role("button", name="Monitor", exact=True)
    until_listening(page, record_server)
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
    until_listening(page, record_server)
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
    until_true(lambda: recorder.mode == "record" and recorder.monitor.proc is not None
          and page.request.get(record_server + "api/record").json()["monitor_output"])
    page.mouse.move(*AWAY)
    shoot(page, "8c-recording-monitor-on")
    os.kill(recorder.monitor.proc.pid, signal.SIGKILL)
    expect(monitor).to_have_attribute("aria-pressed", "false", timeout=10_000)
    expect(page.get_by_text("Monitoring stopped unexpectedly.")).to_be_visible()
    page.mouse.move(*AWAY)
    shoot(page, "8d-recording-monitor-stopped")
    page.get_by_role("button", name="Start again").click()
    expect(page.get_by_test_id("rip-bar").get_by_text("No release info yet")).to_be_visible()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    expect(monitor).to_have_attribute("aria-pressed", "true")                      # the next starts with it on
    expect(page.get_by_text("Monitoring stopped unexpectedly.")).to_have_count(0)
    page.mouse.move(*AWAY)
    shoot(page, "9c-rip-record-box-monitor")
    monitor.click()
    expect(monitor).to_have_attribute("aria-pressed", "false")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Rips")).click()
    until_idle(page, record_server, 5)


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
    assert served[server].state.recorder.monitor.proc is None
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
    expect(page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent").get_by_text("Check the recording")
           ).to_be_visible()
    expect(page.get_by_label("Release info")).to_have_value("TEST Artist – TEST EP\nA1  First  0:30\n")
    expect(page.get_by_role("button", name="ID tracks anyway", exact=True)).to_be_enabled()   # not started: look first
    shoot(page, "8b-record-unplugged")


def test_a_recording_is_saved_before_its_tracks_are_IDd_in_the_browser(offline_rip, tmp_path, page, monkeypatch):
    """Once the record's over it's made a FLAC, and the page says it's being saved until its rip has it: only then does
    ID tracks start. One that's kept as a WAV after all says why, before its tracks are ID'd and in the review's Notes.
    (Here they're two takes left from the last time, so what makes the FLAC is this process, and can be held.)"""
    import subprocess
    import numpy as np
    from playwright.sync_api import expect
    from leadertape.capture import keeping
    from leadertape.capture.take import partial
    from leadertape.server.job import Settings
    from leadertape.sound import wavfile
    rec, tracklist = offline_rip
    folder, held = tmp_path / "inbox", threading.Event()
    folder.mkdir()

    def start():
        return create_app(folder, tmp_path / "out", home=tmp_path / "home", notify=False, services=lambda opts: offline(),
                          fake_input={"file": None})
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(rec), "-f", "f32le", "-c:a", "pcm_f32le", "-ac", "2", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, "<f4").reshape(-1, 2)
    jobs, rips = start().state.jobs, []
    for name, text in {"TEST with.wav": tracklist.read_text(), "TEST without.wav": ""}.items():
        rips.append(jobs.take_started(folder / name, Settings(), text).id)
        jobs.take_saving(rips[-1])
        w = wavfile.Writer(partial(folder, name), 2, 48000)
        w.write(wavfile.quantise(x))
        w.close()

    def as_flac(take, name):
        assert held.wait(60)
        raise keeping.CantKeep(keeping.NO_ROOM)
    monkeypatch.setattr(keeping, "as_flac", as_flac)
    for server in serve(start()):
        page.goto(f"{server}#/rip/{rips[0]}")
        main = page.get_by_role("main")
        expect(main.get_by_text("Saving the recording")).to_be_visible()
        expect(main.get_by_role("heading", name="Recording")).to_have_count(0)      # nothing's playing: no meters
        sidebar = page.get_by_role("navigation", name="Sidebar")
        expect(sidebar.get_by_text("Saving", exact=True)).to_have_count(2)          # the one waiting its turn too
        shoot(page, "record-saving")
        assert page.request.get(f"{server}api/jobs/{rips[0]}").json()["status"] == "recording"
        held.set()
        notes = main.locator("details", has_text="Notes")
        expect(notes).to_be_visible(timeout=60_000)
        notes.locator("summary").click()
        expect(notes.get_by_text(keeping.NO_ROOM)).to_be_visible()
        shoot(page, "record-kept-as-wav-review")
        page.goto(f"{server}#/rip/{rips[1]}")
        expect(main.get_by_text(keeping.NO_ROOM)).to_be_visible()
        expect(main.get_by_role("alert")).to_have_count(0)          # it's a note: nothing's wrong with it
        shoot(page, "record-kept-as-wav")
