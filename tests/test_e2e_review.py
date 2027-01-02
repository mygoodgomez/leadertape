"""The review in the browser: the tracks and their starts and ends on the waveform, the keyboard, clicks marked by hand."""

import os
import re
import shutil
import sys

import pytest

from conftest import make_recording
from e2e import (AWAY, DARK_INK, INKS, LIGHT_INK, ON_A_RUNNER, RECORDING, analysed, at_rest, files_box, found, in_review,
                 live_jobs, pick, shoot, until, until_true)


def canvas_inks(page):
    """For each canvas, whether it has a pixel in light mode's ink and one in dark mode's."""
    return page.evaluate(INKS, [LIGHT_INK, DARK_INK])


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


def test_make_takes_the_last_nudge_in_the_browser(server, page):
    """A run of nudges is one change to undo. Make takes the last move even before the keys have rested."""
    from playwright.sync_api import expect
    url = analysed(page, server)
    job = url.split("/")[-2]
    first = lambda: page.request.get(url).json()["tracks"][0]["starts_at"]
    edit = lambda r: r.request.method == "PATCH" and r.url == url
    assert first() == pytest.approx(0.78)
    with page.expect_response(edit):
        page.keyboard.press("Shift+ArrowLeft")
        page.keyboard.press("Shift+ArrowLeft")
    saved = page.get_by_text("Saved · Undo with ⌘Z")
    expect(saved).to_be_visible()
    assert first() == pytest.approx(0.58)
    with page.expect_response(edit):
        page.keyboard.press("Meta+z")
    expect(page.get_by_text(re.compile(r"^\d+:\d\d // [\d.]+ kHz$"))).to_be_visible()
    assert first() == pytest.approx(0.78)

    with page.expect_response(edit):
        page.keyboard.press("Shift+ArrowLeft")
    expect(saved).to_be_visible()
    assert first() == pytest.approx(0.68)
    page.keyboard.press("Shift+ArrowLeft")
    page.get_by_role("button", name="Make 2 MP3s").click()
    until(page, server, job, "done", timeout=60)
    assert live_jobs(server).made_plan(job).items[0].segment.cut_start == pytest.approx(0.58)
    assert first() == pytest.approx(0.58)


def test_make_waits_for_the_title_in_the_browser(server, page):
    """Hold the change on its way to the server. A refusal keeps the title here to correct. Once saved, the
    file has the new name and tag."""
    from mutagen.id3 import ID3
    from playwright.sync_api import expect
    url = analysed(page, server)
    job = url.split("/")[-2]
    page.get_by_role("button", name="Track 2: Second").click()
    title = page.get_by_label("Title", exact=True)
    make = page.get_by_role("button", name="Make 2 MP3s")
    page.evaluate("""() => {
        const real = window.fetch;
        window.makes = 0;
        window.fetch = async (url, options) => {
            if (url.endsWith("/render")) window.makes++;
            if (options?.method === "PATCH") {
                const save = await new Promise(resolve => { window.answer = resolve; });
                window.answer = null;
                if (!save) return new Response(JSON.stringify({detail: "The title could not be saved."}), {status: 400});
            }
            return real(url, options);
        };
    }""")
    for save, text in [(False, "Second try"), (True, "Final title")]:
        title.fill(text)
        if not save:                         # once sent already, once sent by leaving the field for Make
            title.press("Enter")
            page.wait_for_function("!!window.answer")
        make.click()
        expect(make).to_be_disabled()
        page.wait_for_function("!!window.answer")
        assert page.evaluate("window.makes") == 0
        page.evaluate("save => window.answer(save)", save)
        if not save:
            expect(page.get_by_role("alert")).to_have_text("The title could not be saved.")
            expect(make).to_be_enabled()
            expect(title).to_have_value(text)
            assert page.evaluate("window.makes") == 0
            assert live_jobs(server).get(job).status == "review"
    until(page, server, job, "done", timeout=60)
    assert page.evaluate("window.makes") == 1
    file = live_jobs(server).made_plan(job).items[1].file
    assert file.name == "TEST Artist - Final title.mp3"
    assert ID3(file)["TIT2"].text == ["Final title"]


@pytest.mark.parametrize("change", ["name", "cover", "EQ"])
def test_make_waits_for_the_inspector_or_cover_in_the_browser(server, page, tmp_path, change):
    """A name is checked and a cover uploaded before the edit. The EQ wheel waits for a pause. Make must
    wait for the whole change in each case."""
    from mutagen.id3 import ID3
    from playwright.sync_api import expect
    from test_covers import image
    url = analysed(page, server)
    job = url.split("/")[-2]
    make = page.get_by_role("button", name="Make 2 MP3s")
    page.evaluate("""end => {
        const real = window.fetch;
        const hold = new Promise(resolve => { window.releaseSave = resolve; });
        window.makes = 0;
        window.fetch = async (url, options) => {
            if (url.endsWith("/render")) window.makes++;
            if (url.endsWith(end) && ["POST", "PATCH"].includes(options?.method)) {
                window.held = true;
                await hold;
            }
            return real(url, options);
        };
    }""", {"name": "/names/example", "cover": "/covers", "EQ": "/plan"}[change])
    if change == "name":
        out = page.locator("#output")
        out.get_by_role("button", name=re.compile("^Output")).click()
        out.get_by_role("button", name="Names and folder").click()
        out.get_by_role("group", name="File name").get_by_role("button", name="Take out Artist").click()
    elif change == "cover":
        page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").click()
        cover = image(tmp_path / "TEST sleeve.png", 300, 200)
        page.get_by_label("Choose a cover image").set_input_files(cover)
    else:
        graph = page.get_by_label(re.compile("^EQ: drag a dot"))
        graph.scroll_into_view_if_needed()
        # Scroll over the bell at 3 kHz, 0 dB, doubling its Q.
        graph.evaluate("""el => {
            const r = el.getBoundingClientRect();
            el.dispatchEvent(new WheelEvent("wheel", {clientX: r.x + r.width * Math.log(3000/20) / Math.log(20000/20),
                clientY: r.y + 47, deltaY: 400, bubbles: true, cancelable: true}));
        }""")
    make.click()
    expect(make).to_be_disabled()
    page.wait_for_function("!!window.held")
    assert page.evaluate("window.makes") == 0
    page.evaluate("window.releaseSave()")
    until(page, server, job, "done", timeout=60)
    assert page.evaluate("window.makes") == 1
    made = live_jobs(server).made_plan(job)
    file = made.items[0].file
    if change == "name":
        assert file.name == "First.mp3"
    elif change == "cover":
        assert ID3(file).getall("APIC")[0].data == cover.read_bytes()
    else:
        assert made.options.eq.bell_q == 2
        assert page.request.get(url).json()["settings"]["eq"]["bell_q"] == 2


def test_review_by_keyboard_in_the_browser(server, page):
    """The canvases follow the system into dark; Play and Space; a nudge and ⌘Z, also before the nudge is sent and
    while its save is on its way; J and K go through the in and out points."""
    from playwright.sync_api import expect
    # The selected flag draws paper-coloured text on ink. An antialiased letter can have
    # exactly the other theme's ink colour. Use a distinct paper for this probe so any
    # opposite ink still fails, down to one pixel. Both ink colours come from the real CSS.
    if sys.platform == "linux":
        page.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
            document.documentElement.style.setProperty('--paper', 'var(--mute)');
        })""")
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
    assert sum(c["dark"] for c in canvas_inks(page)) >= len(drawn)
    if sys.platform == "linux":
        page.evaluate("document.documentElement.style.removeProperty('--paper')")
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


def test_the_output_box_and_a_corrected_title_in_the_browser(server, page):
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    making = lambda: page.request.get(plan_url).json()["making"]
    # Output, a line at the inspector's foot, folded as a review opens. Pressed, its fields come up over the cleanup: one
    # format, what goes with it, and what the names make.
    out = page.locator("#output")
    foot = out.get_by_role("button", name=re.compile("^Output"))
    changed = out.get_by_role("img", name="Changed for this rip")
    expect(foot).to_have_attribute("aria-expanded", "false")
    expect(foot).to_have_text("OutputMP3 · 320 kbps")
    fmt = out.get_by_role("combobox", name="Format")
    expect(fmt).to_have_count(0)
    foot.click()
    expect(foot).to_have_attribute("aria-expanded", "true")
    expect(fmt).to_have_text("MP3")
    expect(out).to_contain_text(re.compile(r"First file: .+ › out › TEST Artist - TEST EP › TEST Artist - First\.mp3"))
    back = out.get_by_role("button", name="Back to the defaults")
    expect(back).to_have_count(0)                    # at the defaults: nothing to go back to
    expect(changed).to_have_count(0)
    shoot(page, "2e-review-output")
    # Each choice is saved, and comes back in the plan: what it makes says so once it has.
    pick(page, fmt, "AIFF")
    expect(foot).to_have_text("OutputAIFF · 24-bit · 48 kHz")
    expect(fmt).to_have_text("AIFF")
    expect(out).to_contain_text("TEST Artist - First.aiff")
    expect(back).to_be_visible()
    expect(changed).to_be_visible()
    expect(out.get_by_role("combobox", name="Bit depth")).to_have_text("24-bit")
    assert making() == "AIFF (24-bit, the recording's rate)"
    mp3 = out.get_by_role("combobox", name="MP3 quality")
    expect(mp3).to_have_count(0)                     # only for MP3s
    shoot(page, "2f-review-output-open")
    pick(page, fmt, "MP3")
    pick(page, mp3, "192 kbps")
    expect(foot).to_have_text("OutputMP3 · 192 kbps")
    expect(mp3).to_have_text("192 kbps")
    assert making() == "MP3 (192 kbps)"
    pick(page, mp3, "320 kbps")
    expect(foot).to_have_text("OutputMP3 · 320 kbps")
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
    # The names are behind a button of their own.
    expect(out.get_by_role("group", name="File name")).to_have_count(0)
    out.get_by_role("button", name="Names and folder").click()
    out.get_by_role("group", name="File name").get_by_role("button", name="Take out Artist").click()
    expect(out).to_contain_text(re.compile(r"First file: .+ › TEST Artist - TEST EP › First\.mp3"))
    # What a rip has can be what new rips get from now on, which ⌘Z doesn't take back.
    use = out.get_by_role("button", name="Use for new rips")
    use.click()
    expect(out.get_by_text("New rips get this too.")).to_be_visible()
    expect(use).to_have_count(0)
    expect(changed).to_have_count(0)
    assert page.request.get(page.url.split("#")[0] + "api/settings").json()["output"]["name"] == "{title}"
    # Escape folds it, and so does a reload.
    foot.focus()
    page.keyboard.press("Escape")
    expect(foot).to_have_attribute("aria-expanded", "false")
    expect(fmt).to_have_count(0)
    foot.click()
    expect(fmt).to_be_visible()
    page.reload()
    expect(foot).to_have_attribute("aria-expanded", "false")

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


def too_long(page, server, *others) -> str:
    """The page open on a rip in review whose second track is said to be 53 s longer than the release (as if it had been
    measured so), with `others` to check about it. Returns its plan's address."""
    job, _ = found(page, server)
    jobs = live_jobs(server)
    plan = jobs.plan(job)
    plan.report.checks = []
    for text, kind in (("53 s longer than the release.", "cut_off"), *others):
        plan.report.warn(f"“Second”: {text}", kind, plan.items[1].id)
    jobs.write_plan(plan, jobs.folder(job) / "plan.json")
    page.goto(f"{server}#/rip/{job}")
    return f"{server}api/jobs/{job}/plan"


def to_check(page, words):
    """The action bar's line of what's left to check."""
    return page.get_by_text(words, exact=True)


def test_a_release_length_that_differs_reads_on_the_selected_row_in_the_browser(server, page):
    """A track much longer than the release says it at its row's end: the triangle in orange, the words not. On the
    row that's open, which is ink (black in light mode, near white in dark), the triangle is in the orange the page has
    on ink: dark mode's in light mode, light mode's in dark."""
    from playwright.sync_api import expect
    page.set_viewport_size({"width": 1320, "height": 840})          # wide enough for all of its words
    too_long(page, server)
    row = page.get_by_role("button", name="Track 2: Second")
    row.click()
    expect(row).to_have_attribute("aria-expanded", "true")
    words, sign = row.get_by_text("53 s longer than the release"), row.locator("[data-icon=alert]")
    expect(words).to_be_visible()
    page.mouse.move(*AWAY)
    for scheme, colour, ink in (("light", "rgb(255, 123, 71)", "rgb(17, 17, 17)"), ("dark", "rgb(196, 54, 0)", "rgb(236, 236, 234)")):
        page.emulate_media(color_scheme=scheme)
        expect(sign).to_have_css("color", colour)
        behind = row.locator("..")
        expect(behind).to_have_css("background-color", ink)
        assert page.evaluate(CONTRAST, [words.element_handle(), behind.element_handle()]) >= 7, scheme
        assert page.evaluate(CONTRAST, [sign.element_handle(), behind.element_handle()]) >= 3, scheme    # (a sign, not words)
    page.emulate_media(color_scheme="light")


def test_a_length_that_differs_is_said_once_in_the_browser(server, page):
    """What's to check about a track is on its row and nowhere else, with how many more there are, and its close-up has
    the triangle. Open, the track lists each. Looks right takes one off the count in the action bar, which never stops
    the files being made."""
    from playwright.sync_api import expect
    page.set_viewport_size({"width": 1320, "height": 840})
    too_long(page, server, ("the preview wasn't found here.", "not_found"))
    said = page.get_by_text(re.compile("53 s longer"))
    row = page.get_by_role("button", name="Track 2: Second")
    expect(row).to_contain_text("53 s longer")
    expect(row).to_contain_text("+ 1 more")
    expect(said).to_have_count(1)
    expect(page.get_by_role("button", name="2 end, something to check")).to_be_visible()
    expect(page.get_by_role("button", name="2 start, something to check")).to_be_visible()     # (the preview's)
    expect(page.get_by_role("button", name="1 end", exact=True)).to_be_visible()
    expect(to_check(page, "2 to check")).to_be_visible()
    expect(page.get_by_role("button", name="Make 2 MP3s")).to_be_enabled()
    row.click()
    opened = page.locator("#track-1")
    expect(opened.get_by_role("button", name="Looks right")).to_have_count(2)
    opened.get_by_role("listitem").filter(has_text="53 s longer than the release").get_by_role("button", name="Looks right").click()
    expect(said).to_have_count(0)
    expect(row).to_contain_text("The preview wasn't found here")
    expect(to_check(page, "1 to check")).to_be_visible()
    opened.get_by_role("button", name="Looks right").click()
    expect(to_check(page, "Nothing left to check")).to_be_visible()


def test_a_track_left_out_in_the_browser(server, page):
    """Unticking Make leaves a track out: it stays in the list, what's to check about it doesn't count, and the main
    button makes one fewer. With none ticked there's nothing to make, which the button says. ⌘Z ticks it again, and
    what was to check is back."""
    from playwright.sync_api import expect
    plan_url = too_long(page, server)
    make = lambda: [t["make"] for t in page.request.get(plan_url).json()["tracks"]]
    second, first = page.get_by_role("checkbox", name="Make “Second”"), page.get_by_role("checkbox", name="Make “First”")
    expect(second).to_have_attribute("aria-checked", "true")
    expect(to_check(page, "1 to check")).to_be_visible()
    second.click()
    expect(second).to_have_attribute("aria-checked", "false")
    row = page.get_by_role("button", name="Track 2: Second")
    expect(row).to_contain_text("left out")
    expect(row).to_have_attribute("aria-expanded", "false")                          # the tick isn't the row
    expect(page.get_by_text("2 tracks · 1 left out", exact=True)).to_be_visible()
    expect(to_check(page, "Nothing left to check")).to_be_visible()
    expect(page.get_by_text(re.compile("53 s longer"))).to_have_count(0)
    expect(page.get_by_role("button", name="Make 1 MP3", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="Make 1 MP3", exact=True)).to_have_text("Make 1 MP3 →")
    assert make() == [True, False]
    first.click()
    none = page.get_by_role("button", name="Make 0 MP3s")
    expect(none).to_be_disabled()
    expect(none.locator("..")).to_have_attribute("aria-description", "Every track is left out. Tick Make on one to make it.")
    first.click()
    expect(page.get_by_role("button", name="Make 1 MP3", exact=True)).to_be_enabled()
    for _ in range(3):
        page.keyboard.press("Meta+z")
    expect(page.get_by_role("button", name="Make 2 MP3s")).to_be_enabled()
    expect(to_check(page, "1 to check")).to_be_visible()
    assert make() == [True, True]


def test_only_the_tracks_ticked_are_made_in_the_browser(server, page):
    """A track that's left out isn't among the files being made, or on Done."""
    from playwright.sync_api import expect
    analysed(page, server)
    page.get_by_role("checkbox", name="Make “First”").click()
    page.get_by_role("button", name="Make 1 MP3", exact=True).click()
    files = files_box(page).get_by_role("listitem")
    expect(files).to_have_count(1, timeout=120_000)
    expect(files).to_contain_text("TEST Artist - Second.mp3")
    expect(page.get_by_role("heading", name="1 MP3 made")).to_be_visible()


def test_the_close_ups_in_the_browser(server, page):
    """Each track's start and end, close up: one pressed is gone to, becomes the one selected, and is heard. J and K go
    through them all in order, hearing each. Folded away, they stay so on another rip, and after a reload."""
    from playwright.sync_api import expect
    analysed(page, server)
    page.set_viewport_size({"width": 1320, "height": 840})
    ups = page.get_by_role("group", name="In / Outs for each track's start and end").get_by_role("button")
    expect(ups).to_have_text(["1 start", "1 end", "2 start", "2 end"])
    tracks = page.request.get(page.url.split("#")[0] + "api/jobs/" + page.url.split("/")[-1] + "/plan").json()["tracks"]
    at = [t[k] for t in tracks for k in ("starts_at", "ends_at")]
    selected = lambda: ups.evaluate_all("(all) => all.map((b) => b.getAttribute('aria-pressed'))").index("true")

    def heard(n, go):
        """`go`, which plays a couple of seconds either side of edge `n`."""
        with page.expect_request(lambda r: "/audio?" in r.url) as asked:
            go()
        start, end = (float(re.search(rf"[?&]{k}=([\d.]+)", asked.value.url)[1]) for k in ("start", "end"))
        assert start == pytest.approx(max(0, at[n] - 2), abs=0.01) and end == pytest.approx(at[n] + 2, abs=0.6)
        assert selected() == n and ups.evaluate_all("(all) => all.filter((b) => b.ariaPressed === 'true').length") == 1

    heard(2, ups.nth(2).click)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    heard(1, lambda: page.keyboard.press("j"))
    heard(0, lambda: page.keyboard.press("j"))
    for n in (1, 2, 3):
        heard(n, lambda: page.keyboard.press("k"))
    page.keyboard.press("Space")

    fold = page.get_by_role("button", name="In / Outs", exact=True)
    expect(fold).to_have_attribute("aria-expanded", "true")
    fold.click()
    expect(ups).to_have_count(0)
    page.reload()
    expect(fold).to_have_attribute("aria-expanded", "false")
    analysed(page, server)                                                # another rip
    expect(fold).to_have_attribute("aria-expanded", "false")
    expect(ups).to_have_count(0)
    fold.click()
    expect(ups).to_have_count(4)


@pytest.mark.looks("Review.tsx", "ReviewTracks.tsx", "CloseUps.tsx", "Waveform.tsx", "wave.ts", "main.tsx",
                   "RipStages.tsx")
def test_the_tracks_are_on_screen_as_review_opens_in_the_browser(server, page):
    """At 1320 by 840, with the close-ups showing, every track is above the action bar as the review opens, with nothing
    scrolled. And nothing on the page is wider than it is, at that width or in the smallest window."""
    from playwright.sync_api import expect
    page.set_viewport_size({"width": 1320, "height": 840})
    too_long(page, server)
    expect(page.get_by_role("button", name="1 start", exact=True)).to_be_visible()
    last = page.get_by_role("button", name="Track 2: Second")
    expect(last).to_be_visible()
    box, bar = last.bounding_box(), page.get_by_role("button", name="Make 2 MP3s").bounding_box()
    # Two tracks here, and room for the four of a 12-inch: a row is 32 px.
    assert box["y"] + box["height"] + 2 * 32 <= bar["y"] - 9, (box, bar)     # (the button is 10 px down in its bar)
    last.click()
    for width in (1320, 1100):
        page.set_viewport_size({"width": width, "height": 840})
        # Once the waveforms are drawn at the new width, a moment after the window has it; if they never are, it fails.
        main = page.get_by_role("main").element_handle()
        page.wait_for_function("([m, w]) => innerWidth === w && m.scrollWidth <= m.clientWidth", arg=[main, width])
        opened = page.locator("#track-1").bounding_box()
        for name in ("Play the start", "Play the end", "Set the start to", "Set the end to"):
            b = page.get_by_role("button", name=name).bounding_box()
            assert opened["x"] < b["x"] and b["x"] + b["width"] < opened["x"] + opened["width"], (width, name)


def test_the_keys_show_while_command_is_held_in_the_browser(server, page):
    """⌘ held shows the keys on their buttons; let go, or pressed with another key, they're gone."""
    from playwright.sync_api import expect
    analysed(page, server)
    page.get_by_role("button", name="Track 1: First").click()
    keys = page.locator("[data-key]")
    expect(keys).to_have_count(0)
    page.keyboard.down("Meta")
    expect(keys).to_have_text(["Space", "J", "K", "I", "O"])
    page.keyboard.up("Meta")
    expect(keys).to_have_count(0)
    page.keyboard.press("Meta+z")
    page.wait_for_timeout(500)
    expect(keys).to_have_count(0)


def test_the_genre_is_chosen_on_the_release_s_heading_in_the_browser(server, page):
    """A release with no genre says so on its heading, with some to choose from; one pressed is its genre, and there's
    nothing left to check."""
    from playwright.sync_api import expect
    job, _ = found(page, server)
    jobs = live_jobs(server)
    plan = jobs.plan(job)
    [(key, release)] = plan.found.items()
    release.genre, release.style_hints = "", ["Tech House", "Techno"]
    plan.report.checks = []
    plan.report.warn("No genre for TEST Artist – TEST EP: set one under Edit release info.", "release", about="genre", release=key)
    jobs.write_plan(plan, jobs.folder(job) / "plan.json")
    page.goto(f"{server}#/rip/{job}")
    heading = page.locator("#release-0")
    expect(heading.get_by_text("No genre", exact=True)).to_be_visible()
    expect(to_check(page, "1 to check")).to_be_visible()
    heading.get_by_role("button", name="Techno", exact=True).click()
    expect(heading.get_by_text("No genre", exact=True)).to_have_count(0)
    expect(to_check(page, "Nothing left to check")).to_be_visible()
    assert page.request.get(f"{server}api/jobs/{job}/plan").json()["releases"][0]["genre"] == "Techno"


def test_a_compilation_by_an_artist_who_comes_up_again_in_the_browser(server, page, tmp_path):
    """Its tracks are in the order listed. The artist's release has one heading, with what's to check about it and where it's
    edited; over the track of theirs that comes after another's, it's only named."""
    from playwright.sync_api import expect
    make_recording(tmp_path / "inbox" / RECORDING, ((1, 0.0005, 0), (35, 0.3, 220), (3, 0.0005, 0), (20, 0.3, 330), (3, 0.0005, 0),
                                                    (28, 0.3, 440), (2, 0.0005, 0)))
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING, "tracklist_text":
        "Album: TEST Comp\nA1 One – First 0:35\nA2 Two – Second 0:20\nB1 One – Third 0:28\n"})
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    one, two = page.locator("#release-0"), page.locator("#release-1")
    again = page.get_by_role("listitem").filter(has_text=re.compile("^One – TEST Comp$"))
    expect(one).to_contain_text("One – TEST Comp")
    expect(two).to_contain_text("Two – TEST Comp")
    expect(again).to_have_count(1)
    rows = [one, page.locator("#track-0"), two, page.locator("#track-1"), again, page.locator("#track-2")]
    for row, title in zip(rows[1::2], ("First", "Second", "Third")):
        expect(row).to_contain_text(title)
    tops = [row.bounding_box()["y"] for row in rows]
    assert tops == sorted(tops)
    expect(again.get_by_role("button")).to_have_count(0)
    page.locator("#track-2").evaluate("(row) => row.scrollIntoView({ block: 'center' })")
    shoot(page, "a-compilation")
    one.get_by_role("button", name="Edit release info").click()
    expect(page.get_by_role("textbox", name="Album", exact=True)).to_have_count(1)
    expect(one.get_by_role("textbox", name="Album", exact=True)).to_have_value("TEST Comp")
    shoot(page, "a-compilation-edited")


def test_eq_off_and_on_and_a_track_s_start_typed_in_the_browser(server, page):
    """The EQ's switch sends no EQ when off, and its bands again when on, even after a reload; a track's start typed
    in its row is set there, said to be set by hand, and Auto puts it back where Leadertape had it; with both set by
    hand, Revert puts back both."""
    from playwright.sync_api import expect
    bands = {"bell_hz": 1000, "bell_db": 2, "high_shelf_hz": 9000, "high_shelf_db": -3}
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
    # Auto puts the one edge back on its own. With both set there's Revert, which puts both back as one change.
    revert = page.get_by_role("button", name="Revert", exact=True)
    expect(revert).to_have_count(0)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        row.get_by_role("button", name="Start: back to auto-detected").click()
    expect(row.get_by_text("Set by hand", exact=True)).to_have_count(0)
    track = plan()["tracks"][1]
    assert not track["start_set"] and track["starts_at"] == pytest.approx(before, abs=0.002)
    start.fill(f"{int((before + 0.5) // 60)}:{(before + 0.5) % 60:06.3f}")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        start.press("Enter")
    assert plan()["tracks"][1]["start_set"]
    end, ended = page.get_by_label("End", exact=True), plan()["tracks"][1]["ends_at"]
    end.fill(f"{int((ended - 0.5) // 60)}:{(ended - 0.5) % 60:06.3f}")
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        end.press("Enter")
    assert plan()["tracks"][1]["end_set"]
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        revert.click()
    expect(revert).to_be_hidden()
    track = plan()["tracks"][1]
    assert not track["start_set"] and track["starts_at"] == pytest.approx(before, abs=0.002)
    assert not track["end_set"] and track["ends_at"] == pytest.approx(ended, abs=0.002)


def test_a_start_dragged_is_set_where_it_was_let_go_in_the_browser(server, page):
    """And not where the page last drew it: on a busy Mac, the pointer's last move and its letting go can come with nothing
    drawn between the two."""
    from e2e import let_go
    plan_url = analysed(page, server)
    start = lambda: page.request.get(plan_url).json()["tracks"][1]["starts_at"]
    page.get_by_role("button", name="Show the start of 2").click()
    was = start()
    zoomed = page.get_by_label(re.compile(r"^Zoomed view"))
    box = zoomed.bounding_box()
    middle, y, second = box["x"] + box["width"] / 2, box["y"] + 8, box["width"] / 20
    page.mouse.move(middle + 5, y)
    page.mouse.down()
    page.mouse.move(middle + second, y, steps=3)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url):
        let_go(page, zoomed, middle + 2 * second, y)
    assert start() == pytest.approx(was + 2, abs=0.1)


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

    # A right-click in a track offers to clean a click there, and what can be done to the track; a click anywhere else closes the menu, marking
    # nothing: in the sidebar, or anywhere in the page's main part, which has the focus (and so held it open).
    on_a_track = [re.compile(r"^Clean a click at \d+:\d\d\.\d\d$"), re.compile(r"^Split 1 at \d+:\d\d$"), "Join 1 with 2",
                  "Don't make 1"]
    for elsewhere in [(5, 5), (box["x"] + box["width"] * 0.8, box["y"] + 60)]:
        page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
        menu = page.get_by_role("menu", name="Track 1")
        expect(menu.get_by_role("menuitem")).to_have_text(on_a_track)
        page.mouse.click(*elsewhere)
        expect(page.get_by_role("menu")).to_have_count(0)
    page.keyboard.press("Space")
    assert not edits and plan()["marks"] == []

    # Space with the right-click menu open closes it and plays, as Space does on the page: it doesn't mark.
    page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
    expect(page.get_by_role("menu", name="Track 1").get_by_role("menuitem")).to_have_text(on_a_track)
    page.keyboard.press("Space")
    expect(page.get_by_role("menu")).to_have_count(0)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    assert plan()["marks"] == [] and listed.count() == 0

    # A CLICK flag shows an × beside it while the pointer is on it, which removes the mark. (The view is 20 s around
    # the first track's end; the flag starts at the click, along the bottom of the zoomed view, 140 px high.)
    page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + 60, button="right")
    with page.expect_response(is_edit, timeout=10_000):
        page.get_by_role("menuitem", name=re.compile("^Clean a click at")).click()
    expect(listed).to_have_accessible_name("1 marked by hand")
    # Listed with its × once the page has its answer (it's counted before): until then its flag, being looked for, has
    # none, and the pointer has to move on the flag to show it.
    expect(page.get_by_role("button", name=re.compile(r"^Remove the mark at \d+:\d\d\.\d\d$"))).to_be_visible()
    [m] = plan()["marks"]
    x = box["x"] + box["width"] * ((m["found"] if m["found"] is not None else m["at"]) - (end - 10)) / 20
    remove = page.get_by_role("button", name="Remove this mark")
    expect(remove).to_have_count(0)
    page.mouse.move(x + 20, box["y"] + 132)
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
        page.get_by_role("menuitem", name=re.compile("^Clean a click at")).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    expect(seconds).to_have_text("2s")
    page.keyboard.press("Space")
    page.unroute(plan_url)


# --- splitting a track, and joining it with the next -------------------------------------------------------------

def test_a_track_is_split_and_joined_in_the_browser(server, page):
    """From the open track: split where the playhead is, joined again, and undone with ⌘Z; joined with the next, whose
    row stays, greyed, and separated again."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    plan = lambda: page.request.get(plan_url).json()
    before = plan()
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    tracks = page.get_by_role("button", name=re.compile("^Track "))
    page.get_by_role("button", name="Track 2: Second").click()
    row = page.get_by_role("group", name="Split/Join track")
    split = row.get_by_role("button", name="Split at playhead")
    expect(split).to_be_disabled()                             # (nothing's been played, so there's no playhead)
    expect(row.get_by_role("button")).to_have_count(1)         # (the last track has none after it to join)

    # Five seconds into the second track, in a view of 20 s with its start in the middle.
    page.get_by_role("button", name="Show the start of 2").click()
    zoomed = page.get_by_label(re.compile("^Zoomed view"))
    box = zoomed.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.75, box["y"] + 60)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    expect(split).to_be_enabled()
    with page.expect_response(is_edit, timeout=10_000):
        split.click()
    expect(tracks).to_have_count(3)
    extra = page.locator("#track-2")
    expect(extra.get_by_text("not on the release", exact=True)).to_be_visible()
    shoot(page, "review-split")
    expect(page.get_by_role("button", name="Track 3: 3")).to_be_visible()
    now = plan()["tracks"]
    assert now[2]["start_set"] and before["tracks"][1]["starts_at"] + 5 <= now[2]["starts_at"] < before["tracks"][1]["starts_at"] + 9
    assert now[1]["ends_at"] <= now[2]["starts_at"] and now[2]["ends_at"] == before["tracks"][1]["ends_at"]
    # The track that was open still is, with what undoes the split beside it.
    expect(page.locator("#track-1").get_by_role("button", name="Track 2: Second")).to_have_attribute("aria-expanded", "true")
    with page.expect_response(is_edit, timeout=10_000):
        row.get_by_role("button", name="Join with 3").click()
    expect(tracks).to_have_count(2)
    for left in (3, 2):                                        # (the join, then the split)
        page.keyboard.press("Meta+z")
        expect(tracks).to_have_count(left)
    assert plan()["tracks"] == before["tracks"]

    page.get_by_role("button", name="Track 1: First").click()
    with page.expect_response(is_edit, timeout=10_000):
        row.get_by_role("button", name="Join with 2").click()
    expect(tracks).to_have_count(1)
    joined = page.get_by_role("listitem").filter(has_text="Second").filter(has_text="in 1")
    expect(joined).to_be_visible()
    joined.scroll_into_view_if_needed()
    shoot(page, "review-joined")
    expect(joined.get_by_role("checkbox")).to_have_count(0)    # (it's in the first's file, whatever's made of that)
    [one] = plan()["tracks"]
    assert (one["title"], one["starts_at"], one["ends_at"]) == ("First", before["tracks"][0]["starts_at"], before["tracks"][1]["ends_at"])
    assert one["vs_release"] == pytest.approx(3.4, abs=0.1)
    # K goes from its start to its end, past the start and the end of the one joined to it.
    page.get_by_role("button", name="Show the start of 1").click()
    page.keyboard.press("k")
    expect(page.get_by_label("Start", exact=True)).to_be_visible()
    shown = page.get_by_role("group", name="In / Outs for each track's start and end").get_by_role("button")
    expect(shown).to_have_count(2)
    expect(shown.nth(1)).to_have_attribute("aria-pressed", "true")
    with page.expect_response(is_edit, timeout=10_000):
        row.get_by_role("button", name="Separate 2 again").click()
    expect(tracks).to_have_count(2)
    assert plan()["tracks"] == before["tracks"]


def test_the_waveforms_menu_splits_joins_and_leaves_out_a_track_in_the_browser(server, page):
    """A right-click on a track: the menu's about that track, and a dashed line marks the place while it's open. Between
    two tracks there's no menu."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    plan = lambda: page.request.get(plan_url).json()
    before = plan()["tracks"]
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    page.get_by_role("button", name="Show the start of 2").click()
    zoomed = page.get_by_label(re.compile("^Zoomed view"))
    box, middle = zoomed.bounding_box(), before[1]["starts_at"]
    at = lambda t: (box["x"] + box["width"] * (0.5 + (t - middle) / 20), box["y"] + 60)
    menu, line = page.get_by_role("menu"), zoomed.locator("[data-menu-at]")
    commands = menu.get_by_role("menuitem")

    def choose(t, command):
        page.mouse.click(*at(t), button="right")
        with page.expect_response(is_edit, timeout=10_000):
            commands.filter(has_text=command).click()
        expect(menu).to_have_count(0)

    page.mouse.click(*at((before[0]["ends_at"] + middle) / 2), button="right")
    page.wait_for_timeout(300)
    expect(menu).to_have_count(0)
    page.mouse.click(*at(middle + 6), button="right")
    expect(page.get_by_role("menu", name="Track 2")).to_be_visible()
    expect(commands).to_have_text([re.compile("^Clean a click at 0:4"), re.compile("^Split 2 at 0:4[45]$"), "Don't make 2"])
    assert commands.locator("svg").evaluate_all("all => all.map((s) => s.dataset.icon)") == ["click", "split", "cross"]
    expect(line).to_have_count(1)
    if folder := os.environ.get("LEADERTAPE_SHOTS"):
        page.screenshot(path=f"{folder}/review-menu.png")
    page.keyboard.press("Escape")
    expect(line).to_have_count(0)

    choose(middle + 6, "Split 2 at")
    expect(page.get_by_role("button", name="Track 3: 3")).to_be_visible()
    assert plan()["tracks"][2]["starts_at"] == pytest.approx(middle + 6, abs=0.1)
    choose(middle + 3, "Join 2 with 3")
    expect(page.get_by_role("button", name="Track 3: 3")).to_have_count(0)
    choose(middle - 5, "Join 1 with 2")
    page.mouse.click(*at(middle + 3), button="right")          # (in the second's music: it's the first's now)
    expect(commands).to_have_text([re.compile("^Clean a click at"), re.compile("^Split 1 at"), "Separate 2 again", "Don't make 1"])
    page.keyboard.press("Escape")
    choose(middle + 3, "Separate 2 again")
    assert plan()["tracks"] == before
    choose(middle + 3, "Don't make 2")
    expect(page.locator("#track-1").get_by_text("left out", exact=True)).to_be_visible()
    choose(middle + 3, "Make 2")
    assert plan()["tracks"] == before


@pytest.mark.looks("Review.tsx", "Waveform.tsx", "CloseUps.tsx")
@pytest.mark.parametrize("folded", [False, True])
def test_the_tracks_stay_put_as_the_waveform_appears_in_the_browser(server, page, folded):
    """A click started on a track while the waveform is being drawn still opens that track."""
    from playwright.sync_api import expect
    job, _ = found(page, server)
    if folded:
        page.add_init_script("localStorage.setItem('leadertape.close-ups', 'folded')")
    held = []
    page.route(f"{server}api/jobs/{job}/peaks", held.append)
    with page.expect_request(f"{server}api/jobs/{job}/peaks"):
        page.goto(f"{server}#/rip/{job}")
    expect(page.get_by_role("button", name="Zoom out")).to_be_visible()
    expect(page.get_by_text("Drawing the waveform")).to_be_visible()
    track = page.get_by_role("button", name="Track 1: First")
    track.scroll_into_view_if_needed()
    box = track.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    for route in held:
        route.continue_()
    expect(page.get_by_label(re.compile("^Zoomed view"))).to_be_visible()
    assert track.bounding_box()["y"] == box["y"]
    page.mouse.up()
    expect(page.get_by_role("button", name="Which of the release's tracks it is")).to_be_visible()


def test_a_track_too_long_is_split_at_its_gap_in_the_browser(server, page):
    """The release has one track, and the recording something after it: beside "End it at the gap", which leaves that out
    of every file, "Split at the gap", which gives it one of its own."""
    from playwright.sync_api import expect
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={
        "recording": RECORDING, "tracklist_text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\n"})
    assert r.ok, r.text()
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    page.goto(f"{server}#/rip/{job}")
    page.get_by_role("button", name=re.compile("^Track 1: First. To check: 2. s longer")).click()
    expect(page.get_by_role("button", name=re.compile("^End it at the gap, 0:3"))).to_be_visible()
    page.get_by_role("button", name="Split at the gap").click()
    expect(page.get_by_role("button", name="Track 2: 2")).to_be_visible()
    first, second = page.request.get(f"{server}api/jobs/{job}/plan").json()["tracks"]
    assert first["ends_at"] == pytest.approx(36.2, abs=0.1) and not first["checks"]
    assert second["starts_at"] == pytest.approx(38.8, abs=0.1) and not second["start_set"]
    expect(page.get_by_role("button", name=re.compile("^Track 1: First$"))).to_be_visible()


# --- another release, and the tracks ID'd again ---------------------------------------------------------------------

def rip_ready(page, server, text, splits=(), **edit) -> str:
    """The page open on a rip in review whose release info was `text`, changed by `edit`, and with these `splits` as if set
    while it recorded. Returns the rip's id."""
    from playwright.sync_api import expect
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    headers = {"x-leadertape-token": token}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text": None if splits else text})
    assert r.ok, r.text()
    job = r.json()["id"]
    if splits:
        live_jobs(server).take_split(job, splits)
        r = page.request.put(f"{server}api/jobs/{job}/tracklist", headers=headers, data={"text": text})
        assert r.ok and page.request.post(f"{server}api/jobs/{job}/find", headers=headers).ok, r.text()
    until(page, server, job, "review", timeout=60)
    if edit:
        r = page.request.patch(f"{server}api/jobs/{job}/plan", headers=headers, data=edit)
        assert r.ok, r.text()
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    return job


def test_the_release_is_changed_and_the_tracks_idd_again_in_the_browser(search_server, page):
    """"Change release…" searches for the release there is; one that fits is picked, and the row under it says what ID
    tracks will keep. Then a notice says what it kept, and its Revert ID changes is the one way back until the next
    change."""
    from playwright.sync_api import expect
    from test_search import EP, REMIXES
    server, ferric, _ = search_server
    ferric.lengths[REMIXES] = [34, 21]                          # (so it fits the recording)
    job = rip_ready(page, server, EP, trims={0: {"start": 1.5, "end": 34.5}}, make={1: False})
    plan = lambda: page.request.get(f"{server}api/jobs/{job}/plan").json()
    before = plan()
    main = page.get_by_role("main")
    heading = page.locator("#release-0")
    find = page.get_by_role("button", name="ID tracks", exact=True)
    make = page.get_by_role("button", name=re.compile("^Make 1 MP3"))
    solid = make.evaluate("(b) => getComputedStyle(b).backgroundColor")
    page.get_by_role("button", name="Track A1: Track 1").click()
    revert = page.locator("#track-0").get_by_role("button", name="Revert", exact=True)
    expect(revert).to_be_visible()

    heading.get_by_role("button", name="Change release…").click()
    box = page.get_by_label("Release info", exact=True)
    expect(box).to_have_value("Halden Ross Night Shift EP")
    expect(box).to_be_focused()
    nothing = page.get_by_text("Pick the release, paste its link or type its tracks. Nothing changes until “ID tracks”.")
    expect(nothing).to_be_visible()
    expect(find).to_be_disabled()
    expect(make).to_be_visible()
    expect(make).not_to_have_css("background-color", solid)      # (ID tracks is the solid one)
    expect(page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem")).to_have_count(3)
    shoot(page, "review-change-search")
    box.fill("halden ross night shift")                         # (the remixes too)
    remixes = page.get_by_role("region", name="Night Shift (Remixes) // Halden Ross").get_by_role("listitem")
    expect(remixes).to_have_count(1, timeout=10_000)
    # One that doesn't fit says so, and holds ID tracks.
    page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem").nth(1).get_by_role("button").click()
    expect(page.get_by_text("This doesn't fit your recording", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("Pick one that fits, or keep this one.", exact=True)).to_be_visible()
    expect(find).to_be_disabled()
    page.get_by_role("button", name="Back to the results").click()
    remixes.get_by_role("button").click()
    expect(page.get_by_text("This fits your recording", exact=True)).to_be_visible(timeout=20_000)
    expect(heading).to_contain_text("ID tracks will work the tracks out for this pressing. "
                                    "It will keep the start/end points you set and the tracks you left out.")
    shoot(page, "review-change-picked")
    assert plan() == before

    find.click()
    expect(main.get_by_text("Tracks ID'd again.", exact=True)).to_be_visible(timeout=60_000)
    expect(main.get_by_text("It kept the start/end points you set and the tracks you left out.", exact=True)).to_be_visible()
    expect(heading).to_contain_text("Halden Ross – Night Shift (Remixes)")
    expect(make).to_be_visible()                                # (the second's still left out)
    expect(make).to_have_css("background-color", solid)
    expect(find).to_have_count(0)
    now = plan()["tracks"]
    assert (now[0]["starts_at"], now[0]["ends_at"], now[1]["make"]) == (1.5, 34.5, False)
    page.get_by_role("button", name="Track A1: Track 1").click()
    expect(page.get_by_label("Start", exact=True)).to_be_visible()
    expect(revert).to_have_count(0)                             # (one way back at a time)
    shoot(page, "review-idd-again")
    back = page.get_by_role("button", name="Revert ID changes")
    back.click()
    expect(heading).to_contain_text("Halden Ross – Night Shift EP")
    expect(back).to_have_count(0)
    assert plan() == before
    page.keyboard.press("Meta+z")                               # (nothing from before the run is left to undo)
    page.wait_for_timeout(300)
    assert plan() == before

    # Again; and a change puts the notice away, with the track's own Revert back.
    heading.get_by_role("button", name="Change release…").click()
    box.fill(REMIXES)
    expect(find).to_be_enabled(timeout=20_000)
    find.click()
    expect(back).to_be_visible(timeout=60_000)
    page.get_by_role("checkbox", name="Make “Track 2”").click()
    expect(back).to_have_count(0)
    page.get_by_role("button", name="Track A1: Track 1").click()
    expect(revert).to_be_visible()


def test_the_splits_in_the_review_in_the_browser(white_label_server, page):
    """How the tracks were found counts them, and a start one led to says so while it's automatic. One that led to nothing is
    something to check, on the track it's in."""
    from playwright.sync_api import expect
    server, _ = white_label_server
    page.set_viewport_size({"width": 1320, "height": 840})
    job = rip_ready(page, server, "Lookup: none", splits=[51.0, 70.0, 127.0])
    heading, main = page.locator("#release-0"), page.get_by_role("main")
    expect(heading.get_by_text("Found from the gaps and your 2 splits", exact=True)).to_be_visible()
    row = main.get_by_role("listitem").filter(has=page.get_by_role("button", name=re.compile(r"^Track A2: ")))
    expect(row).to_contain_text("The split you set at 1:10 wasn't used")
    row.get_by_role("button", name=re.compile(r"^Track A2: ")).click()
    said = row.get_by_text("Auto-detected by your split", exact=True)
    expect(said).to_have_attribute("aria-description", "You set a split at 0:51 while recording")
    expect(row.get_by_text("Auto-detected", exact=True)).to_be_visible()                     # (its end)
    shoot(page, "review-splits")
    page.get_by_role("button", name=re.compile("A2 start")).first.click()                    # (with its flag, on the waveform)
    heading.evaluate("(h) => { for (let e = h; e; e = e.parentElement) e.scrollTop = 0; }")
    shoot(page, "review-split-flag")
    start = row.get_by_label("Start", exact=True)
    start.fill("0:51.5")
    start.press("Enter")
    expect(said).to_have_count(0)
    row.get_by_role("button", name="Start: back to auto-detected").click()
    expect(said).to_be_visible()
    assert [t["split"] for t in page.request.get(f"{server}api/jobs/{job}/plan").json()["tracks"]] == [None, 51.0, 127.0, None]


def test_a_track_that_runs_straight_into_the_next_in_the_browser(white_label_server, page):
    """Switched on, the first's end is where the next starts: its field says so, it's one close-up and one stop for J and K,
    and dragging either flag moves both. One split in the middle of its music plays on by itself; switched off, the two share
    a moment, which is something to check."""
    from playwright.sync_api import expect
    server, _ = white_label_server
    page.set_viewport_size({"width": 1320, "height": 840})
    job = rip_ready(page, server, "Lookup: none")
    plan_url = f"{server}api/jobs/{job}/plan"
    tracks = lambda: page.request.get(plan_url).json()["tracks"]
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    before = tracks()
    ups = page.get_by_role("group", name="In / Outs for each track's start and end").get_by_role("button")
    apart = [f"{t} {edge}" for t in ("A1", "A2", "B1", "B2") for edge in ("start", "end")]
    expect(ups).to_have_text(apart)

    def edit(go):
        with page.expect_response(is_edit, timeout=10_000) as answer:
            go()
        assert answer.value.ok, answer.value.text()

    page.get_by_role("button", name=re.compile("^Track A2: ")).click()
    expect(page.locator("#track-1").get_by_role("switch")).to_have_count(1)                  # (it's the last of its side)
    page.get_by_role("button", name=re.compile("^Track A1: ")).click()
    row = page.locator("#track-0")
    on = row.get_by_role("switch", name="“A1” runs straight into “A2”")
    expect(on).to_have_attribute("aria-checked", "false")
    expect(row.get_by_text("Auto-detected", exact=True)).to_have_count(2)
    edit(on.click)
    expect(on).to_have_attribute("aria-checked", "true")
    expect(row.get_by_text("Where A2 starts", exact=True)).to_be_visible()
    now = tracks()
    assert now[0]["ends_at"] == now[1]["starts_at"] == before[1]["starts_at"]
    expect(row.get_by_label("End", exact=True)).to_have_value(f"0:{now[0]['ends_at']:06.3f}")
    expect(ups).to_have_text(["A1 start", "A1 into A2", *apart[3:]])
    shoot(page, "review-runs-on")

    ups.nth(0).click()
    for n in (1, 2):
        page.keyboard.press("k")
        expect(ups.nth(n)).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("j")
    expect(ups.nth(1)).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Space")
    page.get_by_role("main").evaluate("(m) => { m.scrollTop = 0; }")
    shoot(page, "review-runs-on-line")

    # The line's in the middle of the view: dragged by the first's flag two seconds earlier, then the second's three later.
    zoomed = page.get_by_label(re.compile("^Zoomed view"))
    for from_x, by in ((-20, -2), (20, 3)):
        was, box = tracks()[1]["starts_at"], zoomed.bounding_box()
        ups.nth(1).click()
        x, y, second = box["x"] + box["width"] / 2 + from_x, box["y"] + 8, box["width"] / 20
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + (by * second - from_x) / 2, y, steps=4)
        page.mouse.move(box["x"] + box["width"] / 2 + by * second, y, steps=4)
        edit(page.mouse.up)
        now = tracks()
        assert now[0]["ends_at"] == now[1]["starts_at"] == pytest.approx(was + by, abs=0.15)
        expect(row.get_by_text("Where A2 starts", exact=True)).to_be_visible()
    for _ in range(3):
        edit(lambda: page.keyboard.press("Meta+z"))
    # (All but what there was to check of the second's end: a start set by hand has dealt with that, undone or not.)
    of = lambda all: [{k: v for k, v in t.items() if k not in ("checks", "cut_off")} for t in all]
    assert of(tracks()) == of(before)
    expect(on).to_have_attribute("aria-checked", "false")

    b1 = page.locator("#track-2")
    b1.get_by_role("button", name=re.compile("^Track B1: ")).click()
    page.get_by_role("button", name="Show the start of B1").click()
    box = zoomed.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.8, box["y"] + 60)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=15_000)
    page.keyboard.press("Space")
    edit(b1.get_by_role("button", name="Split at playhead").click)
    on = b1.get_by_role("switch", name=re.compile("runs straight into"))
    expect(on).to_have_attribute("aria-checked", "true")
    edit(on.click)
    expect(b1.get_by_role("button", name=re.compile("To check: Shares 0.2 s with “.*”: there's no gap between them, so each has a little of the other"))).to_be_visible()
    now = tracks()
    assert now[2]["ends_at"] - now[3]["starts_at"] == pytest.approx(0.2, abs=0.01)     # (the split set where it starts)
    shoot(page, "review-runs-on-off")


def test_the_review_of_a_record_that_isnt_released_in_the_browser(white_label_server, page):
    """Its heading says so, and how the tracks were found; the Release column's empty and nothing's asked for. Another count
    of tracks changes nothing until ID tracks, which keeps what was set by hand; and a release can be added later."""
    from playwright.sync_api import expect
    server, _ = white_label_server
    page.set_viewport_size({"width": 1320, "height": 840})
    job = rip_ready(page, server, "Lookup: none", trims={1: {"start": 51.0}})
    plan = lambda: page.request.get(f"{server}api/jobs/{job}/plan").json()
    info = lambda: page.request.get(f"{server}api/jobs/{job}/tracklist").json()
    before = plan()
    heading, main = page.locator("#release-0"), page.get_by_role("main")
    rows = page.get_by_role("button", name=re.compile(r"^Track \w+: "))
    expect(heading.get_by_text("Not released", exact=True)).to_be_visible()
    expect(heading.get_by_text("Found from the gaps", exact=True)).to_be_visible()
    for none in ("No genre", "No cover"):
        expect(main.get_by_text(none, exact=True)).to_have_count(0)
    # (Its place, its title, and its length, with none of the release's beside it.)
    expect(rows).to_have_text([re.compile(rf"^{t}{t}\d:\d\d(\D|$)") for t in ("A1", "A2", "B1", "B2")])
    many, more = heading.get_by_label("Tracks", exact=True), heading.get_by_label("Tracks: one more", exact=True)
    expect(many).to_have_value("4")
    shoot(page, "review-not-released")

    # Another count: a row says what a run would do, and Cancel puts it back.
    more.click()
    row = heading.get_by_role("group", name="Another count of tracks")
    expect(row).to_contain_text("ID tracks will look for 5 tracks. It will keep the start/end points you set.")
    shoot(page, "review-another-count")
    row.get_by_role("button", name="Cancel").click()
    expect(row).to_have_count(0)
    expect(many).to_have_value("4")
    more.click()
    heading.get_by_label("Tracks: one fewer", exact=True).click()
    expect(row).to_have_count(0)                                # (what there is already)
    many.fill("")
    expect(row).to_contain_text("ID tracks will work out how many tracks there are from the gaps.")
    many.fill("9")
    assert (plan(), info()["waiting"]) == (before, None)
    row.get_by_role("button", name="ID tracks").click()
    failed = main.get_by_text(re.compile("There aren't 9 tracks to be found"))
    expect(failed.first).to_be_visible(timeout=60_000)
    assert plan() == before
    page.get_by_role("button", name="Dismiss", exact=True).first.click()
    expect(many).to_have_value("4")
    many.fill("3")
    row.get_by_role("button", name="ID tracks").click()
    expect(main.get_by_text("Tracks ID'd again.", exact=True)).to_be_visible(timeout=60_000)
    expect(main.get_by_text("It kept the start/end points you set.", exact=True)).to_be_visible()
    expect(rows).to_have_count(3)
    expect(many).to_have_value("3")
    expect(row).to_have_count(0)
    assert info()["text"] == "Lookup: none\nCount: 3"
    shoot(page, "review-counted-again")
    page.get_by_role("button", name="Revert ID changes").click()
    expect(rows).to_have_count(4)
    assert plan() == before

    # What its files are to be tagged with, under Edit release info; then the heading has it.
    heading.get_by_role("button", name="Edit release info").click()
    heading.get_by_label("Artist", exact=True).fill("TEST Artist")
    heading.get_by_label("Album", exact=True).fill("TEST White")
    page.keyboard.press("Enter")
    expect(heading.get_by_text("TEST Artist – TEST White", exact=True)).to_be_visible()
    expect(heading.get_by_text("Not released", exact=True)).to_be_visible()
    heading.get_by_role("button", name="Done").click()
    # And a release, for when it turns up: a search for what's known of it.
    heading.get_by_role("button", name="Add a release…").click()
    box = page.get_by_label("Release info", exact=True)
    expect(box).to_have_value("TEST Artist TEST White")
    box.fill("")
    expect(page.get_by_role("button", name="Not released", exact=True)).to_have_count(0)      # (it is already)
    box.fill("TEST Artist – TEST White\nLookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35")
    expect(heading).to_contain_text("ID tracks will work the tracks out for this release info. It will keep the start/end points you set.")
    page.get_by_role("button", name="ID tracks", exact=True).click()
    expect(page.get_by_role("button", name="Track B1: Third")).to_be_visible(timeout=60_000)
    expect(heading.get_by_role("button", name="Change release…")).to_be_visible()


def test_changing_the_release_is_cancelled_stopped_or_fails_in_the_browser(server, page):
    """Each leaves the release and its tracks as they were. Tracks typed out open as they were typed; one that failed says
    why, and can be tried again."""
    from playwright.sync_api import expect
    typed = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\nA2  Second  0:20"
    job = rip_ready(page, server, typed)
    plan = lambda: page.request.get(f"{server}api/jobs/{job}/plan").json()
    waiting = lambda: page.request.get(f"{server}api/jobs/{job}/tracklist").json()["waiting"]
    before, jobs = plan(), live_jobs(server)
    change, cancel = page.get_by_role("button", name="Change release…"), page.locator("#release-0").get_by_role("button", name="Cancel")
    box, find = page.get_by_label("Release info", exact=True), page.get_by_role("button", name="ID tracks", exact=True)
    change.click()
    expect(box).to_have_value(typed)
    with page.expect_response(lambda r: r.url.endswith("/tracklist") and r.request.method == "PUT"):
        box.fill(typed.replace("Second", "Other"))
    expect(page.locator("#release-0")).to_contain_text("ID tracks will work the tracks out for this release info.")
    expect(find).to_be_enabled()
    cancel.click()
    expect(box).to_have_count(0)
    until_true(lambda: waiting() is None)
    change.click()
    expect(box).to_have_value(typed)

    # Stopped, while it waits its turn.
    box.fill(typed.replace("Second", "Other"))
    expect(find).to_be_enabled()
    jobs.hold = lambda: True
    find.click()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.get_by_text("Stopped. The release and its tracks are as they were.")).to_be_visible()
    expect(in_review(page)).to_be_visible()
    assert plan() == before
    page.locator("[data-notice=plain]").get_by_role("button", name="Dismiss").click()
    expect(page.get_by_text("Stopped. The release and its tracks are as they were.")).to_have_count(0)
    jobs.hold = lambda: False

    # A release that can't be read.
    change.click()
    box.fill("https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001")
    expect(find).to_be_enabled(timeout=20_000)
    find.click()
    failed = page.locator("[data-notice=failed]")
    expect(failed).to_contain_text("The tracks couldn't be ID'd again, so they're as they were.", timeout=60_000)
    expect(failed).to_contain_text("musicbrainz.org/release/00000000")
    expect(page.get_by_role("button", name="Track 2: Second")).to_be_visible()
    shoot(page, "review-not-idd-again")
    with page.expect_response(lambda r: r.url.endswith("/find") and r.request.method == "POST"):
        failed.get_by_role("button", name="Try again").click()
    until(page, server, job, "review", timeout=60)
    expect(failed).to_be_visible()
    failed.get_by_role("button", name="Dismiss").click()
    expect(failed).to_have_count(0)
    assert plan() == before and waiting() is None


def test_a_scroll_from_before_the_title_menu_opened_leaves_it_open_in_the_browser(server, page):
    """Opening a track scrolls it into view. Its scroll event can reach the menu after the click on the arrow."""
    from playwright.sync_api import expect
    analysed(page, server)
    expect(page.get_by_label(re.compile("^Zoomed view"))).to_be_visible()
    page.get_by_role("button", name="Track 2: Second").click()
    name = "Which of the release's tracks it is"
    arrow = page.get_by_role("button", name=name)
    at_rest(arrow)
    arrow.click()
    menu = page.get_by_role("menu", name=name)
    expect(menu).to_be_visible()

    main = page.get_by_role("main")
    main.dispatch_event("scroll")                       # the earlier scroll, delivered late
    at_rest(arrow)
    expect(menu.get_by_role("menuitemradio", name="Second")).to_be_focused()
    main.evaluate("el => el.scrollTop += el.scrollTop > 0 ? -40 : 40")
    expect(menu).to_be_hidden()


def test_which_of_the_releases_tracks_a_track_is_in_the_browser(server, page):
    """The arrow at the end of its Title: the release's tracks, with a tick on the one it is, and none of them. Its start and
    end stay; ⌘Z puts a typed title back."""
    from playwright.sync_api import expect
    plan_url = analysed(page, server, tags={1: {"title": "Typed"}})
    plan = lambda: page.request.get(plan_url).json()
    before = plan()["tracks"][1]
    is_edit = lambda r: r.request.method == "PATCH" and r.url == plan_url
    page.get_by_role("button", name=re.compile("^Track 2: Typed")).click()
    title, arrow = page.get_by_label("Title", exact=True), page.get_by_role("button", name="Which of the release's tracks it is")
    arrow.click()
    items = page.get_by_role("menu", name="Which of the release's tracks it is").get_by_role("menuitemradio")
    expect(items).to_have_text(["First", "Longer One", "Second", "Not on the release"])
    expect(items.nth(2)).to_have_attribute("aria-checked", "true")
    expect(items.nth(2)).to_be_focused()
    if folder := os.environ.get("LEADERTAPE_SHOTS"):
        page.screenshot(path=f"{folder}/review-title-menu.png")
    with page.expect_response(is_edit, timeout=10_000):
        items.nth(1).click()
    expect(title).to_have_value("Longer One")
    expect(page.get_by_role("button", name=re.compile("^Track 2: Longer One. To check: "))).to_be_visible()
    now = plan()["tracks"][1]
    assert (now["starts_at"], now["ends_at"]) == (before["starts_at"], before["ends_at"])
    expect(page.locator('[data-tip^="Not on the recording"]')).to_contain_text("Second")
    arrow.click()
    with page.expect_response(is_edit, timeout=10_000):
        items.nth(3).click()
    expect(page.locator("#track-1").get_by_text("not on the release", exact=True)).to_be_visible()
    shoot(page, "review-which-track")
    for _ in range(2):
        with page.expect_response(is_edit, timeout=10_000):
            page.keyboard.press("Meta+z")
    expect(title).to_have_value("Typed")
    assert plan()["tracks"][1] == before
