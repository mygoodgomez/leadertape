"""The review's Cleanup box in the browser."""

import re

import pytest

from api_client import with_faults
from e2e import analysed, let_go, live_jobs, pick, resize, shoot, two_lines


def test_cleanup_in_the_browser(server, page):
    """Click repair and what it removes, hiss reduction, and a switch of what to hear while a stretch is loading."""
    from playwright.sync_api import expect
    analysed(page, server)
    # Cleanup: with none yet there's only the original to hear, which Removed says, with a way to turn some on; hear
    # what it removes, then add hiss reduction.
    removed = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Removed")
    off = page.get_by_text("It's off.")
    expect(off).to_have_count(0)
    removed.click()
    expect(off).to_be_visible()
    with page.expect_request(lambda r: "/audio?" in r.url and "variant=original" in r.url, timeout=5_000):
        page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    page.get_by_role("button", name="Try Normal").click()
    expect(off).to_have_count(0, timeout=10_000)
    expect(page.get_by_role("combobox", name="Click repair")).to_have_text("Normal")
    expect(page.get_by_role("switch", name="Rumble filter")).to_have_attribute("aria-checked", "true")
    expect(removed).to_have_attribute("aria-checked", "true")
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


def test_the_cleanup_levels_in_the_browser(server, page):
    """Off, Gentle, Normal and Strong, over the separate controls: one press sets each control as Settings' level would,
    and is one step of undo. Changing one control lights none of them, and says only that it's your own mix; put back,
    the level's lit again. Mono bass, the volume and the clicks marked by hand aren't part of a level."""
    from playwright.sync_api import expect
    from leadertape.sound.sound_types import PRESETS
    plan_url = analysed(page, server)
    clean = lambda: page.request.get(plan_url).json()["settings"]["clean"]
    levels = page.get_by_role("radiogroup", name="Cleanup", exact=True)
    lit = lambda: levels.get_by_role("radio", checked=True)
    line = page.locator("#cleanup [aria-live=polite]")
    clicks = page.get_by_role("combobox", name="Click repair")
    expect(levels.get_by_role("radio")).to_have_text(["Off", "Gentle", "Normal", "Strong"])
    expect(lit()).to_have_text("Off")
    expect(line).to_have_text("The recording as it is.")
    page.get_by_role("switch", name="Mono bass").click()
    expect(page.get_by_role("switch", name="Mono bass")).to_have_attribute("aria-checked", "true", timeout=10_000)
    for name, preset, says in (("Gentle", "light", "Loud clicks and turntable rumble."),
                               ("Normal", "standard", "Clicks and turntable rumble."),
                               ("Strong", "heavy", "Clicks, rumble, and a little crackle and hiss.")):
        levels.get_by_role("radio", name=name).click()
        expect(lit()).to_have_text(name, timeout=10_000)
        expect(line).to_have_text(says)
        nothing = {"derumble": False, "declick": None, "decrackle": None, "dehiss": None}
        assert clean() == {**nothing, **PRESETS[preset], "mono_bass": 100.0, "tracks": None}
    expect(clicks).to_have_text("Normal")
    pick(page, clicks, "Strong")
    expect(lit()).to_have_count(0, timeout=10_000)
    expect(line).to_have_text("Your own mix.")
    pick(page, clicks, "Normal")
    expect(lit()).to_have_text("Strong", timeout=10_000)
    pick(page, page.get_by_role("combobox", name="Volume"), "As recorded")
    expect(page.get_by_role("combobox", name="Volume")).to_have_text("As recorded", timeout=10_000)
    expect(lit()).to_have_text("Strong")
    levels.get_by_role("radio", name="Off").click()
    expect(lit()).to_have_text("Off", timeout=10_000)
    assert clean() == {**nothing, "mono_bass": 100.0, "tracks": None}
    page.keyboard.press("Meta+z")
    expect(lit()).to_have_text("Strong", timeout=10_000)
    assert clean() == {**nothing, **PRESETS["heavy"], "mono_bass": 100.0, "tracks": None}
    # And one more: the volume, back to what it was.
    page.keyboard.press("Meta+z")
    expect(page.get_by_role("combobox", name="Volume")).to_have_text("Peak −1 dB", timeout=10_000)
    expect(lit()).to_have_text("Strong")


def test_a_band_dragged_is_set_where_it_was_let_go_in_the_browser(server, page):
    """And not where the page last drew it (see `let_go`)."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    page.get_by_role("switch", name="EQ", exact=True).click()
    graph = page.get_by_label(re.compile("^EQ: drag a dot"))
    graph.scroll_into_view_if_needed()
    box = graph.bounding_box()
    grab = re.compile("cursor-grab")
    # The treble's dot, looked for from the right.
    x, y = next((x, y) for x in range(int(box["x"] + box["width"]) - 6, int(box["x"]), -10)
                for y in range(int(box["y"]) + 6, int(box["y"] + box["height"]) - 20, 10)
                if page.mouse.move(x, y) or grab.search(graph.get_attribute("class")))
    page.mouse.down()
    expect(graph).to_have_class(re.compile("cursor-grabbing"))
    page.mouse.move(x, y + 8, steps=2)
    up_to = box["y"] + 20
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url) as answer:
        let_go(page, graph, x, up_to)
    gain = answer.value.json()["settings"]["eq"]["high_shelf_db"]
    assert gain > 3, gain


@pytest.mark.looks("Eq.tsx")
def test_the_eq_readout_is_centred_in_the_browser(server, page):
    """The letters under the crosshair have the same space on either side, and above and below."""
    analysed(page, server)
    graph = page.locator("#eq canvas")
    graph.hover(position={"x": 180, "y": 28})
    # Find the readout by its solid background. The axis runs the whole width and
    # the dotted crosshair is to its right. Count the space around the light letters.
    margins = page.wait_for_function("""() => {
        const c = document.querySelector('#eq canvas'), scale = c.width / c.clientWidth;
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        const ink = (x, y) => {
            const i = 4 * (y * c.width + x);
            return d[i + 3] === 255 && d[i] < 100;
        };
        const rows = Array.from({length: c.height}, (_, i) => i)
            .filter(y => ink(6 * scale, y) && ink(7 * scale, y) && !ink(0, y));
        if (rows.length < 10 * scale) return false;
        const top = rows[0], bottom = rows.at(-1);
        let left = 6 * scale, right = left;
        while (ink(left - 1, top)) left--;
        while (ink(right + 1, top)) right++;
        const xs = [], ys = [];
        for (let y = top; y <= bottom; y++) for (let x = left; x <= right; x++)
            if (!ink(x, y)) { xs.push(x); ys.push(y); }
        return [Math.min(...xs) - left, right - Math.max(...xs), Math.min(...ys) - top, bottom - Math.max(...ys)]
            .map(n => n / scale);
    }""").json_value()
    left, right, top, bottom = margins
    assert min(margins) > 0 and abs(left - right) <= 1 and abs(top - bottom) <= 1, margins


def test_the_spectrum_with_the_eq_off_in_the_browser(server, page):
    """The spectrum works with EQ off, without a caption. Only the enabled EQ describes its bands."""
    from playwright.sync_api import expect
    analysed(page, server)
    eq = page.locator("#eq")
    expect(eq.get_by_role("switch", name="EQ")).to_have_attribute("aria-checked", "false")
    expect(eq).to_have_text("EQ")
    graph = lambda: eq.locator("canvas").evaluate("(c) => c.toDataURL()")
    still = graph()
    page.wait_for_timeout(300)
    assert graph() == still
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    expect(eq).to_have_text("EQ")
    page.wait_for_function("(was) => document.querySelector('#eq canvas').toDataURL() !== was", arg=still, timeout=10_000)
    first = graph()
    page.wait_for_function("(was) => document.querySelector('#eq canvas').toDataURL() !== was", arg=first, timeout=10_000)
    page.keyboard.press("Space")
    eq.get_by_role("switch", name="EQ").click()
    expect(eq.get_by_text("High shelf 11.0 kHz, −4.0 dB")).to_be_visible()


@pytest.mark.looks("Review.tsx", "Output.tsx", "Shell.tsx", "frame.tsx")
def test_the_output_is_level_with_the_action_bar_in_the_browser(server, page):
    """The output's line is pinned at the inspector's foot, its top edge level with the action bar's, however far the
    inspector is scrolled, with its fields open or not. What's made and the main button are on one line each."""
    from playwright.sync_api import expect
    analysed(page, server)
    foot = page.locator("#output > button")
    make = page.get_by_role("button", name="Make 2 MP3s")
    inspector = page.get_by_role("complementary", name="Inspector")
    for width, height in ((1320, 840), (1100, 700)):
        resize(page, width, height)
        bar = make.evaluate("(b) => { while (b && !b.classList.contains('border-t')) b = b.parentElement; return b.getBoundingClientRect().top; }")
        for end in (0, 10_000):
            inspector.evaluate("(a, y) => a.firstElementChild.scrollTo(0, y)", end)
            assert foot.evaluate("(b) => b.parentElement.getBoundingClientRect().top") == bar, (width, end)
            box = foot.bounding_box()
            assert box["height"] == 52 and box["y"] + box["height"] == height, (width, end)
        assert make.bounding_box()["height"] == 32, width
        foot.click()
        expect(foot).to_have_attribute("aria-expanded", "true")
        box = foot.bounding_box()
        assert box["y"] + box["height"] == height, width
        foot.click()


def test_the_wow_switch_in_the_browser(server, page):
    """Wow has no switch until a side wobbles enough to need it, only a line that says why; its name says what it
    does, either way. Then it can, and with it alone on there's something to hear on Cleaned (the stretch with the wow
    corrected)."""
    from playwright.sync_api import expect
    from leadertape.sound.wow import LAPS, WowReading
    plan_url = analysed(page, server)
    switch = page.get_by_role("switch", name="Wow", exact=True)
    cleaned = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Cleaned")
    expect(switch).to_have_count(0)
    line = page.locator("#cleanup p", has_text=re.compile(r"^Wow "))
    expect(line).to_have_text("Wow couldn't be measured")
    expect(line.locator("[data-icon=check]")).to_have_count(0)
    expect(line.get_by_text("couldn't be measured")).to_have_attribute("aria-description", re.compile(r"^The wow couldn't be measured on every side: "))
    name = page.locator("[data-tip]", has_text=re.compile(r"^Wow$"))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects off-centre wow: "))
    off = page.get_by_text("It's off.")
    cleaned.click()
    expect(off).to_be_visible()
    # The TEST recording's tones are too few to tell from: the rip is given a side that runs true, as if it had been
    # measured, which is good news; then one that wobbles ±1%.
    job_id = plan_url.split("/")[-2]
    jobs = live_jobs(server)

    def wobbles(share, cents):
        plan = jobs.plan(job_id)
        plan.wow = [WowReading("", "33⅓", LAPS["33⅓"], [share] + [0.0] * 11, (0.0, plan.info["duration"]), (share, share),
                               cents, 20.0, True, True)]
        jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
        page.reload()
    wobbles(0.0005, 0.9)
    expect(line).to_have_text("Wow none to fix, it runs true")
    expect(line.locator("[data-icon=check]")).to_be_visible()
    expect(switch).to_have_count(0)
    wobbles(0.01, 17.2)
    expect(line).to_have_count(0)
    expect(switch).to_be_enabled()
    expect(switch.locator("..")).to_have_attribute("aria-description", re.compile(r"^Corrects the wow on the record\."))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects off-centre wow: "))
    expect(switch).to_have_attribute("aria-checked", "false")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true", timeout=10_000)
    assert page.request.get(plan_url).json()["settings"]["wow"]["on"]
    cleaned.click()
    expect(off).to_have_count(0)
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=30_000)
    page.keyboard.press("Space")
    # Switched off again, there's nothing but the original to hear.
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false", timeout=10_000)
    expect(off).to_be_visible()


def test_the_speed_switch_in_the_browser(server, page):
    """Turntable speed has no switch, only a line that says why, with no locked groove measured, or with a speed that was
    right; its name says what it does, either way. Given a reading 0.42% fast it can, and says by how much; and the thing to check that the
    reading makes leads to it."""
    from playwright.sync_api import expect
    from leadertape.sound import speed as S
    plan_url = analysed(page, server)
    switch = page.get_by_role("switch", name="Turntable speed", exact=True)
    expect(switch).to_have_count(0)
    line = page.locator("#cleanup p", has_text=re.compile(r"^Turntable speed "))
    expect(line).to_have_text("Turntable speed couldn't be measured")
    expect(line.locator("[data-icon=check]")).to_have_count(0)
    expect(line.get_by_text("couldn't be measured")).to_have_attribute("aria-description", re.compile(r"^No locked groove was recorded"))
    name = page.locator("[data-tip]", has_text=re.compile(r"^Turntable speed"))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects a turntable that ran a little fast or slow\. "))
    # The TEST recording has no locked groove: the rip is given a reading, as if one had been measured.
    job_id = plan_url.split("/")[-2]
    jobs = live_jobs(server)
    plan = jobs.plan(job_id)
    reading = lambda speed: S.SpeedReading("", "33⅓", S.TURNS["33⅓"] / speed, speed, 12, 0.00001, (56.0, 58.0), "Second",
                                           (0.0, plan.info["duration"]))
    plan.speed_readings = [reading(1.00023)]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    page.reload()
    expect(line).to_have_text("Turntable speed right, within 0.03%")
    expect(line.locator("[data-icon=check]")).to_be_visible()
    expect(switch).to_have_count(0)
    r = reading(1.0042)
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


@pytest.mark.looks("Cleanup.tsx", "Review.tsx", "ReviewTracks.tsx", "Eq.tsx")
def test_the_cleanup_box_at_every_width_in_the_browser(server, page):
    """The Cleanup box is in the inspector, 300 px wide whatever the window: Loudness's fields stay inside it, on
    one line under the choice, and nothing in the inspector is wider than it, at each width. The box keeps its
    height and the EQ under it stays put, whichever volume is chosen."""
    from playwright.sync_api import expect
    analysed(page, server)
    cleanup = page.locator("#cleanup")
    inspector = page.get_by_role("complementary", name="Inspector")
    expect(cleanup).to_be_visible()
    # A quick save doesn't blink the waveform's title bar to "Saving" and back: it's said only of one that has taken
    # 0.4 s, as a busy machine's may (so how long each had taken by then is noted). (The chip `analysed` waits for can
    # come before the waveform's box, so the box is waited for too: the script needs its heading.)
    expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
    page.evaluate("""() => { window.barSaw = []; let sent = null;
      const { fetch } = window;
      window.fetch = (...asked) => { if (asked[1]?.method === 'PATCH') sent = performance.now(); return fetch(...asked); };
      const bar = [...document.querySelectorAll('h2')].find((h) => h.textContent === 'Recording').parentElement;
      new MutationObserver(() => window.barSaw.push([bar.textContent, performance.now() - sent])).observe(bar, { subtree: true, childList: true, characterData: true }); }""")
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
    saw = page.evaluate("window.barSaw")
    assert not [(t, after) for t, after in saw if "Saving" in t and after < 399], saw
    for width in widths:
        resize(page, width)
        assert inspector.bounding_box()["width"] == 300, width
        box, field = cleanup.bounding_box(), cleanup.get_by_label("Max limit dB").bounding_box()
        assert field["x"] + field["width"] <= box["x"] + box["width"], width
        assert two_lines(volume, lufs, cleanup.get_by_label("Max limit dB")), width
        assert inspector.evaluate("(el) => el.firstElementChild.scrollWidth <= el.clientWidth"), width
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


def test_fixing_a_fault_of_the_setup_in_the_browser(server, page):
    """A channel that was found upside down can be fixed from its check, beside Dismiss. Nothing is until then. The check
    goes, and Cleanup has it switched on, with something to hear on Cleaned and Removed; switched off, the check's back.
    It's one step of undo. A recording with nothing wrong has no such row."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    expect(page.locator("#cleanup")).to_contain_text("Turntable speed")
    expect(page.get_by_role("switch", name=re.compile("channel"))).to_have_count(0)
    with_faults(live_jobs(server), plan_url.split("/")[-2])
    page.reload()
    on = lambda: {f["kind"]: f["on"] for f in page.request.get(plan_url).json()["settings"]["fixes"]}      # noqa: E731
    checks = page.get_by_role("list", name="To check about the recording").get_by_role("listitem")
    upside_down = checks.filter(has_text="wired the wrong way round")
    flipped = page.get_by_role("switch", name="Right channel flipped")
    louder = page.get_by_role("switch", name="Left channel +1.8 dB")
    expect(upside_down.get_by_role("button")).to_have_text(["[Fix]", "[Dismiss]"])
    expect(flipped).to_have_attribute("aria-checked", "false")
    expect(louder).to_have_attribute("aria-checked", "false")
    removed = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Removed")
    removed.click()
    expect(page.get_by_text("It's off.")).to_be_visible()
    shoot(page, "2d-review-a-fault")
    upside_down.get_by_role("button", name="Fix").click()
    expect(upside_down).to_have_count(0, timeout=10_000)
    expect(flipped).to_have_attribute("aria-checked", "true")
    expect(louder).to_have_attribute("aria-checked", "false")
    assert on() == {"balance": False, "polarity": True}
    expect(page.get_by_text("It's off.")).to_have_count(0)
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=30_000)
    page.keyboard.press("Space")
    shoot(page, "2e-review-a-fault-fixed")
    flipped.click()
    expect(upside_down).to_be_visible(timeout=10_000)
    page.keyboard.press("Meta+z")
    expect(upside_down).to_have_count(0, timeout=10_000)
    page.keyboard.press("Meta+z")
    expect(upside_down).to_be_visible(timeout=10_000)
    assert on() == {"balance": False, "polarity": False}
