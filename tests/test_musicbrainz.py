"""MusicBrainz as a catalog (musicbrainz.py), on its answers saved as JSON in tests/fixtures/musicbrainz/: TEST
releases in the shape MusicBrainz's web service gives them. Nothing goes online: each test answers the requests
itself, and the spacing between them is kept by a pretend clock."""

import dataclasses
import importlib.metadata
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from leadertape import LeadertapeError, events
from leadertape.catalogs import genres, links, musicbrainz, services, tracklist
from leadertape.catalogs.metadata import Release, Track
from leadertape.rip import release_info
from leadertape.rip.plan import Report

FIXTURES = Path(__file__).parent / "fixtures" / "musicbrainz"
EP, NO_LENGTHS, REISSUE = ("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
                           "00000000-0000-4000-8000-000000000003")
RELEASES = {EP: "release-ep.json", NO_LENGTHS: "release-no-lengths.json", REISSUE: "release-reissue.json"}


def saved(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class Clock:
    """Time as musicbrainz.py sees it: it passes only when it sleeps."""
    def __init__(self):
        self.now, self.started = 1000.0, time.time()

    def monotonic(self):
        return self.now

    def time(self):
        return self.started + self.now - 1000.0

    def sleep(self, s):
        self.now += max(s, 0)


class MusicBrainzHere:
    """Answers what's asked of musicbrainz.org: a release from its saved answer, a search from `searches` (the
    first whose key is in the query), and writes down each request (its address, User-Agent and time)."""
    def __init__(self, clock, searches=None, busy=0):
        self.clock, self.searches, self.busy, self.asked = clock, searches or {}, busy, []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.asked.append((url, req.get_header("User-agent"), self.clock.now))
        assert urllib.parse.urlsplit(url).hostname == "musicbrainz.org", url
        if self.busy:
            self.busy -= 1
            raise urllib.error.HTTPError(url, 503, "Service Temporarily Unavailable", {"Retry-After": "1"}, None)
        path = urllib.parse.urlsplit(url).path
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        if path == "/ws/2/release/":
            q = query["query"][0]
            body = next((saved(name) for key, name in self.searches.items() if key in q),
                        {"count": 0, "offset": 0, "releases": []})
        else:
            name = RELEASES.get(path.rsplit("/", 1)[-1])
            if name is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            body = saved(name)
        return Answer(json.dumps(body).encode())

    def paths(self):
        return [urllib.parse.urlsplit(url).path + "?" + urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get(
            "query", [""])[0] for url, _, _ in self.asked]


class Answer:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def mb(monkeypatch):
    """MusicBrainz, answered here (`mb.searches` says what each search finds)."""
    clock = Clock()
    here = MusicBrainzHere(clock)
    monkeypatch.setattr(musicbrainz, "time", clock)
    monkeypatch.setattr(musicbrainz, "_last", -musicbrainz.SPACING)
    monkeypatch.setattr(urllib.request, "urlopen", here)
    return here


def discogs_release(positions=("A1", "A2", "B1"), titles=("First", "Longer One", "Second"), barcode="1234567890128",
                    catnos=(("TEST Label", "TEST 001"),), art_url=None):
    """A Discogs release as discogs.get_release makes one, with no lengths."""
    tracks = [Track(number=i + 1, title=t, artist="TEST Artist", duration=None, position=p)
              for i, (p, t) in enumerate(zip(positions, titles))]
    return Release(artist="TEST Artist", album="TEST EP (Discogs)", year="2026", genre="", total=len(tracks),
                   tracks=tracks, art_url=art_url, source="discogs", source_url="https://www.discogs.com/release/1",
                   label="TEST Label – TEST 001", style_hints=["Deep House"], barcode=barcode, catnos=list(catnos))


# --- reading a release ---------------------------------------------------------------------------------------

def test_a_vinyl_ep_with_sides(mb):
    rel = musicbrainz.get_release(EP)
    assert (rel.artist, rel.album, rel.year, rel.source) == ("TEST Artist", "TEST EP", "2026", "musicbrainz")
    assert [(t.number, t.position, t.title, t.duration) for t in rel.tracks] == [
        (1, "A1", "First", 35), (2, "A2", "Longer One", 160), (3, "B1", "Second", 20)]
    assert rel.tracks[2].artist == "TEST Artist & TEST Guest" and rel.tracks[0].artist == "TEST Artist"
    assert (rel.label, rel.catnos, rel.barcode, rel.total) == ("TEST Label – TEST001", [("TEST Label", "TEST001")],
                                                               "1234567890128", 3)
    assert rel.source_url == f"https://musicbrainz.org/release/{EP}"
    assert rel.art_url == f"https://coverartarchive.org/release/{EP}/front-1200"
    assert rel.format == '12" Vinyl'
    # Its tags and its release group's, most voted first; one voted down to nothing isn't. They choose the genre.
    assert rel.style_hints == ["electronic", "deep house", "tech house"]
    assert genres.choose(rel.style_hints) == "House"


def test_a_release_with_no_lengths(mb):
    rel = musicbrainz.get_release(NO_LENGTHS)
    assert [(t.position, t.title, t.duration) for t in rel.tracks] == [
        ("A1", "First", None), ("A2", "Longer One", None), ("B1", "Second", None)]
    assert rel.art_url is None and rel.year == "2026" and rel.barcode == ""


def test_a_release_on_two_records_numbers_its_tracks_through():
    """Sides keep their letters; a second disc's tracks numbered 1, 2… are written 2-1, 2-2, as Discogs writes them."""
    d = saved("release-reissue.json")
    d["media"] = [{**d["media"][0], "position": 1}, {**d["media"][0], "position": 2}]
    d["media"][1]["tracks"] = [{**t, "number": str(i + 1)} for i, t in enumerate(d["media"][1]["tracks"])]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(musicbrainz, "_get", lambda path, params: d)
        rel = musicbrainz.get_release(REISSUE)
    assert [t.position for t in rel.tracks] == ["A", "B", "2-1", "2-2"] and [t.number for t in rel.tracks] == [1, 2, 3, 4]
    assert rel.format == '2×12" Vinyl'


def test_a_release_link(mb):
    url = f"https://musicbrainz.org/release/{EP}"
    assert links.kind(url) == "musicbrainz" and links.kind(f"musicbrainz.org/release/{EP}/discids") == "musicbrainz"
    assert links.describe(url) == "MusicBrainz release"
    rel = services.MusicBrainz().read(url)
    assert rel.album == "TEST EP" and len(rel.tracks) == 3
    assert tracklist.parse(url).blocks[0].link == url
    # A release that isn't there: said, as for a Discogs link.
    with pytest.raises(LeadertapeError, match="MusicBrainz has no release"):
        musicbrainz.get_release("00000000-0000-4000-8000-00000000dead")


# --- looking a release up ------------------------------------------------------------------------------------

def test_a_lookup_picks_the_earliest_vinyl_pressing_with_every_title(mb):
    """Of several pressings: not the CD, not another artist's, and of the vinyl ones the earliest whose tracklist has
    every recorded title."""
    mb.searches = {'release:"TEST EP"': "search-pressings.json"}
    rel = musicbrainz.find_release("TEST Artist", "TEST EP", ["First", "Second"])
    assert rel.source_url.endswith(EP)
    assert [p for p in mb.paths() if not p.startswith("/ws/2/release/?")] == [f"/ws/2/release/{EP}?"]
    search = mb.paths()[0]
    assert 'release:"TEST EP" AND artist:"TEST Artist" AND format:' in search and "Vinyl" in search
    # A title on neither: the reissue is tried too, then nothing is found.
    assert musicbrainz.find_release("TEST Artist", "TEST EP", ["First", "Nowhere"]) is None
    assert f"/ws/2/release/{REISSUE}?" in mb.paths()


def test_a_lookup_by_catalogue_number(mb):
    mb.searches = {'catno:"TEST001"': "search-barcode.json"}
    rel = musicbrainz.find_release("TEST Artist", "", ["Second"], catno="TEST001")
    assert rel.source_url.endswith(EP)


def test_the_lookup_comes_after_discogs_and_asks_nothing_of_apple(mb):
    """The real catalogs, with no Discogs key or token: a typed list is looked up on MusicBrainz, the only one that
    can be asked, and nothing goes to Apple (or anywhere else)."""
    mb.searches = {'release:"TEST EP"': "search-pressings.json"}
    t = tracklist.parse("TEST Artist – TEST EP\nA1 First\nB1 Second")
    report = Report()
    with events.listening(lambda e: None):
        (g,) = release_info.groups_of(t.blocks[0], t.source, report, services.Services.default())
    assert g.release.source == "musicbrainz" and [it.track.duration for it in g.items] == [35, 20]
    assert {urllib.parse.urlsplit(url).hostname for url, _, _ in mb.asked} == {"musicbrainz.org"}
    assert not report.warnings


def test_an_apple_music_link_isnt_read():
    """Apple Music links get what any link Leadertape doesn't read gets, naming the ones it does."""
    for url in ("https://music.apple.com/gb/album/test-ep/1440000000", "https://music.apple.com/album/test-ep/1440000000",
                "https://itunes.apple.com/us/album/test-ep/id1440000000"):
        assert links.kind(url) is None
        with pytest.raises(tracklist.Unreadable, match="can read links to Bandcamp pages and MusicBrainz releases"):
            tracklist.parse(url)


# --- the same pressing, for a Discogs release's lengths ----------------------------------------------------

def test_the_same_pressing_by_its_barcode(mb):
    mb.searches = {"barcode:1234567890128": "search-barcode.json"}
    same = musicbrainz.same_pressing(discogs_release())
    assert same.source_url.endswith(EP) and [t.duration for t in same.tracks] == [35, 160, 20]
    assert len(mb.asked) == 2                    # the search and the release: no more


def test_the_same_pressing_by_its_label_and_catalogue_number(mb):
    """With no barcode: the label and catalogue number together, written a little differently ("TEST 001")."""
    mb.searches = {'label:"TEST Label" AND catno:"TEST 001"': "search-barcode.json"}
    same = musicbrainz.same_pressing(discogs_release(barcode=""))
    assert same.source_url.endswith(EP)
    # Neither: nothing to look for, and nothing asked.
    assert musicbrainz.same_pressing(discogs_release(barcode="", catnos=())) is None and len(mb.asked) == 2


def test_no_pressing_when_two_releases_match(mb):
    """Two vinyl pressings with that label and catalogue number (a repress): neither is taken, and neither is read."""
    mb.searches = {'catno:"TEST002"': "search-catno-two.json"}
    assert musicbrainz.same_pressing(discogs_release(barcode="", catnos=[("TEST Label", "TEST002")])) is None
    assert [p for p in mb.paths() if not p.startswith("/ws/2/release/?")] == []


@pytest.mark.parametrize("differs", [
    dict(positions=("A1", "B1"), titles=("First", "Second")),                              # how many tracks
    dict(positions=("A1", "B1", "B2")),                                                    # the positions
    dict(titles=("First", "Something Else", "Second")),                                    # a title
])
def test_no_pressing_when_the_tracklists_differ(mb, differs):
    mb.searches = {"barcode:1234567890128": "search-barcode.json"}
    assert musicbrainz.same_pressing(discogs_release(**differs)) is None


def numbered(monkeypatch, positions, order=(0, 1, 2)):
    """The EP as MusicBrainz would have it with these positions, its tracks in this order."""
    rel = musicbrainz.get_release(EP)
    tracks = [dataclasses.replace(rel.tracks[i], position=p) for i, p in zip(order, positions)]
    monkeypatch.setattr(musicbrainz, "get_release", lambda release_id: dataclasses.replace(rel, tracks=tracks))


@pytest.mark.parametrize("positions", [
    ("1", "2", "3"),                    # one record: A1, A2, B1
    ("1-1", "1-2", "2-1"),              # two, the second numbered from 1 again
    ("1-1", "1-2", "2-3"),              # or going on from the first
])
def test_the_same_pressing_numbered_with_no_sides(mb, monkeypatch, positions):
    """Many vinyl releases on MusicBrainz are numbered 1, 2, 3…, where Discogs has A1, A2, B1: the same, in order."""
    mb.searches = {"barcode:1234567890128": "search-barcode.json"}
    numbered(monkeypatch, positions)
    same = musicbrainz.same_pressing(discogs_release())
    assert same and [t.duration for t in same.tracks] == [35, 160, 20]


@pytest.mark.parametrize("positions, order, titles", [
    (("1", "2", "3"), (1, 0, 2), ("First", "Longer One", "Second")),          # the same tracks in another order
    (("1", "2", "3"), (0, 1, 2), ("First", "Something Else", "Second")),      # a title
    (("1", "3", "2"), (0, 1, 2), ("First", "Longer One", "Second")),          # not numbered in order
    (("1", "2", "B1"), (0, 1, 2), ("First", "Longer One", "Second")),         # numbers and sides together
])
def test_numbers_alone_dont_make_it_the_same_pressing(mb, monkeypatch, positions, order, titles):
    mb.searches = {"barcode:1234567890128": "search-barcode.json"}
    numbered(monkeypatch, positions, order)
    assert musicbrainz.same_pressing(discogs_release(titles=titles)) is None


def test_a_found_pressing_only_counts_on_vinyl(mb):
    """The barcode's release on MusicBrainz is a CD: not the vinyl pressing Discogs has."""
    d = saved("search-barcode.json")
    d["releases"][0]["media"][0]["format"] = "CD"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(musicbrainz, "search", lambda q, limit=25: d["releases"])
        assert musicbrainz.same_pressing(discogs_release()) is None


# --- a good client ---------------------------------------------------------------------------------------------

def test_requests_are_a_second_apart_and_say_who_asks(mb):
    """At most one request a second, each with Leadertape's name, version and site, and nothing about the person;
    an answer is kept, so asking again asks nothing."""
    mb.searches = {"barcode:1234567890128": "search-barcode.json"}
    musicbrainz.same_pressing(discogs_release())
    musicbrainz.get_release(NO_LENGTHS)
    times = [t for _, _, t in mb.asked]
    assert len(times) == 3 and all(b - a >= musicbrainz.SPACING for a, b in zip(times, times[1:]))
    version = importlib.metadata.version("leadertape")
    assert {agent for _, agent, _ in mb.asked} == {f"Leadertape/{version} ( https://leadertape.app )"}
    assert musicbrainz.get_release(EP).album == "TEST EP" and len(mb.asked) == 3          # from the cache
    assert list((musicbrainz.paths.cache() / "musicbrainz").glob("*.json"))


def test_a_busy_musicbrainz_is_asked_again(mb):
    """MusicBrainz answers 503 when it's busy: asked again after the wait it gives, then it answers."""
    mb.busy = 2
    assert musicbrainz.get_release(EP).album == "TEST EP"
    times = [t for _, _, t in mb.asked]
    assert len(times) == 3 and all(b - a >= 1 for a, b in zip(times, times[1:]))
    mb.busy = 10
    with pytest.raises(LeadertapeError, match="MusicBrainz answered 503"):
        musicbrainz.get_release(NO_LENGTHS)
