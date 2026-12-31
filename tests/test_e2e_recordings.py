"""A rip's recordings, in the browser: the row that adds the next side, their list, what the review shows of them, and a side
recorded into a rip or recorded again (tests/e2e.py)."""

import re
import subprocess
import time

import pytest

from leadertape.server.app import create_app

import takes as T
from api_client import BOTH_SIDES, SIDE_A
from conftest import offline
from e2e import STARTS, host_calls, in_review, preview_loaded, resize, serve, shoot, until

ROW = "Recorded one side at a time? Add the next side to this rip: the release is fitted across the recordings, in order. Or drop a file here."


@pytest.fixture
def app_server(tmp_path):
    """The page in the pretend Mac app, which hands over files' paths."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": None}, fake_host=True)
    yield from serve(app)


def rip_with(page, server, *files, text=None) -> tuple[str, dict]:
    """A rip of these recordings, used where they are; ID'd, if it's given its release info."""
    page.goto(server)
    headers = {"x-leadertape-token": page.locator('meta[name="leadertape-token"]').get_attribute("content")}
    r = page.request.post(f"{server}api/inbox/local", headers=headers, data={"path": str(files[0])})
    assert r.ok, r.text()
    rip = r.json()["id"]
    for f in files[1:]:
        assert page.request.post(f"{server}api/jobs/{rip}/recordings", headers=headers, data={"recording": str(f)}).ok
    if text:
        assert page.request.put(f"{server}api/jobs/{rip}/tracklist", headers=headers, data={"text": text}).ok
        assert page.request.post(f"{server}api/jobs/{rip}/find", headers=headers).ok
        until(page, server, rip, "review", timeout=60)
    page.goto(f"{server}#/rip/{rip}")
    return rip, headers


def drop_on(page, target, *names) -> None:
    """Files dropped on `target` (a locator), or on the window."""
    page.evaluate("""([el, names]) => {
        const dt = new DataTransfer();
        for (const n of names) dt.items.add(new File(["TEST"], n, { type: "audio/aiff" }));
        for (const type of ["dragover", "drop"])
            (el ?? window).dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
    }""", [target and target.element_handle(), list(names)])


def test_the_next_side_is_added_in_the_browser(app_server, side_files, page):
    """The row's words are the same with one recording and with two; a file's added by Choose a file, or dropped on the row.
    With two there's a list, each playing; Move up and Remove."""
    from playwright.sync_api import expect
    a, b = side_files
    rip, _ = rip_with(page, app_server, a)
    row = page.get_by_test_id("add-recording")
    says = row.locator("p").first
    expect(says).to_have_text(ROW)
    expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
    expect(page.get_by_role("list", name="Recordings")).to_have_count(0)
    expect(row.get_by_role("button")).to_have_text(["Record the next side", "[Choose a file]"])
    shoot(page, "99-one-recording")

    row.get_by_role("button", name="Choose a file").click()
    panel = page.get_by_role("dialog", name="Choose a recording")
    panel.get_by_role("textbox", name="Path").fill(str(b))
    peaks = f"{app_server}api/jobs/{rip}/peaks?n="
    with page.expect_response(peaks + "0") as first, page.expect_response(peaks + "1") as second:
        panel.get_by_role("button", name="Choose").click()
    for drawing in (first.value, second.value):
        assert drawing.ok, (drawing.url, drawing.status)
        assert drawing.finished() is None
    expect(page.get_by_role("heading", name="Recordings", exact=True)).to_be_visible()
    expect(page.get_by_text("2 recordings // 2:52")).to_be_visible()
    listed = page.get_by_role("list", name="Recordings").get_by_role("listitem")
    expect(listed).to_have_text([re.compile(r"Recording 11:27TEST side A\.aif"), re.compile(r"Recording 21:25TEST side B\.aif")])
    expect(says).to_have_text(ROW)
    expect(page.get_by_text("Drawing the waveform")).to_have_count(0)
    expect(page.get_by_text("No waveform", exact=False)).to_have_count(0)
    shoot(page, "99-two-recordings")

    # Each plays, by itself.
    playing = lambda n: page.get_by_role("button", name=f"Pause recording {n}")                     # noqa: E731
    with page.expect_response(lambda r: "/audio?" in r.url) as asked:
        page.get_by_role("button", name="Play recording 2").click()
    assert "n=1" in asked.value.url and "start=0.000" in asked.value.url
    expect(playing(2)).to_be_visible()
    expect(playing(1)).to_have_count(0)
    page.get_by_role("button", name="Play recording 1").click()
    expect(playing(1)).to_be_visible()
    expect(playing(2)).to_have_count(0)
    playing(1).click()

    # In another order, and without one, whose file stays where it is; and dropped on the row, it's back.
    expect(listed.nth(0).get_by_role("button", name="Move recording 1 up")).to_have_count(0)
    page.get_by_role("button", name="Move recording 2 up").click()
    expect(listed).to_have_text([re.compile("TEST side B"), re.compile("TEST side A")])
    page.get_by_role("button", name="Remove recording 1").click()
    expect(page.get_by_role("heading", name="Recording", exact=True)).to_be_visible()
    expect(listed).to_have_count(0)
    assert b.is_file()
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(b))
    drop_on(page, row, b.name)
    expect(listed).to_have_text([re.compile("TEST side A"), re.compile("TEST side B")])
    drop_on(page, row, b.name)
    expect(row.get_by_role("alert")).to_have_text("“TEST side B.aif” is in this rip already.")
    drop_on(page, row, "notes.txt")
    expect(row.get_by_role("alert")).to_have_text("“notes.txt” isn't a recording Leadertape can use (WAV, AIFF, FLAC or MP3).")


def test_a_side_added_in_a_browser_is_copied_in(server, side_files, tmp_path, page):
    """A browser can't say where a file is, so it's sent, as on New rip."""
    from playwright.sync_api import expect
    page.goto(server)
    token = page.locator('meta[name="leadertape-token"]').get_attribute("content")
    r = page.request.post(f"{server}api/jobs", headers={"x-leadertape-token": token}, data={"recording": str(side_files[0])})
    assert r.ok, r.text()
    rip = r.json()["id"]
    page.goto(f"{server}#/rip/{rip}")
    with page.expect_file_chooser() as dialog:
        page.get_by_role("button", name="Choose a file").click()
    # The browser copies the file to the inbox before asking to add it to this rip.
    recordings = f"{server}api/jobs/{rip}/recordings"
    with page.expect_response(lambda r: r.request.method == "POST" and r.url == recordings) as added:
        dialog.value.set_files(side_files[1])
    assert added.value.ok, added.value.text()
    expect(page.get_by_role("list", name="Recordings").get_by_role("listitem")).to_have_count(2)
    assert (tmp_path / "inbox" / "TEST side B.aif").is_file()


def test_two_recordings_are_one_timeline_in_the_review_in_the_browser(app_server, side_files, page):
    """Side B added once side A's tracks are ID'd: the rip is as it was, with a line that says what ID tracks will do. Then a
    strip over the tracks says which recording is which, and a flag where the second begins, which no track can be dragged
    past."""
    from playwright.sync_api import expect
    a, b = side_files
    rip, headers = rip_with(page, app_server, a, text=SIDE_A)
    expect(in_review(page)).to_be_visible()
    row = page.get_by_test_id("add-recording")
    expect(row.locator("p").first).to_have_text(ROW)
    expect(page.get_by_role("list", name="Recordings")).to_have_count(0)
    expect(page.get_by_role("group", name="Recordings")).to_have_count(0)
    shoot(page, "99-review-one")
    page.request.patch(f"{app_server}api/jobs/{rip}/plan", headers=headers, data={"trims": {"0": {"start": 6.5}}})
    page.reload()

    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(b))
    drop_on(page, row, b.name)
    again = page.get_by_role("group", name="The recordings have changed")
    expect(again).to_contain_text("ID tracks will fit the release across the 2 recordings, in order. It will keep the start/end points you set.")
    shoot(page, "99-review-side-added")
    page.request.put(f"{app_server}api/jobs/{rip}/tracklist", headers=headers, data={"text": BOTH_SIDES})
    again.get_by_role("button", name="ID tracks").click()
    expect(page.get_by_text("Tracks ID'd again.")).to_be_visible(timeout=60_000)
    expect(page.get_by_text("It kept the start/end points you set.")).to_be_visible()
    expect(again).to_have_count(0)
    expect(page.get_by_role("list", name="Recordings").get_by_role("listitem")).to_have_count(2)

    # The strip: each across its part, over the tracks' numbers, on it.
    strip = page.get_by_role("group", name="Recordings")
    buttons = strip.get_by_role("button")
    expect(buttons).to_have_count(2)
    first, second = buttons.nth(0), buttons.nth(1)
    expect(first).to_have_text("RECORDING 1 TEST side A.aif")
    expect(second).to_have_text("RECORDING 2 TEST side B.aif")
    one, two = first.bounding_box(), second.bounding_box()
    b1 = page.get_by_role("button", name="Show the start of B1").bounding_box()
    a2 = page.get_by_role("button", name="Show the start of A2").bounding_box()
    assert abs(one["x"] + one["width"] - two["x"]) < 1 and one["y"] < b1["y"]
    assert a2["x"] + a2["width"] <= two["x"] + 1 <= b1["x"] + 1
    second.click()
    page.wait_for_timeout(300)
    shoot(page, "99-review-two")

    # B1's start, dragged as far left as it goes, stops where its recording starts.
    plan = lambda: page.request.get(f"{app_server}api/jobs/{rip}/plan").json()                      # noqa: E731
    join = plan()["recordings"][1]["at"]
    zoomed = page.get_by_label("Zoomed view: drag")
    box = zoomed.bounding_box()
    page.get_by_role("button", name="Show the start of B1").click()
    page.wait_for_timeout(300)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 80)
    page.mouse.down()
    page.mouse.move(box["x"] + 60, box["y"] + 80, steps=5)
    page.mouse.up()
    deadline = time.monotonic() + 10
    while not (b1 := plan()["tracks"][2])["start_set"]:
        assert time.monotonic() < deadline, "the start wasn't set"
        page.wait_for_timeout(100)
    assert b1["starts_at"] == pytest.approx(join, abs=0.02)
    assert plan()["tracks"][1]["ends_at"] <= join


def test_a_missing_side_is_said_by_name_in_the_browser(app_server, side_files, tmp_path, page):
    from playwright.sync_api import expect
    a, b = side_files
    rip, _ = rip_with(page, app_server, a, b, text=BOTH_SIDES)
    moved = b.rename(tmp_path / "TEST moved.aif")
    expect(page.get_by_text("Can't find “TEST side B.aif”.")).to_be_visible(timeout=15_000)
    expect(page.get_by_text("Can't find “TEST side A.aif”.")).to_have_count(0)
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()                     # (the review's open)
    with preview_loaded(page, app_server):
        page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()                    # side A still plays
    page.get_by_role("button", name="Locate…").click()
    panel = page.get_by_role("dialog", name="Locate the recording")
    panel.get_by_role("textbox", name="Path").fill(str(moved))
    panel.get_by_role("button", name="Choose").click()
    expect(page.get_by_text("Can't find")).to_have_count(0)

    # Both gone, and one put back: only the other's still said to be missing.
    away = moved.rename(tmp_path / "TEST away B.aif"), a.rename(tmp_path / "TEST away A.aif")
    expect(page.get_by_text("Can't find “TEST side A.aif”.")).to_be_visible(timeout=15_000)
    expect(page.get_by_text("Can't find “TEST moved.aif”.")).to_be_visible(timeout=15_000)
    away[1].rename(a)
    expect(page.get_by_text("Can't find “TEST side A.aif”.")).to_have_count(0, timeout=15_000)
    expect(page.get_by_text("Can't find “TEST moved.aif”.")).to_be_visible()


def test_files_dropped_together_can_be_one_record_in_the_browser(app_server, side_files, page):
    """On New rip each recording is a rip of its own, unless they're said to be a record's sides: then they're one rip, in
    order by their names, ID'd once they're all in it."""
    from playwright.sync_api import expect
    a, b = side_files
    page.goto(app_server)
    page.get_by_label("Release info").fill(BOTH_SIDES)
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = p; }", [str(b), str(a)])
    drop_on(page, None, b.name, a.name)
    expect(page.get_by_text("Drop one recording at a time: each is a rip of its own.")).to_be_visible()
    shoot(page, "99-new-rip-two-dropped")
    assert page.request.get(f"{app_server}api/jobs").json() == []
    assert len(host_calls(page, "dropped")) == 1
    page.get_by_role("button", name="These are sides of one record").click()
    expect(page).to_have_url(re.compile(r"#/rip/"))
    expect(in_review(page)).to_be_visible(timeout=60_000)
    [job] = page.request.get(f"{app_server}api/jobs").json()
    assert [r["path"] for r in job["recordings"]] == [str(a), str(b)] and job["tracks"] == 4


@pytest.fixture
def side_b_clips(tmp_path, monkeypatch):
    """A server whose recorder records both sides of a record, eight times faster than real time, side B much too loud; and
    after that, side B as it should be. With where the takes go."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    side = lambda music, seed: [T.thump(), T.groove(5, seed=seed), music(40, seed=seed + 1), T.groove(5, seed=seed + 2),   # noqa: E731
                                music(50, seed=seed + 3), T.locked(30, seed=seed + 4)]
    loud = lambda secs, seed: T.clipped_music(secs, over=1.3, seed=seed)                            # noqa: E731
    takes = {"both": T.take(T.up(6), *side(T.music, 20), T.up(10), *side(loud, 40)), "again": T.take(T.up(4), *side(T.music, 40), T.up(4))}
    for name, x in takes.items():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0",
                        "-c:a", "pcm_f32le", str(tmp_path / f"{name}.wav")], input=x.astype("float32").tobytes(), check=True)
    fake = {"file": str(tmp_path / "both.wav"), "speed": 8}
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, services=lambda opts: offline(), fake_input=fake)
    for url in serve(app):
        yield url, lambda: fake.update(file=str(tmp_path / "again.wav"))


FOUR = "Artist: TEST Artist\nAlbum: TEST EP\nLookup: none\n\nA1 First 0:40\nA2 Second 0:50\nB1 Third 0:40\nB2 Fourth 0:50\n"


def test_side_b_is_recorded_again_in_the_browser(side_b_clips, page):
    """Side B clips: “Start side B again” keeps side A, and its rip has the box to record side B in at once. Recorded, it's
    the next side: the page says it's side B, and both sides' tracks are ID'd at Stop."""
    from playwright.sync_api import expect
    from e2e import until_idle, until_listening
    server, side_b_as_it_should_be = side_b_clips
    resize(page, 1320, 840)
    page.goto(server)
    page.get_by_label("Release info").fill(FOUR)
    page.get_by_role("button", name="Record", exact=True).click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    # The warning belongs to side B. Its tracks appear as soon as side A ends and stay up while B plays.
    expect(page.get_by_role("list", name="Side B's tracks")).to_be_visible(timeout=40_000)
    again = page.get_by_role("button", name="Start side B again")
    expect(again).to_be_visible(timeout=40_000)
    expect(again).to_have_attribute("aria-description", re.compile("^The rip keeps what was recorded before this side"))
    shoot(page, "99-side-b-again")
    side_b_as_it_should_be()
    again.click()

    expect(page.get_by_role("heading", name="Record the next side", exact=True)).to_be_visible(timeout=STARTS)
    [job] = page.request.get(f"{server}api/jobs").json()
    assert job["status"] == "recorded" and len(job["recordings"]) == 1 and 140 < job["length"] < 147
    expect(page.get_by_role("button", name="Record the next side")).to_be_disabled()                 # (its box is open)
    shoot(page, "99-record-the-next-side")
    # Let the level check start and release the input before opening a fresh one.
    until_listening(page, server)
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.get_by_role("heading", name="Record the next side", exact=True)).to_have_count(0)
    until_idle(page, server, 5)
    page.get_by_role("button", name="Record the next side").click()
    record = page.get_by_role("button", name="Record", exact=True)
    expect(record).to_be_enabled(timeout=STARTS)
    record.click()
    box = page.get_by_role("heading", name="Recording", exact=True).locator("xpath=ancestor::section[1]")
    expect(box.get_by_text("B1 Third", exact=True)).to_be_visible(timeout=STARTS)
    expect(box.get_by_role("list", name="Side B's tracks")).to_be_visible()
    shoot(page, "99-recording-the-next-side")
    expect(box.get_by_text("Side B has ended", exact=True)).to_be_visible(timeout=40_000)
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(in_review(page)).to_be_visible(timeout=60_000)
    [job] = page.request.get(f"{server}api/jobs").json()
    assert len(job["recordings"]) == 2 and job["tracks"] == 4 and not job["recordings_changed"]
