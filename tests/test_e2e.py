"""The web page in a real (headless) browser, on a synthetic recording. Claude's two calls are stood in for.

Screenshots of each screen, light and dark, desktop and phone width, go to $VINYLRIP_SHOTS if set.
"""

import os
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from vinylrip.server.app import STATIC, create_app

from conftest import offline

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not (STATIC / "index.html").exists(), reason="the page isn't built")

ROWS = [{"position": "A1", "title": "First", "artist": "TEST Artist", "album": "TEST EP", "time": "1:00", "truncated": False},
        {"position": "A2", "title": "Second", "artist": "TEST Artist", "album": "TEST EP", "time": "0:45", "truncated": False}]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2b9dd4a0000000049454e44ae426082")


class ScriptedJudge:
    """Answers as Claude would, for the TEST recording."""

    def read_tracklist(self, image):
        return {"tracks": ROWS, "source_app": "other", "catalog_number": "", "problem": ""}

    def resolve_release(self, artist, album, rows):
        return {"found": False, "notes": "not looked up in tests"}

    def review(self, findings):
        return {"releases": [{"release_id": r["release_id"], "genre": "Techno", "year": "2026", "note": ""}
                             for r in findings["releases"]], "splits": [], "notes": []}


@pytest.fixture
def server(offline_rip, tmp_path):
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / "TEST 1-Audio 0001 [2026-12-03 121950].aif")
    (inbox / "TEST tracklist.png").write_bytes(PNG)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(judge=ScriptedJudge()))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    srv.should_exit = True
    thread.join(5)
    app.state.jobs.stop()


def shoot(page, name):
    folder = os.environ.get("VINYLRIP_SHOTS")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        for label, width in (("desktop", 1200), ("phone", 390)):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(150)
            page.screenshot(path=f"{folder}/{name}-{label}-{scheme}.png", full_page=True)
    page.set_viewport_size({"width": 1200, "height": 900})
    page.emulate_media(color_scheme="light")


def test_rip_in_the_browser(server):
    from playwright.sync_api import expect, sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server)

        # The newest recording and screenshot are the pair to rip.
        expect(page.get_by_text("TEST 1-Audio 0001 [2026-12-03 121950].aif")).to_be_visible()
        expect(page.get_by_role("img", name="Tracklist screenshot TEST tracklist.png")).to_be_visible()
        expect(page.get_by_text("Starts with no cleanup")).to_be_visible()      # the defaults from Settings
        shoot(page, "1-home")
        # Or the tracklist as text, which says whether vinylrip reads it itself.
        tracklist_as = page.get_by_role("radiogroup", name="Tracklist as")
        tracklist_as.get_by_role("radio", name="Text").click()
        expect(page.get_by_role("button", name="Find tracks")).to_be_disabled()
        page.get_by_label("Tracklist as text").fill("Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First  1:00\nA2  Second  0:45")
        expect(page.get_by_text("2 tracks · TEST Artist – TEST EP")).to_be_visible()
        page.get_by_label("Tracklist as text").fill("1. First\n2. Second")
        expect(page.get_by_text("Not in the simple format; Claude will read it")).to_be_visible()
        shoot(page, "1b-home-text")
        tracklist_as.get_by_role("radio", name="Screenshot").click()
        page.get_by_role("button", name="Find tracks").click()

        expect(page.get_by_text("Analysing the audio")).to_be_visible()
        expect(page.get_by_text("Ready to review")).to_be_visible(timeout=60_000)
        expect(page.get_by_text("TEST Artist – TEST EP").first).to_be_visible()
        plan_url = f"{server.rstrip('/')}/api/jobs/{page.url.split('/rip/')[1]}/plan"
        split_time = lambda: page.request.get(plan_url).json()["tracks"][0]["split_after"]["time"]
        before = split_time()
        shoot(page, "2-review")

        # Play around the split, nudge it with the keyboard, then undo the nudge.
        page.get_by_role("button", name="Play", exact=True).click()
        page.wait_for_function("() => [...document.querySelectorAll('button')].some(b => b.textContent.includes('Pause'))", timeout=15_000)
        page.keyboard.press("Space")
        page.keyboard.press("Shift+ArrowRight")
        expect(page.get_by_text("Saved · ⌘Z undoes")).to_be_visible(timeout=10_000)
        assert split_time() == pytest.approx(before + 0.1, abs=0.002)
        page.keyboard.press("Meta+z")
        for _ in range(50):
            if split_time() == pytest.approx(before, abs=0.002):
                break
            page.wait_for_timeout(200)
        assert split_time() == pytest.approx(before, abs=0.002)

        # Cleanup: with none yet there's only the original to hear; turn on click repair, hear what it
        # removes, then add hiss reduction.
        removed = page.get_by_role("radiogroup", name="What to hear").get_by_role("radio", name="Removed")
        expect(removed).to_be_disabled()
        page.get_by_role("radiogroup", name="Click repair").get_by_role("radio", name="Normal").click()
        expect(removed).to_be_enabled(timeout=10_000)
        removed.click()
        page.get_by_role("button", name="Play", exact=True).click()
        page.wait_for_function("() => [...document.querySelectorAll('button')].some(b => b.textContent.includes('Pause'))", timeout=30_000)
        page.keyboard.press("Space")
        page.get_by_role("radiogroup", name="Hiss reduction").get_by_role("radio", name="6 dB").click()
        expect(page.get_by_role("radiogroup", name="Hiss reduction").get_by_role("radio", name="6 dB")).to_have_attribute(
            "aria-checked", "true", timeout=10_000)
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
        # Which tracks get cleaned is a column of the track list.
        expect(page.get_by_role("checkbox", name="Clean “First”")).to_be_checked()
        shoot(page, "2c-review-cleanup")

        # Correct a title; the MP3 is named after it.
        page.get_by_role("button", name="Track 2: Second").click()
        page.get_by_label("Title").fill("Second (Edit)")
        page.get_by_label("Title").press("Enter")
        expect(page.get_by_text("edited")).to_be_visible(timeout=10_000)
        shoot(page, "2b-review-editing")

        page.get_by_role("button", name="Make MP3s").click()
        expect(page.get_by_role("button", name="Show in Finder").first).to_be_visible(timeout=120_000)
        expect(page.get_by_text("2 MP3s made in")).to_be_visible()
        expect(page.get_by_text("Second (Edit)").first).to_be_visible()
        # The MP3s play from the track list, which stays editable.
        page.get_by_role("button", name="Play MP3", exact=True).first.click()
        page.wait_for_function("() => document.querySelector('audio[data-mp3]').currentTime > 0.2", timeout=10_000)
        page.get_by_role("button", name="Pause MP3", exact=True).click()
        assert page.request.get(server.rstrip("/") + page.get_by_role("link", name="Report").get_attribute("href")).ok
        shoot(page, "3-done")
        page.keyboard.press("?")
        expect(page.get_by_text("Previous or next split")).to_be_visible()
        # Changing something after the MP3s are made says they're out of date.
        page.locator("#release-0").get_by_role("button", name="Edit release info").click()   # on its heading in the tracks
        page.get_by_label("Genre").fill("House")
        page.get_by_label("Genre").press("Enter")
        expect(page.get_by_text("MP3s out of date")).to_be_visible(timeout=10_000)
        page.get_by_role("button", name="Make MP3s again").click()     # beside it, in the bar at the bottom
        expect(page.get_by_text("2 MP3s made in")).to_be_visible(timeout=120_000)

        page.get_by_role("link", name="Rips").click()
        expect(page.get_by_text("Recent rips")).to_be_visible()
        expect(page.get_by_text("Done", exact=True)).to_be_visible()
        # The rip's files have left the New rip box.
        expect(page.get_by_text("Drop the recording here")).to_be_visible()
        expect(page.get_by_text("Drop a screenshot of the tracklist here")).to_be_visible()
        shoot(page, "4-home-with-history")
        assert not errors, errors
        browser.close()


def test_settings_and_offline(server):
    from playwright.sync_api import expect, sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server)
        page.get_by_role("banner").get_by_role("link", name="Settings").click()
        expect(page.get_by_role("heading", name="Settings")).to_be_visible()
        page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
        expect(page.get_by_text("Saved", exact=True)).to_be_visible()
        shoot(page, "5-settings")

        # New rips start with the saved default.
        page.get_by_role("link", name="Rips").click()
        expect(page.get_by_text("Starts with normal cleanup")).to_be_visible()

        # With the server unreachable, a banner says so; it goes when the server answers again.
        page.route("**/api/**", lambda route: route.abort())
        page.get_by_role("banner").get_by_role("link", name="Settings").click()
        expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_visible(timeout=10_000)
        shoot(page, "6-offline")
        expect(page.get_by_text("vinylrip isn't running")).to_have_count(1)   # the banner, not the page too
        page.unroute("**/api/**")
        expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_hidden(timeout=10_000)
        expect(page.get_by_role("radiogroup", name="Default cleanup")).to_be_visible()   # loaded once back
        assert not errors, errors
        browser.close()
