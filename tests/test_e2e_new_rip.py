"""New rip in the browser: a recording chosen, its release info typed, pasted or searched for, and a rip up to its tracks
being found. (The interface and recording are test_e2e_record.py's.)"""

import re
import shutil
import sys

import pytest

from leadertape.server.app import create_app

from conftest import make_recording, offline
from e2e import (AWAY, DARK_INK, INKS, LIGHT_INK, PAGE, RECORDING, WAITING_FOR_RIP, analysis_held, at_rest, choose, cursor,
                 files_box, found, held_at, in_review, live_jobs, notice_look, resize, serve, shoot, starting_rip, tail_at, until,
                 until_idle, until_true)


def test_rip_in_the_browser(server, tmp_path, page):
    """The whole way, by clicking: a recording ripped, its release info given, ID tracks, Make MP3s, the MP3s made.
    The tests after this one go through each part in detail, each starting where it needs to (got to by the API)."""
    from playwright.sync_api import expect
    page.goto(server)
    with starting_rip(page):
        choose(page, tmp_path / "inbox" / RECORDING)              # (already in the Recordings folder: that one is used)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/tracklist") and r.request.method == "PUT"):
        page.get_by_label("Release info").fill(PAGE)
    page.get_by_role("button", name="ID tracks", exact=True).click()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    # The release's track that isn't on the recording is listed under it too, as not recorded.
    missing = page.locator('[data-tip^="Not on the recording"]')
    expect(missing).to_have_count(1)
    expect(missing).to_contain_text(re.compile(r"Longer One.*2:40.*not on the recording"))
    box = missing.bounding_box()
    x = box["x"] + box["width"] * 0.6
    page.mouse.move(x, box["y"] + box["height"] / 2)
    expect(page.get_by_role("tooltip")).to_have_text("Not on the recording, so there's nothing to make")
    assert abs(tail_at(page) - x) <= 2                          # under the pointer, not at the row's start
    page.mouse.move(*AWAY)
    page.get_by_role("button", name="Make 2 MP3s").click()
    expect(files_box(page).get_by_text("TEST Artist - First.mp3")).to_be_visible(timeout=120_000)
    # Where they are is the way there: the folder, not a "Show in Finder" button.
    expect(page.get_by_role("button", name=re.compile(r"› out › TEST Artist - TEST EP$"))).to_be_visible()
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)


@pytest.mark.looks("Home.tsx")
def test_choose_a_file_stays_put_as_the_recordings_folder_appears_in_the_browser(server, tmp_path, page):
    """The folder's path can take several lines. A click already started must still open the file dialog."""
    from playwright.sync_api import expect
    settings = page.request.get(server + "api/settings").json()
    folder = tmp_path / ("A long folder name " * 10 + "for recordings")
    settings["recordings_folder"] = str(folder)
    held = []
    page.route("**/api/settings", held.append)
    page.goto(server)
    button = page.get_by_role("button", name="Choose a file")
    expect(page.get_by_text("The file is copied into the folder for recordings.")).to_be_visible()
    page.evaluate("document.fonts.ready")
    box = at_rest(button)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    pressed = at_rest(button)
    assert held
    for route in held:
        route.fulfill(json=settings)
    page.unroute("**/api/settings")
    expect(page.get_by_text(" › ".join(folder.parts[1:]))).to_be_visible()
    assert at_rest(button)["y"] == pressed["y"]
    with page.expect_file_chooser() as dialog:
        page.mouse.up()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/jobs")) as made:
        dialog.value.set_files(tmp_path / "inbox" / RECORDING)
    assert made.value.ok, made.value.text()
    expect(page).to_have_url(re.compile(r"#/rip/"))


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
    expect(page.get_by_text(f"The file is copied into {in_words}.")).to_be_visible()
    shoot(page, "f2-1-new-rip")
    page.get_by_label("Release info").fill(PAGE)
    choose(page, dropped)
    expect(in_review(page)).to_be_visible(timeout=60_000)
    assert (recordings / dropped.name).read_bytes() == dropped.read_bytes() and dropped.exists()

    page.locator("#output").get_by_role("button", name="Output").click()
    page.get_by_role("switch", name="Cue sheet beside the recording").click()
    expect(page.locator("#output").get_by_role("button", name="Output")).to_have_text("OutputMP3 · 320 kbps + cue sheet")
    shoot(page, "f2-2-cue-sheet")
    page.get_by_role("button", name="Make 2 MP3s").click()
    expect(files_box(page).get_by_text("TEST Artist - First.mp3")).to_be_visible(timeout=120_000)
    expect(files_box(page).get_by_role("paragraph").filter(has_text="Cue sheet in")).to_have_text(f"Cue sheet in {in_words}")
    shoot(page, "f2-3-done")
    assert sorted(p.name for p in recordings.iterdir()) == sorted(
        [RECORDING, dropped.name, "TEST side A.cue", "TEST side A - splits.json"])
    assert not list((tmp_path / "out").rglob("*.flac"))

    found(page, server)                                              # a rip of the one there already
    page.goto(server + "#/rips")
    rips = page.get_by_role("list", name="Rips").get_by_role("listitem")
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
    """New rip: the recording (made now, or a file), its release info, for either, and what the rip will make. What the box
    reads from a .txt chosen, what it can't read, and its guide."""
    from playwright.sync_api import expect
    page.goto(server)

    # New rip: Record, or a file; then the release info. Empty, the box says what else it takes.
    expect(page.get_by_role("heading", name="Record it now", exact=True)).to_be_visible()
    expect(page.get_by_text("Press “Record”, then drop the needle.", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Use a file", exact=True)).to_be_visible()
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    expect(page.get_by_text("Drop a recording here")).to_be_visible()
    expect(page.get_by_text("WAV, AIFF, FLAC or MP3, one at a time")).to_be_visible()
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    expect(page.get_by_text("now, while it records, or after", exact=True)).to_be_visible()
    # (No Discogs here, as it can't be read without a key.)
    other_ways = page.get_by_text("Or paste a MusicBrainz or Bandcamp link, or type the tracks, one a line.", exact=True)
    expect(other_ways).to_be_visible()
    makes = page.get_by_role("region", name="This rip will make")
    for what, value in (("Audio Format", "MP3, 320 kbps"), ("Cleanup", "Off"), ("Volume", "Peak −1 dB")):
        expect(makes.get_by_role("combobox", name=what)).to_have_text(what + value)
    expect(makes.get_by_text(re.compile(r"^.+ › out$"))).to_be_visible()                          # the folder, to read
    expect(makes.get_by_role("combobox")).to_have_count(3)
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
    expect(other_ways).to_be_hidden()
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

    # By "type the tracks", the guide to what Leadertape reads, in a modal over the page.
    box.fill("")
    page.get_by_role("button", name="How to type them").click()
    guide = page.get_by_role("dialog", name="Release Info input")
    expect(guide.get_by_role("heading", name="Lines you can add")).to_be_visible()
    expect(guide.get_by_text("Tracks: A1, B2")).to_be_visible()
    shoot(page, "1b2-home-tracklist-guide")
    page.keyboard.press("Escape")
    expect(guide).to_be_hidden()
    expect(page.get_by_role("button", name="How to type them")).to_be_focused()


@pytest.mark.cold_cache
def test_a_rip_with_no_tracklist_asks_what_it_was_in_the_browser(server, tmp_path, page, monkeypatch):
    """Ripped with the box empty, the rip asks for its tracklist, keeps it as it's typed, and finds the tracks.
    (Its cache starts empty, so that ID'ing is there to be seen.)"""
    from playwright.sync_api import expect
    page.goto(server)
    # A recording ripped with the box empty is a rip at once, asking what it was.
    with starting_rip(page):
        choose(page, tmp_path / "inbox" / RECORDING)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(page.get_by_role("heading", name="Release info", exact=True)).to_be_visible()
    recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent").get_by_role("listitem")
    expect(recent).to_contain_text("1 min recorded")
    expect(recent).to_contain_text("Needs release info")
    stages = page.get_by_role("list", name="Stages")
    expect(stages.locator("[aria-current=step]")).to_have_text("Release info")
    expect(stages).not_to_contain_text("Record")                 # not recorded here
    expect(page.get_by_test_id("rip-bar").get_by_text("1:01 recorded", exact=True)).to_be_visible()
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
    expect(page.get_by_text("Pick the release first.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Start again")).to_have_count(0)      # not recorded here: Delete instead
    expect(page.get_by_role("button", name="Delete rip")).to_be_visible()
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
    # The album: then who it's by is still to be typed, and the caret's where it goes.
    page.get_by_role("button", name="The album").click()
    expect(box).to_have_value("Artist: \nAlbum: TEST Name\nA1 First 0:35\nB1 Second 0:20")
    expect(box).to_be_focused()
    expect(page.get_by_text("Type the artist after “Artist:”.")).to_be_visible()
    page.keyboard.type("TEST Artist")
    expect(box).to_have_value("Artist: TEST Artist\nAlbum: TEST Name\nA1 First 0:35\nB1 Second 0:20")
    expect(page.get_by_text("read as 2 tracks", exact=True)).to_be_visible()
    expect(find).to_be_enabled()
    # What "ID tracks" does is in its balloon.
    expect(find.locator("..")).to_have_attribute("aria-description", "Works out where each track starts and ends, and names the files")
    box.fill("TEST Name\nA1 First 0:35\nB1 Second 0:20")
    expect(question).to_be_visible()
    shoot(page, "1c2-release-info-asks")
    page.get_by_role("button", name="The artist").click()
    expect(box).to_have_value("Artist: TEST Name\nA1 First 0:35\nB1 Second 0:20")
    expect(question).to_be_hidden()
    expect(page.get_by_text("read as 2 tracks", exact=True)).to_be_visible()
    url = f"{server}api/jobs/{page.url.split('/')[-1]}/tracklist"
    with page.expect_response(lambda r: r.url == url and r.request.method == "PUT"
                              and r.request.post_data_json.get("text") == PAGE) as saved:
        box.fill(PAGE)                                            # saved a moment after it's typed
    assert saved.value.ok, saved.value.text()
    expect(find).to_be_enabled()
    shoot(page, "1c-what-was-it")
    page.reload()                                                 # kept on the rip as it's typed
    expect(page.get_by_label("Release info")).to_have_value(PAGE)
    go_on = analysis_held(monkeypatch)
    page.get_by_role("button", name="ID tracks", exact=True).click()

    expect(page.get_by_text("Reading the release info")).to_be_visible()
    go_on.set()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    expect(page.get_by_text("TEST Artist – TEST EP").first).to_be_visible()
    shoot(page, "2-review")


def test_an_earlier_read_cant_clear_the_release_info_just_saved_in_the_browser(server, page):
    """An empty tracklist asked for before the edit arrives after the save. A later edit elsewhere still shows."""
    from playwright.sync_api import expect
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    headers = {"x-leadertape-token": token}
    made = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING})
    assert made.ok, made.text()
    job = made.json()["id"]
    url = f"{server}api/jobs/{job}/tracklist"
    page.goto(f"{server}#/rip/{job}")
    box = page.get_by_label("Release info")
    expect(box).to_be_editable()
    find = page.get_by_role("button", name="ID tracks", exact=True)
    expect(find).to_be_disabled()
    held = []

    def hold_read(route):
        if route.request.method == "GET":
            held.append(route)
            page.evaluate("window.readHeld = true")
        else:
            route.continue_()

    page.route(url, hold_read)
    poll = "document.dispatchEvent(new Event('visibilitychange'))"
    page.evaluate(poll)
    page.wait_for_function("window.readHeld")
    old = held[0].fetch()
    assert old.ok and not old.json()["text"]
    with page.expect_response(lambda r: r.url == url and r.request.method == "PUT") as saved:
        box.fill(PAGE)
    assert saved.value.ok, saved.value.text()
    expect(find).to_be_enabled()
    with page.expect_response(url) as read:
        held[0].fulfill(response=old)
    read.value.finished()
    at_rest(box)
    assert box.input_value() == PAGE and find.is_enabled()

    later = PAGE.replace("TEST EP", "TEST LP")
    edited = page.request.put(url, headers=headers, data={"text": later})
    assert edited.ok, edited.text()
    page.unroute(url)
    page.evaluate(poll)
    expect(box).to_have_value(later)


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
        recent = page.get_by_role("navigation", name="Sidebar").get_by_role("list", name="Recent").get_by_role("listitem")
        expect(recent.filter(has_text="Waiting")).to_have_count(1)
        expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
        # Held up by the recording, and why.
        expect(page.get_by_text("Waiting for the recording to stop", exact=True)).to_be_visible()
        expect(page.get_by_text("Nothing else runs while a record plays. “ID tracks” starts by itself when the "
                                "recording stops.", exact=True)).to_be_visible()
        expect(page.get_by_text(WAITING_FOR_RIP)).to_have_count(0)
        shoot(page, "1d-waiting")
        page.get_by_role("button", name="Cancel").click()
        expect(recent.filter(has=page.get_by_text("Recorded", exact=True))).to_have_count(1)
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
        title = page.get_by_text(WAITING_FOR_RIP, exact=True)
        expect(title).to_be_visible()
        expect(page.get_by_text("Another rip is having its tracks ID'd. This starts by itself when it's done.", exact=True)).to_be_visible()
        assert notice_look(title) == {"kind": "plain", "tape": False, "sign": None, "orange": 0}
        expect(page.get_by_text("Waiting for the recording to stop")).to_have_count(0)
        shoot(page, "1d2-waiting-for-the-rip-before")
        # One more behind it isn't next.
        shutil.copy(tmp_path / "inbox" / RECORDING, tmp_path / "inbox" / "TEST third.aif")
        r = page.request.post(server + "api/jobs", headers=headers,
                              data={"recording": "TEST third.aif", "tracklist_text": PAGE})
        assert r.ok, r.text()
        page.goto(f"{server}#/rip/{r.json()['id']}")
        expect(page.get_by_text("In line.", exact=True)).to_be_visible()
        expect(page.get_by_text("Another rip is having its tracks ID'd, and 1 more rip is waiting before this one. "
                                "This starts by itself after them.", exact=True)).to_be_visible()
        page.goto(f"{server}#/rip/{job}")
        expect(title).to_be_visible()
        go_on.set()
        expect(page.get_by_text(WAITING_FOR_RIP)).to_be_hidden(timeout=60_000)
        until(page, server, job, "review", timeout=60)
    finally:
        go_on.set()


SAID = """() => {
    window.said = [];
    const note = () => {
        const now = document.querySelector('[role=status].font-bold')?.textContent;
        if (now && now !== window.said.at(-1)) window.said.push(now);
        if (document.querySelector('[data-testid=crossing]')) window.crossed = true;
    };
    new MutationObserver(note).observe(document, { subtree: true, childList: true, characterData: true });
}"""


def found_tracks(page):
    """The flags over the waveform, each its words, and where it starts and ends across the box, 0 to 1."""
    return page.get_by_role("list", name="Tracks found").evaluate("""(list) => {
        const box = list.getBoundingClientRect();
        return [...list.children].map((li) => {
            const r = li.getBoundingClientRect();
            return [li.textContent, (r.left - box.left) / box.width, (r.right - box.left) / box.width];
        });
    }""")


@pytest.mark.cold_cache
def test_tracks_land_on_the_waveform_in_the_browser(server, page, monkeypatch):
    """While a rip's tracks are ID'd, its page says what's being done and shows no track before it's found. Once they
    are, each lands on the waveform where the review will have it. The steps are folded away. Opened again, the page has
    them there already; and it goes on to the review by itself."""
    from playwright.sync_api import expect
    from leadertape.rip import checking
    from leadertape.sound import track_edges
    finding = held_at(monkeypatch, track_edges, "find_segments")
    checking_ = held_at(monkeypatch, checking, "recording_checks")
    page.add_init_script(f"({SAID})()")
    try:
        headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]}
        r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text": PAGE})
        assert r.ok, r.text()
        job = r.json()["id"]
        page.goto(f"{server}#/rip/{job}")
        box = page.locator("section", has=page.get_by_role("heading", name="ID'ing tracks", exact=True))
        line = box.get_by_role("status")
        expect(line).to_have_text("Finding where each track starts and ends", timeout=20_000)
        flags = box.get_by_role("list", name="Tracks found").get_by_role("listitem")
        expect(flags).to_have_count(0)
        expect(box.get_by_test_id("crossing")).to_have_count(1)
        # The steps: folded, with what each found.
        steps = box.get_by_role("list", name="Steps").get_by_role("listitem")
        expect(steps).to_have_count(0)
        box.get_by_role("button", name="Show the steps").click()
        expect(steps).to_have_text([re.compile("^Reading the release info"), re.compile("^Finding the release"),
                                    "Reading the recording1:01, 48 kHz",
                                    re.compile("^Finding where each track starts and ends2 of 3 tracks are on the recording"),
                                    "Checking the recording"])
        assert [s.get_attribute("data-state") for s in steps.all()] == ["done", "done", "done", "current", "pending"]
        box.get_by_role("button", name="Show details").click()
        expect(box.get_by_text("Checksumming the recording…")).to_be_visible()
        shoot(page, "1f-iding-steps")
        box.get_by_role("button", name="Hide the steps").click()
        expect(steps).to_have_count(0)
        # The recording plays meanwhile, in place of the crossing line.
        with page.expect_response(lambda r: "/audio?" in r.url and r.ok):
            box.get_by_role("button", name="Play").click()
        expect(box.get_by_role("button", name="Pause")).to_be_visible(timeout=15_000)
        expect(box.get_by_test_id("crossing")).to_be_hidden()
        box.get_by_role("button", name="Pause").click()
        assert not [s for s in page.evaluate("said") if "found" in s]                 # nothing found, nothing said to be

        finding.set()
        expect(line).to_have_text("2 of 2 tracks found", timeout=20_000)
        said = page.evaluate("said")
        assert said[-1] == "2 of 2 tracks found" and "0 of 2 tracks found" in said        # they landed, one after another
        expect(flags).to_have_text(["01 First", "02 Second"])
        expect(box.get_by_test_id("crossing")).to_have_count(0)
        shoot(page, "1g-tracks-found")
        box.get_by_role("button", name="Show the steps").click()
        box.get_by_role("button", name="Show details").click()
        expect(box.get_by_text(re.compile(r"First 0:0\d\.\d to 0:\d\d\.\d"))).to_be_visible()
        # Opened again: folded, and the tracks simply there.
        page.reload()
        expect(line).to_have_text("2 of 2 tracks found")
        assert page.evaluate("said") == ["2 of 2 tracks found"]
        expect(steps).to_have_count(0)
        at = found_tracks(page)
        checking_.set()
        expect(in_review(page)).to_be_visible(timeout=60_000)
        plan = page.request.get(f"{server}api/jobs/{job}/plan").json()
        wanted = [(t["starts_at"] / plan["duration"], t["ends_at"] / plan["duration"]) for t in plan["tracks"]]
        for (_, start, end), (a, b) in zip(at, wanted, strict=True):
            assert start == pytest.approx(a, abs=0.003) and end == pytest.approx(b, abs=0.003)
    finally:
        finding.set()
        checking_.set()


@pytest.mark.cold_cache
def test_tracks_found_without_motion_in_the_browser(server, page, monkeypatch):
    """Asked for less motion, no line crosses the waveform, and the tracks are all there as soon as they're found."""
    from playwright.sync_api import expect
    from leadertape.rip import checking
    from leadertape.sound import track_edges
    finding = held_at(monkeypatch, track_edges, "find_segments")
    checking_ = held_at(monkeypatch, checking, "recording_checks")
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(f"({SAID})()")
    try:
        headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]}
        r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text": PAGE})
        page.goto(f"{server}#/rip/{r.json()['id']}")
        line = page.get_by_role("main").get_by_role("status")
        expect(line).to_have_text("Finding where each track starts and ends", timeout=20_000)
        expect(page.get_by_test_id("crossing")).to_be_hidden()
        finding.set()
        expect(line).to_have_text("2 of 2 tracks found", timeout=20_000)
        assert not [s for s in page.evaluate("said") if re.match("[01] of 2", s)]
        expect(page.get_by_role("list", name="Tracks found").locator("li").first).to_have_css("animation-name", "none")
    finally:
        finding.set()
        checking_.set()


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


# --- searching for the release from the release info box (issue #31) ----------------------------------------------

def test_pressings_that_look_alike_are_told_apart_or_are_one_row_in_the_browser(server, page):
    """A catalog can list an album's pressings with the same label, catalogue number, year and country: each row
    leaves out the format words every pressing of the album shares (Album) and those of nearly every LP (33 ⅓ RPM,
    Stereo), so what tells them apart (Clear) shows, in a column of its own beside the size (12"). Pressings that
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
    expect(album.get_by_text("Night Shift // Halden Ross // Ferric", exact=True)).to_be_visible()
    assert [r.get_by_role("button").inner_text().split("\n") for r in rows.all()] == [
        ["FER001", words, f"{year} · UK", 'Vinyl, 12"', "Select"]
        for words, year in (("Test Pressing", "2007"), ("Misprint, Repress", "2007"),
                            ("Clear, Limited Edition, Numbered, Reissue, Repress", "2020"))]
    for words in ("Album", "33 ⅓ RPM", "Stereo"):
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
    expect(page.get_by_role("button", name="Change")).to_be_visible(timeout=1000)
    expect(page.get_by_text("Ferric Records // FER004 // 2019")).to_be_visible(timeout=1000)
    page.wait_for_timeout(2500)                  # (its link read meanwhile)
    expect(page.get_by_text("Ferric Records // FER004 // 2019")).to_be_visible()
    assert page.evaluate("window.said") is False


def drag_corner(page, box, by):
    at = box.bounding_box()
    x, y = at["x"] + at["width"] - 3, at["y"] + at["height"] - 3
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + by, steps=10)
    page.mouse.up()


def has_resize_corner(page):
    """Probe a plain textarea, independent of the app. Linux WebKit can lack a native resize handle."""
    page.set_content('<textarea style="resize:vertical;height:40px"></textarea>')
    box = page.locator("textarea")
    before = box.bounding_box()["height"]
    drag_corner(page, box, 60)
    return box.bounding_box()["height"] > before


def test_the_release_info_box_is_dragged_no_shorter_than_one_line_in_the_browser(server, page, browser_session, new_context):
    """The box's corner dragged up as far as it goes, empty or with three lines in it: it stays a line tall at least,
    as it is empty, and dragged down again it grows."""
    if sys.platform == "linux" and page.context.browser.browser_type.name == "webkit" and not has_resize_corner(page):
        # Check the actual field's CSS constraints in WebKit too. The gesture itself must
        # still work in a browser with a handle. Never fall back on failure in the app.
        check_release_box(server, page, native=False)
        page.close()
        chromium = browser_session.chromium.launch(executable_path=shutil.which("chromium"))
        page = new_context(using=chromium, viewport={"width": 1200, "height": 900}).new_page()
    check_release_box(server, page, native=True)


def check_release_box(server, page, *, native):
    from playwright.sync_api import expect
    page.goto(server)
    # (The interface, once it's listed, makes the box above taller, and moves this one down.)
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    box = page.get_by_label("Release info")
    expect(box).to_have_css("resize", "vertical")
    one = at_rest(box)["height"]
    line = box.evaluate("b => parseFloat(getComputedStyle(b).lineHeight)")

    def resize_by(by):
        if native:
            drag_corner(page, box, by)
        else:
            box.evaluate("(b, dy) => b.style.height = Math.max(0, b.offsetHeight + dy) + 'px'", by)
        return box.bounding_box()["height"]

    assert resize_by(3 * line) > one + 2 * line
    assert abs(resize_by(-6 * line) - one) < 1
    box.fill("one\ntwo\nthree")
    assert abs(resize_by(-6 * line) - one) < 1
    assert box.evaluate("b => b.scrollHeight > b.clientHeight")    # (the rest scrolls)


def test_searching_for_the_release_on_new_rip_in_the_browser(search_server, page):
    """One line that isn't a link is a search, asked a second after typing stops: the pressings found, by album, both
    catalogs' in one list; a pick takes the box's place, and "Change" brings the results back, asking nothing. A typed list shows the release ID tracks will look up, and another can be picked for it."""
    from playwright.sync_api import expect
    from test_search import EP, TEST_PRESSING
    server, ferric, brainz = search_server
    page.goto(server)
    box = page.get_by_label("Release info")
    expect(box).to_have_attribute("placeholder", "Artist and album, or the catalogue number")
    # A search box: one line at first, growing with what's typed to 6 lines at most, then scrolling.
    one = box.bounding_box()["height"]
    line = box.evaluate("b => parseFloat(getComputedStyle(b).lineHeight)")
    lines = lambda: (box.bounding_box()["height"] - one) / line + 1           # noqa: E731  (how many lines it shows)
    assert one < 2 * line
    # The magnifier, centred on it. (Both measured at once: the page moves as the interface is found, above.)
    middle = "(el) => { const r = el.getBoundingClientRect(); return r.top + r.height / 2; }"
    assert abs(box.evaluate(f"(box) => ({middle})(document.querySelector('[data-icon=search]')) - ({middle})(box)")) < 1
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
    # An album found as one pressing is one row, under the album's title, artist and label as the others are.
    expect(remixes.get_by_text("Night Shift (Remixes) // Halden Ross // Ferric Records", exact=True)).to_be_visible()
    expect(remixes.get_by_role("listitem")).to_have_count(1)
    expect(remixes.get_by_role("button")).to_contain_text("FER007")
    # The same pressing in both catalogs is one row, credited to both, and first (on the same year, before one
    # catalog's alone); vinyl first, so the CD only MusicBrainz has is last.
    rows = ep.get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(rows.nth(0).get_by_text("FER004", exact=True)).to_be_visible()
    expect(rows.nth(1).get_by_text("FER004TP", exact=True)).to_be_visible()
    expect(rows.nth(0)).to_contain_text("2 tracks")
    expect(rows.nth(2).get_by_text("FER004CD", exact=True)).to_be_visible()
    # Where it's all from, "Data provided by Discogs and MusicBrainz", said once at its head, linked: not on each row,
    # which is a button from end to end.
    credit = page.get_by_text("Data provided by Discogs and MusicBrainz", exact=True)
    expect(credit).to_have_count(1)
    expect(credit.get_by_role("link")).to_have_text(["Data provided by Discogs", "MusicBrainz"])
    assert credit.bounding_box()["y"] < ep.bounding_box()["y"]
    expect(ep.get_by_role("link")).to_have_count(0)
    row, button = rows.nth(0).bounding_box(), rows.nth(0).get_by_role("button").bounding_box()
    assert button["width"] == row["width"]
    # A row is picked by a click anywhere on it: the pointing hand says so, over all of it, and its Select turns over.
    select = rows.nth(0).get_by_text("Select", exact=True)
    page.mouse.move(*AWAY)
    off = select.evaluate("(s) => getComputedStyle(s).backgroundColor")
    page.mouse.move(row["x"] + row["width"] / 2, row["y"] + row["height"] / 2)
    page.wait_for_function("([s, off]) => getComputedStyle(s).backgroundColor !== off", arg=[select.element_handle(), off])
    assert cursor(rows.nth(0).get_by_role("button")) == "pointer"
    assert cursor(remixes.get_by_role("button")) == "pointer"
    box.evaluate("(el) => el.scrollIntoView()")                 # (for the screenshots)
    shoot(page, "31-search-results")

    # A pick, by a click on the middle of its row: the pressing picked, where the box was, with its own pages at the
    # catalogs, and how much there is on it, once it's been read. (Where the row is now: the page has scrolled since.)
    row = rows.nth(0).bounding_box()
    page.mouse.click(row["x"] + row["width"] / 2, row["y"] + row["height"] / 2)
    info = page.get_by_role("heading", name="Release info", exact=True).locator("xpath=ancestor::section[1]")
    expect(info.get_by_text("Ferric Records // FER004 // 2019 // Data provided by Discogs and MusicBrainz")).to_be_visible()
    expect(box).to_have_count(0)
    expect(info.get_by_role("link", name="Data provided by Discogs")).to_have_attribute("href", EP)
    expect(info.get_by_role("link", name="MusicBrainz")).to_have_attribute(
        "href", "https://musicbrainz.org/release/00000000-0000-0000-0000-000000000004")
    expect(info.get_by_text("2 tracks, 0:55", exact=True)).to_be_visible()
    expect(page.get_by_text("now, while it records, or after")).to_have_count(0)
    shoot(page, "31-search-picked")
    change = info.get_by_role("button", name="Change")
    change.click()
    expect(box).to_have_value("halden ross night shift")
    expect(found).to_be_visible()
    page.wait_for_timeout(1500)                                  # (a search would have been asked by now)
    assert ferric.asked == ["halden ross night shift"]
    # With the keyboard: Return on the row, and it's read once, however often it's picked.
    rows.nth(1).get_by_role("button").focus()
    page.keyboard.press("Enter")
    expect(info.get_by_text("Ferric Records // FER004TP // 2019")).to_be_visible()
    expect(info.get_by_text("1 track, 0:56", exact=True)).to_be_visible()
    change.click()
    rows.nth(1).get_by_role("button").click()
    expect(info.get_by_text("1 track, 0:56", exact=True)).to_be_visible()
    assert ferric.read_links.count(TEST_PRESSING) == 1
    change.click()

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


def test_none_of_the_releases_found_for_a_typed_list_in_the_browser(search_server, page):
    """"None of these", after the others found, has the list used as it's typed: nothing of a release with a similar name is
    borrowed. "Look it up after all" is the way back."""
    from playwright.sync_api import expect
    server, ferric, _ = search_server
    typed = "Halden Ross – Night Shift EP\nA1  Test Cut 0:35\nA2  Test Dub 0:20"
    page.goto(server)
    box = page.get_by_label("Release info", exact=True)
    box.fill(typed)
    others = page.get_by_role("button", name=re.compile(r"Not this one\?"))
    others.click()
    expect(page.get_by_role("region", name="Night Shift EP // Halden Ross").get_by_role("listitem")).to_have_count(3)
    none = page.get_by_role("button", name="None of these")
    expect(none).to_contain_text("Use the list as typed, and look nothing up.")
    none.scroll_into_view_if_needed()
    shoot(page, "new-rip-none-of-these")
    none.click()
    expect(page.get_by_text(re.compile("^ID tracks will use // your list as typed$", re.I))).to_be_visible()
    expect(page.get_by_text("No lookup: the titles, order and lengths are the ones you typed. No cover, year or label is borrowed "
                            "from a release with a similar name.")).to_be_visible()
    expect(page.get_by_role("list", name="Tracks").get_by_role("listitem")).to_have_count(2)
    expect(page.get_by_text("Ferric Records // FER004 // 2019")).to_have_count(0)
    as_typed = "Halden Ross – Night Shift EP\nLookup: none\nA1  Test Cut 0:35\nA2  Test Dub 0:20"
    expect(box).to_have_value(as_typed)
    shoot(page, "new-rip-as-typed")
    page.get_by_role("button", name="Look it up after all").click()
    expect(box).to_have_value(typed)
    expect(others).to_be_visible()

    looked_up = ferric.found
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING, "tracklist_text": as_typed})
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    plan = page.request.get(f"{server}api/jobs/{job}/plan").json()
    [rel] = plan["releases"]
    assert ([rel[k] for k in ("artist", "album", "year", "genre", "label", "art_url")], [t["title"] for t in plan["tracks"]]) == (
        ["Halden Ross", "Night Shift EP", "", "", None, None], ["Test Cut", "Test Dub"])
    assert not [c for c in plan["checks"] if c["kind"] in ("release", "art")] and ferric.found == looked_up


def test_a_record_that_isnt_released_in_the_browser(white_label_server, page):
    """From a recording to its tracks without typing a thing: Not released, on New rip or on the rip's page, with how many
    tracks there are if it's known, and ID tracks. The rip doesn't ask for release info any more, and no catalog is asked
    for anything (white_label_server)."""
    from playwright.sync_api import expect
    server, _ = white_label_server
    page.set_viewport_size({"width": 1320, "height": 840})
    page.goto(server)
    box = page.get_by_label("Release info", exact=True)
    not_released = page.get_by_role("button", name="Not released", exact=True)
    expect(page.get_by_text("No release // A white label, a dubplate, a test pressing, your own cut, a mix: nothing to look up or type.")).to_be_visible()
    shoot(page, "new-rip-no-release")
    box.fill("test")
    expect(not_released).to_have_count(0)                       # (only under an empty box)
    box.fill("")
    not_released.click()
    card = page.get_by_role("group", name="Not released")
    expect(card).to_contain_text("ID tracks finds the tracks from the gaps in the recording, and names each by where it is on the record: "
                                 "A1, A2, B1… You can title them in the review.")
    expect(card).to_contain_text("Left empty, ID tracks works out how many tracks there are from the gaps.")
    expect(box).to_have_count(0)
    many, more, fewer = (card.get_by_label(f"How many tracks?{x}", exact=True) for x in ("", ": one more", ": one fewer"))
    expect(many).to_have_value("")
    expect(fewer).to_be_disabled()
    more.click()
    expect(card).to_contain_text("ID tracks looks for 1 track.")
    more.click()
    expect(many).to_have_value("2")
    many.fill("12")
    expect(card).to_contain_text("ID tracks looks for 12 tracks.")
    shoot(page, "new-rip-not-released")
    many.fill("")
    expect(card).to_contain_text("Left empty,")
    # The ways back: to the search; and to typing the tracks, which is a list from its first line.
    card.get_by_role("button", name="Back to the search").click()
    expect(box).to_have_value("")
    expect(box).to_be_focused()
    not_released.click()
    card.get_by_role("button", name="Type it").click()
    expect(box).to_be_focused()
    page.keyboard.type("TEST Artist - TEST Dub")
    expect(page.get_by_role("list", name="Tracks").get_by_role("listitem")).to_have_text(["TEST Artist – TEST Dub"])
    box.fill("")

    # A rip with none yet, given it on its own page.
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING})
    job = r.json()["id"]
    page.goto(f"{server}#/rip/{job}")
    find = page.get_by_role("button", name="ID tracks", exact=True)
    needs = page.get_by_text("Pick the release first.", exact=True)
    expect(needs).to_be_visible()
    expect(find).to_be_disabled()
    not_released.click()
    expect(needs).to_have_count(0)
    many.fill("4")
    expect(find).to_be_enabled()
    until_true(lambda: page.request.get(f"{server}api/jobs/{job}/tracklist").json()["text"] == "Lookup: none\nCount: 4\n")
    page.reload()                                               # (it's kept, as any release info is)
    expect(many).to_have_value("4")
    shoot(page, "rip-not-released")
    page.goto(server + "#/rips")
    expect(page.get_by_role("main").get_by_role("button", name=re.compile("^ID tracks: "))).to_be_visible()
    expect(page.get_by_text(re.compile("^(Needs|Add) release info"))).to_have_count(0)
    page.goto(f"{server}#/rip/{job}")
    find.click()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    expect(page.get_by_role("button", name=re.compile(r"^Track (A1|A2|B1|B2): \1\b"))).to_have_count(4)


def test_a_pick_stays_as_it_is_in_the_box_on_a_rip_in_the_browser(search_server, page):
    """The rip's release info is asked for again every 5 s (another window's change shows), and the server keeps it as
    a file, ending in a newline: a pick stays the pick, not a box with a link in it a moment later, and a change from
    elsewhere still shows."""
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
    card = page.get_by_text("Ferric Records // FER004 // 2019")
    expect(card).to_be_visible()
    at = at_rest(card)
    kept = lambda: page.request.get(f"{server}api/jobs/{job}/tracklist").json()["text"]                    # noqa: E731
    page.wait_for_timeout(7_000)                                  # past the next time it's asked for
    assert kept().strip() == link
    expect(card).to_be_visible()
    expect(box).to_have_count(0)
    assert card.bounding_box()["y"] == at["y"]
    # Changed elsewhere (another window): it shows here.
    r = page.request.put(f"{server}api/jobs/{job}/tracklist", headers={"x-leadertape-token": token},
                         data={"text": "Halden Ross – Night Shift EP\nA1. First 1:00\nA2. Second 1:00"})
    assert r.ok, r.text()
    expect(box).to_have_value(re.compile(r"^Halden Ross – Night Shift EP\nA1\. First 1:00\nA2\. Second 1:00\n?$"), timeout=10_000)


def test_a_pick_is_checked_against_the_recording_in_the_browser(search_server, page):
    """On a rip whose recording is in, the release picked is checked against it, and one line says whether it fits, with
    a sign: one that doesn't names a pressing that does, with a button that picks it, and holds "ID tracks" until
    another is picked or it's kept. Opened again, the page still has the release and the answer."""
    from playwright.sync_api import expect
    from test_search import EP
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
    warning = page.get_by_text("This doesn't fit your recording", exact=True)
    sign = page.locator("[data-fit] [data-sign]")
    expect(warning).to_be_visible(timeout=20_000)
    expect(sign).to_have_attribute("data-sign", "look")
    expect(page.get_by_text("It lists 1 track. FER004, which fits, lists 2.", exact=True)).to_be_visible()
    find = page.get_by_role("button", name="ID tracks", exact=True)
    expect(find).to_be_disabled()
    expect(page.get_by_text("Pick one that fits, or keep this one.", exact=True)).to_be_visible()
    shoot(page, "31-check-warning")
    # The pressing that fits, in one press: picked, checked, and "ID tracks" is on.
    page.get_by_role("button", name="Use FER004 instead").click()
    expect(page.get_by_text("This fits your recording", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("Both of its tracks end at a gap in the music.", exact=True)).to_be_visible()
    expect(sign).to_have_attribute("data-sign", "right")
    expect(warning).to_be_hidden()
    expect(page.get_by_text("Ferric Records // FER004 // 2019 // Data provided by Discogs and MusicBrainz")).to_be_visible()
    expect(find).to_be_enabled()
    shoot(page, "31-check-fits")
    # The page opened again: the link in its box, its release under it as its catalog has it, and the answer.
    page.reload()
    expect(box).to_have_value(re.compile(f"^{re.escape(EP)}\\s*$"))
    expect(page.get_by_text("Night Shift EP", exact=True)).to_be_visible()
    expect(page.get_by_text("This fits your recording", exact=True)).to_be_visible()
    # Back to the results, and the test pressing again, kept: "ID tracks" can start, and there's no sign.
    box.fill("FER004")
    test_pressing.get_by_role("button").click()
    expect(warning).to_be_visible(timeout=20_000)
    page.get_by_role("button", name="Back to the results").click()
    expect(box).to_have_value("FER004")
    expect(rows).to_have_count(3)
    test_pressing.get_by_role("button").click()
    expect(warning).to_be_visible(timeout=20_000)
    page.get_by_role("button", name="Keep FER004TP").click()
    expect(page.get_by_text("You kept FER004TP. It lists 1 track.", exact=True)).to_be_visible()
    expect(sign).to_have_count(0)
    expect(find).to_be_enabled()


def test_a_pick_that_doesnt_fit_or_cant_be_checked_in_the_browser(search_server, page):
    """With no other pressing that fits, there's none to use instead, only what's been picked to keep. One with no
    lengths can't be checked: a question mark, not a warning, and "ID tracks" is on."""
    from playwright.sync_api import expect
    from test_search import EP, TEST_PRESSING
    server, ferric, brainz = search_server
    ferric.lengths[EP] = ferric.lengths[TEST_PRESSING] = [55.5]
    token = re.search(r'name="leadertape-token" content="([^"]+)"', page.request.get(server).text())[1]
    def rip(link):
        r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={"recording": RECORDING})
        assert r.ok, r.text()
        page.goto(f"{server}#/rip/{r.json()['id']}")
        page.get_by_label("Release info").fill(link)
    rip(TEST_PRESSING)
    expect(page.get_by_text("This doesn't fit your recording", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("It lists 1 track, and the gaps don't line up.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Keep FER004TP")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^Use "))).to_have_count(0)
    find = page.get_by_role("button", name="ID tracks", exact=True)
    expect(find).to_be_disabled()
    ferric.lengths[EP] = [None, None]
    rip(EP)
    expect(page.get_by_text("This can't be checked", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("It has no track lengths. ID tracks finds the gaps by itself, and you check them in Review.")).to_be_visible()
    expect(page.locator("[data-fit] [data-sign]")).to_have_attribute("data-sign", "unknown")
    expect(find).to_be_enabled()
    shoot(page, "31-check-unknown")


def test_a_menu_opened_with_the_keys_keeps_its_place_in_the_browser(server, page):
    """A menu that opens under a pointer that's only resting there stays on the choice made, so Return can't pick another.
    It follows the pointer once it moves."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(server)
    volume = page.get_by_role("region", name="This rip will make").get_by_role("combobox", name="Volume")
    volume.click()
    menu = page.get_by_role("listbox", name="Volume")
    first = menu.get_attribute("aria-activedescendant")
    last = menu.get_by_role("option").last
    expect(last).to_have_attribute("aria-selected", "false")
    under, there = last.bounding_box(), last.get_attribute("id")
    page.keyboard.press("Escape")
    page.mouse.move(under["x"] + 30, under["y"] + under["height"] / 2)       # over where the last choice will be
    volume.focus()
    page.keyboard.press("ArrowDown")
    expect(menu).to_be_visible()
    page.wait_for_timeout(500)
    expect(menu).to_have_attribute("aria-activedescendant", first)
    page.mouse.move(under["x"] + 34, under["y"] + under["height"] / 2)
    expect(menu).to_have_attribute("aria-activedescendant", there)


def test_what_a_new_rip_will_make_in_the_browser(server, tmp_path, page):
    """The strip at New rip's foot: a choice is for this rip only. It goes with a file, Settings stays as it was, and the
    next New rip starts from Settings again. A menu opens over the strip, says what each choice does, and is worked with
    the keys as any list is."""
    from playwright.sync_api import expect
    resize(page, 1320, 840)
    page.goto(server)
    makes = page.get_by_role("region", name="This rip will make")
    cleanup, volume = makes.get_by_role("combobox", name="Cleanup"), makes.get_by_role("combobox", name="Volume")
    cleanup.click()
    levels = page.get_by_role("listbox", name="Cleanup")
    expect(levels.get_by_role("option")).to_have_text([
        "OffThe recording as it is.", "GentleLoud clicks and turntable rumble.", "NormalClicks and turntable rumble.",
        "StrongClicks, rumble, and a little crackle and hiss."])
    assert levels.bounding_box()["y"] + levels.bounding_box()["height"] <= cleanup.bounding_box()["y"] + 1
    shoot(page, "2-new-rip-menu")
    levels.get_by_role("option", name="Gentle").click()
    expect(cleanup).to_have_text("CleanupGentle")
    volume.focus()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(volume).to_have_text("VolumeAs recorded")
    was = page.request.get(server + "api/settings").json()
    with starting_rip(page):
        choose(page, tmp_path / "inbox" / RECORDING)
    expect(page).to_have_url(re.compile(r"#/rip/"))
    job = page.request.get(f"{server}api/jobs/{page.url.split('/')[-1]}").json()
    assert (job["settings"]["clean"], job["settings"]["loud"], job["settings"]["output"]["level"]) == ("light", False, "as-recorded")
    assert job["settings"]["output"]["formats"] == ["mp3"]
    assert page.request.get(server + "api/settings").json() == was
    page.goto(server + "#/")
    expect(cleanup).to_have_text("CleanupOff")
    expect(volume).to_have_text("VolumePeak −1 dB")


def test_a_mix_s_list_with_the_time_each_track_starts_in_the_browser(server, page):
    """What the box says of it: how many tracks, when each starts, and what ID tracks does with that. Times that can't be
    start times are asked about, with what they could be; and the forms are in "How to type them"."""
    from playwright.sync_api import expect
    page.goto(server)
    page.get_by_role("button", name="How to type them").click()
    guide = page.get_by_role("dialog", name="Release Info input")
    expect(guide.get_by_text("A mix, with the time each track starts")).to_be_visible()
    guide.get_by_text("A mix, with the time each track starts").scroll_into_view_if_needed()
    shoot(page, "100-how-to-type-a-mix")
    guide.get_by_role("button", name="Close", exact=True).last.click()

    box = page.get_by_label("Release info")
    mix = "Delmar Quist – Live at Ferric\n0:00 Halden Ross – Tannoy\n5:48 Mira Okonjo – Glass Elevator\n12:09 Halden Ross – Quiet Hours\n18:11 Tessel & Vane – Night Bus"
    says = page.get_by_text("Read as a mix: ID tracks starts each track at its time, with no gap or fade between them. You can move any start in the review.")
    box.fill(mix)
    expect(page.get_by_text("read as 4 tracks, each with the time it starts", exact=True)).to_be_visible()
    expect(says).to_be_visible()
    listed = page.get_by_role("list", name="Tracks").get_by_role("listitem")
    expect(listed).to_have_text(["Halden Ross – Tannoystarts 0:00", "Mira Okonjo – Glass Elevatorstarts 5:48",
                                 "Halden Ross – Quiet Hoursstarts 12:09", "Tessel & Vane – Night Busstarts 18:11"])
    shoot(page, "100-a-mix")
    box.fill(mix.replace("Ferric", "Ferric\nLookup: none"))                             # (its card says something else)
    expect(page.get_by_text("your list as typed")).to_be_visible()
    expect(page.get_by_text("read as 4 tracks, each with the time it starts", exact=True)).to_be_visible()
    expect(says).to_be_visible()

    box.fill(mix.replace("0:00", "4:10"))
    expect(page.get_by_text("These look like start times, but the first is 4:10, not 0:00.")).to_be_visible()
    expect(says).to_have_count(0)
    shoot(page, "100-not-start-times")
    page.get_by_role("button", name="They're lengths").click()
    expect(box).to_have_value(re.compile(r"\nHalden Ross – Tannoy  4:10\n"))
    expect(page.get_by_text("read as 4 tracks", exact=True)).to_be_visible()
    box.fill(mix.replace("12:09", "2:09"))
    expect(page.get_by_text("These look like start times, but 2:09 comes after 5:48.")).to_be_visible()
    expect(page.get_by_role("button", name="They're lengths")).to_have_count(0)
    page.get_by_role("button", name="Leave them out").click()
    expect(box).to_have_value(mix.replace("0:00 ", "").replace("5:48 ", "").replace("12:09 ", "").replace("18:11 ", ""))
