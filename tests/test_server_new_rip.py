"""The web app's API for New rip: a recording brought in, and what its release info is read as."""

import shutil
import time

import pytest

from api_client import TRACKLIST, start, upload, wait


def test_a_rips_release_info_is_kept_in_its_folder(client, tmp_path):
    """Pasted text is kept with the rip; the Recordings folder has only recordings."""
    job_id = start(client)
    kept = tmp_path / "home" / "jobs" / job_id / "tracklist" / "tracklist.txt"
    assert kept.read_text() == TRACKLIST and client.get(f"/api/jobs/{job_id}").json()["tracklist"] == "tracklist.txt"
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert [p.name for p in (tmp_path / "inbox").iterdir()] == ["TEST recording.aif"]
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": "1. A\n2. B"})
    assert r.status_code == 400 and "has no artist" in r.json()["detail"]
    r = client.post("/api/inbox", files=[("files", ("TEST shot.png", b"x", "image/png"))])
    assert r.status_code == 400 and "screenshots aren't read" in r.json()["detail"]


@pytest.mark.cold_cache
def test_a_file_with_no_tracklist_waits_for_one(client):
    """A recording dropped on the page is a rip at once; Find tracks starts when it's told what it is."""
    client.put("/api/settings", json={"clean": "light", "output": {"formats": ["aiff"]}})
    job = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()
    assert job["status"] == "recorded" and job["tracklist"] is None and not job["recorded_here"]
    assert job["settings"]["clean"] == "light" and job["files_word"] == "AIFFs"    # as Settings say
    assert job["settings"]["output"]["formats"] == ["aiff"]
    assert job["length"] == pytest.approx(61, abs=0.1)
    assert client.get(f"/api/jobs/{job['id']}/tracklist").json() == {"text": None, "waiting": None}
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": TRACKLIST})
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": "  "})          # taken back
    assert client.get(f"/api/jobs/{job['id']}").json()["tracklist"] is None
    client.put(f"/api/jobs/{job['id']}/tracklist", json={"text": TRACKLIST})
    client.post(f"/api/jobs/{job['id']}/find")
    assert wait(client, job["id"], ("review", "failed"))["status"] == "review"
    # A tracklist that was wrong: Find tracks fails, the tracklist is changed, and it's found again.
    bad = client.post("/api/jobs", json={"recording": "TEST recording.aif",
                                         "tracklist_text": "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Only  9:00\n"})
    done = wait(client, bad.json()["id"], ("review", "failed"))
    if done["status"] == "failed":
        client.put(f"/api/jobs/{done['id']}/tracklist", json={"text": TRACKLIST})
        client.post(f"/api/jobs/{done['id']}/find")
        assert wait(client, done["id"], ("review", "failed"))["status"] == "review"
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 200


def test_tracklist_check(client):
    r = client.post("/api/tracklist/check", json={"text": TRACKLIST}).json()
    assert r == {"readable": True, "tracks": 2, "releases": ["TEST Artist – TEST EP: 2 tracks"], "notes": [],
                 "read": [{"artist": "TEST Artist", "album": "TEST EP", "label": "", "catno": "", "year": "",
                           "read": "read as 2 tracks"}],
                 "problem": "", "question": None,
                 "listed": [{"position": "A1", "title": "First", "artist": "", "time": "0:35", "starts": ""},
                            {"position": "A2", "title": "Second", "artist": "", "time": "0:20", "starts": ""}], "lookup": True}
    r = client.post("/api/tracklist/check", json={"text": "https://www.discogs.com/release/123-TEST"}).json()
    assert r["readable"] and r["tracks"] == 0 and r["releases"][0].startswith("Discogs release 123: the whole release")
    assert r["read"][0]["read"] == r["releases"][0] and not r["read"][0]["artist"]    # a link on its own: no name yet
    assert r["listed"] == []                                       # a link's tracks aren't known until it's looked up
    r = client.post("/api/tracklist/check", json={"text": "Artsit: TEST Artist\nAlbum: X\nA1 Y"}).json()
    assert r["notes"] == ["Read “Artsit” as Artist."]
    r = client.post("/api/tracklist/check", json={"text": "Lookup: none\nCount: 4"}).json()
    assert (r["readable"], r["lookup"], r["tracks"], r["listed"]) == (True, False, 0, [])
    assert r["read"][0]["read"] == "4 tracks, found from the gaps in the recording"
    assert client.post("/api/tracklist/lookup", json={"text": f"Lookup: none\n{TRACKLIST}"}).json()["found"] is None
    r = client.post("/api/tracklist/check", json={"text": "1. First 1:00"}).json()
    assert not r["readable"] and "no artist" in r["problem"] and r["question"] is None


def test_the_tracks_are_shown_in_the_order_listed(client):
    r = client.post("/api/tracklist/check", json={"text": "First | A | X | 0:35\nSecond | B | X | 0:20\nThird | A | X | 0:28\n"}).json()
    assert [t["title"] for t in r["listed"]] == ["First", "Second", "Third"] and r["tracks"] == 3
    assert r["releases"] == ["A – X: 2 tracks", "B – X: 1 track"]


def test_a_mix_with_the_time_each_track_starts_is_checked(client):
    """Each start is told apart from a length, and times that can't be start times are asked about."""
    mix = "TEST DJ – TEST Mix\n0:00 A – One\n5:48 B – Two  4:10\n"
    r = client.post("/api/tracklist/check", json={"text": mix}).json()
    assert r["read"][0]["read"] == "read as 2 tracks, each with the time it starts" and not r["notes"]
    assert [(t["starts"], t["time"], t["artist"], t["title"]) for t in r["listed"]] == [("0:00", "", "A", "One"), ("5:48", "4:10", "B", "Two")]
    r = client.post("/api/tracklist/check", json={"text": mix.replace("0:00", "6:00")}).json()
    assert not r["readable"] and r["question"]["ask"] == "These look like start times, but the first is 6:00, not 0:00."
    assert [a["label"] for a in r["question"]["answers"]] == ["They're lengths", "Leave them out"]
    assert r["question"]["answers"][0]["text"] == "TEST DJ – TEST Mix\nA – One  6:00\nB – Two  4:10  5:48\n"


def test_tracklist_check_asks_when_an_answer_would_do(client):
    """A name on its own before the tracks: the check asks whether it's the artist or the album, offering each
    answer that gets past the question as the release info it makes, and lists the tracks as it reads them."""
    def check(text):
        return client.post("/api/tracklist/check", json={"text": text}).json()

    tracks = "A1 Mojo Rhythm 6:24\nA2 I Wanna Dance 6:11\n"
    r = check(f"Mojo Rhythm\n{tracks}")
    assert not r["readable"] and r["problem"].startswith("Is “Mojo Rhythm” the artist or the album?")
    q = r["question"]
    assert q["ask"] == "Is “Mojo Rhythm” the artist or the album?" and "don't say who they're by" in q["why"]
    # The tracks don't name their artists, so “The album” leaves the artist to type, and says where.
    artist, album = q["answers"]
    assert artist == {"label": "The artist", "text": f"Artist: Mojo Rhythm\n{tracks}", "caret": None}
    assert album == {"label": "The album", "text": f"Artist: \nAlbum: Mojo Rhythm\n{tracks}", "caret": len("Artist: ")}
    asks = check(album["text"])
    assert not asks["readable"] and asks["problem"] == "Type the artist after “Artist:”." and asks["question"] is None
    typed = album["text"][:album["caret"]] + "Headhunters" + album["text"][album["caret"]:]
    assert check(typed)["releases"] == ["Headhunters – Mojo Rhythm: 2 tracks"]
    assert [t["title"] for t in r["listed"]] == ["Mojo Rhythm", "I Wanna Dance"]
    assert check(q["answers"][0]["text"])["releases"] == ["Mojo Rhythm: 2 tracks"]
    # A line before the name stays the release's: the year here.
    r = check(f"Electronic · 2019\nMojo Rhythm\n{tracks}")
    album = r["question"]["answers"][1]
    assert album["text"][:album["caret"]].endswith("Artist: ")
    answer = check(r["question"]["answers"][0]["text"])
    assert answer["readable"] and answer["releases"] == ["Mojo Rhythm: 2 tracks"]
    assert answer["read"][0]["year"] == "2019"

    # Two names: which is the artist? The answer is one line, “Artist – Album”, in their place.
    r = check("Headhunters\nMojo Rhythm\nA1 One\nA2 Two")
    q = r["question"]
    assert q["ask"] == "Which is the artist: “Headhunters” or “Mojo Rhythm”?"
    assert q["answers"] == [{"label": "“Headhunters”", "text": "Headhunters – Mojo Rhythm\nA1 One\nA2 Two", "caret": None},
                            {"label": "“Mojo Rhythm”", "text": "Mojo Rhythm – Headhunters\nA1 One\nA2 Two", "caret": None}]
    assert check(q["answers"][1]["text"])["releases"] == ["Mojo Rhythm – Headhunters: 2 tracks"]
    # Three lines or more before the tracks: the last two are asked about; the others are left out, as before.
    for lead in ("Vinyl LP", "Label: Strange Cargo", "Vinyl LP\nReissue"):
        r = check(f"{lead}\nHeadhunters\nMojo Rhythm\nA1 One 1:00\nA2 Two 2:00\n")
        assert [a["label"] for a in r["question"]["answers"]] == ["“Headhunters”", "“Mojo Rhythm”"], lead
        for a, name in zip(r["question"]["answers"], ("Headhunters – Mojo Rhythm", "Mojo Rhythm – Headhunters")):
            answer = check(a["text"])
            assert answer["readable"] and answer["releases"] == [f"{name}: 2 tracks"], (lead, answer)


def test_upload_of_a_file_already_there(client, tmp_path):
    """The same file added again isn't copied: the one there is chosen, whatever it's called now."""
    assert upload(client, "TEST a.wav", b"TEST A").json() == {"saved": ["TEST a.wav"], "already": []}
    r = client.post("/api/inbox", files=[("files", ("TEST a.wav", b"TEST A", "audio/wav")),
                                         ("files", ("renamed.wav", b"TEST A", "audio/wav"))])
    assert r.json() == {"saved": ["TEST a.wav", "TEST a.wav"], "already": ["TEST a.wav", "TEST a.wav"]}
    rec = (tmp_path / "inbox" / "TEST recording.aif").read_bytes()
    assert upload(client, "TEST recording.aif", rec).json() == {"saved": ["TEST recording.aif"],
                                                                "already": ["TEST recording.aif"]}
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == ["TEST a.wav", "TEST recording.aif"]


def test_upload(client, tmp_path):
    """A recording's copy goes into the Recordings folder; nothing but a recording does."""
    assert upload(client, "TEST a.wav", b"TEST A").json() == {"saved": ["TEST a.wav"], "already": []}
    assert upload(client, "TEST a.wav", b"TEST B").json() == {"saved": ["TEST a (2).wav"], "already": []}
    # The path is dropped, only the name is kept.
    assert upload(client, "../evil.wav", b"x").json() == {"saved": ["evil.wav"], "already": []}
    for name in ("run.sh", "tracklist.txt", ".hidden.wav"):
        assert upload(client, name, b"x").status_code == 400, name
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == ["TEST a (2).wav", "TEST a.wav",
                                                                      "TEST recording.aif", "evil.wav"]


def test_the_folders_files_arent_listed_or_removed_by_the_page(client):
    """What's in the Recordings folder is the person's, seen in the Finder: the page doesn't list, read or delete
    it."""
    assert client.get("/api/inbox").status_code == 405
    for ask in (client.get, client.delete):
        assert ask("/api/inbox/TEST%20recording.aif").status_code == 404


def test_a_recording_can_be_bigger_than_a_cover(client):
    """The two uploads have limits of their own: a recording isn't held to a cover's 100 MB."""
    from leadertape.server.routes import new_rip, rip
    assert new_rip.MAX_UPLOAD == 8 * 1024 ** 3 and rip.MAX_COVER_UPLOAD == 100 * 1024 ** 2
    r = client.post("/api/inbox", files=[("files", ("TEST big.wav", bytes(rip.MAX_COVER_UPLOAD + 1), "audio/wav"))])
    assert r.status_code == 200, r.text


def test_a_recording_that_isnt_there_or_isnt_one_is_refused(client, tmp_path):
    """A whole path names a recording anywhere on this Mac: one that's gone, or a file that isn't a recording, is
    refused, saying so."""
    r = client.post("/api/jobs", json={"recording": str(tmp_path / "TEST gone.aif")})
    assert r.status_code == 400 and "There's no recording “TEST gone.aif”" in r.json()["detail"]
    r = client.post("/api/jobs", json={"recording": "/etc/hosts"})
    assert r.status_code == 400 and "isn't a file Leadertape can use" in r.json()["detail"]


def test_a_file_put_in_the_folder_by_hand_doesnt_become_a_rip(client, tmp_path):
    """The Recordings folder is where recordings are kept, not a queue: nothing in it becomes a rip by itself,
    neither what was there as Leadertape started (the fixture's) nor what's put there since."""
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", tmp_path / "inbox" / "TEST side B.aif")
    time.sleep(0.5)
    assert client.get("/api/jobs").json() == [] and client.get("/api/activity").json()["rips"] == 0
    assert not hasattr(client.app.state, "found")
