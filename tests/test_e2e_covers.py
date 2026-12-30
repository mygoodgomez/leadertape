"""Covers in the browser: choosing one, and how they're drawn."""

import re
from pathlib import Path

import pytest

from e2e import BACK_TAB, ON_A_RUNNER, PAGE, RECORDING, TAB, analysed, analysis_held, choose, in_review, shoot, starting_rip, until


@pytest.mark.cold_cache
def test_cover_in_the_browser(server, tmp_path, page, monkeypatch):
    """The cover on a release's heading in the tracks opens Edit release info, where a cover is chosen with the
    file dialog or by dropping it; ⌘Z and Revert put the release's own back. With two releases, each cover opens
    its own."""
    import base64
    import subprocess
    from playwright.sync_api import expect

    def image(name, w, h):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=red:s={w}x{h}", "-frames:v", "1",
                        str(path)], check=True)
        return path

    page.goto(server)
    choose(page, tmp_path / "TEST tracklist.txt")
    expect(page.get_by_label("Release info")).to_have_value(PAGE)
    go_on = analysis_held(monkeypatch)
    with starting_rip(page):
        choose(page, tmp_path / "inbox" / RECORDING)
    expect(page.get_by_text("Reading the release info")).to_be_visible()
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    expect(header).to_have_count(0)                     # nothing to open yet
    go_on.set()
    expect(in_review(page)).to_be_visible(timeout=60_000)

    release = page.locator("#release-0")
    expect(page.get_by_label("Choose a cover image")).to_have_count(0)     # its details closed
    header.click()
    expect(release.get_by_role("button", name="Done")).to_be_visible()
    expect(release.get_by_text("None yet")).to_be_visible()
    expect(release.get_by_role("button", name="Revert", exact=True)).to_be_hidden()
    page.get_by_label("Choose a cover image").set_input_files(image("TEST sleeve.png", 300, 200))
    expect(release.get_by_text("300 × 200")).to_be_visible(timeout=10_000)
    thumb = header.locator("img")
    expect(thumb).to_have_attribute("src", re.compile(r"/art/0\?v="))
    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=thumb.element_handle())
    shoot(page, "8-cover")
    # ⌘Z: the release's own again (none, here).
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Meta+z")
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    expect(header.locator("img")).to_have_count(0)

    # Dropped on it: a JPEG, square this time.
    b64 = base64.b64encode(image("TEST dropped.jpg", 64, 64).read_bytes()).decode()
    page.evaluate("""(b64) => {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const dt = new DataTransfer();
        dt.items.add(new File([bytes], "TEST dropped.jpg", { type: "image/jpeg" }));
        const box = document.querySelector("[data-testid=cover-drop]");
        for (const type of ["dragover", "drop"]) box.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
    }""", b64)
    expect(release.get_by_text("64 × 64")).to_be_visible(timeout=10_000)
    release.get_by_role("button", name="Revert", exact=True).click()
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    # Any image will do: a GIF is made into a PNG, at its own size.
    from test_covers import other_image
    page.get_by_label("Choose a cover image").set_input_files(other_image(tmp_path / "TEST art.gif"))
    expect(release.get_by_text("96 × 64")).to_be_visible(timeout=10_000)
    release.get_by_role("button", name="Revert", exact=True).click()
    expect(release.get_by_text("None yet")).to_be_visible(timeout=10_000)
    # What isn't an image is refused, and says why.
    notes = tmp_path / "TEST notes.jpg"
    notes.write_text("Artist: TEST Artist")
    page.get_by_label("Choose a cover image").set_input_files(notes)
    expect(release.get_by_text("TEST notes.jpg isn't an image Leadertape can read")).to_be_visible(timeout=10_000)

    # Two releases: each one's cover, on its heading, opens its own.
    token = page.evaluate("document.querySelector('meta[name=leadertape-token]').content")
    r = page.request.post(server + "api/jobs", headers={"x-leadertape-token": token}, data={
        "recording": "TEST 1-Audio 0001 [2026-12-03 121950].aif",
        "tracklist_text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\n\n"
                          "Artist: TEST Other\nAlbum: TEST LP\n\nB1  Second  0:20\n"})
    assert r.ok, r.text()
    page.goto(f"{server}#/rip/{r.json()['id']}")
    expect(in_review(page)).to_be_visible(timeout=60_000)
    page.get_by_role("button", name="Edit the cover of TEST Other – TEST LP").click()
    expect(page.locator("#release-1").get_by_role("button", name="Done")).to_be_visible()
    expect(page.locator("#release-0").get_by_role("button", name="Edit release info")).to_be_visible()


def two_colour_cover(path: Path) -> Path:
    """A cover red on the left and blue on the right."""
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xc02020:s=100x200",
                    "-f", "lavfi", "-i", "color=c=0x2040c0:s=100x200", "-filter_complex", "hstack", "-frames:v", "1",
                    str(path)], check=True)
    return path


# Every stage a cover (Cover.tsx) shows, in the order shown, from the page's first moment.
COVER_STAGES = """window.coverStages = [];
new MutationObserver((records) => {
    for (const r of records) {
        const els = r.type === "attributes" ? [r.target]
            : [...r.addedNodes].flatMap((n) => n.querySelectorAll ? [n, ...n.querySelectorAll("[data-dither]")] : []);
        for (const el of els) if (el.dataset?.dither) window.coverStages.push(el.dataset.dither);
    }
}).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-dither"] });"""

# Each cover's canvas: the size it's drawn at, the size it's shown at, inside the cover's border, its colours, and
# the colour most of its left and right quarters are.
COVER_CANVASES = """(covers) => covers.map((cover) => {
    const c = cover.querySelector("canvas");
    const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const at = (x, y) => { const i = (y * c.width + x) * 4; return `${d[i]},${d[i + 1]},${d[i + 2]}`; };
    const most = (x0, x1) => {
        const n = {};
        for (let y = 0; y < c.height; y++) for (let x = x0; x < x1; x++) n[at(x, y)] = (n[at(x, y)] || 0) + 1;
        return Object.entries(n).sort((a, b) => b[1] - a[1])[0][0].split(",").map(Number);
    };
    const colours = new Set();
    for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) colours.add(at(x, y));
    const q = Math.floor(c.width / 4);
    // How far the canvas's centre is from the cover's (its borders, if any, are the same each side), and where the
    // canvas and the image under it are (CSS pixels, from the window's top left), and the screen's pixels to one.
    const cr = c.getBoundingClientRect(), br = cover.getBoundingClientRect(), ir = cover.querySelector("img").getBoundingClientRect();
    const off = [((cr.left - br.left) + (cr.right - br.right)) / 2, ((cr.top - br.top) + (cr.bottom - br.bottom)) / 2];
    return { width: c.width, height: c.height, shown: parseFloat(c.style.width), inside: cover.clientWidth,
             exact: br.width, off, colours: [...colours], left: most(0, q), right: most(c.width - q, c.width),
             canvas: [cr.x, cr.y, cr.width, cr.height], img: [ir.x, ir.y, ir.width, ir.height], dpr: devicePixelRatio };
})"""


def lined_up(c) -> None:
    """A cover's dither and its image, as COVER_CANVASES measured them, line up: the image is exactly where the
    canvas is, the same size, and the canvas is centred on the cover to within half a screen pixel."""
    assert c["img"] == c["canvas"], c
    assert max(abs(o) * c["dpr"] for o in c["off"]) <= 0.5, c


# Each step a cover takes on its way to its image when pointed at, or back to its dither on leaving: the step
# ("dither" for its dither), its canvas's width, and when (the page's clock).
REVEAL_STEPS = """(cover) => { window.revealSteps = []; window.revealWatch?.disconnect();
    window.revealWatch = new MutationObserver(() => { const step = cover.dataset.reveal ?? "dither";
        window.revealSteps.push({ step, width: cover.querySelector('canvas')?.width, at: performance.now() });
    });
    window.revealWatch.observe(cover, { attributes: true, attributeFilter: ['data-reveal'] }); }"""


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx")
def test_a_cover_safari_hasnt_decoded_yet_in_the_browser(server, tmp_path, new_context):
    """Safari can say an image has loaded before its pixels can be read: drawn then, it's black. The cover's dither is
    made from a bitmap of it instead, so here, where every image drawn straight onto a canvas is black, it's still
    the cover's own colours."""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script("""{ const draw = CanvasRenderingContext2D.prototype.drawImage;
        CanvasRenderingContext2D.prototype.drawImage = function (img, ...rest) {
          draw.call(this, img, ...rest);
          if (img instanceof HTMLImageElement) { this.fillStyle = "#000"; this.fillRect(0, 0, this.canvas.width, this.canvas.height); }
        }; }""")
    page = context.new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)
    page.goto(f"{server}#/rip/{r.json()['id']}")
    cover = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP").locator(".cover")
    expect(cover).to_have_attribute("data-dither", "done")
    expect(cover.locator("canvas")).to_have_count(1)       # (drawn once the cover knows its size: can be after done)
    [small] = page.evaluate(COVER_CANVASES, [cover.element_handle()])
    red, blue = small["left"], small["right"]
    assert red[0] > 150 and red[1] < 90 and red[2] < 90, small
    assert blue[2] > 150 and blue[0] < 90, small


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx", "Rips.tsx")
def test_covers_are_dithered_in_the_browser(server, tmp_path, new_context):
    """A cover is shown as a dither of itself in four of its own colours, made at the size it's shown, over the
    image itself, which shows instead when the cover is pointed at or focused with the keyboard. One that was there
    when the page drew it comes up as it is, without developing."""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    context = new_context(viewport={"width": 1200, "height": 900})
    context.add_init_script(COVER_STAGES)
    page = context.new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)

    page.goto(f"{server}#/rip/{r.json()['id']}")
    expect(in_review(page)).to_be_visible(timeout=60_000)
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    cover = header.locator(".cover")
    expect(cover).to_have_attribute("data-dither", "done")
    # The image is still there, under its dither, as it was: a copy of the cover for the page, its own text none.
    expect(header.locator("img")).to_have_attribute("src", re.compile(r"/art/0\?v="))
    expect(header.locator("img")).to_have_attribute("alt", "")
    expect(header.locator("canvas")).to_have_attribute("aria-hidden", "true")
    [small] = page.evaluate(COVER_CANVASES, [cover.element_handle()])
    # A cell to each CSS pixel at this size (a 9-unit square), the canvas as big as the cover or a part of a cell over,
    # and centred on it (to the screen's pixel), so the dither sits where the image does.
    assert small["shown"] == small["width"] and 0 <= small["width"] - small["inside"] < 1, small
    lined_up(small)
    assert len(small["colours"]) <= 4, small
    red, blue = small["left"], small["right"]
    assert red[0] > 150 and red[1] < 90 and red[2] < 90, small
    assert blue[2] > 150 and blue[0] < 90, small

    # Pointed at: up to the image in steps, each finer or in more colours than the last, then the image itself,
    # all in well under a second (by the page's clock); and back down the same steps when the pointer leaves.
    at_most = 3000 if ON_A_RUNNER else 1000
    visibility = "(el) => getComputedStyle(el).visibility"
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    cover.hover()
    expect(cover).to_have_attribute("data-reveal", "image")
    assert header.locator("img").evaluate(visibility) == "visible"
    assert header.locator("canvas").evaluate(visibility) == "hidden"
    steps = page.evaluate("() => window.revealSteps")
    assert [s["step"] for s in steps] == ["1", "2", "3", "image"], steps
    assert steps[0]["width"] == small["width"] and steps[1]["width"] == steps[2]["width"] == 2 * small["width"], steps
    assert 3 * 85 <= steps[-1]["at"] - steps[0]["at"] < at_most, steps
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    page.mouse.move(600, 10)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert header.locator("canvas").evaluate(visibility) == "visible"
    steps = page.evaluate("() => window.revealSteps")
    assert [s["step"] for s in steps] == ["3", "2", "1", "dither"], steps
    assert [s["width"] for s in steps] == [2 * small["width"], 2 * small["width"], small["width"], small["width"]], steps
    assert 3 * 85 <= steps[-1]["at"] - steps[0]["at"] < at_most, steps
    # With reduced motion, straight to the image and straight back.
    page.emulate_media(reduced_motion="reduce")
    page.evaluate(REVEAL_STEPS, cover.element_handle())
    cover.hover()
    expect(cover).to_have_attribute("data-reveal", "image")
    page.mouse.move(600, 10)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert [s["step"] for s in page.evaluate("() => window.revealSteps")] == ["image", "dither"]
    page.emulate_media(reduced_motion="no-preference")
    # Focused with the keyboard: the image too.
    page.locator("#release-0").get_by_role("button").nth(1).focus()              # the one after it
    page.keyboard.press(BACK_TAB)
    expect(header).to_be_focused()
    assert header.evaluate("(el) => el.matches(':focus-visible')")
    expect(cover).to_have_attribute("data-reveal", "image")
    assert header.locator("canvas").evaluate(visibility) == "hidden"
    page.keyboard.press(TAB)
    expect(cover).not_to_have_attribute("data-reveal", re.compile(r".*"))
    assert header.locator("canvas").evaluate(visibility) == "visible"

    # In the grid of rips the cover is big: a cell is two CSS pixels. Every copy of it, at whatever size, has the same
    # four colours (or fewer).
    page.goto(f"{server}#/rips")
    covers = page.locator(".cover")
    expect(page.get_by_role("main").locator(".cover[data-dither=done]").first).to_be_visible()
    expect(page.locator(".cover:not([data-dither=done])")).to_have_count(0)
    expect(page.locator(".cover:not(:has(canvas))")).to_have_count(0)    # (each drawn once it knows its size)
    shown = page.evaluate(COVER_CANVASES, covers.element_handles())
    big = [c for c in shown if c["inside"] >= 96]
    assert big and len(big) < len(shown), shown
    for c in shown:
        cell = 2 if c["inside"] >= 96 else 1
        assert c["shown"] == c["width"] * cell and 0 <= c["width"] * cell - c["inside"] < cell, c
        lined_up(c)
    assert len({colour for c in shown for colour in c["colours"]}) <= 4, shown
    # None of them developed: they were there when the page drew them.
    stages = page.evaluate("window.coverStages")
    assert "done" in stages and not {"placeholder", "coarse", "finer"} & set(stages), stages


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx", "Rips.tsx")
@pytest.mark.parametrize("dpr", [1, 2, 1.5])
def test_a_cover_s_image_is_where_its_dither_is_in_the_browser(server, tmp_path, new_context, dpr):
    """Pointed at, a cover's image shows exactly where its dither was, at every size a cover is shown, on a screen of
    1, 2 or 1.5 pixels to a CSS pixel, in a window whose width puts the grid's covers between pixels. (The dither is
    whole cells, a little bigger than the cover; the image filled the cover alone, so the two were different sizes,
    a pixel apart at an edge.)"""
    from playwright.sync_api import expect
    art = two_colour_cover(tmp_path / "TEST cover.png")
    page = new_context(viewport={"width": 1203, "height": 900}, device_scale_factor=dpr).new_page()
    html = page.request.get(server).text()
    headers = {"x-leadertape-token": re.search(r'name="leadertape-token" content="([^"]+)"', html)[1]}
    r = page.request.post(server + "api/jobs", headers=headers, data={"recording": RECORDING, "tracklist_text":
        f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   0:35\nA2  Second  0:20\n"})
    assert r.ok, r.text()
    until(page, server, r.json()["id"], "review", timeout=60)
    # (Each page once it's come: the rip's shows its name and cover first, then its review; and its covers are there
    # still for a moment on the way to Rips.)
    for where, there in ((f"#/rip/{r.json()['id']}", in_review(page)),
                         ("#/rips", page.get_by_role("heading", name="Rips", exact=True))):
        page.goto(server + where)
        expect(there).to_be_visible()
        covers = page.locator(".cover")
        expect(page.get_by_role("main").locator(".cover[data-dither=done]").first).to_be_visible()
        expect(page.locator(".cover:not([data-dither=done])")).to_have_count(0)
        expect(page.locator(".cover:not(:has(canvas))")).to_have_count(0)
        shown = page.evaluate(COVER_CANVASES, covers.element_handles())
        # (Some in the grid are a fraction of a pixel in size. A rip's page has only whole ones: a size there is in px.)
        assert any(c["exact"] % 1 for c in shown) == (where == "#/rips"), shown
        for c in shown:
            lined_up(c)


@pytest.mark.looks("dither.ts", "ReleaseCover.tsx")
@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_a_cover_develops_when_it_arrives(server, tmp_path, new_context, motion):
    """Art that arrives where there was none develops: the drawn record, a coarse dither, a finer one, the cover's
    own. Not for those who'd rather nothing moved: for them, its dither at once."""
    from playwright.sync_api import expect
    context = new_context(viewport={"width": 1200, "height": 900}, reduced_motion=motion)
    context.add_init_script(COVER_STAGES)
    page = context.new_page()
    analysed(page, server)
    header = page.get_by_role("button", name="Edit the cover of TEST Artist – TEST EP")
    header.click()
    release = page.locator("#release-0")
    expect(release.get_by_text("None yet")).to_be_visible()
    expect(header.locator(".cover")).to_have_count(0)
    page.evaluate("window.coverStages = []")
    page.get_by_label("Choose a cover image").set_input_files(two_colour_cover(tmp_path / "TEST cover.png"))
    expect(header.locator(".cover")).to_have_attribute("data-dither", "done", timeout=10_000)
    stages = page.evaluate("window.coverStages")
    seen = [s for i, s in enumerate(stages) if i == 0 or s != stages[i - 1]]
    if motion == "reduce":
        assert not {"placeholder", "coarse", "finer"} & set(stages), stages
    else:
        steps = iter(seen)
        assert all(s in steps for s in ("placeholder", "coarse", "finer", "done")), seen     # in that order
    # Where a cover is chosen, it's shown as it is.
    expect(page.get_by_test_id("cover-drop").locator("canvas")).to_have_count(0)
    expect(page.get_by_test_id("cover-drop").get_by_role("img")).to_be_visible()
