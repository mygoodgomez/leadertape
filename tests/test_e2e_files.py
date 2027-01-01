"""Making the files in the browser: the progress, Done, the files in the Finder, the report. (Playing them is
test_e2e_playing.py's.)"""

import re
import time
from pathlib import Path

import pytest

from e2e import (ASKED, AWAY, FLOURISHES, FLOURISHES_ASKED, FRAMES_BY_TIMER, RECORDING, TAB, WAITING_FOR_RIP, analysed, files_box,
                 found, in_review, live_jobs, made, made_seen, notice_look, resize, shoot, shown_in_finder, until,
                 until_idle)
from leadertape.server.written import would_write


def test_waiting_rips_show_the_full_disk_until_the_queue_recovers(server, page, monkeypatch):
    import errno
    import threading
    from playwright.sync_api import expect

    job, _ = found(page, server)
    jobs = live_jobs(server)
    save = jobs.save
    full = threading.Event()
    full.set()

    def blocked(rip):
        if full.is_set() and rip.id == job and rip.status in ("rendering", "failed"):
            raise OSError(errno.ENOSPC, "No space left on device")
        save(rip)

    monkeypatch.setattr(jobs, "save", blocked)
    message = page.get_by_text("The disk is full. Free some space so the waiting rips can start.", exact=True)
    try:
        page.goto(f"{server}#/rip/{job}")
        page.get_by_role("button", name="Make 2 MP3s").click()
        expect(message).to_be_visible()
        page.goto(server + "#/rips")
        expect(message).to_be_visible()
    finally:
        full.clear()
    expect(message).to_be_hidden()
    assert jobs.get(job).status == "failed"


def test_a_make_waiting_for_the_recording_in_the_browser(server, page, monkeypatch):
    """Make MP3s pressed while a record plays: the "Making files" box says that the make waits for the recording
    to stop, in place of its line under the bar and above the tracks. The notice goes by itself once the recording
    stops and the make starts. (The Trash is macOS's: the take thrown away is deleted.)"""
    from playwright.sync_api import expect
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    job, headers = found(page, server)
    page.goto(f"{server}#/rip/{job}")
    expect(in_review(page)).to_be_visible()
    r = page.request.post(server + "api/record", headers=headers, data={"device": "Test input", "hostapi": "Test"})
    assert r.ok, r.text()
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    main = page.get_by_role("main")
    title = main.get_by_text("Waiting for the recording to stop", exact=True)
    try:
        page.get_by_role("button", name="Make 2 MP3s").click()
        expect(making.get_by_text("waiting", exact=True)).to_be_visible(timeout=10_000)
        # Held up by the recording, and why: nothing is wrong, so it's a plain notice.
        expect(title).to_be_visible()
        assert notice_look(title) == {"kind": "plain", "tape": False, "sign": None, "orange": 0}
        expect(main.get_by_text("Nothing else runs while a record plays. Making the files starts by itself when "
                                  "the recording stops.", exact=True)).to_be_visible()
        expect(main.get_by_text(WAITING_FOR_RIP)).to_have_count(0)
        expect(page.get_by_role("button", name="Stop", exact=True)).to_be_visible()             # (nothing's made yet)
        tracks = making.get_by_role("listitem")
        expect(tracks).to_have_count(2)
        assert title.bounding_box()["y"] < tracks.first.bounding_box()["y"]       # above the tracks
        shoot(page, "3x-waiting-for-the-recording")
    finally:
        page.request.post(server + "api/record/discard", headers=headers)
        until_idle(page, server, 10)
    expect(title).to_be_hidden(timeout=10_000)
    until(page, server, job, "done", timeout=120)


def test_making_the_files_in_the_browser(server, page):
    """A row per track while they're made, then Done, the success screen: the files, played from there. Its review
    says they were made and nothing about them; Make MP3s there asks before replacing them. Got to with the cleanup
    and the corrected title the tests before this one leave the rip with: the cleanup also keeps the make going
    long enough to see the rows."""
    from playwright.sync_api import expect
    analysed(page, server, cleanup={"declick": "normal", "dehiss": 6}, tags={1: {"title": "Second (Edit)"}})
    page.get_by_role("button", name="Make 2 MP3s").click()
    # While they're made, a row per track, made a track at a time (each cleaned first); recording waits.
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    expect(making.get_by_role("listitem").filter(has_text="Second (Edit)")).to_be_visible(timeout=10_000)
    expect(page.get_by_text("Recording waits while the files are made.")).to_be_visible()
    files = files_box(page)
    expect(page.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))).to_be_visible(timeout=120_000)
    expect(files.get_by_role("listitem")).to_have_count(2)
    expect(files.get_by_role("listitem").last).to_contain_text("TEST Artist - Second (Edit).mp3")
    expect(files.get_by_role("listitem").last).to_contain_text("LUFS")
    expect(page.get_by_text("TEST Artist - TEST EP", exact=True)).to_be_visible()          # the folder's own name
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
    page.get_by_role("button", name="Make 2 MP3s").click()
    ask = page.get_by_role("dialog", name="Replace files")
    expect(ask).to_contain_text("2 files with these names are already in")
    expect(ask.get_by_role("listitem")).to_have_text(["TEST Artist - First.mp3", "TEST Artist - Second (Edit).mp3"])
    shoot(page, "3-replace")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(page.get_by_text("Made", exact=True)).to_be_visible()
    page.get_by_role("button", name="Make 2 MP3s").click()
    ask.get_by_role("button", name="Replace").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)


def test_showing_the_files_in_the_finder_in_the_browser(server, page, monkeypatch):
    """On Done, "Show files" and the folder over the files show the first file in the Finder, selected; each file's
    "More" menu, by its button, the keyboard or a right-click on the row, shows that one. "Show in Finder"
    is only ever a menu item, and a page open on another device offers none of it."""
    from playwright.sync_api import expect
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append(", ".join(Path(f).name for f in p)))
    made(page, server)
    files = files_box(page)
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)

    # “Show files” is the main button, alone in ink.
    bar = page.get_by_role("button", name="Show files").locator("xpath=..")
    expect(bar.locator("[data-variant=primary]")).to_have_text(["Show files"])
    page.get_by_role("button", name="Show files").click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])
    shown.clear()

    # The folder: the path from the home folder down (here, from the top: the test's folder isn't in it),
    # with the whole path in its balloon.
    folder = page.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))
    expect(folder).not_to_contain_text("/")
    expect(folder).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/out/TEST Artist - TEST EP$"))
    folder.click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])

    # The second row's More: its menu's one item, focused, shows that file.
    rows = files.get_by_role("listitem")
    more = rows.nth(1).get_by_role("button", name="More for “Second”")
    expect(more).to_be_visible()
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
    page.get_by_role("button", name="Make 2 MP3s").click()
    ask = page.get_by_role("dialog", name="Replace files")
    shown.clear()
    ask.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$")).click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])
    second = ask.get_by_role("button", name="TEST Artist - Second.mp3")
    expect(second).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/TEST Artist - Second\.mp3$"))
    second.click()
    shown_in_finder(page, shown, ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"])
    for key in ("Enter", "Space"):                              # (and with the keyboard, as any button)
        shown.clear()
        second.press(key)
        shown_in_finder(page, shown, ["TEST Artist - Second.mp3"])
    expect(ask.get_by_role("listitem")).to_have_count(2)
    report = live_jobs(server).plan(page.url.rsplit("/", 1)[1]).report_file
    assert report.exists()
    (report.parent / "TEST Artist - Second.mp3").unlink()
    second.click()
    expect(ask.get_by_role("alert")).to_have_text("“TEST Artist - Second.mp3” isn't there any more.")
    shoot(page, "3-replace-shown")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()


def second_held(monkeypatch):
    """The second track waits to be made until the event is set, or the make is stopped (or a while has gone by)."""
    import threading
    from leadertape import events
    from leadertape.rip import encoding
    go_on = threading.Event()
    encode = encoding.encode_track

    def held(it, *a, **k):
        if it.out_title.startswith("Second"):
            deadline = time.monotonic() + 60           # (should the test fail before it lets go)
            while not go_on.wait(0.05) and time.monotonic() < deadline:
                events.checkpoint()
        return encode(it, *a, **k)

    monkeypatch.setattr(encoding, "encode_track", held)
    return go_on


def failing_at_the_second(monkeypatch, error: Exception):
    """Making the second track fails with `error`. Returns what puts it right."""
    from leadertape.rip import encoding
    encode = encoding.encode_track

    def broken(it, *a, **k):
        if it.out_title.startswith("Second"):
            raise error
        return encode(it, *a, **k)

    monkeypatch.setattr(encoding, "encode_track", broken)
    return lambda: monkeypatch.setattr(encoding, "encode_track", encode)


def test_a_make_that_fills_the_disk_in_the_browser(server, page, monkeypatch):
    """What failed and why, what's there, and what to press, all in view; the log, with what the Mac said, is folded. The
    sidebar's label has hazard tape, not a recording's dot. “Try again” makes the track that's left."""
    from playwright.sync_api import expect
    put_right = failing_at_the_second(monkeypatch, OSError(28, "No space left on device", "Second.mp3"))
    page.set_viewport_size({"width": 1100, "height": 700})
    analysed(page, server)
    page.get_by_role("button", name="Make 2 MP3s").click()
    title = page.get_by_text("Making the files failed: the disk filled up", exact=True)
    expect(title).to_be_in_viewport(ratio=1, timeout=60_000)
    look = notice_look(title)
    assert (look["kind"], look["tape"], look["sign"]) == ("failed", True, "look")
    expect(page.get_by_text("1 of 2 were finished. “Try again” makes the other one.")).to_be_in_viewport(ratio=1)
    rows = page.locator("section", has=page.get_by_role("heading", name="Making files")).get_by_role("listitem")
    expect(rows.nth(0)).to_contain_text("Made")
    expect(rows.nth(1)).to_contain_text("not made")
    for name in ("Delete rip", "Back to review", "Try again"):
        expect(page.get_by_role("button", name=name)).to_be_in_viewport(ratio=1)
    failed = page.get_by_role("list", name="Recent").locator("[data-look]")
    expect(failed).to_have_attribute("data-look", "failed")
    said = page.get_by_text("No space left on device")
    expect(said).to_have_count(0)
    page.mouse.move(*AWAY)
    shoot(page, "3f-disk-full")
    page.get_by_role("button", name="Show the log").click()
    expect(said).to_be_in_viewport()
    shoot(page, "3f-disk-full-log")
    put_right()
    page.get_by_role("button", name="Try again").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=60_000)


def test_a_make_that_fails_unexpectedly_in_the_browser(server, page, monkeypatch):
    """A failure nobody foresaw is said as one, and its log is open, at its end: there's nothing better to say. What failed
    and what to press are in view all the same, as it fails with the page open and once it's opened again."""
    from playwright.sync_api import expect
    failing_at_the_second(monkeypatch, ZeroDivisionError("TEST division by zero"))
    page.set_viewport_size({"width": 1100, "height": 700})
    analysed(page, server)
    page.get_by_role("button", name="Make 2 MP3s").click()
    title = page.get_by_text("Making the files failed unexpectedly: TEST division by zero", exact=True)
    for _ in range(2):
        expect(title).to_be_in_viewport(ratio=1, timeout=60_000)
        expect(page.get_by_role("button", name="Try again")).to_be_in_viewport(ratio=1)
        expect(page.get_by_role("button", name="Hide the log")).to_be_visible()
        expect(page.get_by_text("ZeroDivisionError: TEST division by zero")).to_be_visible()
        page.reload()
    shoot(page, "3f-unexpected")


def test_going_on_with_a_stopped_make_in_the_browser(server, page, monkeypatch):
    """“Make the other one” makes only that: the first track shows as made, with its figures and to play, from the start.
    With the review changed since, the button says it makes them all again, and it does."""
    from playwright.sync_api import expect
    go_on = second_held(monkeypatch)
    plan_url = analysed(page, server)
    job = plan_url.split("/")[-2]
    first = would_write(live_jobs(server).plan_to_make(job))[0][0][0]
    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    rows = making.get_by_role("listitem")

    def stop():
        expect(rows.nth(1)).to_contain_text("Making", timeout=60_000)
        page.get_by_role("button", name="Stop, keep 1 file", exact=True).click()
        expect(page.get_by_text("Stopped. 1 of 2 is made and kept.")).to_be_visible(timeout=10_000)
    page.get_by_role("button", name="Make 2 MP3s").click()
    stop()
    was = first.stat().st_mtime_ns
    page.get_by_role("button", name="Make the other one").click()
    expect(rows.first).to_contain_text(re.compile(r"LUFS.*Made"), timeout=10_000)
    expect(rows.first.get_by_role("button", name="Play “First”")).to_be_visible()
    stop()
    assert first.stat().st_mtime_ns == was                                       # left as it was
    # The other's title changed: its file's another, and so the first is made again too.
    page.get_by_role("button", name="Back to review").click()
    page.get_by_role("button", name="Track 2: Second").click()
    page.get_by_label("Title").fill("Second (Edit)")
    page.get_by_label("Title").press("Enter")
    page.get_by_role("button", name="Make all 2 again").click()
    stop()
    assert first.stat().st_mtime_ns != was
    page.get_by_role("button", name="Make the other one").click()
    go_on.set()
    expect(page.get_by_role("heading", name="2 MP3s made")).to_be_visible(timeout=60_000)    # (stopped, it has 2 rows too)
    expect(files_box(page).get_by_role("listitem")).to_have_count(2)
    expect(files_box(page)).to_contain_text("Second (Edit)")


@pytest.mark.parametrize("answer", ["refused", "refused after leaving", "saved"])
def test_a_nudge_when_leaving_review_for_a_stopped_make_in_the_browser(server, page, answer):
    """Leaving Review sends a waiting nudge. Only Review retries it. A late refusal still says why
    Carry on stopped, and the next press goes on with the saved start."""
    from playwright.sync_api import expect
    job, _ = found(page, server)
    jobs = live_jobs(server)
    jobs.update(job, status="interrupted", stage="render")
    page.goto(f"{server}#/rip/{job}")
    page.get_by_role("button", name="Back to review").click()
    expect(page.get_by_role("button", name="1 start", exact=True)).to_be_visible()
    back = page.get_by_role("button", name="Back to where it got to")
    carry = page.get_by_role("button", name="Carry on", exact=True)
    url = f"{server}api/jobs/{job}/plan"
    edits, held = [], []

    def save(route):
        if route.request.method != "PATCH":
            return route.continue_()
        edits.append(route.request.post_data_json)
        if answer == "refused after leaving" and len(edits) == 1:
            held.append(route)
        elif answer == "saved":
            route.continue_()
        else:
            route.fulfill(status=400, json={"detail": "Start could not be saved."})

    page.route(url, save)
    edit = lambda r: r.method == "PATCH" and r.url == url
    if answer == "refused":
        page.keyboard.press("Shift+ArrowLeft")
        expect(page.get_by_role("alert")).to_have_text("Start could not be saved.")
        with page.expect_response(lambda r: edit(r.request)):
            carry.click()                         # retry the nudge without pressing the arrow again
        expect(carry).to_be_enabled()
        assert len(edits) == 2 and edits[0] == edits[1]
        back.click()
    else:
        with page.expect_request(edit):
            page.keyboard.press("Shift+ArrowLeft")
            back.click()
    expect(in_review(page)).to_be_hidden()
    if answer == "refused after leaving":
        carry.click()                             # the save is still on its way
        expect(carry).to_be_disabled()
        held[0].fulfill(status=400, json={"detail": "Start could not be saved."})
        expect(page.get_by_role("alert")).to_have_text("Start could not be saved.")
        expect(carry).to_be_enabled()
        assert jobs.get(job).status == "interrupted"

    retry = f"{server}api/jobs/{job}/retry"
    with page.expect_request(lambda r: edit(r) or r.url == retry) as sent:
        carry.click()
    assert sent.value.url == retry
    assert sent.value.response().ok
    until(page, server, job, "done", timeout=60)
    assert len(edits) == (2 if answer == "refused" else 1)
    assert jobs.made_plan(job).items[0].segment.cut_start == pytest.approx(0.68 if answer == "saved" else 0.78)


def test_the_whole_rip_as_one_file_in_the_browser(server, page, monkeypatch):
    """Its switch, under Cue sheet, says where it goes, and the line at the foot that there's one. It's one more to make: on
    the button, in the rows as they're made, on Stop, and among the files, where it plays. New rips have the switch in
    Settings."""
    import threading
    from playwright.sync_api import expect
    from leadertape import events
    from leadertape.rip import encoding
    go_on, encode = threading.Event(), encoding.encode_track

    def held(it, *a, **k):
        deadline = time.monotonic() + 60               # (should the test fail before it lets go)
        while "one file" in it.out_title and not go_on.wait(0.05) and time.monotonic() < deadline:
            events.checkpoint()
        return encode(it, *a, **k)
    monkeypatch.setattr(encoding, "encode_track", held)
    analysed(page, server)
    out = page.locator("#output")
    foot = out.get_by_role("button", name=re.compile("^Output"))
    foot.click()
    where = out.get_by_text("In the same folder, named after the album, with a cue sheet of the tracks.")
    on = out.get_by_role("switch", name="Also make the whole rip as one file")
    expect(on).to_have_attribute("aria-checked", "false")
    expect(where).to_have_count(0)
    on.click()
    expect(foot).to_have_text("OutputMP3 · 320 kbps + one file")
    expect(where).to_be_visible()
    shoot(page, "one-file-switch")
    page.get_by_role("button", name="Make 3 MP3s").click()

    making = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    rows = making.get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(rows.nth(2)).to_contain_text(re.compile("TEST EP, as one file.*Making"), timeout=60_000)
    expect(making.get_by_text("The whole rip", exact=True)).to_be_visible()
    expect(making.get_by_text("2 of 3", exact=True)).to_be_visible()
    expect(page.get_by_text("Making files // the whole rip", exact=True)).to_be_visible()
    shoot(page, "one-file-making")
    page.get_by_role("button", name="Stop, keep 2 files", exact=True).click()
    expect(page.get_by_text("Stopped. 2 of 3 are made and kept.")).to_be_visible(timeout=10_000)
    go_on.set()
    page.get_by_role("button", name="Make the other one").click()

    files = files_box(page)
    expect(page.get_by_role("heading", name="3 MP3s made")).to_be_visible(timeout=60_000)    # (stopped, it has 3 rows too)
    expect(files.get_by_role("listitem")).to_have_count(3)
    expect(files.get_by_role("listitem").last).to_contain_text(re.compile("TEST EP.mp3.*0:5.*LUFS"))
    files.get_by_role("button", name="Play “TEST EP, as one file”").click()
    page.wait_for_function("() => document.querySelector('audio[data-file]').currentTime > 0.2", timeout=10_000)
    files.get_by_role("button", name="Pause “TEST EP, as one file”").click()
    shoot(page, "one-file-made")

    page.goto(f"{server}#/settings/files-and-output")
    new = page.get_by_role("switch", name="Also make the whole rip as one file")
    with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/settings")):
        new.click()
    expect(new).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("In the same folder, named after the album, with a cue sheet of the tracks.")).to_be_visible()
    assert page.request.get(f"{server}api/settings").json()["output"]["one_file"] is True
    shoot(page, "one-file-settings")


def test_stopping_the_make_half_way_in_the_browser(server, page, monkeypatch):
    """While the second track is made, Stop says it keeps the first's file, and does: the first track's made, with its
    loudness and clicks, nothing looks wrong, and going on makes the other one. And the same rip as if Leadertape had
    been quit there, or the make had failed."""
    from playwright.sync_api import expect
    go_on = second_held(monkeypatch)
    plan_url = analysed(page, server, cleanup={"declick": "normal"})
    job = plan_url.split("/")[-2]
    tracks = [files[0] for files in would_write(live_jobs(server).plan_to_make(job))[0]]
    page.get_by_role("button", name="Make 2 MP3s").click()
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
    expect(making.get_by_text("1 of 2", exact=True)).to_be_visible()                  # made, in the title bar
    play = first.get_by_role("button", name="Play “First”").bounding_box()
    chip = first.locator("span.border", has_text="Made").bounding_box()
    assert play["height"] == play["width"] == chip["height"] and play["y"] == chip["y"]      # the button as tall as the chip
    shoot(page, "3m-making")
    page.get_by_role("button", name="Stop, keep 1 file", exact=True).click()
    title = page.get_by_text("Stopped. 1 of 2 is made and kept.", exact=True)
    expect(title).to_be_visible(timeout=10_000)
    assert [t.exists() for t in tracks] == [True, False]                              # what the button said
    expect(page.get_by_text("First. The recording and your review are as you left them.", exact=True)).to_be_visible()
    assert notice_look(title) == {"kind": "plain", "tape": False, "sign": None, "orange": 0}
    got = page.locator("section", has=page.get_by_role("heading", name="Files", exact=True))
    expect(got.get_by_role("progressbar")).to_have_count(0)
    expect(got.get_by_role("listitem").first).to_contain_text(re.compile(r"LUFS // \d+ clicks? repaired"))
    expect(got.get_by_role("listitem").nth(1)).to_contain_text("not made")
    expect(page.get_by_role("button", name="Delete rip")).to_be_visible()
    shoot(page, "3s-stopped")
    expect(page.get_by_role("button", name="Make the other one")).to_be_visible()
    # “Back to review” shows the review, and back.
    page.get_by_role("button", name="Back to review").click()
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Make the other one")).to_be_visible()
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
    failed = page.get_by_text("Making the files failed: the disk filled up")
    expect(failed).to_be_visible()
    look = notice_look(failed)                                                       # hazard tape over a sign
    assert (look["kind"], look["tape"], look["sign"]) == ("failed", True, "look")
    page.get_by_role("button", name="Show the log").click()                          # the log, a press away
    expect(page.get_by_role("button", name="Hide the log")).to_be_visible()
    box = page.locator("section", has=page.get_by_role("heading", name="Making files"))
    expect(box.get_by_text("stopped at 1 of 2")).to_be_visible()
    shoot(page, "3f-failed")

    # The track the make had finished, changed since (tagged again, say), is the person's: “Try again” asks before
    # replacing it (and not about a file at the report's name, whoever wrote it: that's Leadertape's). Cancel
    # leaves it.
    jobs.plan(job).report_file.write_text("the person's own")
    theirs = would_write(jobs.plan_to_make(job))[0][0][0]           # the first track's MP3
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
# if two came together) and as each frame is drawn, with the time (ms) of each; and each report, as the page has it
# (aria-valuenow, at once), with the width lit then (px). A change is timed by the frame it was made in, where the test
# has FRAMES_BY_TIMER: it's heard of once all of the frame is drawn, which on a busy Mac can be 20 ms on or more, and
# the tick after it then looks that much too soon.
WATCH_TICKS = """(bar) => {
  const lit = bar.firstElementChild.firstElementChild;
  const count = (style) => { const w = parseFloat(/width:\\s*([\\d.]+)px/.exec(style || "")?.[1] ?? "0");
                             return w > 0 ? Math.round((w + 2) / 6) : 0; };
  const at = () => window.frameAt ?? performance.now();
  const log = window.ticksSeen = { changes: [[count(lit.getAttribute("style")), performance.now()]], frames: [], reports: [] };
  new MutationObserver((records) => {
    for (const r of records) log.changes.push([count(r.oldValue), at()]);
    log.changes.push([count(lit.getAttribute("style")), at()]);
  }).observe(lit, { attributes: true, attributeFilter: ["style"], attributeOldValue: true });
  new MutationObserver(() => log.reports.push([bar.getAttribute("aria-valuenow"), lit.getBoundingClientRect().width]))
    .observe(bar, { attributes: true, attributeFilter: ["aria-valuenow"] });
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
    page.add_init_script(FRAMES_BY_TIMER)           # (a tick a frame, at most: a Mac too busy to give them never gets there)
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

    def report(f: float) -> float:
        """`f` (another whole per cent) reported, and the ticks the page showed as it had it, by its own account: by
        the time it's asked, a busy machine may have lit more."""
        jobs.update(job, overall=f)
        return page.wait_for_function("(now) => window.ticksSeen.reports.find(([was]) => was === now)",
                                      arg=str(round(f * 100))).json_value()[1]

    shows(0.1)                                      # a bar that comes shows how far it has got
    bar.evaluate(WATCH_TICKS)
    # Reports about a second apart, a tick or less each; then a jump of 4 ticks: spread over a third of the wait, not at
    # once.
    for f in (0.105, 0.11):
        page.wait_for_timeout(1000)
        jobs.update(job, overall=f)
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


@pytest.mark.looks("ui.tsx")
def test_a_report_drawn_with_a_tick_leaves_the_bar_a_tick_at_a_time_in_the_browser(server, page):
    """A report that has come but isn't drawn yet as a tick is lit is drawn with that tick (React draws the two
    together): the bar still goes on a tick at a time. (Two runs of steps went on side by side then, two ticks a
    frame, until it had caught up.) On a busy Mac a report can wait like that: here every one does, React's own
    messages to itself (how it puts off drawing) held 60 ms."""
    page.add_init_script("""{ const post = MessagePort.prototype.postMessage;
      MessagePort.prototype.postMessage = function (...a) { setTimeout(() => post.apply(this, a), 60); }; }""")
    jobs = live_jobs(server)
    job, _ = found(page, server)
    jobs.update(job, status="rendering", stage="render", overall=0.1)
    resize(page, 1320)
    page.goto(f"{server}#/rip/{job}")
    bar = page.get_by_role("progressbar", name="Files made")
    bar.evaluate(WATCH_TICKS)
    for f in (0.3, 0.4, 0.5, 0.6):                  # each while the bar catches up on the one before
        jobs.update(job, overall=f)
        page.wait_for_timeout(300)
    page.wait_for_function("(bar) => bar.getAttribute('aria-valuenow') === '60'", arg=bar.element_handle())
    n = round((bar.evaluate("b => b.firstElementChild.getBoundingClientRect().width") + 2) / 6)
    page.wait_for_function("n => window.ticksSeen.changes.at(-1)[0] === n", arg=ticks_lit(0.6, n))
    frames = [k for k, _ in page.evaluate("window.ticksSeen.frames")]
    rises = [(a, b) for a, b in zip(frames, frames[1:]) if a != b]
    assert len(rises) > 50 and all(b == a + 1 for a, b in rises), [r for r in rises if r[1] != r[0] + 1]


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
        page.get_by_role("button", name="Make 2 MP3s").click()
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
        expect(page.get_by_text("Stopped. No files were made.")).to_be_visible(timeout=10_000)
        got = page.locator("section", has=page.get_by_role("heading", name="Files", exact=True))
        expect(got.get_by_text("not made", exact=True)).to_have_count(2)
        expect(got.get_by_text("Made", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Make 2 MP3s")).to_be_visible()
        jobs.update(job, status="interrupted", error="Leadertape stopped while this was running.")
        page.reload()
        expect(page.get_by_text("0 of 2 were finished.", exact=False)).to_be_visible()
    finally:
        jobs.hold = lambda: False


def test_a_made_rip_stays_made_in_the_browser(server, page):
    """The success screen is shown once after a make: the rip opens to its review after that, and stays made
    whatever's changed (the files made are exports). Make MP3s from there, with nothing of the same names left,
    asks nothing."""
    from playwright.sync_api import expect
    plan_url = made(page, server)
    job = plan_url.split("/")[-2]
    # Seen once (once the page has said so: leaving before then, it'd be shown again), away and back, it's the
    # review, with the quiet line and the report.
    made_seen(page, server, job)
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
    page.get_by_role("button", name="Make 2 MP3s").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)
    expect(page.get_by_role("dialog", name="Replace files")).to_have_count(0)


def test_the_report_in_the_browser(server, page):
    """The report opens over the page, titled with the record: its keys, a click outside it, the download, and a phone's
    width."""
    from playwright.sync_api import expect
    made(page, server, tags={1: {"title": "Second (Edit)"}})
    # On Done, from the bar at the bottom. What went through unchecked is a plain note, with the way back to it.
    report = page.get_by_role("dialog", name="Report")
    title = page.get_by_text("2 things went through unchecked.", exact=True)
    expect(title).to_be_visible()
    expect(page.get_by_text("TEST EP wasn't looked up, so it is tagged from the tracklist alone. No cover.", exact=True)).to_be_visible()
    assert notice_look(title) == {"kind": "plain", "tape": False, "sign": None, "orange": 0}
    expect(page.get_by_role("button", name="Back to review")).to_have_count(1)                # the note's
    shoot(page, "3-done-a-note")
    opener = page.get_by_role("button", name="View report")
    opener.click()
    expect(report.get_by_role("heading", name="Tracks", exact=True)).to_be_visible()
    expect(report.get_by_text("TEST Artist – TEST EP", exact=True)).to_be_visible()
    assert page.evaluate("() => !document.activeElement.matches(':focus-visible')")     # a click's: no focus ring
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
    expect(report.get_by_text(f"From “{Path(RECORDING).name}” // MP3 · 320 kbps", exact=True)).to_be_visible()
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
        report.get_by_role("link", name="Save as Markdown").click()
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


def test_what_is_next_once_the_files_are_made_in_the_browser(server, page):
    """Done: with nothing left to check there's no note, and “Back to review” is in the bar. The folder's own name is whole,
    however long, where its path is cut short; and “Next record” opens New rip, with nothing in the field."""
    from playwright.sync_api import expect
    album = "Night Shift EP (The Extended Versions, With An Intro)"
    job, headers = found(page, server, tags={n: {"album": album} for n in (0, 1)})
    plan_url = f"{server}api/jobs/{job}/plan"
    assert page.request.post(f"{server}api/jobs/{job}/render", headers=headers).ok
    until(page, server, job, "done", timeout=120)
    checks = [c["id"] for c in page.request.get(plan_url).json()["checks"]]
    assert page.request.patch(plan_url, headers=headers, data={"dismiss": checks}).ok
    resize(page, 1100, 700)
    page.goto(f"{server}#/rip/{job}")
    folder = page.get_by_role("button", name=re.compile(re.escape(f"› out › TEST Artist - {album}") + "$"))
    expect(folder).to_be_visible()
    front, name = (folder.locator(f"xpath=span/span[{n}]") for n in (1, 2))
    assert front.evaluate("(e) => e.scrollWidth > e.clientWidth")                    # its front is cut short…
    expect(name).to_have_text(f"TEST Artist - {album}")
    assert name.evaluate("(e) => e.scrollWidth <= e.clientWidth")                    # …and its end isn't
    expect(page.get_by_text("went through unchecked", exact=False)).to_have_count(0)
    bar = page.get_by_role("button", name="Show files").locator("xpath=..")
    expect(bar.get_by_role("button")).to_have_text(["[View report]", "[Back to review]", "Next record →", "Show files"])
    shoot(page, "3-done-nothing-to-check")
    page.get_by_role("button", name="Next record").click()
    expect(page.get_by_role("heading", name="Record it now")).to_be_visible()
    expect(page.get_by_label("Release info")).to_have_value("")


def test_two_releases_have_a_folder_each_in_the_browser(server, page, monkeypatch):
    """A recording with two releases on it: Done lists both folders, and plays two files of one name. Its review's
    "Made" line has the folder they share, which shows them in the Finder with both selected. (And the success
    screen's flourish, not fixed here, is one of the known kinds.)"""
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
        expect(page.get_by_role("button", name=re.compile(rf"› out › TEST Artist - {album}$"))).to_be_visible()
    page.get_by_role("button", name="Show files").click()                         # the folder that holds them
    shown_in_finder(page, shown, ["TEST Artist - TEST EP, TEST Artist - TEST LP"])
    shown.clear()
    expect(files.get_by_role("listitem").last).to_contain_text("TEST Artist - TEST LP › TEST Artist - Same.mp3")
    play = files.get_by_role("listitem").last.get_by_role("button", name="Play “Same”")
    with page.expect_response(lambda r: "/files/" in r.url and "/peaks" not in r.url) as got:
        play.click()
    assert got.value.ok
    page.wait_for_function(f"() => ({ASKED})().length > 0")
    assert page.evaluate(ASKED)[0]["kind"] in FLOURISHES
    shoot(page, "f3-4-two-releases")
    page.get_by_role("button", name="Back to review").click()
    made_in = page.get_by_role("button", name=re.compile(r"› out$"))
    expect(made_in).to_have_attribute("aria-description", re.compile(r"^Show in Finder\n/.+/out$"))
    made_in.click()
    shown_in_finder(page, shown, ["TEST Artist - TEST EP, TEST Artist - TEST LP"])
    shoot(page, "f3-4-two-releases-made")


def test_replace_asks_again_if_another_file_appears(server, page):
    from playwright.sync_api import expect
    job = analysed(page, server).split("/")[-2]
    ((first,), (second,)), _ = would_write(live_jobs(server).plan_to_make(job))
    first.parent.mkdir(parents=True, exist_ok=True)
    first.write_bytes(b"original")
    page.get_by_role("button", name="Make 2 MP3s").click()
    ask = page.get_by_role("dialog", name="Replace file", exact=True)
    expect(ask.get_by_role("listitem")).to_have_text([first.name])
    second.write_bytes(b"new")
    ask.get_by_role("button", name="Replace", exact=True).click()
    again = page.get_by_role("dialog", name="Replace files", exact=True)
    expect(again.get_by_role("listitem")).to_have_text([first.name, second.name])
    assert first.read_bytes() == b"original" and second.read_bytes() == b"new"
    again.get_by_role("button", name="Replace", exact=True).click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=120_000)
