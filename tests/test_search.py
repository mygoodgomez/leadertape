"""Searching the catalogs from the release info box (search.py), and checking the release picked against the recording
(fitting.py): with made-up releases from TEST catalogs, never the real ones."""

import shutil
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import LeadertapeError
from leadertape.catalogs import discogs, musicbrainz, search
from leadertape.catalogs.metadata import Release, Track
from leadertape.catalogs.search import Hit
from leadertape.rip import fitting, recorded
from leadertape.server.app import create_app

from conftest import offline, stop_jobs

TOKEN = "TEST-token"


# --- the line, and what it finds -------------------------------------------------------------------------------------

def test_a_line_is_searched_as_words_and_when_short_as_a_catalogue_number_or_a_barcode():
    assert search.wanted("halden ross night shift") == {"words": "halden ross night shift"}
    assert search.wanted("  FER 004 ") == {"words": "FER 004", "catno": "FER 004"}
    assert search.wanted("5 021603 051213") == {"words": "5 021603 051213", "catno": "5 021603 051213",
                                                "barcode": "5021603051213"}
    assert search.wanted("0 5021603 05121 3 0 Halden") == {"words": "0 5021603 05121 3 0 Halden"}


def hit(source, id, *, title="Night Shift EP", artist="Halden Ross", **kw):
    link = (f"https://www.discogs.com/release/{id}" if source == "discogs"
            else f"https://musicbrainz.org/release/{id}")
    return Hit(source=source, id=str(id), link=link, artist=artist, title=title, **kw)


def test_the_same_pressing_in_both_catalogs_is_one_row_with_discogss_link():
    """By the barcode when both have one, else by the label and the catalogue number together (letters and digits
    only); vinyl first, then the earliest, and on the same date the rows in both catalogs first."""
    hits = [
        hit("discogs", 1, year="2019", date="2019", label="Ferric Records", catno="FER 004", vinyl=True,
            album="discogs:master:9"),
        hit("discogs", 2, year="2019", date="2019", label="Ferric Records", catno="FER004CD", barcode="5021603051213"),
        hit("discogs", 3, year="2022", date="2022", label="Ferric Records", catno="FER004RP", vinyl=True),
        hit("discogs", 4, year="2019", date="2019", label="Ferric Records", catno="FER004TP", vinyl=True),
        hit("musicbrainz", "a", date="2019-05-03", label="Ferric Records", catno="FER004", vinyl=True, tracks=4,
            album="musicbrainz:release-group:g"),
        hit("musicbrainz", "b", date="2019-05-03", label="Other Label", catno="FER004CD", barcode="05021603051213"),
        hit("musicbrainz", "c", date="2018", label="Ferric Records", catno="FER004DL"),
        hit("musicbrainz", "a", date="2019-05-03", label="Ferric Records", catno="FER004", vinyl=True, tracks=4),
        hit("discogs", 1, year="2019", date="2019", label="Ferric Records", catno="FER 004", vinyl=True),
        hit("discogs", 5, title="Night Shift (Remixes)", year="2020", date="2020", catno="FER007", vinyl=True),
    ]
    albums = search.grouped(hits)
    assert [(a.title, len(a.rows)) for a in albums] == [("Night Shift EP", 5), ("Night Shift (Remixes)", 1)]
    album = albums[0]
    assert album.albums == ["discogs:master:9", "musicbrainz:release-group:g"]
    rows = [(r.discogs and r.discogs.id, r.musicbrainz and r.musicbrainz.id) for r in album.rows]
    assert rows == [("1", "a"), ("4", None), ("3", None), (None, "c"), ("2", "b")]
    merged = album.rows[0]
    assert merged.shown is merged.discogs and merged.shown.link == "https://www.discogs.com/release/1"
    assert merged.tracks == 4 and merged.vinyl


def test_albums_with_every_word_come_first_and_alone():
    """A catalog finds every release with any one of the words: those with all of them show, the others don't."""
    albums = search.grouped([
        hit("discogs", 1, artist="Delmar Quist", title="Night Moves"),
        hit("discogs", 2), hit("discogs", 3, title="Shift Work", artist="Halden Ross"),
        hit("discogs", 4, title="Night Shift (Remixes)", artist="Ross Halden"),
    ])
    assert [a.title for a in search.ordered(albums, "halden ross night shift")] == [
        "Night Shift EP", "Night Shift (Remixes)"]
    # A catalogue number found shows even without the words; nothing with every word shows everything.
    coded = search.grouped([hit("discogs", 5, catno="FER-004"), hit("discogs", 6, title="Other", catno="FER0045")])
    assert [a.title for a in search.ordered(coded, "FER 004")] == ["Night Shift EP"]
    assert len(search.ordered(albums, "nothing like it")) == 4


def test_musicbrainz_is_asked_with_every_word_in_a_field():
    """Its search reads only the title when no field is named: each word is in the title, artist, label or
    catalogue number; a short line is a catalogue number too, with and without its spaces."""
    q = musicbrainz.query("halden ross")
    assert q == ('((release:"halden" OR artist:"halden" OR label:"halden" OR catno:"halden") AND '
                 '(release:"ross" OR artist:"ross" OR label:"ross" OR catno:"ross")) OR catno:"halden ross" '
                 'OR catno:"HALDENROSS"')
    assert 'catno:"FER 004" OR catno:"FER004"' in musicbrainz.query("FER 004")
    assert musicbrainz.query("5021603051213").endswith("barcode:5021603051213")


def test_discogs_is_asked_once_for_the_words_and_for_a_spaced_catalogue_number_as_one(monkeypatch):
    asked = []

    def answer(path, params, *, quick=False):
        asked.append((path, params, quick))
        return {"results": [{"id": 7, "type": "release", "title": "Halden Ross - Night Shift EP", "year": "2019",
                             "catno": "FER004", "label": ["Ferric Records"], "format": ["Vinyl", '12"', "EP"],
                             "uri": "/release/7-Halden-Ross-Night-Shift-EP", "master_id": 9, "barcode": [],
                             "thumb": "https://i.discogs.com/TEST/thumb.jpeg"}]}
    monkeypatch.setattr(discogs, "_get", answer)
    hits = discogs.search("FER 004")
    assert [p for _, p, _ in asked] == [{"q": "FER 004", "type": "release", "per_page": 50},
                                        {"catno": "FER004", "type": "release", "per_page": 50}]
    assert all(quick for *_, quick in asked)
    assert len(hits) == 1 and hits[0].link == "https://www.discogs.com/release/7-Halden-Ross-Night-Shift-EP"
    assert hits[0].vinyl and hits[0].album == "discogs:master:9" and hits[0].cover.startswith("/api/search/cover?of=")
    asked.clear()
    discogs.search("FER004")
    assert len(asked) == 1


def test_a_search_lets_discogs_be_for_a_minute_once_its_at_its_limit(monkeypatch, tmp_path):
    """One try, no waits: ID tracks waits the limit out, a search doesn't."""
    (tmp_path / "discogs-app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "discogs-app.json"))
    calls = []

    def answer(req, **kw):
        calls.append(kw.get("timeout"))
        raise urllib.error.HTTPError(req.full_url, 429, "TEST: too many", {}, None)
    monkeypatch.setattr("urllib.request.urlopen", answer)
    monkeypatch.setattr(discogs.time, "sleep", lambda s: pytest.fail("a search never sleeps"))
    monkeypatch.setattr(discogs, "_rest_until", 0.0)
    with pytest.raises(LeadertapeError, match="limit"):
        discogs.search("halden ross")
    with pytest.raises(LeadertapeError, match="limit"):
        discogs.search("halden ross")
    assert calls == [discogs.QUICK_TIMEOUT]


def test_a_musicbrainz_search_waits_briefly_for_its_turn_and_gives_way_to_a_newer_one(monkeypatch, tmp_path):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, **kw: pytest.fail("never asked"))
    old = musicbrainz.turn()
    musicbrainz.turn()
    with pytest.raises(musicbrainz.GaveWay):
        musicbrainz.search_line("halden ross", old)
    with musicbrainz._lock:            # ID tracks on another rip, asking
        t0 = time.monotonic()
        with pytest.raises(musicbrainz.GaveWay):
            musicbrainz.search_line("halden ross", musicbrainz.turn())
        assert time.monotonic() - t0 < musicbrainz.QUICK_TURN + 0.5


# --- asking the catalogs at once -------------------------------------------------------------------------------------

class Searched:
    """A TEST catalog that answers a search after `delay` seconds, or raises."""
    searchable = True

    def __init__(self, name, label, hits, delay=0.0, fails=False):
        self.name, self.label, self.hits, self.delay, self.fails = name, label, hits, delay, fails
        self.asked = 0

    def search(self, line, turn):
        self.asked += 1
        time.sleep(self.delay)
        if self.fails:
            raise LeadertapeError("TEST: can't be reached")
        return list(self.hits)


def test_the_catalogs_are_asked_at_once_and_a_late_one_is_asked_again_for():
    quick = Searched("discogs", "Discogs", [hit("discogs", 1, vinyl=True)])
    late = Searched("musicbrainz", "MusicBrainz", [hit("musicbrainz", "a", label="X", catno="Y")], delay=2.0)
    searches = search.Searches(lambda: [quick, late])
    t0 = time.monotonic()
    first = searches.ask("halden ross")
    assert search.FIRST_WAIT <= time.monotonic() - t0 < search.FIRST_WAIT + 0.4
    assert first.waiting == ["MusicBrainz"] and len(first.albums[0].rows) == 1
    then = searches.ask("halden  ross", again=True)
    assert then.waiting == [] and len(then.albums[0].rows) == 2
    # Asked again (Back to the results, or the words typed back): nothing's asked of the catalogs.
    searches.ask("halden ross")
    assert (quick.asked, late.asked) == (1, 1)


def test_a_catalog_that_cant_answer_leaves_the_others():
    searches = search.Searches(lambda: [Searched("discogs", "Discogs", [], fails=True),
                                        Searched("musicbrainz", "MusicBrainz", [hit("musicbrainz", "a")])])
    got = searches.ask("halden ross")
    assert got.failed == ["Discogs"] and [a.title for a in got.albums] == ["Night Shift EP"]


# --- the server --------------------------------------------------------------------------------------------------

EP = "https://www.discogs.com/release/1-Halden-Ross-Night-Shift-EP"
TEST_PRESSING = "https://www.discogs.com/release/2-Halden-Ross-Night-Shift-EP"
REMIXES = "https://www.discogs.com/release/3-Halden-Ross-Night-Shift-Remixes"


class Ferric:
    """A TEST Discogs with one album of the synthetic recording (conftest.TRACKS: 0:35 and 0:20, a gap between): the EP,
    which fits it, its test pressing, which lists the two as one track, and a remix 12", another album."""
    name, label, searchable = "discogs", "Discogs", True

    def __init__(self):
        self.found = 0
        self.read_links = []
        self.others = []        # other catalogs the rips are given, after it
        self.lengths = {EP: [35, 20], TEST_PRESSING: [55.5], REMIXES: [20, 35]}
        self.catnos = {EP: "FER004", TEST_PRESSING: "FER004TP", REMIXES: "FER007"}

    def release(self, url):
        return Release(artist="Halden Ross", album="Night Shift EP" if url != REMIXES else "Night Shift (Remixes)",
                       year="2019", genre="", total=len(self.lengths[url]), art_url=None, source="discogs",
                       source_url=url, label="Ferric Records", format='Vinyl, 12", EP',
                       catnos=[("Ferric Records", self.catnos[url])],
                       tracks=[Track(number=i + 1, title=f"Track {i + 1}", artist="Halden Ross", duration=d,
                                     position=f"A{i + 1}") for i, d in enumerate(self.lengths[url])])

    def find(self, artist, album, titles, catno):
        self.found += 1
        return self.release(EP)

    def read(self, url):
        self.read_links.append(url)
        return self.release(next(u for u in self.lengths if url.startswith(u)))

    def same_pressing(self, rel):
        return None

    def album(self, rel):
        return "9" if rel.source_url != REMIXES else "10"

    def hits(self, urls):
        return [Hit(source="discogs", id=u.split("/")[-1].split("-")[0], link=u, artist="Halden Ross",
                    title=self.release(u).album, year="2019", date="2019", label="Ferric Records",
                    catno=self.catnos[u], vinyl=True, formats=["Vinyl", '12"'], album="discogs:master:9")
                for u in urls]

    def pressings(self, album, artist, turn):
        return self.hits([TEST_PRESSING, EP]) if album == "9" else []

    def search(self, line, turn):
        return self.hits([TEST_PRESSING, EP, REMIXES])


@pytest.fixture
def ferric():
    return Ferric()


@pytest.fixture
def client(offline_rip, tmp_path, ferric, monkeypatch):
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: shutil.rmtree(p) if p.is_dir() else p.unlink())
    rec, _ = offline_rip
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(rec, inbox / rec.name)
    app = create_app(inbox, tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                     services=lambda opts: offline(catalogs=[ferric, *ferric.others]))
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        yield c
    stop_jobs(app.state.jobs)


def wait(client, job_id, done, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        job = client.get(f"/api/jobs/{job_id}").json()
        if done(job):
            return job
        time.sleep(0.1)
    raise AssertionError(f"still {job['status']}, {job['fit']}")


def checked(job):
    return job["fit"] and job["fit"]["state"] != "checking"


def test_a_search_answers_with_albums_of_pressings(client):
    got = client.post("/api/search", json={"line": "halden ross night shift"}).json()
    assert got["line"] == "halden ross night shift" and got["waiting"] == [] and got["asked"] == ["Discogs"]
    assert [(a["title"], len(a["pressings"])) for a in got["albums"]] == [("Night Shift EP", 2),
                                                                         ("Night Shift (Remixes)", 1)]
    first = got["albums"][0]["pressings"][0]
    assert first["link"] == first["discogs"] and first["musicbrainz"] == "" and first["vinyl"]
    more = client.post("/api/search/pressings", json={"albums": ["discogs:master:9"], "artist": "Halden Ross",
                                                      "title": "Night Shift EP"}).json()
    assert {p["catno"] for p in more["pressings"]} == {"FER004", "FER004TP"}


def test_only_a_catalogs_pictures_are_fetched_for_the_page(client, monkeypatch):
    fetched = []
    monkeypatch.setattr("leadertape.catalogs.metadata.fetch",
                        lambda url, **kw: fetched.append(url) or b"\xff\xd8\xff TEST")
    assert client.get("/api/search/cover", params={"of": "http://127.0.0.1:1/x.jpeg"}).status_code == 404
    assert client.get("/api/search/cover", params={"of": "https://i.discogs.com.example/x.jpeg"}).status_code == 404
    assert client.get("/api/search/cover", params={"of": "file:///etc/hosts"}).status_code == 404
    assert fetched == []
    r = client.get("/api/search/cover", params={"of": "https://i.discogs.com/TEST/x.jpeg"})
    assert r.status_code == 200 and r.content == b"\xff\xd8\xff TEST"
    client.get("/api/search/cover", params={"of": "https://i.discogs.com/TEST/x.jpeg"})
    group = "00000000-0000-0000-0000-00000000000b"
    monkeypatch.setattr("leadertape.catalogs.metadata.fetch",
                        lambda url, **kw: fetched.append(url) or (b"\xff\xd8\xff" if "group" in url
                                                                  else (_ for _ in ()).throw(LeadertapeError("404"))))
    r = client.get("/api/search/cover", params={"of": f"mb:00000000-0000-0000-0000-00000000000a:{group}"})
    assert r.status_code == 200
    assert fetched == ["https://i.discogs.com/TEST/x.jpeg",
                       "https://coverartarchive.org/release/00000000-0000-0000-0000-00000000000a/front-250",
                       f"https://coverartarchive.org/release-group/{group}/front-250"]


def test_how_much_there_is_on_the_release_picked(client, ferric):
    """Its tracks and their length together, read at its catalog; with a track's length missing, no length."""
    length = lambda link: client.post("/api/search/length", json={"link": link})          # noqa: E731
    listed = [{"position": "A1", "title": "Track 1", "artist": "", "time": "0:35", "starts": ""},
              {"position": "A2", "title": "Track 2", "artist": "", "time": "0:20", "starts": ""}]
    got = length(EP).json()
    # The release itself comes with it, as a search finds it: for one that wasn't picked from what was found.
    found = got.pop("found")
    assert (found["link"], found["title"], found["artist"], found["catno"], found["discogs"]) == (
        EP, "Night Shift EP", "Halden Ross", "FER004", EP)
    assert got == {"tracks": 2, "seconds": 55, "listed": listed}
    ferric.lengths[EP] = [35, None]
    got = length(EP).json()
    assert (got["tracks"], got["seconds"], got["listed"]) == (2, None, [listed[0], {**listed[1], "time": ""}])
    assert length("https://example.com/other").status_code == 400


def test_the_lookup_shown_for_a_typed_list_is_the_one_id_tracks_uses(client, ferric):
    text = "Halden Ross – Night Shift EP\nA1  Track 1\nA2  Track 2\n"
    got = client.post("/api/tracklist/lookup", json={"text": text}).json()
    assert got["found"]["link"] == EP and got["found"]["catno"] == "FER004" and got["line"] == "Halden Ross Night Shift EP"
    assert client.post("/api/tracklist/lookup", json={"text": EP}).json() == {"found": None, "line": "", "problem": ""}
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": text}).json()["id"]
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"
    assert ferric.found == 1


def test_a_pick_that_fits_starts_id_tracks(client, ferric):
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": EP}).json()["id"]
    job = wait(client, job_id, checked)
    assert job["fit"]["state"] == "fits" and job["fit"]["says"] == "Both of its tracks end at a gap in the music."
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"


def test_a_pressing_that_fits_with_no_catalogue_number(client, ferric):
    """It's called "another pressing"; and the one picked, with none either, has no name to keep it by."""
    ferric.catnos[EP] = ferric.catnos[TEST_PRESSING] = ""
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TEST_PRESSING}).json()["id"]
    fit = wait(client, job_id, checked)["fit"]
    assert fit["says"] == "It lists 1 track. Another pressing, which fits, lists 2."
    assert (fit["name"], fit["other"], fit["other_name"]) == ("", EP, "another pressing")


@pytest.mark.parametrize("kept, tracks, says", [
    (4, 4, "All 4 of its tracks end at a gap in the music."),
    (2, 2, "Both of its tracks end at a gap in the music."),
    (1, 1, "Its one track ends at a gap in the music."),
    (2, 4, "2 of its 4 tracks are on the recording, and each ends at a gap in the music."),       # (a side recorded)
    (1, 2, "1 of its 2 tracks is on the recording, and ends at a gap in the music."),
])
def test_what_is_said_of_one_that_fits(kept, tracks, says):
    assert fitting.fitted(kept, tracks) == says


def test_a_pick_that_doesnt_fit_holds_id_tracks_and_names_one_that_does(client, ferric):
    """After a take (here, a recording brought in with its release info), ID tracks waits for the check; a test
    pressing that lists the two tracks as one doesn't fit, and the EP, another pressing, does."""
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                            "tracklist_text": TEST_PRESSING}).json()["id"]
    job = wait(client, job_id, checked)
    assert job["status"] == "recorded" and job["fit"]["state"] == "misfit" and job["fit"]["hold"]
    assert job["fit"]["says"] == "It lists 1 track. FER004, which fits, lists 2."
    assert (job["fit"]["name"], job["fit"]["tracks"]) == ("FER004TP", 1)
    assert (job["fit"]["other"], job["fit"]["other_name"]) == (EP, "FER004")
    r = client.post(f"/api/jobs/{job_id}/find")
    assert r.status_code == 400 and "pick one that fits, or keep this one" in r.json()["detail"]
    # Another picked: checked, and as it fits, ID tracks goes on by itself.
    job = client.put(f"/api/jobs/{job_id}/tracklist", json={"text": EP}).json()
    assert job["fit"]["state"] == "checking" and job["fit"]["hold"]
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"


def test_keep_it_lets_id_tracks_go_on(client):
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                            "tracklist_text": TEST_PRESSING}).json()["id"]
    wait(client, job_id, checked)
    job = client.post(f"/api/jobs/{job_id}/fit/keep").json()
    assert job["fit"]["state"] == "kept" and not job["fit"]["hold"]
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"


def test_a_release_picked_to_id_the_tracks_again_with_is_checked_first(client):
    """In the review: one that doesn't fit holds ID tracks until it's kept, and one that does never starts it by itself.
    Taken back, there's no answer to show."""
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": EP}).json()["id"]
    wait(client, job_id, lambda j: j["status"] in ("review", "failed"))
    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": TEST_PRESSING})
    job = wait(client, job_id, checked)
    assert job["status"] == "review" and job["fit"]["state"] == "misfit" and job["fit"]["other"] == EP
    r = client.post(f"/api/jobs/{job_id}/find")
    assert r.status_code == 400 and "pick one that fits, or keep this one" in r.json()["detail"]
    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": EP})
    job = wait(client, job_id, checked)
    assert job["status"] == "review" and job["fit"]["state"] == "fits" and job["again"] is None
    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": TEST_PRESSING})
    wait(client, job_id, checked)
    job = client.post(f"/api/jobs/{job_id}/fit/keep").json()
    assert job["fit"]["state"] == "kept" and job["status"] == "review"
    assert client.put(f"/api/jobs/{job_id}/tracklist", json={"text": None}).json()["fit"] is None


def test_on_a_recorded_rip_a_pick_is_checked_and_id_tracks_is_the_persons_to_start(client, ferric):
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"]
    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": TEST_PRESSING})
    job = wait(client, job_id, checked)
    assert job["fit"]["state"] == "misfit" and not job["fit"]["hold"] and job["status"] == "recorded"
    # The words typed back (a search, not saved), then a typed list: the check goes, and ID tracks can start.
    job = client.put(f"/api/jobs/{job_id}/tracklist", json={"text": "Halden Ross – Night Shift EP\nA1 Track 1\n"}).json()
    assert job["fit"] is None and job["status"] == "recorded"
    assert client.post(f"/api/jobs/{job_id}/find").status_code == 200


def test_a_release_with_no_lengths_isnt_held(client, ferric):
    ferric.lengths[TEST_PRESSING] = [None]
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                            "tracklist_text": TEST_PRESSING}).json()["id"]
    job = wait(client, job_id, checked)
    assert job["fit"]["state"] == "unknown" and "no track lengths" in job["fit"]["says"]
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"


class Busy:
    """A TEST MusicBrainz that can't be reached, asked for the lengths a Discogs release is missing."""
    name, label, searchable = "musicbrainz", "MusicBrainz", False

    def same_pressing(self, rel):
        raise LeadertapeError("MusicBrainz answered 503 for /release/")


def test_a_release_whose_lengths_couldnt_be_had_says_so_and_isnt_held(client, ferric):
    """Its lengths missing because the catalog they'd come from didn't answer: that's what it says, not that the
    release has none."""
    ferric.lengths[TEST_PRESSING] = [None]
    ferric.others.append(Busy())
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                            "tracklist_text": TEST_PRESSING}).json()["id"]
    job = wait(client, job_id, checked)
    assert job["fit"]["state"] == "unknown" and not job["fit"]["hold"]
    assert job["fit"]["says"] == ("Its lengths come from MusicBrainz, which couldn't be reached just now. ID tracks finds "
                                  "the gaps by itself, and you check them in Review.")
    assert wait(client, job_id, lambda j: j["status"] in ("review", "failed"))["status"] == "review"


def test_a_side_at_the_wrong_speed_is_named():
    """The release fits once a side is taken as played at the wrong speed: it says which side, and how long its music
    runs against its tracks."""
    tracks = [Track(number=i + 1, title=f"Track {i + 1}", artist="Ludwig A.F.", duration=d, position=p)
              for i, (p, d) in enumerate([("A1", 482), ("A2", 407), ("B1", 286), ("B2", 257)])]
    rel = Release(artist="Ludwig A.F.", album="Between Worlds", year="2019", genre="", total=4, art_url=None,
                  source="discogs", source_url=EP, label="Exo", format="Vinyl", catnos=[("Exo", "XIN-003")],
                  tracks=tracks)
    fit = recorded.Fit(fits=False, kept=[0, 1, 2, 3], worst=10.3, speeds={"B": 45 / (100 / 3)}, music=[891, 721],
                       runs=[(0, 2), (2, 4)])
    assert fitting.wrong_speed(rel, fit) == (
        "Side B looks to have been recorded at 33⅓ rpm, though it plays at 45: its music runs 12:01, where its tracks "
        "add up to 9:03. Recorded at the right speed, it would fit; as it is, ID tracks could put starts and ends in "
        "the wrong places.")
    fit.speeds, fit.music, fit.runs = {"A": (100 / 3) / 45}, [261], [(0, 1)]
    assert fitting.wrong_speed(rel, fit).startswith(
        "Side A looks to have been recorded at 45 rpm, though it plays at 33⅓: its music runs 4:21, where its track "
        "is 8:02.")


def test_a_pick_at_the_wrong_speed_holds_id_tracks_and_says_so(client, monkeypatch):
    slow = recorded.Fit(fits=False, kept=[0, 1], worst=5.0, speeds={"A": 45 / (100 / 3)}, music=[74.25], runs=[(0, 2)])
    monkeypatch.setattr("leadertape.rip.recorded.fit", lambda lengths, db, sides=None: slow)
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": EP}).json()["id"]
    job = wait(client, job_id, checked)
    assert job["fit"]["state"] == "misfit" and job["fit"]["speed"] and job["fit"]["hold"]
    assert job["fit"]["says"].startswith("Side A looks to have been recorded at 33⅓ rpm, though it plays at 45")
    assert job["status"] != "review"


def test_while_recording_nothing_is_checked_and_at_stop_the_pick_is(client, tmp_path):
    """A pick made while recording is kept, not checked; when the take is in, it's checked before ID tracks starts,
    and one that doesn't fit holds it."""
    from leadertape.server.job import Settings
    jobs = client.app.state.jobs
    take = tmp_path / "inbox" / "TEST recording.aif"
    job = jobs.take_started(take, Settings())
    job = client.put(f"/api/jobs/{job.id}/tracklist", json={"text": TEST_PRESSING}).json()
    assert job["status"] == "recording" and job["fit"] is None
    jobs.take_done(job["id"], take)
    job = wait(client, job["id"], checked)
    assert job["status"] == "recorded" and job["fit"]["state"] == "misfit" and job["fit"]["hold"]


def test_a_discogs_pressing_has_what_is_written_beside_its_formats_first_and_how_many_have_it():
    """What's written beside Discogs's format words ("Clear") comes first, as what most often tells a pressing from
    the others; and how many people have it, from a search or a master's versions, orders pressings of the same date."""
    found = discogs._hit({"id": 5, "title": "Burial - Untrue", "year": "2020", "catno": "HDBLP002", "label": ["Hyperdub"],
                          "format": ["Vinyl", "LP", "Album", "Reissue"], "community": {"have": 458},
                          "formats": [{"name": "Vinyl", "qty": "2", "text": "Clear, 180 gr", "descriptions": ["LP"]}]})
    assert found.formats == ["Clear", "180 gr", "Vinyl", "LP", "Album", "Reissue"] and found.have == 458
    rows = [search.Row(discogs=Hit(source="discogs", id=str(n), link=str(n), artist="Burial", title="Untrue",
                                   year="2007", date="2007", vinyl=True, have=have)) for n, have in [(1, 30), (2, 14685), (3, 0)]]
    assert [r.discogs.id for r in sorted(rows, key=search.Row.key)] == ["2", "1", "3"]
