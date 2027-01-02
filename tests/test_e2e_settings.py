"""Settings in the browser, and as the Mac app shows it."""

import re

import pytest

from leadertape.server.app import create_app

from conftest import offline
from e2e import (host_calls, host_send, host_told, let_go, record_phase, resize, serve, shoot, two_lines, until, until_idle,
                 until_true)


def test_settings_and_offline(server, page):
    from playwright.sync_api import expect
    page.goto(server)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    tabs = page.get_by_role("navigation", name="Settings")
    expect(tabs.get_by_role("link", name="General")).to_have_attribute("aria-current", "page")
    tabs.get_by_role("link", name="Cleanup").click()
    expect(page).to_have_url(re.compile(r"#/settings/cleanup$"))
    expect(page.get_by_role("heading", name="Default Cleanup Settings")).to_be_visible()
    # Each level says what it takes out. Changed, it says that it's for new rips, until another tab's opened.
    levels = page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio")
    expect(levels).to_have_text(["OffNothing taken out", "GentleLoud clicksRumble", "NormalClicksRumble",
                                 "StrongClicksRumbleSome crackleSome hiss"])
    new_rips = page.get_by_text("New rips will use this. Rips you've started stay as they are.")
    expect(new_rips).to_have_count(0)
    page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    expect(new_rips).to_be_visible()
    # Loudness's target and limit go on a line of their own, under the choice.
    level = page.get_by_role("radiogroup", name="Default volume")
    level.get_by_role("radio", name="Loudness").click()
    expect(page.get_by_label("LUFS")).to_be_visible()
    assert two_lines(level, page.get_by_label("LUFS"), page.get_by_label("Max limit dB"))
    level.get_by_role("radio", name="Peak −1 dB").click()
    expect(page.get_by_label("LUFS")).to_be_hidden()
    shoot(page, "5-settings-cleanup")
    tabs.get_by_role("link", name="Files & Output").click()
    expect(page).to_have_url(re.compile(r"#/settings/files-and-output$"))
    expect(page.get_by_role("heading", name="Output Format")).to_be_visible()
    expect(new_rips).to_have_count(0)
    # One format at a time: choosing one replaces the other.
    fmt = page.get_by_role("radiogroup", name="Format")
    fmt.get_by_role("radio", name="AIFF").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "true")
    expect(fmt.get_by_role("radio", name="MP3")).to_have_attribute("aria-checked", "false")
    fmt.get_by_role("radio", name="MP3").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "false")
    expect(new_rips).to_have_count(1)                                           # (under the box changed, not Names too)
    shoot(page, "5-settings")
    expect(page.get_by_role("group", name="File name")).to_be_visible()         # (on the same pane, Files & Output)

    # The folders given to `leadertape serve` are shown, on the same pane, and not to be typed over.
    main = page.get_by_role("main")
    expect(main.get_by_text(re.compile(r"› inbox // set by “leadertape serve”$"))).to_be_visible()
    expect(main.get_by_text(re.compile(r"› out // set by “leadertape serve”$"))).to_be_visible()
    expect(page.get_by_label("Recordings folder")).to_have_count(0)

    # Auto-stop, on the Recording pane: off to start with, its time greyed out until it's on.
    tabs.get_by_role("link", name="Recording").click()
    auto = page.get_by_role("switch", name="Auto-stop recording when the record ends")
    after = page.get_by_role("combobox", name="Auto-stop after")
    expect(auto).to_have_attribute("aria-checked", "false")
    expect(page.get_by_text("When it's off, the recording runs until you press “Stop”.", exact=True)).to_be_visible()
    expect(after).to_have_text("1 minute")
    expect(after).to_be_disabled()
    after.scroll_into_view_if_needed()
    shoot(page, "5-settings-auto-stop-off")
    auto.click()
    expect(auto).to_have_attribute("aria-checked", "true")
    after.click()
    # 30 seconds is the shortest: a quiet passage can be taken for the run-out.
    expect(page.get_by_role("listbox", name="Auto-stop after").get_by_role("option")).to_have_text(
        ["30 seconds", "1 minute", "2 minutes", "5 minutes"])
    page.get_by_role("option", name="30 seconds").click()
    expect(after).to_have_text("30 seconds")
    page.reload()
    expect(page.get_by_role("combobox", name="Auto-stop after")).to_have_text("30 seconds")
    shoot(page, "5-settings-recording")

    # New rips start with the saved default. Auto-stop is in Settings only, not ticked on New rip.
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    makes = page.get_by_role("region", name="This rip will make")
    expect(makes.get_by_role("combobox", name="Cleanup")).to_have_text("CleanupNormal")
    expect(makes.get_by_role("combobox", name="Volume")).to_have_text("VolumePeak −1 dB")
    expect(page.get_by_text("Stop by itself when the record ends")).to_have_count(0)

    # With the server unreachable, a banner says so; it goes when the server answers again.
    page.route("**/api/**", lambda route: route.abort())
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    # Before the next click: the banner moves the page down as it comes, and a click it comes in the middle of (after
    # the press, before the release) lands on nothing.
    expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_visible(timeout=10_000)
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Cleanup").click()
    expect(page).to_have_url(re.compile(r"#/settings/cleanup$"))
    shoot(page, "6-offline")
    expect(page.get_by_text("Leadertape isn't running")).to_have_count(1)   # the banner, not the page too
    page.unroute("**/api/**")
    expect(page.get_by_role("status").filter(has_text="isn't running")).to_be_hidden(timeout=10_000)
    expect(page.get_by_role("radiogroup", name="Default cleanup")).to_be_visible()   # loaded once back


@pytest.fixture
def notifying_server(offline_rip, tmp_path, monkeypatch):
    """A server that sends notifications, into `.sent` instead of macOS."""
    sent: list[str] = []
    monkeypatch.setattr("leadertape.inputs.notify", sent.append)
    here = tmp_path / "notifying"                  # (beside `server`'s, which a test may want too)
    app = create_app(here / "inbox", here / "out", home=here / "home", services=lambda opts: offline(),
                     fake_input={"file": None})        # (no interface: see `server`)
    for url in serve(app):
        yield url, sent


def test_notifications_in_the_browser(notifying_server, server, page):
    from playwright.sync_api import expect
    url, sent = notifying_server
    page.goto(url)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Notifications").click()
    expect(page.get_by_role("heading", name="Notifications")).to_be_visible()
    # Each is beside one as macOS shows it. The switch for all of them goes halfway when some are on; off, they all are,
    # and pressed from there, on.
    every = page.get_by_role("switch", name="All notifications")
    expect(every).to_have_attribute("aria-checked", "true")
    for says in ("Ready to review: Halden Ross – Night Shift EP", "Files made: Halden Ross – Night Shift EP",
                 "Making the files failed: Pale Circuit – Chalk Lines",
                 "Recording stopped at 14:02: the interface went away. Halden Ross – Night Shift EP",
                 "Needle's up: Halden Ross – Night Shift EP, 25:46 recorded"):
        expect(page.get_by_text(says, exact=True)).to_be_visible()
    expect(page.get_by_text("Leadertape is in front")).to_have_count(0)      # (the app's: a browser has none of it)
    made = page.get_by_role("switch", name="Files made")
    expect(made).to_have_attribute("aria-checked", "true")
    made.click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("switch", name="Files made")).to_have_attribute("aria-checked", "false")
    expect(page.get_by_role("switch", name="Ready to review")).to_have_attribute("aria-checked", "true")
    expect(every).to_have_attribute("aria-checked", "mixed")
    five = [page.get_by_role("switch", name=name, exact=True) for name in (
        "Ready to review", "Files made", "Something failed", "A recording stopped by itself",
        "A recording reached the end of the record")]
    every.click()                                                            # halfway: all on
    expect(every).to_have_attribute("aria-checked", "true")
    for one in five:
        expect(one).to_have_attribute("aria-checked", "true")
    every.click()
    expect(every).to_have_attribute("aria-checked", "false")
    for one in five:
        expect(one).to_have_attribute("aria-checked", "false")
    expect(page.get_by_role("button", name="Send a test notification")).to_be_disabled()
    expect(page.get_by_text("Switch one on first.")).to_be_visible()
    five[2].click()                                                          # one on: only that one
    expect(every).to_have_attribute("aria-checked", "mixed")
    expect(five[0]).to_have_attribute("aria-checked", "false")
    until_true(lambda: page.request.get(url + "api/settings").json()["notify"] == {
        "on": True, "review": False, "made": False, "failed": True, "take_stopped": False, "take_end": False})
    # The test is sent whichever are switched on.
    page.get_by_role("button", name="Send a test notification").click()
    expect(page.get_by_text("Sent. If nothing appeared")).to_be_visible()
    assert sent == ["Leadertape notifications are working"]
    shoot(page, "7-notifications")

    # Started with --no-notify: the switches can't be changed, and it says why.
    page.goto(server)
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="Settings").click()
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Notifications").click()
    expect(page.get_by_text("Off: Leadertape was started with")).to_be_visible()
    expect(page.get_by_role("switch", name="All notifications")).to_be_disabled()
    expect(page.get_by_role("switch", name="Ready to review")).to_be_disabled()
    expect(page.get_by_role("button", name="Send a test notification")).to_be_disabled()


def test_theme_in_the_browser(server, new_context):
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, color_scheme="light")
    page = context.new_page()
    theme = lambda: page.evaluate("document.documentElement.dataset.theme")
    paper = lambda: page.evaluate("getComputedStyle(document.documentElement).backgroundColor")
    page.goto(server + "#/settings")
    group = page.get_by_role("radiogroup", name="Theme")

    # System, to start with: it follows the OS, as it changes, with the page open.
    expect(group.get_by_role("radio", name="System")).to_have_attribute("aria-checked", "true")
    assert theme() == "light" and paper() == "rgb(242, 242, 240)"
    expect(page.get_by_text("Light now, as the system is.", exact=True)).to_be_visible()
    page.emulate_media(color_scheme="dark")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert paper() == "rgb(11, 11, 11)"
    expect(page.get_by_text("Dark now, as the system is.", exact=True)).to_be_visible()
    shoot(page, "7-settings-theme")

    # Light or Dark wins over the OS.
    group.get_by_role("radio", name="Light").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    assert paper() == "rgb(242, 242, 240)"
    page.emulate_media(color_scheme="light")
    # Switching snaps every control to the other theme, rather than those with a hover fade fading into it
    # while the page snaps: System, unchosen throughout, is in dark's --ink-2 by the next frame.
    assert page.evaluate("""async () => {
        const radio = (name) => [...document.querySelectorAll('[role=radiogroup][aria-label=Theme] button')]
          .find((b) => b.textContent === name);
        radio('Dark').click();
        await new Promise((r) => requestAnimationFrame(r));
        return getComputedStyle(radio('System')).color;
    }""") == "rgb(194, 194, 192)"
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert page.evaluate("document.querySelector('meta[name=color-scheme]').content") == "dark"

    # It's kept, and set before the app's script runs, so the page never shows light first: with the
    # script held back, the page is already dark.
    page.route("**/assets/*.js", lambda route: route.abort())
    page.reload()
    assert theme() == "dark" and paper() == "rgb(11, 11, 11)"
    page.unroute("**/assets/*.js")
    page.reload()
    expect(page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="Dark")).to_have_attribute(
        "aria-checked", "true")

    # Kept in this browser only: another still follows its own system.
    other = new_context(color_scheme="light").new_page()
    other.goto(server)
    expect(other.locator("html")).to_have_attribute("data-theme", "light")

    # A choice made in one tab reaches the others in the same browser.
    tab = context.new_page()
    tab.goto(server)
    expect(tab.locator("html")).to_have_attribute("data-theme", "dark")
    page.get_by_role("radiogroup", name="Theme").get_by_role("radio", name="System").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    expect(tab.locator("html")).to_have_attribute("data-theme", "light")
    assert page.evaluate("localStorage.getItem('leadertape-theme')") is None   # System is no choice kept


@pytest.mark.looks("Settings.tsx", "RecordParts.tsx")
def test_settings_recording_grows_with_the_pane_in_the_browser(server, page):
    """Settings › Recording: the interface's fields, its meters and their words are as wide as the pane, up to a
    width that reads well (56 rem for the fields, 100 characters for a hint), not a narrow column with room beside
    it."""
    from playwright.sync_api import expect
    page.goto(server + "#/settings/recording")
    interface = page.get_by_role("combobox", name="Interface")
    expect(interface).to_have_text("Test input")
    refresh = page.get_by_role("main").get_by_role("button", name="Refresh the list")
    hint = page.get_by_text("It records at the sample rate the interface is set to")
    level = page.get_by_text("Leadertape can't change the interface's gain: turn its knob.")
    column = hint.locator("..")                        # the row's, beside its name
    fields = lambda: refresh.locator("..").bounding_box()["width"]       # noqa: E731  (the pickers and the refresh)
    char = page.evaluate("""() => { const s = document.createElement("span"); s.className = "text-xs";
        s.textContent = "0".repeat(100); document.body.append(s); const w = s.getBoundingClientRect().width; s.remove();
        return w / 100; }""")
    rem = page.evaluate("() => parseFloat(getComputedStyle(document.documentElement).fontSize)")
    for width in (1100, 1600, 2400):
        resize(page, width)
        room = column.bounding_box()["width"]
        assert abs(fields() - min(room, 56 * rem)) <= 1, (width, fields(), room)
        for words in (hint, level):
            assert abs(words.bounding_box()["width"] - min(room, 100 * char)) <= 1, (width, words.bounding_box(), room)
    assert fields() == 56 * rem and room > 56 * rem            # at 2400 px, as wide as they go, with room to spare


def test_settings_panes_in_the_browser(server, page):
    """Settings opens on the pane its address names (General when it names none, or one there isn't); the
    sidebar's interface opens Recording. The Mac app's own switches never show in a browser. The rumble filter
    follows the cleanup preset until it's changed; mono bass is 100 Hz when on."""
    from playwright.sync_api import expect
    tabs = page.get_by_role("navigation", name="Settings")
    page.goto(server + "#/settings/recording")
    expect(tabs.get_by_role("link", name="Recording")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("heading", name="The end of the record")).to_be_visible()
    expect(page.get_by_role("combobox", name="Interface")).to_have_text("Test input")
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)   # it listens, kept or not
    page.goto(server + "#/settings/nothing-here")
    expect(tabs.get_by_role("link", name="General")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("radiogroup", name="Theme")).to_be_visible()
    expect(page.get_by_role("heading", name="The app")).to_have_count(0)
    expect(page.get_by_text("Show the recording in the menu bar")).to_have_count(0)
    assert page.locator("#sidebar-toggle").bounding_box()["x"] == 0         # no room for the window's buttons
    tabs.get_by_role("link", name="Files & Output").click()
    expect(page.get_by_role("heading", name="Folders")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^Change"))).to_have_count(0)   # the app's folder panel
    # Files and Output were two panes, and are one: their old addresses open it, at its own address.
    expect(tabs.get_by_role("link")).to_have_text(
        ["General", "Recording", "Cleanup", "Files & Output", "Notifications", "Discogs"])
    for old in ("files", "output"):
        page.goto(server + f"#/settings/{old}")
        expect(page).to_have_url(re.compile(r"#/settings/files-and-output$"))
        expect(tabs.get_by_role("link", name="Files & Output")).to_have_attribute("aria-current", "page")
        expect(page.get_by_role("main").get_by_role("heading", level=2)).to_have_text(
            ["Output format", "Folders", "Names"], ignore_case=True)      # what's made first, then where, then names
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name=re.compile(r"^Interface")).click()
    expect(page).to_have_url(re.compile(r"#/settings/recording$"))
    expect(tabs.get_by_role("link", name="Recording")).to_have_attribute("aria-current", "page")

    tabs.get_by_role("link", name="Cleanup").click()
    cleanup = page.get_by_role("radiogroup", name="Default cleanup")
    rumble = page.get_by_role("switch", name="Rumble filter")
    mono = page.get_by_role("switch", name="Mono bass", exact=True)
    saved = lambda: page.request.get(server + "api/settings").json()
    expect(cleanup.get_by_role("radio", name="Off")).to_have_attribute("aria-checked", "true")
    expect(rumble).to_have_attribute("aria-checked", "false")
    cleanup.get_by_role("radio", name="Gentle").click()
    expect(rumble).to_have_attribute("aria-checked", "true")                # as the preset says
    assert saved()["derumble"] is None
    rumble.click()
    expect(rumble).to_have_attribute("aria-checked", "false")
    cleanup.get_by_role("radio", name="Strong").click()
    expect(cleanup.get_by_role("radio", name="Strong")).to_have_attribute("aria-checked", "true")
    expect(rumble).to_have_attribute("aria-checked", "false")               # changed, it stays as it was left
    assert saved()["derumble"] is False
    expect(mono).to_have_attribute("aria-checked", "false")
    mono.click()
    expect(mono).to_have_attribute("aria-checked", "true")
    assert saved()["mono_bass"] == 100
    mono.click()
    expect(mono).to_have_attribute("aria-checked", "false")
    assert saved()["mono_bass"] is None
    shoot(page, "5-settings-cleanup-low-end")
    tabs.get_by_role("link", name="Discogs").click()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    shoot(page, "5-settings-discogs")


def test_discogs_is_suggested_only_where_it_can_be_asked(server, page, tmp_path, monkeypatch):
    """Run from source, with no app key and no token, the release info box suggests no Discogs link (it couldn't be
    read), only a copied Discogs page; a token saved in Settings brings Discogs back without a reload, and removing it
    takes it away. With Leadertape's own key, as the app has, Settings has no Discogs pane, unless Discogs turns the
    key away: then it's back, asking for a token. The notice Discogs asks for is in the pane (issue vinylrip#83)."""
    from playwright.sync_api import expect

    from leadertape.catalogs import discogs
    hint = lambda: page.get_by_text(re.compile(r"^Or paste a .* link, or type the tracks"))          # noqa: E731
    page.goto(server)
    expect(hint()).to_have_text("Or paste a MusicBrainz or Bandcamp link, or type the tracks, one a line.")
    page.goto(server + "#/settings/discogs")
    expect(page.get_by_text("Without it, paste the release's Discogs page instead of its link.")).to_be_visible()
    expect(page.get_by_text("isn't affiliated with, sponsored or endorsed by Discogs", exact=False)).to_be_visible()
    page.get_by_label("Discogs token").fill("TEST-token")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved", exact=True).first).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Or paste a Discogs, MusicBrainz or Bandcamp link, or type the tracks, one a line.")
    page.goto(server + "#/settings/discogs")
    page.get_by_role("button", name="Remove").click()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Or paste a MusicBrainz or Bandcamp link, or type the tracks, one a line.")
    # The app's own key: Discogs is there, and Settings has no Discogs pane, as there's nothing in it to set. Its
    # address opens General.
    (tmp_path / "discogs-app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "discogs-app.json"))
    tabs = page.get_by_role("navigation", name="Settings")
    page.goto(server + "#/settings/discogs")
    expect(page).to_have_url(re.compile(r"#/settings/general$"))
    expect(tabs.get_by_role("link")).to_have_text(["General", "Recording", "Cleanup", "Files & Output", "Notifications"])
    expect(page.get_by_label("Discogs token")).to_have_count(0)
    shoot(page, "83-settings-own-key")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Or paste a Discogs, MusicBrainz or Bandcamp link, or type the tracks, one a line.")
    # Discogs turns the key away: a token is asked for, and its links aren't suggested.
    monkeypatch.setattr(discogs, "_turned_away", True)
    page.goto(server + "#/settings/general")
    tabs.get_by_role("link", name="Discogs").click()
    expect(page.get_by_text("Discogs has stopped accepting Leadertape's own key", exact=False)).to_be_visible()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    shoot(page, "83-settings-discogs-key-turned-away")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Or paste a MusicBrainz or Bandcamp link, or type the tracks, one a line.")


def test_what_recordings_are_kept_as_in_the_browser(own_folders, page):
    """Files & Output, under the Recordings folder: FLAC, a new install's, or WAV, saved as it's pressed."""
    from playwright.sync_api import expect
    server, _ = own_folders
    page.goto(server + "#/settings/files-and-output")
    keep = page.get_by_role("main").get_by_role("radiogroup", name="Keep recordings as")
    flac, wav = keep.get_by_role("radio", name="FLAC"), keep.get_by_role("radio", name="WAV")
    expect(flac).to_be_checked()
    expect(page.get_by_text("Where new recordings go. Files you drop on New rip are copied here.")).to_be_visible()
    expect(page.get_by_text("The same audio quality either way. FLAC takes about 40% less space. WAV opens in more audio editors.")).to_be_visible()
    wav.click()
    expect(wav).to_be_checked()
    until_true(lambda: page.request.get(server + "api/settings").json()["keep_as"] == "wav")
    page.reload()
    expect(wav).to_be_checked()
    expect(flac).not_to_be_checked()


def test_the_files_pane_in_the_browser(own_folders, page, monkeypatch):
    """Where recordings and files go, and what they're called: a folder reads as the page writes one, is shown in the
    Finder when pressed, and with Change… is typed over as a path, checked as you leave it. The example follows the
    folder and the names."""
    from playwright.sync_api import expect
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append(p))
    server, home = own_folders
    saved = lambda: page.request.get(server + "api/settings").json()                # noqa: E731
    page.goto(server + "#/settings/files-and-output")
    main = page.get_by_role("main")
    recordings, files = main.get_by_role("group", name="Recordings folder"), main.get_by_role("group", name="Processed files folder")
    path = lambda which: which.get_by_role("button").first                          # noqa: E731
    expect(path(recordings)).to_have_text("Music › Leadertape › Raw Recordings")
    expect(path(recordings)).to_have_attribute("aria-description", f"Show in Finder\n{home / 'Music/Leadertape/Raw Recordings'}")
    expect(path(files)).to_have_text("Music › Leadertape › Processed Rips")
    looks = main.get_by_text("Processed Rips › Halden Ross - Night Shift EP › Halden Ross - Tannoy.mp3", exact=True)
    expect(looks).to_be_visible()
    shoot(page, "f3-1-files-pane")
    path(files).click()                                                          # (not there until files are made)
    expect(main.get_by_role("alert")).to_have_text("There's no folder Processed Rips yet: it's made when it's first needed.")
    (home / "Music/Leadertape/Processed Rips").mkdir(parents=True)
    path(files).click()
    until_true(lambda: shown == [(home / "Music/Leadertape/Processed Rips",)])
    expect(main.get_by_role("alert")).to_have_count(0)

    # Changed, it's a path, to type over. Left as it was, nothing's saved, nor with Esc.
    def typing(which):
        which.get_by_role("button", name=re.compile("^Change")).click()
        field = which.get_by_role("textbox")
        expect(field).to_be_focused()
        return field
    field = typing(files)
    expect(field).to_have_value("~/Music/Leadertape/Processed Rips")
    field.blur()
    expect(path(files)).to_have_text("Music › Leadertape › Processed Rips")
    typing(files).fill("~/Elsewhere")
    field.press("Escape")
    expect(path(files)).to_have_text("Music › Leadertape › Processed Rips")
    assert saved()["files_folder"] == str(home / "Music/Leadertape/Processed Rips") and not (home / "Elsewhere").exists()

    # One that can't be used: why, with what was typed still there to put right.
    typing(files).fill("~/Nowhere/Rips")
    field.press("Enter")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    expect(field).to_have_value("~/Nowhere/Rips")
    shoot(page, "f3-2-folder-refused")
    # Checked again: the same answer while it's still so; once what it's to be made in is there, it's made and saved.
    again = main.get_by_role("button", name="Check the folder again")
    again.click()
    expect(main.get_by_role("alert")).to_have_text("Checking…")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    (home / "Nowhere").mkdir()
    again.click()
    expect(path(files)).to_have_text("Nowhere › Rips")
    expect(again).to_have_count(0)
    assert (home / "Nowhere/Rips").is_dir() and saved()["files_folder"] == str(home / "Nowhere/Rips")
    typing(files).fill("~/Music/Rips")
    field.press("Enter")
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    expect(path(files)).to_have_text("Music › Rips")
    expect(main.get_by_role("alert")).to_have_count(0)
    assert (home / "Music/Rips").is_dir() and saved()["files_folder"] == str(home / "Music/Rips")
    # The example follows the folder, and the names as they're changed: a folder's name can have a folder in it.
    expect(main.get_by_text("Rips › Halden Ross - Night Shift EP › Halden Ross - Tannoy.mp3", exact=True)).to_be_visible()
    folder = main.get_by_role("group", name="Folder", exact=True)
    folder.get_by_role("button", name="Take out Album artist").click()
    main.get_by_role("button", name="Add Label").last.click()
    expect(main.get_by_text("Rips › Night Shift EP - Tarn Records › Halden Ross - Tannoy.mp3", exact=True)).to_be_visible()
    folder.get_by_role("combobox", name="Between Album and Label").click()
    page.get_by_role("option", name="A folder inside it").click()
    expect(main.get_by_text("Rips › Night Shift EP › Tarn Records › Halden Ross - Tannoy.mp3", exact=True)).to_be_visible()
    until_true(lambda: saved()["output"]["folder"] == "{album}/{label}")
    # Emptied, it's the folder it started as.
    typing(files).fill("")
    field.press("Enter")
    expect(path(files)).to_have_text("Music › Leadertape › Processed Rips")

    # One iCloud Drive syncs is said, more quietly, and used all the same (issue vinylrip#144).
    (home / "Library/Mobile Documents/com~apple~CloudDocs").mkdir(parents=True)
    field = typing(recordings)
    field.fill("~/Library/Mobile Documents/com~apple~CloudDocs/Vinyl")
    field.press("Enter")
    expect(path(recordings)).to_have_text("Library › Mobile Documents › com~apple~CloudDocs › Vinyl")
    synced = main.get_by_text("This is an iCloud Drive, which uploads each recording as it's made", exact=False)
    expect(synced).to_be_visible()
    expect(main.get_by_role("alert")).to_have_count(0)
    shoot(page, "f3-2b-folder-synced")
    typing(recordings).fill("")
    field.press("Enter")
    expect(path(recordings)).to_have_text("Music › Leadertape › Raw Recordings")
    expect(synced).to_have_count(0)

    # New rip says where its recording and its files go.
    page.goto(server)
    expect(page.get_by_text("The file is copied into Music › Leadertape › Raw Recordings.")).to_be_visible()
    makes = page.get_by_role("region", name="This rip will make")
    expect(makes.get_by_text("Music › Leadertape › Processed Rips", exact=True)).to_be_visible()
    shoot(page, "f3-3-new-rip")


def test_names_from_blocks_in_the_browser(server, page, tmp_path):
    """A file's name changed with its blocks: one added, one taken out, a mark changed, words of your own, and one moved with
    the arrow keys and by dragging it. The next rip's files are called what the page said they would be."""
    from playwright.sync_api import expect
    saved = lambda: page.request.get(server + "api/settings").json()["output"]["name"]          # noqa: E731
    page.set_viewport_size({"width": 1320, "height": 1000})
    page.goto(server + "#/settings/files-and-output")
    main = page.get_by_role("main")
    name = main.get_by_role("group", name="File name")
    blocks = lambda: name.locator("[data-block]")                                                # noqa: E731
    expect(blocks()).to_have_text(["Artist", "Title"])
    main.get_by_role("button", name="Add Year").first.click()
    expect(blocks()).to_have_text(["Artist", "Title", "Year"])
    until_true(lambda: saved() == "{artist} - {title} - {year}")
    expect(main.get_by_text("New rips will use this. Rips you've started stay as they are.")).to_have_count(1)
    # The arrow keys move the block the keyboard's on, which stays on it, no further than the first.
    block = name.get_by_role("button", name="Year", exact=True)
    block.focus()
    for _ in range(3):
        page.keyboard.press("ArrowLeft")
        expect(block).to_be_focused()
    expect(blocks()).to_have_text(["Year", "Artist", "Title"])
    until_true(lambda: saved() == "{year} - {artist} - {title}")
    # Moved on again before the first move is saved: that one's answer puts nothing back, and the last is what's saved.
    held, asks = [], []

    def hold_the_first(route):
        if route.request.method == "PUT":
            asks.append(route.request.post_data_json["output"]["name"])
            if not held:
                held.append(route)
                return
        route.continue_()
    page.route("**/api/settings", hold_the_first)
    page.keyboard.press("ArrowRight")
    until_true(lambda: page.wait_for_timeout(20) or held)
    page.keyboard.press("ArrowRight")
    expect(blocks()).to_have_text(["Artist", "Title", "Year"])
    name.evaluate("""(box) => { window.orders = [];
        new MutationObserver(() => window.orders.push([...box.querySelectorAll('[data-block]')].map((b) => b.textContent).join()))
            .observe(box, { childList: true }); }""")
    held[0].continue_()
    until_true(lambda: page.wait_for_timeout(20) or len(asks) == 2)
    until_true(lambda: page.wait_for_timeout(20) or saved() == "{artist} - {title} - {year}")
    expect(blocks()).to_have_text(["Artist", "Title", "Year"])
    expect(block).to_be_focused()
    page.wait_for_timeout(300)                                    # (the answer's drawn)
    assert page.evaluate("window.orders") == []                   # not put back, even for a moment
    assert asks == ["{artist} - {year} - {title}", "{artist} - {title} - {year}"]
    page.unroute("**/api/settings")
    for _ in range(2):
        page.keyboard.press("ArrowLeft")
    until_true(lambda: saved() == "{year} - {artist} - {title}")
    expect(block).to_be_focused()
    # The mark between two, from its menu.
    name.get_by_role("combobox", name="Between Year and Artist").click()
    expect(page.get_by_role("option")).to_have_text(["Dash // -", "Space", "Dot // .", "Underscore // _", "Comma // ,", "Nothing"])
    page.get_by_role("option", name="Dot").click()
    until_true(lambda: saved() == "{year}. {artist} - {title}")
    # Dragged past the one before it.
    title = name.get_by_role("button", name="Title", exact=True).bounding_box()
    artist = name.get_by_role("button", name="Artist", exact=True).bounding_box()
    page.mouse.move(title["x"] + 10, title["y"] + 10)
    page.mouse.down()
    page.mouse.move(artist["x"] + 5, artist["y"] + 10, steps=6)
    page.mouse.up()
    expect(blocks()).to_have_text(["Year", "Title", "Artist"])
    until_true(lambda: saved() == "{year}. {title} - {artist}")
    # There and back, each time let go before its last move is drawn.
    for past, then in (("Artist", "{year}. {artist} - {title}"), ("Artist", "{year}. {title} - {artist}")):
        block = name.get_by_role("button", name="Title", exact=True)
        box, other = block.bounding_box(), name.get_by_role("button", name=past, exact=True).bounding_box()
        page.mouse.move(box["x"] + 10, box["y"] + 10)
        page.mouse.down()
        let_go(page, block, other["x"] + (other["width"] - 5 if other["x"] > box["x"] else 5), other["y"] + 10)
        until_true(lambda: saved() == then)
    # Words of your own; emptied, they're gone, and Escape puts back what was there.
    main.get_by_role("button", name="Add Your own words").first.click()
    words = name.get_by_role("textbox")
    expect(words).to_be_focused()
    page.keyboard.type("off vinyl")
    page.keyboard.press("Enter")
    until_true(lambda: saved() == "{year}. {title} - {artist} - off vinyl")
    words.fill("another")
    words.press("Escape")
    expect(words).to_have_value("off vinyl")
    # A name a file can't have says why, and isn't saved.
    words.fill("a/b")
    words.press("Enter")
    expect(main.get_by_text("A file name can't have / in it", exact=False)).to_be_visible()
    words.fill("off vinyl")
    words.press("Enter")
    name.get_by_role("button", name="Take out Artist").click()
    until_true(lambda: saved() == "{year}. {title} - off vinyl")
    looks = main.get_by_text("out › Halden Ross - Night Shift EP › 1996. Tannoy - off vinyl.mp3", exact=True)
    expect(looks).to_be_visible()
    shoot(page, "5-settings-names")

    # The same record as the example's, made: the file is where, and called what, the page said.
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    recording = next((tmp_path / "inbox").iterdir()).name
    r = page.request.post(server + "api/jobs", headers=headers, data={
        "recording": recording, "tracklist_text": "Artist: Halden Ross\nAlbum: Night Shift EP\nYear: 1996\n\nA1  Tannoy  0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    job = r.json()["id"]
    until(page, server, job, "review", timeout=60)
    assert page.request.post(f"{server}api/jobs/{job}/render", headers=headers).ok
    until(page, server, job, "done", timeout=120)
    made = [str(f.relative_to(tmp_path / "out")) for f in (tmp_path / "out").rglob("*.mp3")]
    assert "Halden Ross - Night Shift EP/1996. Tannoy - off vinyl.mp3" in made, made


def test_settings_in_the_mac_app(server, new_context):
    """Inside the Mac app (which says so before the page loads), General has the app's own switches."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, color_scheme="light")
    context.add_init_script("window.leadertapeHost = {}")
    page = context.new_page()
    page.goto(server + "#/settings")
    expect(page.get_by_role("heading", name="The app")).to_be_visible()
    for name in ("Show the recording in the menu bar", "Show progress on the Dock icon", "Check for updates automatically"):
        expect(page.get_by_role("switch", name=name)).to_have_attribute("aria-checked", "true")
    dock = page.get_by_role("switch", name="Show progress on the Dock icon")
    dock.click()
    expect(dock).to_have_attribute("aria-checked", "false")
    shoot(page, "5-settings-general-in-the-app")


def test_settings_listens_to_the_kept_interface_in_the_browser(record_server, page):
    """The Recording pane's meter is New rip's: it listens without being asked while the pane is open, and stops
    when another pane is chosen."""
    from playwright.sync_api import expect
    token = page.request.get(record_server).text()
    token = re.search(r'name="leadertape-token" content="([^"]+)"', token)[1]
    r = page.request.put(record_server + "api/settings", headers={"x-leadertape-token": token},
                         data={"record_device": "Test input", "record_hostapi": "Test"})
    assert r.ok, r.text()
    page.goto(record_server + "#/settings/recording")
    expect(page.get_by_text("It clipped: turn the input gain down by about 11 dB")).to_be_visible(timeout=15_000)
    expect(page.get_by_label("L clip light: clipped")).to_be_visible()
    assert record_phase(page, record_server) == "checking"
    shoot(page, "5-settings-recording-listening")
    # Another pane: it stops. Back: it listens again, until another pane is chosen again.
    tabs = page.get_by_role("navigation", name="Settings")
    tabs.get_by_role("link", name="Cleanup").click()
    expect(page.get_by_role("radiogroup", name="Default cleanup")).to_be_visible()
    until_idle(page, record_server, 4)
    tabs.get_by_role("link", name="Recording").click()
    expect(page.get_by_role("button", name="Measure again")).to_be_visible(timeout=15_000)
    tabs.get_by_role("link", name="Cleanup").click()
    until_idle(page, record_server, 4)


def test_settings_asks_the_app_in_the_browser(fake_host_folders_server, page, tmp_path):
    """In the app, Settings shows the app's version; a folder can be chosen with the Mac's panel ("Change…"),
    checked and saved as a typed one is; and when macOS doesn't let Leadertape notify, Notifications says so, with
    the way to System Settings."""
    from playwright.sync_api import expect
    server = fake_host_folders_server
    page.goto(server + "#/settings")
    expect(page.get_by_text("Leadertape 0.0.0 (pretend app)")).to_be_visible()

    # A folder, chosen: the panel opens at the folder that's set.
    page.goto(server + "#/settings/files-and-output")
    expect(page.get_by_text("Where new recordings go. Files you drop on New rip stay where they are.")).to_be_visible()
    shown = page.get_by_role("group", name="Recordings folder").get_by_role("button").first
    expect(shown).to_be_visible()
    before = page.request.get(server + "api/settings").json()["recordings_folder"]
    page.get_by_role("button", name="Change the recordings folder").click()
    panel = page.get_by_role("dialog", name="Choose a folder")
    path = panel.get_by_role("textbox", name="Path")
    expect(path).to_have_value(before)
    assert [c["args"] for c in host_calls(page, "chooseFolder")] == [[before]]
    chosen = tmp_path / "Chosen recordings"
    path.fill(str(chosen))
    panel.get_by_role("button", name="Choose").click()
    expect(panel).to_have_count(0)
    expect(shown).to_have_attribute("aria-description", f"Show in Finder\n{chosen}")      # saved: the whole path in its balloon
    assert page.request.get(server + "api/settings").json()["recordings_folder"] == str(chosen)
    assert chosen.is_dir()                                                 # made, as a typed one is
    shoot(page, "a5-files-in-the-app")
    # Cancelled, nothing changes.
    page.get_by_role("button", name="Change the recordings folder").click()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    expect(shown).to_have_attribute("aria-description", f"Show in Finder\n{chosen}")

    # Notifications allowed: nothing to say.
    page.goto(server + "#/settings/notifications")
    expect(page.get_by_role("switch", name="All notifications")).to_be_visible()
    # In the app, none while Leadertape is in front (the test notification all the same): it says so.
    expect(page.get_by_text("None show while Leadertape is in front, except this test.")).to_be_visible()
    host_told(page, "notifications")
    off = page.get_by_text("Notifications are switched off for Leadertape in System Settings › Notifications.")
    expect(off).to_have_count(0)
    # Switched off in System Settings meanwhile: said when the window comes back to the front.
    page.evaluate("window.leadertapeHost.answers.notifications = 'denied'")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(off).to_be_visible()
    shoot(page, "a5-notifications-switched-off-in-system-settings")
    page.get_by_role("button", name="Open System Settings").click()
    assert host_calls(page, "openNotificationSettings") == [{"name": "openNotificationSettings", "args": []}]


def test_the_app_switches_in_the_browser(fake_host_server, page):
    """In the app, Settings › General › The app has three switches: the menu bar, the Dock's progress and checking for
    updates by itself (on until switched off), each told to the app as it's switched. No “Open Leadertape at login”:
    taken out by decision."""
    from playwright.sync_api import expect
    page.goto(fake_host_server + "#/settings")
    expect(page.get_by_role("switch")).to_have_count(3)
    switches = {name: page.get_by_role("switch", name=name) for name in (
        "Show the recording in the menu bar", "Show progress on the Dock icon", "Check for updates automatically")}
    for switch in switches.values():
        expect(switch).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("at login", exact=False)).to_have_count(0)
    expect(page.get_by_text("Once a day, and as Leadertape opens.", exact=False)).to_be_visible()
    updates = switches["Check for updates automatically"]
    updates.click()
    expect(updates).to_have_attribute("aria-checked", "false")
    assert host_calls(page, "setAppSwitch") == [{"name": "setAppSwitch", "args": ["check_for_updates", False]}]
    assert page.evaluate("window.leadertapeHost.switches.check_for_updates") is False
    page.goto(fake_host_server + "#/")                    # Settings again: as it was left
    page.goto(fake_host_server + "#/settings")
    expect(updates).to_have_attribute("aria-checked", "false")
    # Set by the app itself, as Sparkle's question answered does (issue #16): shown at once, Settings still open, and
    # as it was left when Settings is shown again. Only the switch named.
    host_send(page, "appSwitch", switch="check_for_updates", on=True)
    expect(updates).to_have_attribute("aria-checked", "true")
    host_send(page, "appSwitch", switch="check_for_updates", on=False)
    expect(updates).to_have_attribute("aria-checked", "false")
    expect(switches["Show the recording in the menu bar"]).to_have_attribute("aria-checked", "true")
    page.goto(fake_host_server + "#/")
    page.goto(fake_host_server + "#/settings")
    expect(updates).to_have_attribute("aria-checked", "false")
    assert host_calls(page, "setAppSwitch") == [{"name": "setAppSwitch", "args": ["check_for_updates", False]}]


def test_notifications_are_asked_for_when_switched_on_in_the_browser(fake_host_folders_server, page):
    """In the app, macOS asks the person whether Leadertape may notify only when a notification, or all of them, is
    switched on (or a notification is first sent: the app's own), never as Settings opens; and once they've said no,
    Notifications says so at once."""
    from playwright.sync_api import expect
    page.goto(fake_host_folders_server + "#/settings/notifications")
    show = page.get_by_role("switch", name="All notifications")
    expect(show).to_have_attribute("aria-checked", "true")
    host_told(page, "notifications", [])
    page.evaluate("Object.assign(window.leadertapeHost.answers, {notifications: 'unasked', whenAsked: 'denied'})")
    page.evaluate("dispatchEvent(new Event('focus'))")           # asked again, as the window comes to the front
    page.wait_for_function("window.leadertapeHostCalls.filter((c) => c.name === 'notifications').length >= 2")
    show.click()                                                 # off: nothing to ask
    expect(show).to_have_attribute("aria-checked", "false")
    assert all(c["args"] == [] for c in host_calls(page, "notifications"))
    show.click()                                                 # on: macOS asks, and the person says no
    host_told(page, "notifications", ["ask"])
    expect(page.get_by_text("Notifications are switched off for Leadertape in System Settings › Notifications.")).to_be_visible()
    assert len(host_calls(page, "notifications")) == 3 and host_calls(page, "notifications")[-1]["args"] == ["ask"]
