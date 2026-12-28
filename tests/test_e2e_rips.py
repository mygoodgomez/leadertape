"""The Rips page in the browser, and the rips and settings this Leadertape can't read."""

import json
import re

from conftest import make_recording
from e2e import AWAY, RECORDING, TAB, files_box, found, live_jobs, shoot, until
from leadertape.server.written import would_write


def tiles(page):
    """The rips in the grid, on the tab shown."""
    return page.get_by_role("main").get_by_role("list").get_by_role("listitem")


def test_the_rips_pages_in_the_browser(server, page, tmp_path, monkeypatch):
    """Rips before the first one; then every rip, newest first, each once, with what to do next; To review, the same page on
    another tab, with those waiting on you; listening to one; deleting from either tab, which puts the rip, and a
    recording copied in, in the Trash."""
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

    # One rip ready to review, then a recording with no release info: the newer, so it's the first.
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
    rips = tiles(page)
    expect(rips).to_have_count(2)                                             # each once
    expect(rips.nth(0)).to_have_text(re.compile(r"^Dec 3(, 2026)?, 12:44 PM22 s recorded\s*Delete\s*Add release info →$"))
    expect(rips.nth(1).get_by_role("link")).to_have_text(re.compile(r"^TEST EPTEST Artist2 tracks // 1 to check$"))
    expect(rips.nth(1).get_by_role("button", name="Review", exact=False)).to_have_text("Review →")
    for chip in ("Needs release info", "Ready to review"):                    # (the button says it)
        expect(main.get_by_text(chip)).to_have_count(0)
    shoot(page, "5.1-rips")
    # No "Show in Finder": a made file is shown in the Finder from its rip's Done.
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)

    # To review: both, as they are in All.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^To review")).click()
    expect(page.get_by_role("heading", name="To review")).to_be_visible()
    expect(page.get_by_role("radio", name="To review 2")).to_be_checked()
    expect(rips).to_have_count(2)
    shoot(page, "5.2-rips-to-review")

    # Deleted, once it's been asked: Cancel keeps it; Delete puts the rip and its recording in the Trash.
    delete = rips.nth(0).get_by_role("button", name=re.compile(r"^Delete Dec 3(, 2026)?, 12:44 PM$"))
    expect(delete).to_be_hidden()
    rips.nth(0).hover()
    expect(rips.nth(0).get_by_role("button", name=re.compile("^Listen"))).to_be_hidden()          # nothing ID'd to listen to
    delete.click()
    ask = page.get_by_role("dialog", name="Delete rip")
    expect(ask.get_by_text(re.compile(r"^Delete Dec 3(, 2026)?, 12:44 PM\? The rip and its recording go to the Trash"))).to_be_visible()
    shoot(page, "5.2b-delete-asks")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(rips).to_have_count(2)
    assert not any(trash.iterdir())
    rips.nth(0).hover()
    delete.click()
    ask.get_by_role("button", name="Delete", exact=True).click()
    expect(rips).to_have_count(1)
    expect(page.get_by_role("radio", name="All 1")).to_be_visible()
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other])
    # Listening to the one left: its buttons stay while it plays.
    rips.hover()
    rips.get_by_role("button", name="Listen to TEST Artist – TEST EP").click()
    pause = rips.get_by_role("button", name="Pause TEST Artist – TEST EP")
    page.mouse.move(*AWAY)
    expect(pause).to_be_visible()
    pause.click()
    page.mouse.move(*AWAY)
    rips.get_by_role("button", name="Review").click()
    expect(page).to_have_url(re.compile(rf"#/rip/{reviewed}$"))
    # Back goes to the tab it was opened from.
    page.go_back()
    expect(page.get_by_role("radio", name="To review 1")).to_be_checked()

    # Deleted from All: no rips again.
    page.get_by_role("radio", name="All 1").click()
    expect(page).to_have_url(re.compile(r"#/rips$"))
    rips.hover()
    rips.get_by_role("button", name="Delete TEST Artist – TEST EP").click()
    page.get_by_role("dialog", name="Delete rip").get_by_role("button", name="Delete", exact=True).click()
    expect(main.get_by_role("heading", name="No rips yet")).to_be_visible()
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other, reviewed])
    assert (tmp_path / "inbox" / RECORDING).exists()                          # put in the folder by hand: it stays


def put_rips(server, tmp_path, *rips) -> list[str]:
    """Rips as saved, oldest first, each with what's given of it (`status`, "artist", "album"…). Returns their ids."""
    from leadertape.rip import migrate
    from test_migrate import fixture, put_rip
    recording = next((tmp_path / "inbox").iterdir())
    blank = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "error": None, "step": None, "track": None}
    for n, rip in enumerate(rips):
        title = {"title": f"{rip['artist']} – {rip['album']}"} if rip.get("album") else {"title": None, "artist": None, "album": None}
        put_rip(tmp_path / "home", f"TEST-{n}", {**blank, "id": f"TEST-{n}", "created": f"2026-12-0{n + 1}T10:00:00.000",
                                                 "recording": str(recording), "tracks": 4, "to_check": 0, **title, **rip})
    return [f"TEST-{n}" for n in range(len(rips))]


def test_finding_a_rip_in_the_browser(server, page, tmp_path):
    """Each tab's count is how many it shows, and To review's is the sidebar's. The box finds a rip by its artist or its
    album, whatever its accents; what's in it stays from tab to tab, and goes with the page. One that failed or was
    stopped says so on its cover, and what to do; one that's made has no label at all."""
    from playwright.sync_api import expect
    put_rips(server, tmp_path, {"status": "done", "artist": "Björk", "album": "Début"},
             {"status": "done", "artist": "Halden Ross", "album": "Night Shift EP"},
             {"status": "failed", "stage": "render", "artist": "Pale Circuit", "album": "Chalk Lines"},
             {"status": "cancelled", "stage": "render", "track": 3, "artist": "Mara Veil", "album": "Low Tide"},
             {"status": "review", "to_check": 2, "artist": "Tarn", "album": "Dub Plates 1–3"},
             {"status": "recorded", "tracklist": None})
    page.goto(server + "#/rips")
    rips, main = tiles(page), page.get_by_role("main")
    for tab, n in (("All", 6), ("To review", 2), ("Made", 2)):
        page.get_by_role("radio", name=f"{tab} {n}", exact=True).click()
        expect(page.get_by_role("radio", name=f"{tab} {n}", exact=True)).to_be_checked()
        expect(rips).to_have_count(n)
    expect(page).to_have_url(re.compile(r"#/rips/made$"))
    expect(page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^To review"))).to_have_text(
        re.compile(r"To review\s*2$"))
    page.get_by_role("radio", name="All 6").click()
    rip = lambda album: rips.filter(has_text=album)                                                # noqa: E731
    expect(rip("Chalk Lines").get_by_text("Failed", exact=True)).to_be_visible()
    expect(rip("Chalk Lines").get_by_role("button", name="Try again")).to_be_visible()
    expect(rip("Low Tide").get_by_text("Stopped", exact=True)).to_be_visible()
    expect(rip("Low Tide").get_by_role("button", name="Make the rest")).to_be_visible()
    expect(rip("Dub Plates").get_by_text("2 to check")).to_be_visible()
    expect(main.get_by_text("Done", exact=True)).to_have_count(0)
    expect(rip("Night Shift EP").get_by_role("button")).to_have_count(0)                         # (Delete's hidden)
    shoot(page, "5.4-rips-of-every-kind")

    box = page.get_by_label("Find a rip")
    box.fill("bjork")
    expect(rips).to_have_count(1)
    expect(rips).to_contain_text("Début")
    box.fill("night shift")
    expect(rips).to_have_count(1)
    expect(rips).to_contain_text("Halden Ross")
    page.get_by_role("radio", name="To review 2").click()                                        # the counts are the tabs' own
    expect(main.get_by_text("Nothing here called “night shift”.")).to_be_visible()
    page.get_by_role("radio", name="Made 2").click()
    expect(rips).to_have_count(1)
    box.press("Escape")
    expect(rips).to_have_count(2)
    box.fill("zzz")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    page.go_back()
    expect(page.get_by_label("Find a rip")).to_have_value("")
    expect(rips).to_have_count(2)


def test_listen_and_delete_by_the_keyboard_in_the_browser(server, page, tmp_path):
    """Tab goes from a rip to its Listen, Delete and next step, each seen while it's there."""
    from playwright.sync_api import expect
    put_rips(server, tmp_path, {"status": "review", "artist": "Tarn", "album": "Dub Plates 1–3"})
    page.goto(server + "#/rips")
    rip = tiles(page)
    rip.get_by_role("link").focus()
    for name in (r"^Listen to Tarn", r"^Delete Tarn", r"^Review"):
        page.keyboard.press(TAB)
        button = rip.get_by_role("button", name=re.compile(name))
        expect(button).to_be_focused()
        expect(button).to_be_visible()
    page.get_by_label("Find a rip").focus()
    expect(rip.get_by_role("button", name=re.compile("^Delete"))).to_be_hidden()


def test_going_on_with_a_rip_from_rips_in_the_browser(server, page, tmp_path, monkeypatch):
    """A rip that failed is tried again from its tile: it opens, and goes on. With files in the way, its own page asks."""
    from playwright.sync_api import expect
    from leadertape.rip import encoding
    encode = encoding.encode_track
    monkeypatch.setattr(encoding, "encode_track", lambda *a, **k: 1 / 0)
    job, headers = found(page, server)
    out = would_write(live_jobs(server).plan_to_make(job))[0][1][0]             # (one it won't have got to)
    assert page.request.post(f"{server}api/jobs/{job}/render", headers=headers).ok
    until(page, server, job, "failed", timeout=60)
    monkeypatch.setattr(encoding, "encode_track", encode)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("TEST another file of that name")
    page.goto(server + "#/rips")
    tiles(page).get_by_role("button", name="Try again").click()
    expect(page).to_have_url(re.compile(rf"#/rip/{job}$"))
    ask = page.get_by_role("dialog", name="Replace file")
    expect(ask).to_be_visible()
    ask.get_by_role("button", name="Replace").click()
    expect(files_box(page).get_by_role("listitem")).to_have_count(2, timeout=60_000)


def test_what_a_newer_leadertape_saved_in_the_browser(server, tmp_path, page):
    """Settings and rips a newer Leadertape saved are said, under the title bar, on every page; a change in Settings
    is refused, and a rip of them opened by its address says why it can't be (as does one whose plan is newer).
    Settings that can't be read are said too, until a change starts new ones. (See test_migrate.py.)"""
    from playwright.sync_api import expect
    from leadertape.rip import migrate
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
    from leadertape import folders
    from leadertape.rip import migrate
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
