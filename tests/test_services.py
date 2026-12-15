"""Finding a release through the services it's given: catalogs searched in order, and release links read by
the catalog that knows their site. No patching of the pipeline: each test hands over its own catalogs."""

import pytest

from leadertape import LeadertapeError, discogs, events, genres, metadata, pipeline, services, tracklist
from leadertape.plan import Item, Report

from conftest import offline

TITLES = ["First", "Second"]


def release(source, album="TEST EP (source)", titles=TITLES, genre="", styles=()):
    tracks = [metadata.Track(number=i + 1, title=t, artist="TEST Artist", duration=60.0, position=f"A{i + 1}")
              for i, t in enumerate(titles)]
    return metadata.Release(artist="TEST Artist", album=album, year="2026", genre=genre, total=len(tracks),
                            tracks=tracks, art_url=None, source=source, source_url=f"https://{source}.test/r",
                            style_hints=list(styles))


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


def groups(text, svc):
    t = tracklist.parse(text)
    report = Report()
    with events.listening(lambda e: None):
        got = [g for b in t.blocks for g in pipeline.groups_of(b, t.source, report, svc)]
    return got, report


TYPED = "Artist: TEST Artist\nAlbum: TEST EP\nA1 First\nA2 Second"


def test_catalogs_are_tried_in_order():
    first, second = Catalog("apple"), Catalog("discogs", has=release("discogs"))
    third = Catalog("later", has=release("later"))
    (g,), _ = groups(TYPED, offline(catalogs=[first, second, third]))
    assert g.release.source == "discogs" and (first.asked, second.asked, third.asked) == (1, 1, 0)
    assert g.release.album == "TEST EP (source)" and not g.whole


def test_a_pasted_discogs_pages_album_name_wins():
    page = "TEST Artist – TEST EP\nLabel:\tL – C1\nReleased:\t2026\nTracklist\nA1\tFirst\t1:00\nA2\tSecond\t1:00"
    (g,), _ = groups(page, offline(catalogs=[Catalog("discogs", has=release("discogs"))]))
    assert g.release.album == "TEST EP" and g.whole


def test_a_catalog_can_keep_its_own_album_name():
    (g,), _ = groups(TYPED, offline(catalogs=[Catalog("apple", has=release("apple"), own_album=True)]))
    assert g.release.album == "TEST EP (source)"


def test_not_found_is_tagged_from_the_tracklist():
    (g,), report = groups(TYPED, offline(catalogs=[Catalog("apple")]))
    assert g.release.source == "tracklist" and "wasn't found on TEST apple" in report.warnings[0]
    # Discogs can't be asked (no key, no token), so its links aren't suggested, and a token is.
    assert "Add its Bandcamp or Apple Music link" in report.warnings[0]
    assert any("Discogs token" in n for n in report.notes)


def test_a_link_is_read_by_the_catalog_for_its_site():
    bandcamp = Catalog("bandcamp", page=release("bandcamp", titles=["First", "Second", "Third"]), searchable=False)
    apple = Catalog("apple")
    (g,), _ = groups("https://TEST.bandcamp.com/album/x", offline(catalogs=[apple, bandcamp]))
    assert bandcamp.read_urls == ["https://TEST.bandcamp.com/album/x"] and apple.asked == 0
    assert [it.title for it in g.items] == ["First", "Second", "Third"] and g.whole
    assert all(it.track is not None and it.album == "TEST EP (source)" for it in g.items)


def test_a_link_with_its_tracks_named():
    disc = Catalog("discogs", page=release("discogs", titles=["First", "Second", "Third"]))
    (g,), _ = groups("https://www.discogs.com/release/1\nTracks: A1, A3", offline(catalogs=[disc]))
    assert [it.title for it in g.items] == ["First", "Third"] and not g.whole
    with pytest.raises(LeadertapeError, match="Tracks: B9 isn't on"):
        groups("https://www.discogs.com/release/1\nTracks: B9", offline(catalogs=[disc]))
    # Typed tracks with a link are matched to the release's by title, else by position.
    (g,), _ = groups("Album: Mine\nhttps://www.discogs.com/release/1\nA1 Frist\nA3 Something Else",
                     offline(catalogs=[disc]))
    assert [it.track.title for it in g.items] == ["First", "Third"] and g.release.album == "Mine"


def test_a_link_that_cant_be_read():
    with pytest.raises(LeadertapeError, match="no tracklist Leadertape can read"):
        groups("https://www.discogs.com/release/1", offline(catalogs=[Catalog("discogs")]))


def test_whats_typed_beats_the_catalog_and_chooses_the_genre():
    rel = release("discogs", styles=["Deep House", "Tech House", "Electro"])
    (g,), _ = groups(TYPED + "\nYear: 1999\nLabel: Mine", offline(catalogs=[Catalog("discogs", has=rel)]))
    assert (g.release.year, g.release.label, g.release.genre) == ("1999", "Mine", "House")
    (g,), _ = groups(TYPED + "\nGenre: dub techno", offline(catalogs=[Catalog("discogs", has=release("discogs"))]))
    assert g.release.genre == "Techno"
    (g,), _ = groups(TYPED + "\nGenre: Polka", offline(catalogs=[Catalog("discogs", has=release("discogs"))]))
    assert g.release.genre == "Polka"
    (g,), report = groups(TYPED, offline(catalogs=[Catalog("apple", has=release("apple", genre="Ambient"))]))
    assert g.release.genre == "Ambient" and any("from Apple Music's “Ambient”" in n for n in report.notes)


def test_genres():
    assert [genres.broad(t) for t in ("Deep House", "Tech House", "Electro House", "Dub Techno", "Electro",
                                      "Italo-Disco", "Italo House", "Speed Garage", "Garage House", "Breakbeat",
                                      "Drum n Bass", "Electronic", "Dance", "Trip Hop", "Hip Hop")] == [
        "House", "House", "House", "Techno", "Electro", "Disco", "House", "UK Garage", "House", "Breaks",
        "Drum & Bass", None, None, "Downtempo", "Hip-Hop"]
    assert genres.choose(["Electro", "Techno", "Dub Techno"]) == ("Techno", "tags")
    assert genres.choose(["Electro", "Techno"]) == ("Electro", "tags")          # a tie: the first named
    assert genres.choose(["Electronic"], ["House"]) == ("House", "weak")
    assert genres.choose([], []) == ("", "")


def test_default_catalogs_and_the_discogs_token(monkeypatch):
    cats = services.catalogs()
    assert [c.name for c in cats] == ["apple", "discogs", "bandcamp"]
    assert [c.searchable for c in cats] == [True, False, False]
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST")
    assert cats[1].searchable


def test_discogs_links_are_read_with_the_apps_key(monkeypatch, discogs_app):
    """Leadertape's own key reads a link with no token; a master link is read as its earliest vinyl pressing."""
    asked = []

    def get(path, params=None):
        asked.append(path)
        if path.endswith("/versions"):
            return {"versions": [{"id": 3, "released": "2001", "major_formats": ["Vinyl"]},
                                 {"id": 2, "released": "1999", "major_formats": ["Vinyl"]},
                                 {"id": 1, "released": "1998", "major_formats": ["CD"]}]}
        return {"title": "TEST EP", "year": 1999, "artists": [{"name": "TEST Artist (2)"}],
                "tracklist": [{"position": "A1", "title": "First", "duration": "5:41", "type_": "track"}],
                "images": [{"type": "primary", "uri": ""}], "uri": "https://www.discogs.com/release/2"}

    monkeypatch.setattr(discogs, "_get", get)
    rel = services.Discogs().read("https://www.discogs.com/master/7-TEST")
    assert asked == ["/masters/7/versions", "/releases/2"]
    assert (rel.artist, rel.album, rel.tracks[0].duration, rel.art_url) == ("TEST Artist", "TEST EP", 341, None)
    assert discogs.release_id_from_url("https://www.discogs.com/de/TEST-Artist-TEST-EP/release/42") == 42


def test_discogs_artists_keep_the_words_that_join_them(monkeypatch):
    """Discogs lists collaborators as separate names, each with the word joining it to the next: kept, so two
    artists aren't run together into one ("David Paglia Jay Prouty")."""
    def track(position, title, artists):
        return {"position": position, "title": title, "type_": "track", "artists": artists}

    def get(path, params=None, *, need_token=True):
        return {"title": "TEST EP", "artists": [{"name": "TEST A (2)", "join": "&"}, {"name": "TEST B*", "join": ""}],
                "tracklist": [
                    track("A1", "One", [{"name": "TEST Paglia", "join": ","}, {"name": "TEST Prouty (3)", "join": ""}]),
                    track("A2", "Two", [{"name": "TEST X", "join": "Feat."}, {"name": "TEST Y", "join": ""}]),
                    track("B1", "Three", [{"name": "TEST X", "join": "vs."}, {"name": "TEST Y", "join": "&"},
                                          {"name": "TEST Z", "join": ""}]),
                    track("B2", "Four", []),
                ]}

    monkeypatch.setattr(discogs, "_get", get)
    rel = discogs.get_release(1)
    assert rel.artist == "TEST A & TEST B"
    assert [t.artist for t in rel.tracks] == ["TEST Paglia, TEST Prouty", "TEST X Feat. TEST Y",
                                              "TEST X vs. TEST Y & TEST Z", "TEST A & TEST B"]
    # A compilation with no release artist is "Various".
    monkeypatch.setattr(discogs, "_get", lambda *a, **k: {"title": "TEST Comp", "artists": [], "tracklist": []})
    assert discogs.get_release(2).artist == "Various"


def test_a_catalog_that_cant_be_reached():
    """Offline, or a catalog down: the rip goes on, tagged from the tracklist, and says why."""
    class Down(Catalog):
        def find(self, artist, album, titles, catno):
            raise LeadertapeError("Couldn't reach TEST")

    later = Catalog("discogs", has=release("discogs"))
    (g,), _ = groups(TYPED, offline(catalogs=[Down("apple"), later]))
    assert g.release.source == "discogs"
    (g,), report = groups(TYPED, offline(catalogs=[Down("apple")]))
    assert g.release.source == "tracklist"
    assert "wasn't looked up (TEST apple couldn't be reached)" in report.warnings[0]


def test_no_preview_is_said_once_for_a_release_with_none():
    """A release none of whose recorded tracks has a preview gets one line; one where only some lack one
    gets a line for each of those."""
    vinyl, apple = release("discogs", album="TEST Vinyl"), release("apple", album="TEST Digital")
    apple.tracks[0].clip_url = "https://apple.test/clip"
    items = [Item(title=t.title, artist="TEST Artist", album=rel.album, screen_time=None, release_id=key, track=t)
             for key, rel in (("v", vinyl), ("a", apple)) for t in rel.tracks]
    assert pipeline.no_preview_checks(items, {"v": vinyl, "a": apple}) == [
        ("TEST Vinyl has no preview audio, so its tracks were placed by their lengths and the gaps between them.", None),
        ("No preview audio for “Second”, so its identity and order aren't checked.", 3),
    ]
    # One track on its own is about that track.
    assert pipeline.no_preview_checks(items[:1], {"v": vinyl})[0][1] == 0


@pytest.fixture
def discogs_app(tmp_path, monkeypatch):
    """This copy has Leadertape's own Discogs key (a made-up one)."""
    path = tmp_path / "discogs-app.json"
    path.write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(path))
    return path


def test_discogs_is_asked_with_a_token_else_the_apps_key(monkeypatch, discogs_app):
    """A saved token wins; without one, the app's key and secret sign each call (issue vinylrip#83)."""
    import urllib.request
    sent = []

    def answer(req, **kw):
        sent.append(req.get_header("Authorization"))
        raise OSError("TEST: no network")

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    monkeypatch.setattr(discogs.time, "sleep", lambda s: None)
    with pytest.raises(OSError):
        discogs.get_release(1)
    assert sent[0] == "Discogs key=TEST-key, secret=TEST-secret"
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST-token")
    sent.clear()
    with pytest.raises(OSError):
        discogs.get_release(1)
    assert sent[0] == "Discogs token=TEST-token"


def test_without_a_key_or_a_token_discogs_isnt_asked_or_suggested(monkeypatch, tmp_path):
    """Run from source with no app key and no token: nothing is sent to Discogs, the messages that suggest a link
    leave Discogs out, and it isn't searched. With the key, or a token, Discogs is back in each."""
    import urllib.request
    from leadertape import links

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("Discogs was asked"))
    assert not discogs.usable() and not services.Discogs().searchable
    with pytest.raises(LeadertapeError, match="Discogs needs a token to read a link"):
        services.Discogs().read("https://www.discogs.com/release/1")
    assert discogs.find_release("TEST Artist", "TEST EP", ["First"]) is None
    assert links.sources() == "Bandcamp or Apple Music"
    assert "Discogs" not in links.unknown() and "Discogs" not in tracklist.nothing()
    for given in ("token", "key"):
        with monkeypatch.context() as m:
            if given == "token":
                m.setenv("DISCOGS_TOKEN", "TEST-token")
            else:
                (tmp_path / "app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
                m.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "app.json"))
            assert discogs.usable() and services.Discogs().searchable, given
            assert links.sources() == "Bandcamp, Apple Music or Discogs"
            assert "Discogs releases" in links.unknown() and "Apple Music or Discogs link" in tracklist.nothing()


@pytest.mark.parametrize("kept", ["", "{}", '{"key": "TEST-key"}', "not json", '["TEST"]'])
def test_an_app_key_file_that_cant_be_used_is_no_key(tmp_path, monkeypatch, kept):
    (tmp_path / "app.json").write_text(kept)
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "app.json"))
    assert discogs.app_key() is None and not discogs.usable()


def test_a_key_discogs_turns_away_asks_for_a_token(monkeypatch, discogs_app):
    """Leadertape's key revoked: Discogs answers 401. From then on (until Leadertape quits) Discogs isn't asked again
    with it, its links aren't suggested, and a token is asked for; a token saved meanwhile is used."""
    import urllib.error
    import urllib.request
    from leadertape import links
    asked = []

    def refuse(req, **kw):
        asked.append(req.get_header("Authorization"))
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    assert discogs.key_state() == "yes" and discogs.usable()
    with pytest.raises(LeadertapeError, match="turned Leadertape's key away. Make a free one"):
        discogs.get_release(1)
    assert discogs.key_state() == "turned_away" and not discogs.usable() and not services.Discogs().searchable
    assert links.sources() == "Bandcamp or Apple Music"
    with pytest.raises(LeadertapeError, match="turned Leadertape's key away"):
        discogs.get_release(1)
    assert len(asked) == 1                                    # not asked again with the key
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST-token")
    assert discogs.usable()
    with pytest.raises(LeadertapeError, match="rejected the token"):
        discogs.get_release(1)
    assert asked[-1] == "Discogs token=TEST-token"
