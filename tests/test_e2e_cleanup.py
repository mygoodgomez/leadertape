"""The review's Cleanup box in the browser."""

import re

import pytest

from e2e import analysed, live_jobs, pick, resize, shoot, two_lines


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


def test_the_wow_switch_in_the_browser(server, page):
    """Wow can't be turned on, and its switch says why, until a side wobbles enough to need it; its name says what it
    does, either way. Then it can, and with it alone on there's something to hear on Cleaned (the stretch with the wow
    corrected)."""
    from playwright.sync_api import expect
    from leadertape.sound.wow import LAPS, WowReading
    plan_url = analysed(page, server)
    switch = page.get_by_role("switch", name="Wow", exact=True)
    cleaned = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Cleaned")
    expect(switch).to_be_disabled()
    expect(switch.locator("..")).to_have_attribute("aria-description", "No side of this recording wobbles enough to need correction.")
    name = page.locator("[data-tip]", has_text=re.compile(r"^Wow$"))
    expect(name).to_have_attribute("data-tip", re.compile(r"^Corrects off-centre wow: "))
    off = page.get_by_text("It's off.")
    cleaned.click()
    expect(off).to_be_visible()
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
    """Turntable speed can't be turned on, and its switch says why, with no locked groove measured; its name says what
    it does, either way. Given a reading 0.42% fast it can, and says by how much; and the thing to check that the
    reading makes leads to it."""
    from playwright.sync_api import expect
    from leadertape.sound import speed as S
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
