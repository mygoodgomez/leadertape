"""The page as the Mac app shows it: what it tells the app and asks it, on the pretend app (`--fake-host`)."""

import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from leadertape.server.app import create_app

from conftest import offline
from e2e import (AUDIO, PAGE, RECORDING, STARTS, files_box, host_calls, host_send, host_told, in_review, made, preview_loaded, serve,
                 shoot, shown_in_finder, their_recording, until_idle, until_listening)

SHELL_TOKEN = "TEST-token-the-shell-made"

# What the Mac app's shell puts in the page before it loads (`pageScript`, mac/Sources/Leadertape/WebView.swift): its
# token among the rest, and `post`, kept here where the app hands it to WebKit.
SHELL_SCRIPT = """window.leadertapeHostCalls = [];
window.leadertapeHost = {version: "TEST", switches: {}, microphone: "allowed", token: %s,
  post: (message) => window.leadertapeHostCalls.push(message)};"""


@pytest.fixture
def shell_server(offline_rip, tmp_path):
    """The engine as the Mac app starts it (`leadertape serve --app`), with the shell's token: `server`'s recording,
    and a pretend interface playing it."""
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / RECORDING)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=SHELL_TOKEN, app_shell=True,
                     services=lambda opts: offline(), fake_input={"file": str(rec), "speed": 1})
    yield from serve(app)


def test_the_page_in_the_app_is_given_the_token_by_the_shell_in_the_browser(shell_server, new_context, tmp_path):
    """In the Mac app the engine asks every request for its token, and the page isn't written with it (issue vinylrip#141).
    The shell gives the page it (`window.leadertapeHost.token`), for the header of what the page sends itself, and puts
    it in the web view's cookies before the page loads, for everything else: the page and its scripts, the event
    streams, the recording played through the page's audio, a made file on an <audio> element, a cover, a download.
    Here the browser is the app's window: the cookie added to it as the shell adds it, and the script before the page."""
    import subprocess
    from playwright.sync_api import expect
    server = shell_server
    # Anything else on the Mac that reaches the engine is refused, the page and all.
    stranger = new_context().new_page()
    r = stranger.goto(server)
    assert r.status == 403 and SHELL_TOKEN not in r.text()
    expect(stranger.locator("body")).to_have_text("Leadertape's engine answers only the Leadertape app.")

    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_cookies([{"name": "leadertape_token", "value": SHELL_TOKEN, "url": server, "httpOnly": True,
                          "sameSite": "Strict"}])
    context.add_init_script(SHELL_SCRIPT % json.dumps(SHELL_TOKEN))
    page = context.new_page()
    seen: list[tuple[str, int, str]] = []
    page.on("response", lambda r: seen.append((r.request.resource_type, r.status, r.url)))
    with page.expect_response(lambda r: r.url.endswith("/api/record/events"), timeout=STARTS) as listening:
        page.goto(server)                                       # New rip, which listens to the interface
    assert listening.value.status == 200
    assert SHELL_TOKEN not in page.content() and page.evaluate("document.cookie") == ""       # (HttpOnly)
    # A change the page makes itself: a setting.
    page.goto(server + "#/settings/cleanup")
    page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()

    # A rip, made, by the API with the shell's token; then a made file played, on its <audio> element.
    made(page, server, token=SHELL_TOKEN)
    files = files_box(page)
    files.get_by_role("button", name="Play “First”").click()
    page.wait_for_function(f"() => {AUDIO}.currentTime > 0.2", timeout=10_000)
    files.get_by_role("button", name="Pause “First”").click()
    # The report, downloaded.
    page.get_by_role("button", name="View report").click()
    report = page.get_by_role("dialog", name="Report")
    with page.expect_download() as download:
        report.get_by_role("link", name="Save as Markdown").click()
    assert "| TEST Artist - First.mp3 |" in Path(download.value.path()).read_text()
    page.keyboard.press("Escape")
    # The recording, played through the page's audio, and a cover chosen and shown.
    page.get_by_role("button", name="Back to review").click()
    play = page.get_by_role("button", name="Play", exact=True)
    with preview_loaded(page, server):
        play.click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.keyboard.press("Space")
    cover = tmp_path / "TEST sleeve.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=300x200", "-frames:v", "1",
                    str(cover)], check=True)
    page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").click()
    page.get_by_label("Choose a cover image").set_input_files(cover)
    thumb = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").locator("img")
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=thumb.element_handle(timeout=10_000))

    assert [x for x in seen if x[1] == 403] == []
    kinds = {kind for kind, _, _ in seen}
    assert {"document", "script", "stylesheet", "fetch", "eventsource", "image"} <= kinds, kinds
    # The made file's own request (WebKit calls it `other`, Chromium `media`): played above, so let through.
    assert any(re.search(r"/files/[^/]+\.mp3$", url) and status < 300 for _, status, url in seen), seen


def test_the_pretend_app_in_the_browser(fake_host_server, page):
    """Under `--fake-host` the page is as the Mac app shows it: room for the window's buttons in the title bar, and
    the app's own switches in Settings, which the pretend app keeps. Every message to it is kept, in order; it
    answers a folder or a file with a path typed into a box, and sends the page what the app would."""
    from playwright.sync_api import expect
    # (The page also tells the app things of its own accord: that it has drawn, the theme, where the title bar is.
    # Those are the bridge's, tested below; here, only what this test makes it say.)
    calls = lambda *names: [c for c in page.evaluate("window.leadertapeHostCalls") if c["name"] in names]
    page.goto(fake_host_server + "#/settings")
    expect(page.get_by_role("heading", name="The app")).to_be_visible()
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 78         # the window's buttons go before it

    dock = page.get_by_role("switch", name="Show progress on the Dock icon")
    menu_bar = page.get_by_role("switch", name="Show the recording in the menu bar")
    expect(dock).to_have_attribute("aria-checked", "true")
    expect(menu_bar).to_have_attribute("aria-checked", "true")
    dock.click()
    menu_bar.click()
    expect(dock).to_have_attribute("aria-checked", "false")
    expect(menu_bar).to_have_attribute("aria-checked", "false")
    assert calls("setAppSwitch") == [{"name": "setAppSwitch", "args": ["dock_progress", False]},
                                     {"name": "setAppSwitch", "args": ["menu_bar", False]}]
    assert page.evaluate("window.leadertapeHost.switches") == {"menu_bar": False, "dock_progress": False,
                                                               "check_for_updates": True}
    shoot(page, "a4-settings-in-the-pretend-app")
    page.goto(fake_host_server + "#/")                    # Settings again: the switches as they were left
    page.goto(fake_host_server + "#/settings")
    expect(dock).to_have_attribute("aria-checked", "false")
    expect(menu_bar).to_have_attribute("aria-checked", "false")

    # What the app would send the page.
    page.evaluate("""() => { window.heard = [];
        addEventListener("leadertape:host", (e) => window.heard.push(e.detail)); }""")
    page.evaluate("""window.leadertapeHost.send("navigate", {hash: "#/rips"})""")
    assert page.evaluate("window.heard") == [{"name": "navigate", "hash": "#/rips"}]

    # A folder, answered with what's typed; a file, not answered (Esc).
    page.evaluate("""window.leadertapeHost.post({name: "chooseFolder", args: ["/Volumes/Records"], id: 1})""")
    panel = page.get_by_role("dialog", name="Choose a folder")
    path = panel.get_by_role("textbox", name="Path")
    expect(path).to_have_value("/Volumes/Records")
    expect(path).to_be_focused()
    shoot(page, "a4-the-pretend-folder-panel")
    path.fill("~/Music/Vinyl")
    panel.get_by_role("button", name="Choose").click()
    expect(panel).to_have_count(0)
    page.evaluate("""window.leadertapeHost.post({name: "chooseFile", args: ["locate"], id: 2})""")
    panel = page.get_by_role("dialog", name="Locate the recording")
    expect(panel.get_by_role("button", name="Choose")).to_be_disabled()      # nothing typed yet
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)     # gone, not only hidden: it answers as it closes, just after
    assert page.evaluate("window.heard")[1:] == [{"name": "answer", "id": 1, "value": "~/Music/Vinyl"},
                                                 {"name": "answer", "id": 2, "value": None}]
    assert [c["name"] for c in calls("chooseFolder", "chooseFile")] == ["chooseFolder", "chooseFile"]


# Whether the title's font was there as the page told the pretend app it's ready: asked of the font itself, the one of
# plain letters, as WebKit's document.fonts.check() can say yes of one that failed to load.
WATCH_READY = """(() => {
  let calls;
  Object.defineProperty(window, "leadertapeHostCalls", { get: () => calls, set: (list) => {
    calls = list;
    list.push = (call) => {
      if (call.name === "ready") window.fontAtReady = [...document.fonts].some((f) => /^U\\+0+-0*FF\\b/i.test(f.unicodeRange) && f.status === "loaded");
      return Array.prototype.push.call(list, call);
    };
  } });
})()"""


@pytest.mark.parametrize("font", ["slow", "missing", "never"])
def test_the_page_is_ready_once_its_title_is_in_its_font_in_the_browser(fake_host_server, page, font):
    """The app's launch screen lands its name on the page's own title as the page says it's ready: so not before the
    title's font has loaded, however slowly it comes. One that can't be had doesn't hold the page up, and one that
    doesn't come holds it up for a second. (The page's clock stands still but for that second, so that a busy Mac can't
    use it up before the font is let through.)"""
    from playwright.sync_api import expect
    page.add_init_script(WATCH_READY)
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    asked = []
    title_font = "**/jetbrains-mono-latin-wght-normal-*.woff2"
    page.route(title_font, lambda route: route.abort() if font == "missing" else asked.append(route))
    with page.expect_request(title_font):
        page.goto(fake_host_server, wait_until="commit")
    expect(page.locator("[data-window-title]")).to_have_text("Leadertape")
    if font != "missing":
        page.wait_for_timeout(300)
        assert host_calls(page, "ready") == []                              # drawn, and waiting for the font
    if font == "slow":
        for route in asked:
            route.continue_()
    if font == "never":
        page.clock.run_for(999)
        assert host_calls(page, "ready") == []
        page.clock.run_for(1)
    host_told(page, "ready")
    assert len(host_calls(page, "ready")) == 1
    assert page.evaluate("window.fontAtReady") is (font == "slow")


def test_the_page_waits_for_its_stylesheet_before_its_title_s_font_in_the_browser(fake_host_server, page):
    """It names the font, so before it's there no font seems to be missing. (The page's clock stands still, as above.)"""
    page.add_init_script(WATCH_READY)
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    held = []
    page.route("**/assets/index-*.css", held.append)
    page.goto(fake_host_server, wait_until="commit")
    page.wait_for_selector("[data-window-title]", state="attached")
    page.wait_for_timeout(300)
    assert held and host_calls(page, "ready") == []
    held[0].continue_()
    host_told(page, "ready")
    assert page.evaluate("window.fontAtReady")


def test_the_page_tells_the_app_in_the_browser(fake_host_server, page):
    """Of its own accord, the page tells the app the theme and that it has drawn, once, and where its title bar is
    and the things to click in it (the app drags the window by the rest), again whenever they move. It obeys the
    app's events: going to a page, the sidebar, full screen (no room for the window's buttons). ⌘, and ⌃⌘S are the
    app's menus' keys there, so the page leaves them to the app."""
    from playwright.sync_api import expect
    from e2e import at_rest
    page.goto(fake_host_server + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    host_told(page, "ready")
    host_told(page, "titleBar")
    assert host_calls(page, "themeChanged", "ready") == [{"name": "themeChanged", "args": ["system"]},
                                                         {"name": "ready", "args": []}]

    # The title bar: 38px, with the sidebar toggle to click, and nothing where the window's buttons are. The title,
    # "Leadertape" in the middle, is the window's: no link, and in no hole, so a press there moves the window and a
    # double-click zooms it, as on the rest of the bar.
    # The first titleBar can be in the fallback font. The page reports the new widths on a frame after the font loads.
    page.wait_for_function("document.fonts.status === 'loaded'", timeout=5_000)
    toggle = page.locator("#sidebar-toggle")
    at_rest(toggle)
    place = host_calls(page, "titleBar")[-1]["args"][0]
    # (Each hole in whole pixels, as the page rounds them: within a pixel of the box Playwright measures.)
    near = lambda el, holes: any(all(abs(h - v) <= 1 for h, v in zip(hole, (el["x"], el["y"], el["width"], el["height"])))
                                 for hole in holes)
    inside = lambda x, y, holes: any(h[0] <= x <= h[0] + h[2] and h[1] <= y <= h[1] + h[3] for h in holes)  # noqa: E731
    assert place["height"] == 38
    assert near(toggle.bounding_box(), place["holes"])
    assert all(h[0] >= 78 for h in place["holes"])
    banner = page.get_by_role("banner")
    expect(banner.get_by_role("link", name="Leadertape")).to_have_count(0)
    title = banner.locator("[data-window-title]")
    expect(title).to_have_text("Leadertape")
    for width in (1200, 1300):
        page.set_viewport_size({"width": width, "height": 900})
        box = title.bounding_box()
        assert abs(box["x"] + box["width"] / 2 - width / 2) <= 1                     # in the middle of the window
        holes = host_calls(page, "titleBar")[-1]["args"][0]["holes"]
        for x in (box["x"] + 1, box["x"] + box["width"] / 2, box["x"] + box["width"] - 1):
            assert not inside(x, box["y"] + box["height"] / 2, holes), (x, holes)
    # Told again whenever what's to click moves: in full screen, the toggle goes to the window's edge.
    told = len(host_calls(page, "titleBar"))
    host_send(page, "window", fullscreen=True)
    page.wait_for_function(f"window.leadertapeHostCalls.filter((c) => c.name === 'titleBar').length > {told}")
    assert near(toggle.bounding_box(), host_calls(page, "titleBar")[-1]["args"][0]["holes"])
    host_send(page, "window", fullscreen=False)
    expect(page.locator("[data-window-buttons]")).to_have_count(1)

    # The theme, as it's chosen.
    page.goto(fake_host_server + "#/settings")
    page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="Dark").click()
    host_told(page, "themeChanged", ["dark"])

    # ⌘, and ⌃⌘S do nothing on the page: the app's menus have them...
    page.goto(fake_host_server + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    sidebar = page.get_by_role("navigation", name="Sidebar")
    expect(sidebar).to_have_attribute("data-state", "full")
    page.keyboard.press("Control+Meta+s")
    page.keyboard.press("Meta+Comma")
    page.wait_for_timeout(300)
    expect(page).to_have_url(re.compile(r"#/rips$"))
    expect(sidebar).to_have_attribute("data-state", "full")
    # ...and send the page their events.
    host_send(page, "toggleSidebar")
    expect(sidebar).to_have_attribute("data-state", "collapsed")
    host_send(page, "toggleSidebar")
    expect(sidebar).to_have_attribute("data-state", "full")
    host_send(page, "navigate", hash="#/settings/notifications")
    expect(page.get_by_role("heading", name="Notifications")).to_be_visible()
    host_send(page, "navigate", hash="https://example.com/")      # only the page's own addresses
    page.wait_for_timeout(300)
    expect(page).to_have_url(re.compile(r"#/settings/notifications$"))

    # Full screen: the window's buttons are gone, and so is their room. Back from it, it's back.
    host_send(page, "window", fullscreen=True)
    expect(page.locator("[data-window-buttons]")).to_have_count(0)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 0
    host_send(page, "window", fullscreen=False)
    expect(page.locator("[data-window-buttons]")).to_have_count(1)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 78


@pytest.fixture
def microphone_app(offline_rip, tmp_path, monkeypatch):
    """A working interface, so only the app's microphone permission can keep Record greyed out."""
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: p.unlink())
    rec, _ = offline_rip
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False,
                     services=lambda opts: offline(), fake_input={"file": str(rec), "speed": 1}, fake_host=True)
    yield from serve(app)


def test_the_microphone_refused_in_the_browser(microphone_app, page):
    """Refusing the microphone stops the meter and prevents silent recordings. Only the applicable remedy is
    offered. The meter and Record come back by themselves once macOS allows it."""
    from playwright.sync_api import expect
    page.goto(microphone_app + "#/")
    record = page.get_by_role("button", name="Record", exact=True)
    expect(record).to_be_visible()
    until_listening(page, microphone_app)
    expect(record).to_be_enabled()
    host_told(page, "microphone")
    refused = page.get_by_text("Leadertape isn't allowed to record from your interface.")
    prompt = page.get_by_text("Press “Record”, then drop the needle.")
    expect(prompt).to_be_visible()
    again = page.get_by_role("button", name="Ask for permission again")
    expect(refused).to_have_count(0)                                  # allowed: nothing to say
    page.evaluate("""() => { window.heard = [];
        addEventListener("leadertape:host", (e) => e.detail.name === "microphone" && window.heard.push(e.detail.allowed)); }""")

    # Refused in System Settings meanwhile: said as the app comes back to the front.
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    expect(refused).to_be_visible()
    expect(record).to_be_disabled()
    expect(prompt).to_have_count(0)
    expect(page.get_by_role("alert").filter(has_text="isn't allowed to record")).to_be_visible()
    expect(page.get_by_role("button", name="Choose a file")).to_be_enabled()
    until_idle(page, microphone_app, 5)
    expect(again).to_be_visible()
    shoot(page, "b2-microphone-refused")
    # “Ask for permission again”, and refused again: still said.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'denied'")
    again.click()
    host_told(page, "askForMicrophone")
    page.wait_for_function("window.heard.length === 2")
    assert page.evaluate("window.heard") == ["denied", "denied"]
    expect(refused).to_be_visible()
    expect(record).to_be_disabled()
    # Allowed this time: the notice goes by itself.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'allowed'")
    again.click()
    expect(refused).to_have_count(0)
    assert page.evaluate("window.heard")[-1] == "allowed"
    assert len(host_calls(page, "askForMicrophone")) == 2
    until_listening(page, microphone_app)
    expect(record).to_be_enabled()
    expect(prompt).to_be_visible()
    shoot(page, "b2-microphone-allowed")

    # Refused while New rip wasn't showing: it asks as it opens.
    page.evaluate("window.leadertapeHost.answers.microphone = 'denied'")
    page.goto(microphone_app + "#/rips")
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    asked = len(host_calls(page, "microphone"))
    page.goto(microphone_app + "#/")
    expect(refused).to_be_visible()
    expect(record).to_be_disabled()
    assert len(host_calls(page, "microphone")) == asked + 1
    # Not the person's to allow (`restricted`): said, without a button. Being asked (`unasked`): nothing.
    page.evaluate("window.leadertapeHost.refuseMicrophone('restricted')")
    expect(page.get_by_text("This Mac's administrator decides that.")).to_be_visible()
    expect(refused).to_be_visible()
    expect(record).to_be_disabled()
    expect(again).to_have_count(0)
    shoot(page, "b2-microphone-restricted")
    page.evaluate("window.leadertapeHost.refuseMicrophone('unasked')")
    expect(refused).to_have_count(0)
    until_listening(page, microphone_app)
    expect(record).to_be_enabled()
    # Where macOS asks again only once Leadertape opens again (macOS 14, issue #52): “Ask for permission again”
    # forgets the refusal, and the notice offers “Open Leadertape again” in its place.
    page.evaluate("window.leadertapeHost.answers.microphoneAgain = 'reopen'")
    page.evaluate("window.leadertapeHost.refuseMicrophone()")
    again.click()
    expect(page.get_by_text("macOS will ask when Leadertape opens again.")).to_be_visible()
    expect(refused).to_be_visible()
    expect(record).to_be_disabled()
    expect(again).to_have_count(0)
    shoot(page, "b2-microphone-reopen")
    page.get_by_role("button", name="Open Leadertape again").click()
    host_told(page, "openAgain")
    until_idle(page, microphone_app, 5)


def test_record_checks_the_microphone_again_before_starting_in_the_browser(microphone_app, page):
    """If the permission changed before the window heard about it, even pressing Record starts no recording."""
    from playwright.sync_api import expect
    starts = []

    def started(request):
        if request.url == microphone_app + "api/record" and request.method == "POST":
            starts.append(request.post_data_json["mode"])

    page.on("request", started)
    page.goto(microphone_app)
    record = page.get_by_role("button", name="Record", exact=True)
    until_listening(page, microphone_app)
    expect(record).to_be_enabled()
    page.evaluate("window.leadertapeHost.answers.microphone = 'denied'")
    record.click()
    expect(page.get_by_role("button", name="Ask for permission again")).to_be_visible()
    until_idle(page, microphone_app, 5)
    assert "record" not in starts
    page.get_by_role("button", name="Ask for permission again").click()
    until_listening(page, microphone_app)
    record.click()
    expect(page).to_have_url(re.compile(r"#/rip/"), timeout=STARTS)
    assert starts.count("record") == 1

    # The rip's own Record box checks permission too, even if the refusal came while it wasn't showing.
    page.evaluate("window.leadertapeHost.refuseMicrophone('restricted')")
    page.get_by_role("button", name="Start again").click()
    expect(page.get_by_text("This Mac's administrator decides that.")).to_be_visible()
    expect(record).to_be_disabled()
    until_idle(page, microphone_app, 5)

    page.goto(microphone_app + "#/settings/recording")
    expect(page.get_by_text("This Mac's administrator decides that.")).to_be_visible()
    expect(page.get_by_role("button", name="Measure again")).to_have_count(0)
    shoot(page, "b2-microphone-settings")
    page.evaluate("window.leadertapeHost.refuseMicrophone('allowed')")
    until_listening(page, microphone_app)
    expect(page.get_by_role("button", name="Measure again")).to_be_visible()
    page.goto(microphone_app + "#/rips")
    until_idle(page, microphone_app, 5)


def test_a_menu_leaves_the_field_first_in_the_browser(fake_host_folders_server, page):
    """A menu that goes to another page (Settings…, New Rip, Rips) leaves the field being typed in first, as ⌘, does in
    a browser: a field that saves as it's left is saved, not taken away with what was typed."""
    from playwright.sync_api import expect
    server = fake_host_folders_server
    page.goto(server + "#/settings/files-and-output")
    page.get_by_role("button", name="Add Your own words").first.click()
    field = page.get_by_role("textbox", name="Your own words in the file's name")
    expect(field).to_be_focused()
    field.fill("TEST words")
    with page.expect_response(lambda r: r.request.method != "GET" and r.url == server + "api/settings") as saved:
        host_send(page, "navigate", hash="#/rips")
    assert saved.value.ok, saved.value.text()
    expect(page.get_by_role("heading", name="Rips")).to_be_visible()
    assert page.request.get(server + "api/settings").json()["output"]["name"] == "{artist} - {title} - TEST words"


def test_choosing_a_recording_asks_the_app_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """In the app, New rip's "Choose a file" is the Mac's file panel, not the browser's file box, and the recording
    chosen is a rip where it is: not copied into the Recordings folder."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    boxes = []
    page.on("filechooser", lambda box: boxes.append(box))
    page.goto(server)
    page.get_by_role("button", name="Choose a file").click()
    panel = page.get_by_role("dialog", name="Choose a recording")
    expect(panel).to_be_visible()
    assert host_calls(page, "chooseFile")[0]["args"] == ["open"]
    page.keyboard.press("Escape")                                          # cancelled: nothing
    expect(page.locator("dialog")).to_have_count(0)
    expect(page.get_by_role("alert")).to_have_count(0)
    page.get_by_role("button", name="Choose a file").click()
    panel.get_by_role("textbox", name="Path").fill(str(tmp_path / "TEST theirs" / "side-a.wav"))
    panel.get_by_role("button", name="Choose").click()
    expect(page.get_by_text("There's no recording “side-a.wav”")).to_be_visible()
    page.get_by_role("button", name="Choose a file").click()
    panel.get_by_role("textbox", name="Path").fill(str(side))
    panel.get_by_role("button", name="Choose").click()
    page.wait_for_url(re.compile(r"#/rip/"))
    rip = page.url.rsplit("/", 1)[1]
    job = page.request.get(f"{server}api/jobs/{rip}").json()
    assert job["recording"] == str(side) and not job["ours"]
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [RECORDING]          # no copy
    assert not boxes


def test_a_recording_dropped_in_the_app_is_used_where_it_is_in_the_browser(fake_host_rip_server, offline_rip, tmp_path,
                                                                           page):
    """In the app, a recording dropped on New rip is a rip where it is: the page gets the file's bytes, and asks
    the app where it was dropped from. Nothing is uploaded or copied. If the app can't say, the page says so."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if "/api/upload" in r.url else None)
    page.goto(server)
    expect(page.get_by_text("The file stays where it is.")).to_be_visible()

    def drop(name):
        page.evaluate("""(name) => {
            const dt = new DataTransfer();
            dt.items.add(new File(["TEST"], name, { type: "audio/aiff" }));
            for (const type of ["dragover", "drop"])
                window.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
        }""", name)
    # The app has nothing for it (no path, or another file's).
    page.evaluate("window.leadertapeHost.answers.dropped = null")
    drop(side.name)
    expect(page.get_by_text(f"Leadertape couldn't tell where “{side.name}” was dropped from. Use “Choose a file” instead.")
           ).to_be_visible()
    assert host_calls(page, "dropped") == [{"name": "dropped", "args": [], "id": host_calls(page, "dropped")[0]["id"]}]
    page.get_by_role("button", name="Dismiss").click()
    expect(page.get_by_text(f"couldn't tell where “{side.name}”")).to_have_count(0)
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(tmp_path / "TEST elsewhere.aif"))
    drop(side.name)
    expect(page.get_by_text(f"couldn't tell where “{side.name}”")).to_be_visible()
    assert len(host_calls(page, "dropped")) == 2
    # The app says where: a rip of it there, with the release info in the box.
    page.get_by_label("Release info").fill(PAGE)
    page.evaluate("(p) => { window.leadertapeHost.answers.dropped = [p]; }", str(side))
    drop(side.name)
    page.wait_for_url(re.compile(r"#/rip/"))
    rip = page.url.rsplit("/", 1)[1]
    job = page.request.get(f"{server}api/jobs/{rip}").json()
    assert job["recording"] == str(side) and not job["ours"] and job["tracklist"]
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [RECORDING]          # no copy
    assert not uploads


def checksum_read(page, server, rip):
    """Until the rip's recording's checksum has been read (in the background, as the rip is made)."""
    deadline = time.monotonic() + 30
    while page.request.get(f"{server}api/jobs/{rip}").json()["checksum"] is None:
        assert time.monotonic() < deadline, "the checksum wasn't read"
        page.wait_for_timeout(50)


def test_a_moved_recording_is_located_in_the_browser(fake_host_rip_server, offline_rip, tmp_path, page):
    """A rip whose recording has been moved says it can't find it, and where it was. In the app, “Locate…” opens
    the file panel at that folder; a different recording is refused, and the same one, where it is now, is taken."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    side = their_recording(offline_rip, tmp_path)
    page.goto(server)
    token = page.locator('meta[name="leadertape-token"]').get_attribute("content")
    r = page.request.post(f"{server}api/inbox/local", headers={"x-leadertape-token": token}, data={"path": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    checksum_read(page, server, rip)
    moved = tmp_path / "TEST moved" / "TEST renamed.aif"
    moved.parent.mkdir()
    side.rename(moved)
    other = their_recording(offline_rip, tmp_path, "TEST side B.aif")
    with open(other, "r+b") as f:                                           # the same length, another recording
        f.seek(-4, os.SEEK_END)
        f.write(b"TEST")

    page.goto(f"{server}#/rip/{rip}")
    missing = page.get_by_text("Can't find “TEST side A.aif”.")
    expect(missing).to_be_visible()
    page.get_by_role("button", name="Locate…").click()
    panel = page.get_by_role("dialog", name="Locate the recording")
    expect(panel).to_be_visible()
    assert host_calls(page, "chooseFile")[-1]["args"] == ["locate", str(side.parent)]
    expect(panel.get_by_role("textbox", name="Path")).to_have_value(str(side.parent) + "/")
    panel.get_by_role("textbox", name="Path").fill(str(other))
    panel.get_by_role("button", name="Choose").click()
    expect(page.get_by_role("alert").filter(has_text="That's a different recording.")).to_be_visible()
    expect(missing).to_be_visible()
    shoot(page, "6-rip-recording-missing-in-the-app")

    page.get_by_role("button", name="Locate…").click()
    panel.get_by_role("textbox", name="Path").fill(str(moved))
    panel.get_by_role("button", name="Choose").click()
    expect(missing).to_have_count(0)
    assert page.request.get(f"{server}api/jobs/{rip}").json()["recording"] == str(moved)


def test_a_missing_recording_in_a_browser(server, offline_rip, tmp_path, page):
    """In a browser the rip says the same, but can't offer “Locate…”: a browser can't hand over a file's path. Put
    back, the rip finds it again by itself."""
    from playwright.sync_api import expect
    side = their_recording(offline_rip, tmp_path)
    page.goto(server)
    token = page.locator('meta[name="leadertape-token"]').get_attribute("content")
    r = page.request.post(f"{server}api/jobs", headers={"x-leadertape-token": token}, data={"recording": str(side)})
    assert r.ok, r.text()
    rip = r.json()["id"]
    away = side.rename(tmp_path / "TEST away.aif")
    page.goto(f"{server}#/rip/{rip}")
    missing = page.get_by_text("Can't find “TEST side A.aif”.")
    expect(missing).to_be_visible()
    expect(page.get_by_text("Put it back there")).to_be_visible()
    expect(page.get_by_role("button", name="Locate…")).to_have_count(0)
    away.rename(side)                                                       # put back: seen as the page asks again
    expect(missing).to_have_count(0, timeout=15_000)


def test_the_app_menus_on_a_rip_in_the_browser(fake_host_rip_server, page, monkeypatch):
    """The success screen tells the app File › Show in Finder can be used while it's up, and does what “Show
    files” does when it's chosen; gone, it tells the app so. Edit › Undo undoes the review's last edit, as ⌘Z
    does, and Help › Keyboard Shortcuts shows the review's, as ? does."""
    from playwright.sync_api import expect
    server = fake_host_rip_server
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p).name))
    plan_url = made(page, server)
    host_told(page, "menus", [{"showInFinder": True}])
    host_send(page, "showInFinder")
    shown_in_finder(page, shown, ["TEST Artist - First.mp3"])
    host_send(page, "navigate", hash="#/rips")
    host_told(page, "menus", [{"showInFinder": False}])
    assert [c["args"][0]["showInFinder"] for c in host_calls(page, "menus")][-2:] == [True, False]

    # Edit › Undo, on the review: the nudge undone.
    page.goto(plan_url.replace("api/jobs/", "#/rip/").removesuffix("/plan"))
    expect(in_review(page)).to_be_visible()
    first = lambda: page.request.get(plan_url).json()["tracks"][0]
    before = first()["starts_at"]
    page.keyboard.press("Shift+ArrowLeft")
    expect(page.get_by_text("Saved · Undo with ⌘Z")).to_be_visible(timeout=10_000)
    assert first()["starts_at"] == pytest.approx(before - 0.1, abs=0.002)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url == plan_url) as answer:
        host_send(page, "undo")
    answer.value.finished()
    assert first()["starts_at"] == pytest.approx(before, abs=0.002) and not first()["start_set"]

    shortcuts = page.get_by_role("dialog", name="Keyboard shortcuts")
    expect(shortcuts).to_have_count(0)
    host_send(page, "shortcuts")
    expect(shortcuts).to_be_visible()
