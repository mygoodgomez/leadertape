"""Finding a release through the services it's given: catalogs in order, then Claude's web search,
whose pages the catalogs read. No patching: each test hands over its own catalogs and judge."""

from vinylrip import events, metadata, pipeline, services
from vinylrip.plan import Item, Report

from conftest import offline

TITLES = ["First", "Second"]


def release(source, album="TEST EP (source)", titles=TITLES):
    tracks = [metadata.Track(number=i + 1, title=t, artist="TEST Artist", duration=60.0) for i, t in enumerate(titles)]
    return metadata.Release(artist="TEST Artist", album=album, year="2026", genre="", total=len(tracks),
                            tracks=tracks, art_url=None, source=source, source_url=f"https://{source}.test/r")


class Catalog:
    def __init__(self, name, *, has=None, page=None, searchable=True, own_album=False):
        self.name, self.label, self.searchable, self.own_album = name, f"TEST {name}", searchable, own_album
        self.has, self.page, self.asked, self.read_urls = has, page, 0, []

    def find(self, artist, album, titles, catno):
        self.asked += 1
        return self.has

    def read(self, url):
        self.read_urls.append(url)
        return self.page


class Judge:
    def __init__(self, answer):
        self.answer, self.asked = answer, 0

    def resolve_release(self, artist, album, rows):
        self.asked += 1
        return self.answer


def find(tmp_path, svc, screen_app="other"):
    members = [Item(title=t, artist="TEST Artist", album="TEST EP", screen_time=60.0, screen_app=screen_app)
               for t in TITLES]
    opts = pipeline.Options(audio=tmp_path / "x.aif", image=None, tracklist_file=None, refresh=False)
    report = Report()
    with events.listening(lambda e: None):
        rel = pipeline.find_release(members, tmp_path, opts, report, svc)
    return rel, report


def web_answer(**urls):
    return {"found": True, "artist": "TEST Artist", "album": "TEST EP", "year": "2026", "label": "TEST Label",
            "tracks": [{"number": i + 1, "title": t, "duration_seconds": 60, "position": ""} for i, t in enumerate(TITLES)],
            "artwork_url": "", "source_urls": ["https://web.test/r"], "style_tags": ["techno"], "notes": "",
            "discogs_url": urls.get("discogs", ""), "bandcamp_url": urls.get("bandcamp", "")}


def test_catalogs_are_tried_in_order(tmp_path):
    first, second = Catalog("apple"), Catalog("discogs", has=release("discogs"))
    third = Catalog("later", has=release("later"))
    rel, _ = find(tmp_path, offline(catalogs=[first, second, third]), screen_app="discogs")
    assert rel.source == "discogs" and (first.asked, second.asked, third.asked) == (1, 1, 0)
    assert rel.album == "TEST EP"        # a Discogs screenshot's album name wins


def test_a_catalog_can_keep_its_own_album_name(tmp_path):
    rel, _ = find(tmp_path, offline(catalogs=[Catalog("apple", has=release("apple"), own_album=True)]),
                  screen_app="apple_music")
    assert rel.album == "TEST EP (source)"


def test_without_claude_the_screenshot_is_used(tmp_path):
    rel, report = find(tmp_path, offline(catalogs=[Catalog("apple")]))
    assert rel.source == "screenshot" and "wasn't found" in report.warnings[0]
    assert any("Discogs token" in n for n in report.notes)


def test_claudes_page_is_read_by_the_catalog_that_knows_it(tmp_path):
    bandcamp = Catalog("bandcamp", page=release("bandcamp"), searchable=False)
    judge = Judge(web_answer(bandcamp="https://TEST.bandcamp.com/album/x"))
    rel, _ = find(tmp_path, offline(judge=judge, catalogs=[Catalog("apple"), bandcamp]))
    assert rel.source == "bandcamp" and bandcamp.asked == 0 and bandcamp.read_urls == ["https://TEST.bandcamp.com/album/x"]
    assert rel.label == "TEST Label" and "techno" in rel.style_hints
    # The answer is cached: asked again, Claude isn't.
    find(tmp_path, offline(judge=judge, catalogs=[Catalog("apple"), bandcamp]))
    assert judge.asked == 1


def test_a_page_missing_tracks_falls_back_to_claudes_tracklist(tmp_path):
    partial = Catalog("bandcamp", page=release("bandcamp", titles=["First"]), searchable=False)
    rel, report = find(tmp_path, offline(judge=Judge(web_answer(bandcamp="https://TEST.bandcamp.com/a")), catalogs=[partial]))
    assert rel.source == "web" and [t.title for t in rel.tracks] == TITLES
    assert any("doesn't list every recorded track" in w for w in report.warnings)


def test_default_catalogs_follow_the_discogs_token(monkeypatch):
    assert [c.name for c in services.catalogs()] == ["apple", "bandcamp"]
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST")
    assert [c.name for c in services.catalogs()] == ["apple", "discogs", "bandcamp"]
