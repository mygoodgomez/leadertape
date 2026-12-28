"""Rips and To review in the browser, and the rips and settings this Leadertape can't read."""

import json
import re

from conftest import make_recording
from e2e import RECORDING, found, shoot


def test_the_rips_pages_in_the_browser(server, page, tmp_path, monkeypatch):
    """Rips before the first one; then every rip, the newest waiting on you at the top; To review, each with its
    next step; deleting from either, which puts the rip, and a recording copied in, in the Trash."""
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

    # One rip ready to review, then a recording with no release info: the newer, so it's the one at the top.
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
    turn = page.locator("section", has=page.get_by_role("heading", name="Your turn", exact=True))
    expect(turn.get_by_role("heading", name=re.compile(r"^Dec 3(, 2026)?, 12:44 PM$"))).to_be_visible()
    expect(turn.get_by_text("Needs release info")).to_be_visible()
    expect(turn.get_by_text(re.compile(r"\d+ (seconds|minutes?) recorded"))).to_be_visible()
    expect(turn.get_by_role("button", name="Listen")).to_be_hidden()         # nothing ID'd to listen to yet
    rips = page.locator("section", has=page.get_by_role("heading", name="Rips", exact=True)).get_by_role("listitem")
    expect(rips).to_have_count(2)
    expect(rips.nth(0)).to_contain_text("Needs release info")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("TEST EP")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("TEST Artist")
    expect(rips.nth(1).get_by_role("link")).to_contain_text("Ready to review")
    bar = page.locator("main + div")                                         # the action bar, under the page
    expect(bar.get_by_text("2 rips", exact=True)).to_be_visible()
    shoot(page, "5.1-rips")
    # No "Show in Finder" in the bar: a made file is shown in the Finder from its rip's Done.
    expect(page.get_by_role("button", name="Show in Finder")).to_have_count(0)

    # To review: both, each with its next step.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^To review")).click()
    expect(page.get_by_role("heading", name="To review")).to_be_visible()
    review = page.locator("section", has=page.get_by_role("heading", name="To review", exact=True))
    rows = review.get_by_role("listitem")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).get_by_role("button", name="Add release info")).to_be_visible()
    expect(rows.nth(1).get_by_role("button", name="Review")).to_be_visible()
    expect(rows.nth(1)).to_contain_text("2 tracks ID'd")
    expect(main.get_by_text("Everything else is done, or working by itself.")).to_be_visible()
    expect(bar.get_by_text("2 of 2 rips need you")).to_be_visible()
    shoot(page, "5.2-rips-to-review")

    # Deleted from the list, once it's been asked: Cancel keeps it; Delete puts the rip and its recording in the
    # Trash, and the other is at the top now.
    rows.nth(0).hover()
    rows.nth(0).get_by_role("button", name=re.compile(r"^Delete Dec 3(, 2026)?, 12:44 PM$")).click()
    ask = page.get_by_role("dialog", name="Delete rip")
    expect(ask.get_by_text(re.compile(r"^Delete Dec 3(, 2026)?, 12:44 PM\? The rip and its recording go to the Trash"))).to_be_visible()
    shoot(page, "5.2b-delete-asks")
    ask.get_by_role("button", name="Cancel").click()
    expect(ask).to_be_hidden()
    expect(rows).to_have_count(2)
    assert not any(trash.iterdir())
    rows.nth(0).hover()
    rows.nth(0).get_by_role("button", name=re.compile(r"^Delete Dec 3(, 2026)?, 12:44 PM$")).click()
    ask.get_by_role("button", name="Delete", exact=True).click()
    expect(rows).to_have_count(1)
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other])
    expect(turn.get_by_role("heading", name="TEST EP")).to_be_visible()
    expect(turn.get_by_text("TEST Artist", exact=True)).to_be_visible()
    turn.get_by_role("button", name="Listen").click()
    expect(turn.get_by_role("button", name="Pause")).to_be_visible()
    turn.get_by_role("button", name="Pause").click()
    expect(turn.get_by_role("button", name="Listen")).to_be_visible()
    turn.get_by_role("button", name="Review").click()
    expect(page).to_have_url(re.compile(rf"#/rip/{reviewed}$"))

    # Deleted from the grid: no rips again.
    page.goto(server + "#/rips")
    tile = page.locator("section", has=page.get_by_role("heading", name="Rips", exact=True)).get_by_role("listitem")
    tile.hover()
    tile.get_by_role("button", name="Delete TEST Artist – TEST EP").click()
    page.get_by_role("dialog", name="Delete rip").get_by_role("button", name="Delete", exact=True).click()
    expect(main.get_by_role("heading", name="No rips yet")).to_be_visible()
    assert sorted(p.name for p in trash.iterdir()) == sorted([unnamed, other, reviewed])
    assert (tmp_path / "inbox" / RECORDING).exists()                          # put in the folder by hand: it stays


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
