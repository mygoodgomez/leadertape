"""Settings in the browser, and as the Mac app shows it."""

import re

import pytest

from leadertape.server.app import create_app

from conftest import offline
from e2e import host_calls, host_send, host_told, record_phase, resize, serve, shoot, two_lines, until_idle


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
    page.get_by_role("radiogroup", name="Default cleanup").get_by_role("radio", name="Normal").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    # Loudness's target and limit go on a line of their own, under the choice.
    level = page.get_by_role("radiogroup", name="Default volume")
    level.get_by_role("radio", name="Loudness").click()
    expect(page.get_by_label("Target LUFS")).to_be_visible()
    assert two_lines(level, page.get_by_label("Target LUFS"), page.get_by_label("Max limiting dB"))
    level.get_by_role("radio", name="Peak −1 dB").click()
    expect(page.get_by_label("Target LUFS")).to_be_hidden()
    shoot(page, "5-settings-cleanup")
    tabs.get_by_role("link", name="Files & Output").click()
    expect(page).to_have_url(re.compile(r"#/settings/files-and-output$"))
    expect(page.get_by_role("heading", name="Output Format")).to_be_visible()
    # One format at a time: choosing one replaces the other.
    fmt = page.get_by_role("radiogroup", name="Format")
    fmt.get_by_role("radio", name="AIFF").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "true")
    expect(fmt.get_by_role("radio", name="MP3")).to_have_attribute("aria-checked", "false")
    fmt.get_by_role("radio", name="MP3").click()
    expect(fmt.get_by_role("radio", name="AIFF")).to_have_attribute("aria-checked", "false")
    shoot(page, "5-settings")
    expect(page.get_by_label("File name template")).to_be_visible()             # (on the same pane, Files & Output)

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
    expect(page.get_by_text("with normal cleanup applied and peaks at −1 dB")).to_be_visible()
    expect(page.get_by_role("main").get_by_role("link", name="Settings")).to_have_attribute(
        "href", "#/settings/files-and-output")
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
    # Switched off, the notifications to choose from go; back on, they're as they were.
    show = page.get_by_role("switch", name="Show system notifications")
    expect(show).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("Leadertape is in front")).to_have_count(0)      # (the app's: a browser has none of it)
    made = page.get_by_role("switch", name="Files made")
    expect(made).to_have_attribute("aria-checked", "true")
    made.click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("switch", name="Files made")).to_have_attribute("aria-checked", "false")
    expect(page.get_by_role("switch", name="Ready to review")).to_have_attribute("aria-checked", "true")
    show.click()
    expect(page.get_by_text("Off: Leadertape shows no system notifications")).to_be_visible()
    expect(page.get_by_role("switch", name="Ready to review")).to_have_count(0)
    expect(page.get_by_role("button", name="Send a test notification")).to_have_count(0)
    show.click()
    expect(page.get_by_role("switch", name="Files made")).to_have_attribute("aria-checked", "false")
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
    expect(page.get_by_role("switch", name="Show system notifications")).to_be_disabled()
    expect(page.get_by_role("switch", name="Ready to review")).to_have_count(0)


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


@pytest.mark.looks("Settings.tsx", "Record.tsx")
def test_settings_recording_grows_with_the_pane_in_the_browser(server, page):
    """Settings › Recording: the interface's fields, its meters and their words are as wide as the pane, up to a
    width that reads well (56 rem for the fields, 100 characters for a hint), not a narrow column with room beside
    it."""
    from playwright.sync_api import expect
    page.goto(server + "#/settings/recording")
    interface = page.get_by_role("combobox", name="Interface")
    expect(interface).to_have_text("Test input")
    refresh = page.get_by_role("main").get_by_role("button", name="Refresh the list")
    hint = page.get_by_text("What “Record” records from:")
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
    hint = lambda: page.get_by_text(re.compile(r"^Bandcamp.*: brings the tracks"))          # noqa: E731
    page.goto(server)
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    expect(page.get_by_text("A search", exact=True)).to_be_visible()
    page.goto(server + "#/settings/discogs")
    expect(page.get_by_text("Without it, paste the release's Discogs page instead of its link.")).to_be_visible()
    expect(page.get_by_text("isn't affiliated with, sponsored or endorsed by Discogs", exact=False)).to_be_visible()
    page.get_by_label("Discogs token").fill("TEST-token")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved", exact=True).first).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp, Discogs or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    page.goto(server + "#/settings/discogs")
    page.get_by_role("button", name="Remove").click()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")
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
    expect(hint()).to_have_text("Bandcamp, Discogs or MusicBrainz: brings the tracks, lengths, year, label and cover.")
    # Discogs turns the key away: a token is asked for, and its links aren't suggested.
    monkeypatch.setattr(discogs, "_turned_away", True)
    page.goto(server + "#/settings/general")
    tabs.get_by_role("link", name="Discogs").click()
    expect(page.get_by_text("Discogs has stopped accepting Leadertape's own key", exact=False)).to_be_visible()
    expect(page.get_by_label("Discogs token")).to_be_visible()
    shoot(page, "83-settings-discogs-key-turned-away")
    page.get_by_role("navigation", name="Sidebar").get_by_role("link", name="New rip").click()
    expect(hint()).to_have_text("Bandcamp or MusicBrainz: brings the tracks, lengths, year, label and cover.")


def test_the_files_pane_in_the_browser(own_folders, page):
    """Where recordings and files go, and what they're called: a folder reads as the page writes one, and is typed
    over as a path; it's checked as you leave the field. The example's the whole path, as the names are typed."""
    from playwright.sync_api import expect
    server, home = own_folders
    saved = lambda: page.request.get(server + "api/settings").json()                # noqa: E731
    page.goto(server + "#/settings/files-and-output")
    recordings, files = page.get_by_label("Recordings folder"), page.get_by_label("Processed files folder")
    expect(recordings).to_have_value("Music › Leadertape › Raw Recordings")
    expect(recordings).to_have_attribute("aria-description", str(home / "Music/Leadertape/Raw Recordings"))
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    main = page.get_by_role("main")
    example = "For example: Music › Leadertape › Processed Rips › Artist - Album EP › Artist - Title (Original Mix).mp3"
    expect(main.get_by_text(example)).to_be_visible()
    shoot(page, "f3-1-files-pane")

    # In the field it's a path, to type over. Left as it was, nothing's saved, nor with Esc.
    files.focus()
    expect(files).to_have_value("~/Music/Leadertape/Processed Rips")
    files.blur()
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    files.focus()
    files.fill("~/Elsewhere")
    files.press("Escape")
    expect(files).to_have_value("Music › Leadertape › Processed Rips")
    assert saved()["files_folder"] == str(home / "Music/Leadertape/Processed Rips") and not (home / "Elsewhere").exists()

    # One that can't be used: why, with what was typed still there to put right.
    files.focus()
    files.fill("~/Nowhere/Rips")
    files.press("Enter")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    expect(files).to_have_value("~/Nowhere/Rips")
    shoot(page, "f3-2-folder-refused")
    # Checked again: the same answer while it's still so; once what it's to be made in is there, it's made and saved.
    again = main.get_by_role("button", name="Check the folder again")
    again.click()
    expect(main.get_by_role("alert")).to_have_text("Checking…")
    expect(main.get_by_role("alert")).to_have_text("There's no folder Nowhere to make “Rips” in.")
    (home / "Nowhere").mkdir()
    again.click()
    expect(files).to_have_value("Nowhere › Rips")
    expect(again).to_have_count(0)
    assert (home / "Nowhere/Rips").is_dir() and saved()["files_folder"] == str(home / "Nowhere/Rips")
    files.focus()
    files.fill("~/Music/Rips")
    files.press("Enter")
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    expect(files).to_have_value("Music › Rips")
    expect(main.get_by_role("alert")).to_have_count(0)
    assert (home / "Music/Rips").is_dir() and saved()["files_folder"] == str(home / "Music/Rips")
    # The example follows the folder, and the names as they're typed.
    expect(main.get_by_text("For example: Music › Rips › Artist - Album EP › Artist - Title (Original Mix).mp3")).to_be_visible()
    page.get_by_label("Folder name template").fill("{label}/{album}")
    expect(main.get_by_text("For example: Music › Rips › Label › Album EP › Artist - Title (Original Mix).mp3")).to_be_visible()
    page.get_by_label("Folder name template").blur()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    assert saved()["output"]["folder"] == "{label}/{album}"
    # Emptied, it's the folder it started as.
    files.focus()
    files.fill("")
    files.press("Enter")
    expect(files).to_have_value("Music › Leadertape › Processed Rips")

    # One iCloud Drive syncs is said, more quietly, and used all the same (issue vinylrip#144).
    (home / "Library/Mobile Documents/com~apple~CloudDocs").mkdir(parents=True)
    recordings.focus()
    recordings.fill("~/Library/Mobile Documents/com~apple~CloudDocs/Vinyl")
    recordings.press("Enter")
    expect(recordings).to_have_value("Library › Mobile Documents › com~apple~CloudDocs › Vinyl")
    synced = main.get_by_text("This is an iCloud Drive, which uploads each recording as it's made", exact=False)
    expect(synced).to_be_visible()
    expect(main.get_by_role("alert")).to_have_count(0)
    shoot(page, "f3-2b-folder-synced")
    recordings.focus()
    recordings.fill("")
    recordings.press("Enter")
    expect(recordings).to_have_value("Music › Leadertape › Raw Recordings")
    expect(synced).to_have_count(0)

    # New rip says where its recording and its files go.
    page.goto(server)
    expect(page.get_by_text("The file is copied into Music › Leadertape › Raw Recordings and opens as a rip.")).to_be_visible()
    expect(page.get_by_text("peaks at −1 dB, in Music › Leadertape › Processed Rips.")).to_be_visible()
    shoot(page, "f3-3-new-rip")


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
    field = page.get_by_role("textbox", name="Recordings folder")
    expect(field).to_be_visible()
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
    expect(field).to_have_attribute("aria-description", str(chosen))     # saved: the whole path in its balloon
    assert page.request.get(server + "api/settings").json()["recordings_folder"] == str(chosen)
    assert chosen.is_dir()                                                 # made, as a typed one is
    shoot(page, "a5-files-in-the-app")
    # Cancelled, nothing changes.
    page.get_by_role("button", name="Change the recordings folder").click()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    expect(field).to_have_attribute("aria-description", str(chosen))

    # Notifications allowed: nothing to say.
    page.goto(server + "#/settings/notifications")
    expect(page.get_by_role("switch", name="Show system notifications")).to_be_visible()
    # In the app, none while Leadertape is in front (the test notification all the same): it says so.
    expect(page.get_by_text("None while Leadertape is in front, with its window on the screen")).to_be_visible()
    expect(page.get_by_text("even with Leadertape in front")).to_be_visible()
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
    """In the app, macOS asks the person whether Leadertape may notify only when Show system notifications is
    switched on (or a notification is first sent: the app's own), never as Settings opens; and once they've said no,
    Notifications says so at once."""
    from playwright.sync_api import expect
    page.goto(fake_host_folders_server + "#/settings/notifications")
    show = page.get_by_role("switch", name="Show system notifications")
    expect(show).to_have_attribute("aria-checked", "true")
    host_told(page, "notifications", [])
    page.evaluate("Object.assign(window.leadertapeHost.answers, {notifications: 'unasked', whenAsked: 'denied'})")
    page.evaluate("dispatchEvent(new Event('focus'))")           # asked again, as the window comes to the front
    page.wait_for_function("window.leadertapeHostCalls.filter((c) => c.name === 'notifications').length >= 2")
    show.click()                                                 # off: nothing to ask
    expect(page.get_by_text("Off: Leadertape shows no system notifications")).to_be_visible()
    assert all(c["args"] == [] for c in host_calls(page, "notifications"))
    show.click()                                                 # on: macOS asks, and the person says no
    host_told(page, "notifications", ["ask"])
    expect(page.get_by_text("Notifications are switched off for Leadertape in System Settings › Notifications.")).to_be_visible()
    assert len(host_calls(page, "notifications")) == 3 and host_calls(page, "notifications")[-1]["args"] == ["ask"]
