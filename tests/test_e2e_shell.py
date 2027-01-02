"""What's round every screen, in the browser: the sidebar, the help balloons, the pointer, and the moving dots behind the
page."""

import re

import pytest

from leadertape.server.app import create_app

from conftest import offline
from e2e import (ASKED, AWAY, BACK_TAB, FLOURISHES, FLOURISHES_ASKED, PAGE, RECORDING, TAB, analysed, cursor, files_box,
                 live_jobs, made, made_seen, resize, serve, shoot, tail_at, until, until_listening)


@pytest.mark.looks("ui.tsx", "index.css", "Review.tsx", "ReviewTracks.tsx", "ReviewChecks.tsx", "Record.tsx", "RecordParts.tsx",
                   "Shell.tsx")
def test_the_pointer_says_what_a_click_does_in_the_browser(server, page):
    """The pointing hand over whatever a click acts on, whatever kind it is; "not allowed" over a disabled button. And
    only what's drawn answers a click: a bracketed button, [ like this ], on its brackets and what's between them, not
    on the room around them."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(server)
    record = page.get_by_role("button", name="Record", exact=True)
    until_listening(page, server)
    expect(record).to_be_enabled()
    for clickable in (record, page.get_by_role("button", name="Choose a file"), page.get_by_role("link", name="Rips"),
                      page.get_by_role("combobox", name="Interface"), page.get_by_role("button", name="How to type them")):
        assert cursor(clickable) == "pointer", clickable
    page.get_by_label("Release info").fill("1. First 1:00\n")                   # a list that can't be read
    expect(record).to_be_disabled()
    assert cursor(record) == "not-allowed"
    analysed(page, server)
    edit = page.locator("#release-0").get_by_role("button", name="Edit release info")
    for clickable in (edit, page.get_by_role("button", name="Make 2 MP3s"), page.get_by_role("switch").first,
                      page.get_by_role("button", name=re.compile(r"^Track 1: ")), page.locator("summary")):
        assert cursor(clickable) == "pointer", clickable
    # Just outside the brackets, still inside the button's own box: nothing.
    drawn, room = edit.locator("[data-brackets]").bounding_box(), edit.bounding_box()
    assert room["x"] < drawn["x"] - 3
    page.mouse.click(drawn["x"] - 3, drawn["y"] + drawn["height"] / 2)
    expect(edit).to_have_attribute("aria-expanded", "false")
    page.mouse.click(drawn["x"] + drawn["width"] / 2, drawn["y"] + drawn["height"] / 2)
    expect(page.get_by_role("button", name="Done", exact=True)).to_have_attribute("aria-expanded", "true")


INK, PANEL, ACCENT = "rgb(17, 17, 17)", "rgb(250, 250, 249)", "rgb(255, 79, 0)"      # light (index.css)
FAINT = "rgb(138, 138, 135)"


@pytest.mark.looks("ui.tsx", "index.css")
def test_buttons_turn_over_under_the_pointer_and_never_go_orange_in_the_browser(server, page):
    """Under the pointer a solid button turns over, ink to panel; a bracketed one keeps still, and only its brackets go
    from faint to ink; and one that takes something away gets hazard tape under it. Nothing turns orange."""
    from playwright.sync_api import expect
    analysed(page, server)
    page.mouse.move(*AWAY)
    make = page.get_by_role("button", name="Make 2 MP3s")
    expect(make).to_have_css("background-color", INK)
    make.hover()
    expect(make).to_have_css("background-color", PANEL)
    expect(make).to_have_css("color", INK)
    edit = page.locator("#release-0").get_by_role("button", name="Edit release info")
    bracket = edit.locator("[data-brackets] > span").first
    expect(bracket).to_have_css("color", FAINT)
    edit.locator("[data-brackets]").hover()
    expect(bracket).to_have_css("color", INK)
    expect(edit).to_have_css("color", INK)
    delete = page.get_by_role("button", name="Delete rip")
    tape = """(b) => getComputedStyle(b.querySelector('[data-brackets]'), '::after').backgroundImage"""
    assert "gradient" not in delete.evaluate(tape)
    delete.locator("[data-brackets]").hover()
    assert "repeating-linear-gradient" in delete.evaluate(tape)
    expect(delete).to_have_css("color", INK)


# A rip's label: the shape it's given, its own fill and edge, and what's in the cell at its left (Recording's dot on
# orange, Failed's hazard tape), if it has one.
LABEL = """(c) => { const s = getComputedStyle(c), cell = c.children.length > 1 && getComputedStyle(c.firstElementChild);
    return { look: c.dataset.look, fill: s.backgroundColor, edge: `${s.borderTopStyle} ${s.borderTopColor}`, words: s.color,
             cell: cell ? (cell.backgroundImage === 'none' ? cell.backgroundColor : cell.backgroundImage) : null,
             dot: cell ? c.firstElementChild.childElementCount : 0 }; }"""


@pytest.mark.looks("ui.tsx", "index.css")
def test_each_status_label_has_a_shape_of_its_own_in_the_browser(server, page):
    """Each label's shape says what it means, without reading it or seeing orange. Recording has a dot on orange at its
    left and Failed has hazard tape, so neither can be taken for the other. (In Recent, which has them all but the one
    for what's done: a finished rip has none there, nor on Rips. That one's a made track's, where a make stopped.)"""
    from playwright.sync_api import expect
    plan_url = analysed(page, server)
    statuses = ["review", "recording", "analysing", "done", "cancelled", "failed"]

    each = lambda rip: [{**rip, "id": f"{rip['id']}-{s}", "status": s} for s in statuses]

    def one_of_each(route):
        said = route.fetch().json()
        route.fulfill(json=each(said[0]) if isinstance(said, list) else {**said, "recent": each(said["recent"][0])})
    page.route("**/api/activity*", one_of_each)
    page.route("**/api/jobs", one_of_each)
    page.goto(f"{server}#/rips")
    page.reload()
    recent = page.get_by_role("list", name="Recent").locator("[data-look]")
    expect(recent).to_have_count(len(statuses) - 1)
    turn, live, working, waiting, failed = [c.evaluate(LABEL) for c in recent.all()]
    # On Rips, a label only for what the rip's own button doesn't say.
    on_covers = page.get_by_role("main").get_by_role("listitem").locator("[data-look]")
    expect(on_covers).to_have_count(4)
    assert [c.get_attribute("data-look") for c in on_covers.all()] == ["live", "working", "waiting", "failed"]
    page.unroute_all()
    job = plan_url.split("/")[-2]
    live_jobs(server).update(job, status="cancelled", stage="render", track=2)
    page.goto(f"{server}#/rip/{job}")
    done = page.get_by_role("main").get_by_role("listitem").locator("[data-look]").evaluate(LABEL)
    assert [x["look"] for x in (turn, live, working, done, waiting, failed)] == [
        "turn", "live", "working", "done", "waiting", "failed"]
    assert turn["fill"] == INK
    assert {x["fill"] for x in (live, working, done, waiting, failed)} == {PANEL}       # none of them a box of orange
    assert (live["cell"], live["dot"]) == (ACCENT, 1)
    assert "repeating-linear-gradient" in failed["cell"] and failed["dot"] == 0
    assert working["edge"] == f"solid {ACCENT}" and done["edge"] == f"solid {INK}"
    assert waiting["edge"] == f"dashed {FAINT}" and done["cell"] is waiting["cell"] is None
    assert {x["words"] for x in (live, working, done, failed)} == {INK}


@pytest.mark.looks("ui.tsx", "index.css")
def test_a_window_over_the_page_closes_where_a_box_has_its_square_in_the_browser(server, page):
    """The close button of a question or a report is at the left of its title, outlined in ink, where a box on the
    page has its square: a cross only ever means Close."""
    from playwright.sync_api import expect
    analysed(page, server)
    page.get_by_role("button", name="Delete rip").locator("[data-brackets]").click()
    ask = page.get_by_role("dialog", name="Delete rip")
    close = ask.get_by_role("button", name="Close", exact=True)
    expect(close).to_have_css("border-top-color", INK)
    assert close.bounding_box()["x"] < ask.bounding_box()["x"] + 12
    assert close.bounding_box()["width"] == close.bounding_box()["height"] == 24
    close.click()
    expect(ask).to_be_hidden()


# Every element filled with the accent that has words or an icon of its own in it, and their colour.
ON_ACCENT = """(accent) => [...document.querySelectorAll('body *')].filter((e) => {
    const own = [...e.childNodes].some((n) => (n.nodeType === 3 && n.data.trim()) || n.nodeName === 'svg');
    if (!own || !e.getClientRects().length) return false;
    for (let b = e; b; b = b.parentElement) {
      const back = getComputedStyle(b).backgroundColor;
      if (back === accent) return true;
      if (!/, 0\\)$|transparent/.test(back)) return false;
    }
    return false;
}).map((e) => [e.textContent.trim().slice(0, 40), getComputedStyle(e).color])"""


@pytest.mark.looks("ui.tsx", "index.css")
def test_nothing_dark_is_on_orange_in_the_browser(server, page):
    """What sits on the accent is white, a word or an icon, on every page there is with nothing recording."""
    from playwright.sync_api import expect
    page.goto(server)
    record = page.get_by_role("button", name="Record", exact=True)
    until_listening(page, server)
    expect(record).to_be_enabled()
    expect(record).to_have_css("background-color", ACCENT)
    seen = page.evaluate(ON_ACCENT, ACCENT)
    assert [w for w, _ in seen] == ["Record"]                              # it finds what there is to find
    job = analysed(page, server).split("/")[-2]
    for address in ("", "#/rips", "#/rips/review", f"#/rip/{job}", "#/settings/general", "#/settings/recording",
                    "#/settings/cleanup", "#/settings/files", "#/settings/notifications"):
        page.goto(f"{server}{address}")
        page.get_by_role("heading").first.wait_for()
        for words, colour in page.evaluate(ON_ACCENT, ACCENT):
            assert colour == "rgb(255, 255, 255)", (address, words, colour)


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
    resize(page, 1100, 700)
    eq = page.locator("#eq").get_by_text("EQ", exact=True)
    eq.evaluate("(el) => el.scrollIntoView({ block: 'end' })")
    eq.hover()
    expect(balloon).to_have_text(re.compile(r"^A low shelf, a bell and a high shelf"))
    at, box = eq.bounding_box(), balloon.bounding_box()
    assert box["y"] + box["height"] <= at["y"]
    assert box["y"] >= 0


def test_help_balloons_in_a_modal_in_the_browser(server, page):
    """A help balloon in a modal shows over it (the report's columns), and Escape there puts the balloon away
    before the modal, when it came up from the keyboard."""
    from playwright.sync_api import expect
    made(page, server)
    expect(page.locator("[title]")).to_have_count(0)            # the Done page: no browser tooltip anywhere
    page.get_by_role("button", name="View report").click()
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


@pytest.mark.looks("Record.tsx", "RecordParts.tsx", "Settings.tsx")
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
    until_listening(page, server)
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


@pytest.mark.looks("Record.tsx", "RecordParts.tsx")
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


def steps_of(page) -> list[str]:
    """The bar's steps, as they're drawn: a tick after one that's done, a square before the one it's on."""
    return page.get_by_role("list", name="Stages").evaluate("""(ol) => [...ol.children].map((li) => {
        const words = li.textContent.replace('→', ''), s = li.dataset.step;
        return s === 'done' ? `${words} ✓` : s === 'now' ? `■ ${words}` : words; })""")


def test_a_rip_s_bar_says_whose_it_is_and_how_far_along_in_the_browser(server, page):
    """Across the top of every page of a rip: its name, and its steps, those done ticked and the one it's on marked. It's
    as wide as the page, not the inspector beside it, and stays put as the page scrolls. A rip made from a file has no
    Recording step."""
    from playwright.sync_api import expect
    resize(page, 1320, 700)
    made(page, server)
    bar, current = page.get_by_test_id("rip-bar"), page.get_by_role("list", name="Stages").locator("[aria-current=step]")
    expect(bar.get_by_role("heading", name="TEST Artist – TEST EP", level=1)).to_be_visible()
    expect(page.get_by_role("button", name="Back to review")).to_be_visible()              # Done
    expect(current).to_have_count(0)
    assert steps_of(page) == ["Release info ✓", "ID tracks ✓", "Review ✓", "Make MP3s ✓"]
    on_done = bar.bounding_box()
    page.get_by_role("button", name="Back to review").click()
    expect(current).to_have_text("Review")
    assert steps_of(page) == ["Release info ✓", "ID tracks ✓", "■ Review", "Make MP3s"]
    box, inspector = bar.bounding_box(), page.get_by_role("complementary", name="Inspector").bounding_box()
    assert (box["x"], box["y"]) == (on_done["x"], on_done["y"]) and box["height"] == 40
    assert box["x"] + box["width"] == inspector["x"] and inspector["y"] < box["y"] + 1
    page.get_by_role("main").evaluate("(m) => m.scrollTo(0, m.scrollHeight)")
    assert page.get_by_role("main").evaluate("(m) => m.scrollTop") > 0
    assert bar.bounding_box() == box


def test_an_unnamed_rip_has_one_name_everywhere_in_the_browser(server, new_context, monkeypatch, regional_clock):
    """A rip with no release info is called by when it was recorded, the same in the sidebar, in its bar and in a
    notification about it, which the server names (notices.py)."""
    from playwright.sync_api import expect
    from leadertape.server.notices import rip_name
    page = new_context(viewport={"width": 1200, "height": 900}, locale="en-US").new_page()
    monkeypatch.setattr("leadertape.clock.region", lambda: "en_US")                       # as the browser's
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    job = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING}).json()
    name = rip_name(None, job["recorded"])
    assert re.fullmatch(r"Dec 3(, 2026)?, 12:19 PM", name)
    page.goto(f"{server}#/rip/{job['id']}")
    expect(page.get_by_test_id("rip-bar").get_by_role("heading", level=1)).to_have_text(name)
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent").get_by_role("link")
    expect(recent.locator("[data-ticker]").first).to_have_text(name)


@pytest.mark.looks("RipStages.tsx")
def test_a_rip_s_bar_in_a_narrow_window_in_the_browser(server, page):
    """In the smallest window, with the sidebar and the inspector open, a step that's done keeps its tick and leaves its
    words to a screen reader, so there's room for the rip's name, and nothing in the bar is over anything else."""
    from playwright.sync_api import expect
    analysed(page, server)
    resize(page, 1100, 700)
    stages = page.get_by_role("list", name="Stages")
    expect(page.get_by_role("complementary", name="Inspector")).to_be_visible()
    assert page.get_by_role("heading", level=1).evaluate("""(h) => h.parentElement.getBoundingClientRect().width""") >= 120
    boxes = page.get_by_test_id("rip-bar").evaluate("""(bar) => [bar.querySelector('h1'), ...bar.querySelectorAll('li')]
        .map((e) => e.getBoundingClientRect()).map((r) => [r.left, r.right])""")
    assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), boxes
    bar = page.get_by_test_id("rip-bar").bounding_box()
    assert boxes[-1][1] <= bar["x"] + bar["width"]
    done = stages.get_by_text("ID tracks", exact=True)
    assert done.bounding_box()["width"] <= 1                                         # there, for a screen reader
    assert stages.get_by_text("Make MP3s", exact=True).bounding_box()["width"] > 40

    # Below the old fixed cutoff, a short title and all the step names fit together.
    resize(page, 1200, 700)
    assert done.bounding_box()["width"] > 40
    title = page.get_by_role("heading", level=1)
    assert title.evaluate("h => h.scrollWidth <= h.clientWidth")
    shoot(page, "rip-bar-short")

    # At the same width a longer title needs the space. Widening the bar restores the words.
    album = "TEST Album With a Longer Name"
    page.get_by_role("button", name="Edit release info").click()
    page.get_by_role("textbox", name="Album", exact=True).fill(album)
    page.keyboard.press("Enter")
    expect(title).to_have_text(f"TEST Artist – {album}")
    assert done.bounding_box()["width"] <= 1
    assert title.evaluate("h => h.scrollWidth <= h.clientWidth")
    resize(page, 1440, 840)
    assert done.bounding_box()["width"] > 40
    assert title.evaluate("h => h.scrollWidth <= h.clientWidth")
    shoot(page, "rip-bar-long")


def test_the_sidebar_and_the_rips_page_in_the_browser(server, page):
    from playwright.sync_api import expect
    plan_url = made(page, server)
    made_seen(page, server, plan_url.split("/")[-2])              # (or Recent, below, would open its success screen again)
    expect(page).to_have_title("Leadertape: rip vinyl into tagged tracks")
    # The rip is under Recent, and counted; it's done, so it has no label and doesn't wait on you.
    sidebar = page.get_by_role("navigation", name="Sidebar")
    recent = sidebar.get_by_role("list", name="Recent").get_by_role("link",
                                                                   name=re.compile(r"^TEST EP"))
    expect(recent).to_have_text("TEST EPTEST Artist")                         # the album over the artist, and no label: done
    expect(recent).to_have_attribute("aria-current", "page")                  # the rip on screen
    expect(sidebar.get_by_role("link", name=re.compile(r"^Rips"))).to_have_text(re.compile(r"Rips\s*1$"))
    expect(sidebar.get_by_role("link", name=re.compile(r"^To review"))).to_have_text(re.compile(r"To review\s*0$"))
    sidebar.get_by_role("link", name=re.compile(r"^Rips")).click()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    expect(page.get_by_role("main").get_by_text("2 tracks // Today")).to_be_visible()                # and no label there either
    expect(sidebar.get_by_role("link", name=re.compile(r"^Rips"))).to_have_attribute("aria-current", "page")
    shoot(page, "4-rips")
    # To review lists only what waits on you: nothing here.
    sidebar.get_by_role("link", name=re.compile(r"^To review")).click()
    expect(page.get_by_role("heading", name="To review")).to_be_visible()
    expect(page.get_by_text("Nothing needs you.")).to_be_visible()
    # New rip starts afresh.
    sidebar.get_by_role("link", name="New rip").click()
    expect(page.get_by_text("Drop a recording here")).to_be_visible()
    expect(page.get_by_label("Release info")).to_have_value("")
    # Recent opens the rip.
    recent.click()
    # (Made, and its success screen seen: its review, which says it was made.)
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Make 2 MP3s")).to_be_visible()
    # Collapsed, the recent rips are their covers, each named after its rip, and open it.
    page.get_by_role("banner").get_by_role("button", name="Sidebar").click()
    expect(sidebar).to_have_attribute("data-state", "collapsed")
    cover = sidebar.get_by_role("list", name="Recent").get_by_role("link", name="TEST Artist – TEST EP")
    expect(cover).to_have_attribute("aria-current", "page")
    expect(cover.locator("img, svg").first).to_be_visible()         # its cover, or the record drawn for none
    sidebar.get_by_role("link", name="New rip").click()
    expect(page.get_by_text("Drop a recording here")).to_be_visible()
    cover.click()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="TEST Artist – TEST EP", level=1)).to_be_visible()     # the bar over it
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
    # Collapsed: 31 px of icons, each a square link by its name; no interface; the page takes the rest.
    assert sidebar.bounding_box()["width"] == 32             # (and its border)
    for name in ("New rip", "Rips", "To review", "Settings"):
        box = sidebar.get_by_role("link", name=name, exact=True).bounding_box()
        assert (box["width"], box["height"]) == (31, 32), name   # (and the line under it)
    expect(sidebar.get_by_text("Interface")).to_have_count(0)
    assert main.bounding_box()["x"] == 32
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
    assert main.bounding_box()["x"] == 32
    toggle.click()
    full()
    assert sidebar.bounding_box()["width"] == 250 and main.bounding_box()["x"] == 32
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
    expect(page.get_by_role("main").get_by_role("link", name=re.compile(r"^Dec 3(, 2026)?, 12:19 PM"))).to_be_visible()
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
    expect(to_review).to_have_text(re.compile(r"To review\s*0$"))
    expect(recent).to_have_text(re.compile(r"TEST EP\s*TEST Artist$"))                # done: no status to say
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
    """A recent rip's album too long for the sidebar scrolls, a character a step, while its row is pointed at or has
    the keyboard's focus, and snaps back to its ellipsis after. One that fits never moves. Nothing else in the row
    moves, and the row is named and read out as before. With reduced motion, nothing scrolls."""
    from playwright.sync_api import expect
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server + "#/rips")
    title = "TEST Album With a Name Too Long for the Sidebar"
    for album in (title, "TEST EP"):
        r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
            f"Artist: TEST Artist\nAlbum: {album}\n\nA1  First   0:35\nA2  Second  0:20\n"})
        assert r.ok, r.text()
        until(page, server, r.json()["id"], "review", timeout=60)
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent")
    long = recent.get_by_role("link", name=re.compile("^" + title))
    short = recent.get_by_role("link", name=re.compile(r"^TEST EP"))
    expect(short).to_contain_text("Ready to review")
    expect(long).to_contain_text("Ready to review")
    ticker, artist, fits = long.locator("[data-ticker]").first, long.locator("[data-ticker]").last, short.locator("[data-ticker]").first
    expect(ticker).to_have_attribute("data-ticker", "cut")          # measured: too long for the row
    expect(artist).to_have_attribute("data-ticker", "fits")
    expect(fits).to_have_attribute("data-ticker", "fits")
    # The whole name, as the ticker has it: the row has no help balloon saying it, as the name scrolls instead.
    name = long.evaluate("a => a.textContent")
    assert ticker.evaluate("el => el.textContent") == title and name == title + "TEST Artist" + "Ready to review"
    assert long.get_attribute("title") is None and long.get_attribute("data-tip") is None
    accessible = re.compile(re.escape(title) + r"\s*TEST Artist\s*Ready to review$")
    expect(long).to_have_accessible_name(accessible)
    row, chip = long.bounding_box(), long.get_by_text("Ready to review").bounding_box()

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
    assert long.get_by_text("Ready to review").bounding_box() == chip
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
    expect(page.get_by_role("heading", name=f"TEST Artist – {title}", level=1)).to_be_visible()
    page.mouse.move(800, 400)
    expect(ticker).to_have_attribute("data-ticker", "cut")

    # With reduced motion: cut short, however long it's pointed at, and the whole name in a help balloon.
    page.emulate_media(reduced_motion="reduce")
    long.hover()
    page.wait_for_timeout(1500)
    expect(ticker).to_have_attribute("data-ticker", "cut")
    expect(long.locator("[aria-hidden]").filter(has_text="//")).to_have_count(0)
    expect(long).to_have_attribute("data-tip", f"TEST Artist – {title}")
    expect(page.get_by_role("tooltip")).to_have_text(f"TEST Artist – {title}")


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


CHECK_CENTRE = """(h) => { const r = h.parentElement.previousElementSibling.getBoundingClientRect();
    return [r.left + r.width / 2, r.top + r.height / 2]; }"""


@pytest.mark.looks("Paper.tsx", "moving-paper.js")
def test_each_flourish_runs_and_ends_in_the_browser(server, page):
    """Each flourish runs out across the dots as characters, and ends, leaving the dots as they were
    (New rip has no characters of its own); none throws (a page error fails the test)."""
    from playwright.sync_api import expect
    page.goto(server)
    expect(page.get_by_role("heading", name="Record it now")).to_be_visible()
    page.wait_for_function(f"({PAPER})().moving")
    for kind in FLOURISHES:
        page.evaluate("(kind) => window.dispatchEvent(new CustomEvent('flourish', { detail: { kind, x: 400, y: 300 } }))", kind)
        page.wait_for_function(f"({STATIC})() > 0")
        page.wait_for_function(f"({STATIC})() === 0")
    assert page.evaluate(PAPER)["moving"]


@pytest.mark.looks("Paper.tsx", "moving-paper.js", "Files.tsx")
def test_the_success_screen_runs_a_flourish_from_its_check_in_the_browser(server, new_context):
    """The success screen has a check and "2 MP3s made" over the files, and a flourish runs out across the dots from
    the check: the one picked when the screen appeared (here fixed, Groove), asked for then, and again five seconds
    later as the same one, while a file plays. None under Reduce motion, and the same one again once it's off; none
    once the screen goes."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script("window.leadertapeFlourish = 'groove';" + FLOURISHES_ASKED)
    page = context.new_page()
    made(page, server)
    heading = page.get_by_role("heading", name="2 MP3s made")
    expect(heading).to_be_visible()
    expect(page.get_by_text(re.compile(r"^0:56 // \d+ (KB|MB)$"))).to_be_visible()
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
