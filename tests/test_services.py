"""Finding a release through the services it's given: catalogs searched in order, and release links read by
the catalog that knows their site. No patching of the pipeline: each test hands over its own catalogs."""

import tomllib
from pathlib import Path

import pytest

from leadertape import LeadertapeError, events
from leadertape.catalogs import discogs, genres, metadata, services, tracklist
from leadertape.rip import release_info
from leadertape.rip.plan import Report

from conftest import offline

ROOT = Path(__file__).parents[1]
TITLES = ["First", "Second"]


def release(source, album="TEST EP (source)", titles=TITLES, genre="", styles=()):
    tracks = [metadata.Track(number=i + 1, title=t, artist="TEST Artist", duration=60.0, position=f"A{i + 1}")
              for i, t in enumerate(titles)]
    return metadata.Release(artist="TEST Artist", album=album, year="2026", genre=genre, total=len(tracks),
                            tracks=tracks, art_url=None, source=source, source_url=f"https://{source}.test/r",
                            style_hints=list(styles))


class Catalog:
    def __init__(self, name, *, has=None, page=None, searchable=True, pressing=None):
        self.name, self.label, self.searchable = name, f"TEST {name}", searchable
        self.has, self.page, self.pressing, self.asked, self.read_urls, self.pressed = has, page, pressing, 0, [], []

    def find(self, artist, album, titles, catno):
        self.asked += 1
        return self.has

    def read(self, url):
        self.read_urls.append(url)
        return self.page

    def same_pressing(self, rel):
        self.pressed.append(rel)
        return self.pressing


def groups(text, svc):
    t = tracklist.parse(text)
    report = Report()
    with events.listening(lambda e: None):
        got = [g for b in t.blocks for g in release_info.groups_of(b, t.source, report, svc)]
    return got, report


def listed(text, *catalogs):
    """The tracks a tracklist names, in the order ID tracks looks for them."""
    with events.listening(lambda e: None):
        got, _ = release_info.find_releases(text, Report(), offline(catalogs=list(catalogs)))
    return [(it.title, it.id) for it in release_info.in_order(got)]


TYPED = "Artist: TEST Artist\nAlbum: TEST EP\nA1 First\nA2 Second"
COMP = "Album: TEST Comp\nA1 One – First\nA2 Two – Second\nB1 One – Third\nB2 Three – Fourth\n"


def test_catalogs_are_tried_in_order():
    first, second = Catalog("discogs"), Catalog("musicbrainz", has=release("musicbrainz"))
    third = Catalog("later", has=release("later"))
    (g,), _ = groups(TYPED, offline(catalogs=[first, second, third]))
    assert g.release.source == "musicbrainz" and (first.asked, second.asked, third.asked) == (1, 1, 0)
    assert g.release.album == "TEST EP (source)" and not g.whole


def test_a_pasted_discogs_pages_album_name_wins():
    page = "TEST Artist – TEST EP\nLabel:\tL – C1\nReleased:\t2026\nTracklist\nA1\tFirst\t1:00\nA2\tSecond\t1:00"
    (g,), _ = groups(page, offline(catalogs=[Catalog("discogs", has=release("discogs"))]))
    assert g.release.album == "TEST EP" and g.whole


def test_not_found_is_tagged_from_the_tracklist():
    (g,), report = groups(TYPED, offline(catalogs=[Catalog("musicbrainz")]))
    assert g.release.source == "tracklist" and "wasn't found on TEST musicbrainz" in report.warnings[0]
    # Discogs can't be asked (no key, no token), so its links aren't suggested, and a token is.
    assert report.warnings[0].endswith(
        "so it is tagged from the tracklist alone. A Bandcamp or MusicBrainz link fills in the rest.")
    assert any("Discogs token" in n for n in report.notes)


@pytest.mark.parametrize("text, ids", [
    (COMP, ["One — TEST Comp | First", "Two — TEST Comp | Second", "One — TEST Comp | Third", "Three — TEST Comp | Fourth"]),
    (f"Lookup: none\n{COMP}", ["One — TEST Comp | A1", "Two — TEST Comp | A2", "One — TEST Comp | B1", "Three — TEST Comp | B2"]),
    ("One – First\nTwo – Second\nOne – Third\nThree – Fourth\n",
     ["One —  | First", "Two —  | Second", "One —  | Third", "Three —  | Fourth"]),
    ("First | One | X | 5:00\nSecond | Two | X | 4:00\nThird | One | X | 3:00\nFourth | Three | X | 6:00\n",
     ["One — X | First", "Two — X | Second", "One — X | Third", "Three — X | Fourth"]),
], ids=["a compilation", "not looked up", "no album", "the older form"])
def test_an_artist_who_comes_up_again_leaves_the_tracks_in_the_order_listed(text, ids):
    """Each artist's tracks are looked up together, wherever they are in the list; they were still recorded in its order."""
    assert listed(text) == list(zip(["First", "Second", "Third", "Fourth"], ids))
    asked = Catalog("musicbrainz", has=release("musicbrainz", titles=["Third", "First"]))
    assert [title for title, _ in listed(COMP, asked)] == ["First", "Second", "Third", "Fourth"] and asked.asked == 3


def test_a_links_tracks_go_where_the_link_is():
    """After what's listed before it, a compilation too, and before what's listed after."""
    link = Catalog("bandcamp", page=release("bandcamp", titles=["Fifth", "Sixth"]), searchable=False)
    page = "Artist: TEST Artist\nAlbum: TEST EP\nLink: https://test.bandcamp.com/album/x\n"
    after = "Artist: Four\nAlbum: TEST LP\nC1 Seventh\n"
    order = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh"]
    assert [title for title, _ in listed(f"{COMP}{page}{after}", link)] == order
    assert [title for title, _ in listed(f"{page}{after}", link)] == order[4:]


def test_a_link_is_read_by_the_catalog_for_its_site():
    bandcamp = Catalog("bandcamp", page=release("bandcamp", titles=["First", "Second", "Third"]), searchable=False)
    mb = Catalog("musicbrainz")
    (g,), _ = groups("https://TEST.bandcamp.com/album/x", offline(catalogs=[mb, bandcamp]))
    assert bandcamp.read_urls == ["https://TEST.bandcamp.com/album/x"] and mb.asked == 0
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


def test_genres():
    assert [genres.broad(t) for t in ("Deep House", "Tech House", "Electro House", "Dub Techno", "Electro",
                                      "Italo-Disco", "Italo House", "Speed Garage", "Garage House", "Breakbeat",
                                      "Drum n Bass", "Electronic", "Dance", "Trip Hop", "Hip Hop")] == [
        "House", "House", "House", "Techno", "Electro", "Disco", "House", "UK Garage", "House", "Breaks",
        "Drum & Bass", None, None, "Downtempo", "Hip-Hop"]
    assert genres.choose(["Electro", "Techno", "Dub Techno"]) == "Techno"
    assert genres.choose(["Electro", "Techno"]) == "Electro"          # a tie: the first named
    assert genres.choose(["Electronic", "seen live"]) == ""
    assert genres.choose([]) == ""


def test_default_catalogs_and_the_discogs_token(monkeypatch):
    cats = services.catalogs()
    assert [c.name for c in cats] == ["discogs", "musicbrainz", "bandcamp"]
    assert [c.searchable for c in cats] == [False, True, False]
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST")
    assert cats[0].searchable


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
    (g,), _ = groups(TYPED, offline(catalogs=[Down("discogs"), later]))
    assert g.release.source == "discogs"
    (g,), report = groups(TYPED, offline(catalogs=[Down("discogs")]))
    assert g.release.source == "tracklist"
    assert "wasn't looked up (TEST discogs couldn't be reached)" in report.warnings[0]


@pytest.fixture
def discogs_app(tmp_path, monkeypatch):
    """This copy has Leadertape's own Discogs key (a made-up one)."""
    path = tmp_path / "discogs-app.json"
    path.write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(path))
    return path


def test_the_apps_key_is_looked_for_where_git_and_the_wheel_leave_it_out():
    """The one place it's kept in a checkout. Anywhere else, it could be committed, or go in a wheel."""
    kept = discogs.KEY_FILE.relative_to(ROOT).as_posix()
    builds = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["hatch"]["build"]["targets"]
    assert kept in (ROOT / ".gitignore").read_text().splitlines()
    assert kept in builds["wheel"]["exclude"] and kept in builds["sdist"]["exclude"]
    assert f"/{kept}}}" in (ROOT / "mac" / "build.sh").read_text(), "mac/build.sh takes it from there"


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
    from leadertape.catalogs import links

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("Discogs was asked"))
    assert not discogs.usable() and not services.Discogs().searchable
    with pytest.raises(LeadertapeError, match="Discogs needs a token to read a link"):
        services.Discogs().read("https://www.discogs.com/release/1")
    assert discogs.find_release("TEST Artist", "TEST EP", ["First"]) is None
    assert links.sources() == "Bandcamp or MusicBrainz"
    assert "Discogs" not in links.unknown() and "Discogs" not in tracklist.nothing()
    for given in ("token", "key"):
        with monkeypatch.context() as m:
            if given == "token":
                m.setenv("DISCOGS_TOKEN", "TEST-token")
            else:
                (tmp_path / "app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
                m.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "app.json"))
            assert discogs.usable() and services.Discogs().searchable, given
            assert links.sources() == "Bandcamp, Discogs or MusicBrainz"
            assert "Discogs releases" in links.unknown() and "Discogs or MusicBrainz link" in tracklist.nothing()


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
    from leadertape.catalogs import links
    asked = []

    def refuse(req, **kw):
        asked.append(req.get_header("Authorization"))
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    assert discogs.key_state() == "yes" and discogs.usable()
    with pytest.raises(LeadertapeError, match="turned Leadertape's key away. Make a free one"):
        discogs.get_release(1)
    assert discogs.key_state() == "turned_away" and not discogs.usable() and not services.Discogs().searchable
    assert links.sources() == "Bandcamp or MusicBrainz"
    with pytest.raises(LeadertapeError, match="turned Leadertape's key away"):
        discogs.get_release(1)
    assert len(asked) == 1                                    # not asked again with the key
    monkeypatch.setenv("DISCOGS_TOKEN", "TEST-token")
    assert discogs.usable()
    with pytest.raises(LeadertapeError, match="rejected the token"):
        discogs.get_release(1)
    assert asked[-1] == "Discogs token=TEST-token"


# --- a Discogs release's missing lengths, from the same pressing elsewhere ----------------------------------

def no_lengths(source="discogs", art_url=None):
    rel = release(source, titles=["First", "Second", "Third"])
    rel.tracks[1].duration = rel.tracks[2].duration = None
    rel.art_url = art_url
    return rel


def pressing(art_url="https://covers.test/front"):
    rel = release("musicbrainz", album="TEST EP (MusicBrainz)", titles=["First", "Second", "Third"], styles=["Techno"])
    for t, length in zip(rel.tracks, (61.0, 62.0, None)):
        t.duration, t.artist = length, "TEST Other Artist"
    rel.art_url, rel.source_url = art_url, "https://musicbrainz.test/r"
    return rel


def logged(text, svc):
    said = []
    t = tracklist.parse(text)
    with events.listening(lambda e: said.append(e.text)):
        got = [g for b in t.blocks for g in release_info.groups_of(b, t.source, Report(), svc)]
    return got, said


def test_a_discogs_release_missing_lengths_gets_them_from_the_same_pressing():
    """Found by a lookup: only the lengths it's missing are taken (the titles, artists, album and genre stay
    Discogs's), and its cover too when it has none. The log says where they came from."""
    disc, mb = Catalog("discogs", has=no_lengths()), Catalog("musicbrainz", pressing=pressing())
    (g,), said = logged(TYPED, offline(catalogs=[disc, mb]))
    rel = g.release
    assert [t.duration for t in rel.tracks] == [60.0, 62.0, None]
    assert [t.artist for t in rel.tracks] == ["TEST Artist"] * 3 and rel.album == "TEST EP (source)"
    assert rel.source == "discogs" and rel.art_url == "https://covers.test/front" and rel.genre == ""
    assert mb.pressed == [rel] and mb.asked == 0                    # (Discogs found it: MusicBrainz isn't searched)
    assert ("  Found on TEST discogs: https://discogs.test/r (the lengths from TEST musicbrainz: "
            "https://musicbrainz.test/r)") in said
    # Its own cover is kept.
    disc.has = no_lengths(art_url="https://discogs.test/cover")
    (g,), _ = logged(TYPED, offline(catalogs=[disc, mb]))
    assert g.release.art_url == "https://discogs.test/cover"


def test_a_discogs_link_missing_lengths_gets_them_too():
    disc, mb = Catalog("discogs", page=no_lengths()), Catalog("musicbrainz", pressing=pressing())
    (g,), said = logged("https://www.discogs.com/release/1", offline(catalogs=[disc, mb]))
    assert [t.duration for t in g.release.tracks] == [60.0, 62.0, None]
    assert any(s.startswith("  Found on TEST discogs: https://discogs.test/r (TEST Artist – TEST EP (source), 3 tracks; "
                            "the lengths from TEST musicbrainz: https://musicbrainz.test/r)") for s in said)


def test_lengths_are_only_looked_for_when_some_are_missing():
    disc, mb = Catalog("discogs", has=release("discogs")), Catalog("musicbrainz", pressing=pressing())
    (g,), said = logged(TYPED, offline(catalogs=[disc, mb]))
    assert mb.pressed == [] and not any("the lengths from" in s for s in said)


def test_no_pressing_found_leaves_the_release_as_it_is():
    """No pressing found exactly, one with no lengths to give, or MusicBrainz out of reach: the release is used as
    Discogs has it."""
    class Down(Catalog):
        def same_pressing(self, rel):
            raise LeadertapeError("Couldn't reach TEST")

    nothing = pressing()
    for t in nothing.tracks:
        t.duration = None
    for mb in (Catalog("musicbrainz"), Catalog("musicbrainz", pressing=nothing), Down("musicbrainz")):
        (g,), said = logged(TYPED, offline(catalogs=[Catalog("discogs", has=no_lengths()), mb]))
        assert [t.duration for t in g.release.tracks] == [60.0, None, None] and g.release.art_url is None
        assert not any("the lengths from" in s for s in said)
