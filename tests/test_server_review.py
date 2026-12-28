"""The web app's API for the review: a rip's plan changed, its waveform, what's listened to, clicks marked by hand."""

import json
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from leadertape import events, paths

from api_client import TRACKLIST, start, wait


def test_review_edits(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    split = plan["tracks"][0]["split_after"]
    assert split["index"] == 0 and 36 < split["time"] < 39 and plan["tracks"][1]["split_after"] is None

    r = client.patch(f"/api/jobs/{job_id}/plan", json={"splits": {"0": 37.0}, "tags": {"1": {"title": "Second (Edit)"}}})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["tracks"][0]["split_after"]["moved"] and plan["tracks"][1]["title"] == "Second (Edit)"
    assert plan["tracks"][1]["edited"] == ["title"]
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"splits": {"0": 0.5}}).status_code == 400
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": ["not there"]}).status_code == 400
    warning = plan["checks"][0]
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [warning["text"]]}).status_code == 400   # (by id)
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [warning["id"]]}).json()
    assert warning["text"] not in [c["text"] for c in plan["checks"]]

    peaks = client.get(f"/api/jobs/{job_id}/peaks")
    assert peaks.headers["x-peaks-per-second"] == "100" and len(peaks.content) == 2 * 6100
    # The TEST recording's surface noise is measured in the gap between its two tracks.
    assert -66 < float(peaks.headers["x-peaks-noise-db"]) < -50 and peaks.headers["x-peaks-range-db"] == "96.0"

    wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41})
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    assert abs(len(wav.content) - 44 - 6 * 48000 * 2 * 2) < 4096
    # With no cleanup, Cleaned is the recording (the page adds the EQ to it), and nothing is removed.
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41, "variant": "cleaned"}).status_code == 200
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 35, "end": 41, "variant": "removed"}).status_code == 400


def counting(monkeypatch, what, pause=0.0):
    """Count the calls to `what` (a dotted name), each a list of its first argument, slowed by `pause` (s)."""
    module, name = what.rsplit(".", 1)
    real, calls = getattr(__import__(module, fromlist=[name]), name), []

    def counted(*args, **kwargs):
        calls.append(args[0])
        time.sleep(pause)
        return real(*args, **kwargs)
    monkeypatch.setattr(what, counted)
    return calls


@pytest.mark.cold_cache
def test_a_recordings_waveform_before_its_tracks_are_found_is_the_reviews(client, monkeypatch):
    """A recording dropped in has its waveform before it's told what it is: the one the review shows once the
    tracks are found, made once."""
    decoded = counting(monkeypatch, "leadertape.sound.audio.decode_mono")
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"]
    before = client.get(f"/api/jobs/{job_id}/peaks")
    assert before.status_code == 200 and len(before.content) == 2 * 6100
    assert before.headers["x-peaks-per-second"] == "100" and before.headers["x-peaks-offset"] == "0.0"
    assert before.headers["x-peaks-range-db"] == "96.0" and len(decoded) == 1
    assert client.get(f"/api/jobs/{job_id}/peaks").content == before.content and len(decoded) == 1

    client.put(f"/api/jobs/{job_id}/tracklist", json={"text": TRACKLIST})
    client.post(f"/api/jobs/{job_id}/find")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert [p for p in decoded if p.name == "TEST recording.aif"] == [decoded[0]]     # Find tracks used them
    after = client.get(f"/api/jobs/{job_id}/peaks")
    assert after.content == before.content and after.headers["x-peaks-offset"] == "0.0"
    # The surface noise was the quietest half-second; now it's measured between the tracks. It's still the noise.
    noise = [float(r.headers["x-peaks-noise-db"]) for r in (before, after)]
    assert -66 <= noise[0] < -50 and abs(noise[0] - noise[1]) < 1

    # From a start point, the waveform starts there, as the review's would.
    later = client.post("/api/jobs", json={"recording": "TEST recording.aif", "start": "0:10"}).json()["id"]
    peaks = client.get(f"/api/jobs/{later}/peaks")
    assert len(peaks.content) == 2 * 5100 and peaks.headers["x-peaks-offset"] == "10.0"


def test_a_recording_can_be_heard_before_its_tracks_are_found(client):
    """Before the tracks are ID'd, the rip's recording: how long it is and its format, and any stretch of it as
    it is (a minute at most), as a WAV."""
    job_id = client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"]
    info = client.get(f"/api/jobs/{job_id}/recording").json()
    assert info["duration"] == pytest.approx(61, abs=0.1) and info["sample_rate"] > 0 and info["channels"] == 2
    r = client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 12})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    import io
    import wave
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getframerate() == info["sample_rate"] and w.getsampwidth() == 2
        assert w.getnframes() == pytest.approx(2 * w.getframerate(), rel=0.01)
    # Kept in the cache, in a folder of the rip's, not in the rip's own folder.
    assert len(list((paths.previews() / job_id).glob("*.wav"))) == 1
    assert not (client.app.state.jobs.folder(job_id) / "previews").exists()
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 61}).status_code == 400   # too long
    r = client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 2, "variant": "cleaned"})
    assert r.status_code == 400 and "as it is" in r.json()["detail"]
    # A rip still waiting for its recording has none.
    jobs = client.app.state.jobs
    jobs.update(job_id, status="new", recordings=[])
    assert client.get(f"/api/jobs/{job_id}/recording").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/audio", params={"start": 0, "end": 2}).status_code == 404


def test_listening_slices_have_one_limit_across_every_rip(client):
    """The slices are kept in the cache, a folder per rip, under one limit across them all: past it, the slice
    played longest ago goes first, whichever rip it's of, and one played again counts as new. Deleting a rip
    removes its slices; if the cache is emptied, a slice is made again."""
    one, two = (client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"] for _ in range(2))
    previews = client.app.state.previews

    def kept():
        return set(paths.previews().glob("*/*.wav"))

    def play(job_id, start):
        before = kept()
        r = client.get(f"/api/jobs/{job_id}/audio", params={"start": start, "end": start + 2})
        assert r.status_code == 200 and r.content[:4] == b"RIFF"
        time.sleep(0.02)            # a clear order by time, whatever the file system's clock is like
        [made] = (kept() - before) or [p for p in kept() if p.parent.name == job_id and p.read_bytes() == r.content]
        assert made.parent == paths.previews() / job_id
        return made

    a = play(one, 0)
    previews.limit = int(2.5 * a.stat().st_size)    # room for two 2 s slices, not three
    b = play(two, 2)
    assert kept() == {a, b}
    c = play(one, 4)                # three: the first, played longest ago, goes
    assert kept() == {b, c}
    assert play(two, 2) == b        # played again, so it's new
    d = play(one, 6)                # and c, of the other rip, goes in its place
    assert kept() == {b, d}

    assert client.delete(f"/api/jobs/{one}").status_code == 200
    assert not (paths.previews() / one).exists() and kept() == {b}

    shutil.rmtree(paths.cache())    # as macOS may empty ~/Library/Caches
    assert play(two, 2) == b and kept() == {b}


def test_a_rip_in_review_is_changed_as_before_once_the_cache_is_emptied(client, tmp_path):
    """macOS may empty ~/Library/Caches, and a Mac set up from a backup has none: a rip in review still has its
    waveform, its places to listen, and every change it took before. With its recording gone too, a change says
    the recording can't be found."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    peaks = client.get(f"/api/jobs/{job_id}/peaks").content
    shutil.rmtree(paths.cache())    # as macOS may empty it

    got = client.get(f"/api/jobs/{job_id}/peaks")
    assert got.status_code == 200 and got.content == peaks
    assert client.get(f"/api/jobs/{job_id}/spots").status_code == 200
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert r.status_code == 200, r.text
    first = r.json()["tracks"][0]
    assert (first["starts_at"], first["ends_at"]) == (5.0, 20.0)
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True, "declick": "normal"}})
    assert r.status_code == 200, r.text

    shutil.rmtree(paths.cache())
    (tmp_path / "inbox" / "TEST recording.aif").unlink()
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 6.0}}})
    assert r.status_code == 400 and r.json()["detail"] == "Can't find “TEST recording.aif”."
    assert client.get(f"/api/jobs/{job_id}/plan").json()["tracks"][0]["starts_at"] == 5.0     # nothing changed


def test_the_sides_are_the_ones_the_recorder_heard(client, tmp_path):
    """A record that isn't released, recorded here: which side each of its tracks is on is what the Recording page said."""
    jobs, take = client.app.state.jobs, tmp_path / "inbox" / "TEST take.aif"
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", take)
    job = jobs.take_started(take, jobs.get(start(client)).settings)
    jobs.take_done(job.id, take, 61.0, drops=[{"at": 0.2, "starts": [1.0], "until": 36.0, "ended": True},
                                              {"at": 37.0, "starts": [39.0], "until": 59.0, "ended": False}])
    jobs.set_tracklist(job.id, "Lookup: none\nCount: 2")
    jobs.find(job.id)
    wait(client, job.id, "review")
    plan = client.get(f"/api/jobs/{job.id}/plan").json()
    assert [t["title"] for t in plan["tracks"]] == ["A1", "B1"]
    summary = client.get(f"/api/jobs/{job.id}").json()
    assert (summary["title"], summary["artist"], summary["tracks"]) == (None, None, 2)


@pytest.mark.cold_cache
def test_a_take_has_its_waveform_once_its_in(client, tmp_path):
    """While a take is being recorded, or after it was started again, there's no waveform; once it's in, there is."""
    jobs, take = client.app.state.jobs, tmp_path / "inbox" / "TEST take.aif"
    shutil.copy(tmp_path / "inbox" / "TEST recording.aif", take)                         # as it's being written
    job = jobs.take_started(take, jobs.get(start(client)).settings)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    jobs.take_done(job.id, take, 61.0)
    peaks = client.get(f"/api/jobs/{job.id}/peaks")
    assert peaks.status_code == 200 and len(peaks.content) == 2 * 6100
    jobs.take_gone(job.id)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    # A take whose file has gone has none either.
    gone = tmp_path / "inbox" / "TEST gone.aif"
    job = jobs.take_started(gone, job.settings)
    jobs.take_done(job.id, gone, 61.0)
    assert client.get(f"/api/jobs/{job.id}/peaks").status_code == 404
    assert client.get("/api/jobs/TEST-none/peaks").status_code == 404


@pytest.mark.cold_cache
def test_two_asks_for_a_waveform_at_once_make_it_once(client, monkeypatch):
    """A long recording's waveform takes a while to make: asked for again meanwhile, by its rip or another rip of
    the same file, it's made once, and the file is read once for its checksum."""
    decoded = counting(monkeypatch, "leadertape.sound.audio.decode_mono", pause=0.5)
    read = counting(monkeypatch, "leadertape.inputs.sha256")
    rips = [client.post("/api/jobs", json={"recording": "TEST recording.aif"}).json()["id"] for _ in range(2)]
    with ThreadPoolExecutor(4) as pool:
        asks = list(pool.map(lambda job_id: client.get(f"/api/jobs/{job_id}/peaks"), rips * 2))
    assert [a.status_code for a in asks] == [200] * 4 and len({a.content for a in asks}) == 1
    assert len(decoded) == 1 and len(read) == 1


def test_a_click_marked_by_hand_is_found_kept_and_cleaned(client, tmp_path):
    """A pop 20 s in, marked by hand: found (with its track), joined by a second mark on it, kept while Clicks is
    off, cleaned out of the review's slices at Only marked, and taken off again. Marks outside every track, or
    looking in more than 2 s, are refused; one where nothing stands out is kept, with nothing found."""
    from conftest import SR, TRACKS
    from takes import big_pop
    # The TEST recording, its tones with a quieter hiss (a click stands out from the music, not the hiss), and a pop.
    rec = tmp_path / "inbox" / "TEST recording.aif"
    rng = np.random.default_rng(0)
    parts = []
    for secs, level, freq in TRACKS:
        t = np.arange(int(secs * SR)) / SR
        parts.append((level * np.sin(2 * np.pi * freq * t) if freq else 0) + rng.normal(0, level / 40 if freq else level, len(t)))
    x = np.concatenate(parts)
    pop = big_pop(SR, 1)
    x[20 * SR:20 * SR + len(pop)] += 0.3 * pop / np.abs(pop).max()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", "pcm_s24be", str(rec)], input=x.astype(np.float32).tobytes(), check=True)
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    edit = lambda body: client.patch(f"/api/jobs/{job_id}/plan", json=body)

    r = edit({"mark": {"at": 20.25, "search": [19.65, 20.35]}})
    assert r.status_code == 200, r.text
    [m] = r.json()["marks"]
    assert m["at"] == 20.25 and m["found"] == pytest.approx(20.0, abs=0.001) and m["track"] == 0 and not m["joined"]
    # A second mark on the same click is the first.
    [again] = edit({"mark": {"at": 20.002, "search": [19.99, 20.01]}}).json()["marks"]
    assert again["at"] == 20.25 and again["joined"]
    # Nothing to find: kept, with nothing found.
    marks = edit({"mark": {"at": 10.0, "search": [9.95, 10.05]}}).json()["marks"]
    assert [(m["at"], m["found"]) for m in marks] == [(10.0, None), (20.25, pytest.approx(20.0, abs=0.001))]
    for bad in ({"at": 37.5, "search": [37.45, 37.55]}, {"at": 20.0, "search": [17.0, 20.0]}):
        r = edit({"mark": bad})
        assert r.status_code == 400
    assert "between a track's start and end" in edit({"mark": {"at": 37.5, "search": [37.45, 37.55]}}).json()["detail"]

    def heard(variant):
        wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 19, "end": 21, "variant": variant})
        assert wav.status_code == 200, wav.text
        import io
        import wave
        with wave.open(io.BytesIO(wav.content)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)[:, 0].astype(float) / 32768
    # Clicks off: nothing cleaned, nothing removed; the marks are kept.
    assert heard("cleaned").tolist() == heard("original").tolist()
    plan = edit({"cleanup": {"derumble": False, "declick": "marked"}}).json()
    assert plan["cleanup"] == ["Click repair (only the clicks marked by hand)"] and len(plan["marks"]) == 2
    # At Only marked: the pop comes out, and nothing else changes.
    removed = np.abs(heard("removed"))
    around = slice(int(0.99 * SR), int(1.01 * SR))
    assert removed[around].max() > 0.1 and np.delete(removed, np.r_[around]).max() < 1e-3
    assert edit({"unmark": [20.25]}).json()["marks"][0]["at"] == 10.0
    assert np.abs(heard("removed")).max() < 1e-3


def test_a_track_left_out_gets_no_file(client, tmp_path):
    """`make` says which tracks get a file. One that's left out keeps its place and what was set of it, with nothing
    to check about it; every one left out, there's nothing to make."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    change = lambda **edit: client.patch(f"/api/jobs/{job_id}/plan", json=edit)
    before = client.get(f"/api/jobs/{job_id}/plan").json()
    assert [t["make"] for t in before["tracks"]] == [True, True]
    plan = change(make={"0": False}, tags={"0": {"title": "First (Edit)"}}).json()
    assert [(t["make"], t["title"]) for t in plan["tracks"]] == [(False, "First (Edit)"), (True, "Second")]
    assert not [c for c in plan["checks"] if c["track"] == 0]
    assert change(make={"7": False}).status_code == 400                    # no such track

    assert change(make={"1": False}).status_code == 200
    r = client.post(f"/api/jobs/{job_id}/render")
    assert r.status_code == 400 and r.json()["detail"] == "Every track is left out: tick Make on one to make it."
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "review"        # nothing queued

    assert change(make={"1": True}).status_code == 200
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    [made] = (tmp_path / "out").rglob("*.mp3")
    assert made.name == "TEST Artist - Second.mp3"


def test_a_track_is_split_joined_and_put_back(client):
    """Each answers with the plan as it is then, whose `arrangement`, sent back later, undoes what came after it."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/plan"
    before = client.get(url).json()
    split = client.patch(url, json={"split": {"track": 1, "at": 45.0}})
    assert split.status_code == 200, split.text
    assert [(t["called"], t["starts_at"] == 45.0, t["split_off"], t["extra"]) for t in split.json()["tracks"]] == [
        ("1", False, False, False), ("2", False, False, False), ("3", True, True, True)]
    assert split.json()["tracks"][1]["ends_at"] == 45.0
    joined = client.patch(url, json={"join": 0}).json()
    assert [t["called"] for t in joined["tracks"]] == ["1", "3"]
    second = joined["tracks"][0]["joined"][0]
    assert second["title"] == "Second" and second["length"] == 20.0
    assert client.get(url).json() == joined                                   # (saved)
    apart = client.patch(url, json={"separate": second["id"]}).json()
    assert apart["tracks"] == split.json()["tracks"]
    assert client.patch(url, json={"arrangement": joined["arrangement"]}).json()["tracks"] == joined["tracks"]
    assert client.patch(url, json={"arrangement": before["arrangement"]}).json() == before

    for refused in ({"split": {"track": 0, "at": 0.9}}, {"split": {"track": 7, "at": 20}}, {"join": 1},
                    {"separate": "not there"}):
        r = client.patch(url, json=refused)
        assert r.status_code == 400 and r.json()["detail"], refused
    assert client.get(url).json() == before


def test_a_track_is_set_to_run_straight_into_the_next(client):
    """Its end is the next one's start then, whichever of the two is moved. The plan's `arrangement` from before undoes it."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/plan"
    before = client.get(url).json()
    assert [(t["runs_on"], t["can_run_on"]) for t in before["tracks"]] == [(False, True), (False, False)]
    r = client.patch(url, json={"runs_on": {"0": True}})
    assert r.status_code == 200, r.text
    one, two = r.json()["tracks"]
    assert one["runs_on"] and one["ends_at"] == two["starts_at"] == before["tracks"][1]["starts_at"] and not one["end_set"]
    one, two = client.patch(url, json={"trims": {"0": {"end": two["starts_at"] + 1}}}).json()["tracks"]
    assert one["ends_at"] == two["starts_at"] == pytest.approx(before["tracks"][1]["starts_at"] + 1) and two["start_set"]
    assert client.patch(url, json={"arrangement": before["arrangement"]}).json()["tracks"] == before["tracks"]
    refused = client.patch(url, json={"runs_on": {"1": True}})
    assert refused.status_code == 400 and "no track after “Second” on its side" in refused.json()["detail"]


# --- the release changed, and the tracks ID'd again -----------------------------------------------------------------

REPRESS = "Artist: TEST Artist\nAlbum: TEST EP (Repress)\n\nA1  First (Repress)   0:35\nA2  Second (Repress)  0:20\n"
UNREAD = "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001"        # (no catalog of the tests' has it)


@pytest.fixture
def reviewed(client):
    """A rip in review with a start set, a track left out and a click marked: its id, and its plan as the page has it."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {0: {"start": 1.5}}, "make": {1: False},
                                                       "eq": {"low_shelf_db": 2}})
    assert r.status_code == 200, r.text
    return job_id, r.json()


def pick(client, job_id, text):
    r = client.put(f"/api/jobs/{job_id}/tracklist", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def again(client, job_id, until=("review", "done", "cancelled")) -> dict:
    """ID the rip's tracks again, and wait for that to end."""
    r = client.post(f"/api/jobs/{job_id}/find")
    assert r.status_code == 200 and r.json()["again"]["state"] == "running", r.text
    return wait(client, job_id, until)


def info(client, job_id) -> str:
    return client.get(f"/api/jobs/{job_id}/tracklist").json()["text"]


def test_the_tracks_are_idd_again_for_another_release(client, reviewed):
    """Picking one changes nothing. ID tracks works its tracks out, keeping what was set by hand, and says what of that
    there was. Revert ID changes goes back to the release and the tracks as they were."""
    job_id, before = reviewed
    plan = f"/api/jobs/{job_id}/plan"
    was, text = client.get(f"/api/jobs/{job_id}").json(), info(client, job_id)
    assert pick(client, job_id, REPRESS)["status"] == "review"
    assert client.get(plan).json() == before and info(client, job_id) == text
    job = again(client, job_id)
    assert job["status"] == "review" and job["title"] == "TEST Artist – TEST EP (Repress)"
    assert job["again"] == {"state": "done", "why": "", "kept_edges": True, "kept_left_out": True}
    now = client.get(plan).json()
    assert [t["title"] for t in now["tracks"]] == ["First (Repress)", "Second (Repress)"]
    assert now["tracks"][0]["starts_at"] == 1.5 and now["tracks"][0]["start_set"]
    assert [t["make"] for t in now["tracks"]] == [True, False] and now["settings"]["eq"]["low_shelf_db"] == 2
    assert info(client, job_id) == REPRESS

    job = client.post(f"/api/jobs/{job_id}/find/revert").json()
    assert client.get(plan).json() == before and info(client, job_id) == text
    assert {**job, "updated": ""} == {**was, "updated": ""}
    r = client.post(f"/api/jobs/{job_id}/find/revert")
    assert r.status_code == 400 and "nothing to go back to" in r.json()["detail"]


def test_the_notice_has_only_what_there_was_to_keep(client):
    job_id = start(client)
    wait(client, job_id, ("review", "failed"))
    pick(client, job_id, REPRESS)
    assert again(client, job_id)["again"] == {"state": "done", "why": "", "kept_edges": False, "kept_left_out": False}


def test_the_same_release_info_can_be_used_again(client, reviewed):
    job_id, before = reviewed
    text = info(client, job_id)
    assert again(client, job_id)["again"]["state"] == "done" and info(client, job_id) == text
    assert client.get(f"/api/jobs/{job_id}/plan").json()["tracks"] == before["tracks"]
    assert client.post(f"/api/jobs/{job_id}/find/revert").status_code == 200 and info(client, job_id) == text


def test_theres_no_going_back_once_the_rip_is_changed_or_made(client, reviewed, tmp_path):
    """Nor is anything of it kept in the rip's folder."""
    job_id, _ = reviewed
    folder = client.app.state.jobs.folder(job_id)
    pick(client, job_id, REPRESS)
    again(client, job_id)
    assert (folder / "plan-before.json").is_file() and (folder / "tracklist" / "before.txt").is_file()
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"make": {1: True}}).status_code == 200
    assert client.get(f"/api/jobs/{job_id}").json()["again"] is None
    assert client.post(f"/api/jobs/{job_id}/find/revert").status_code == 400
    assert not (folder / "plan-before.json").exists() and [p.name for p in (folder / "tracklist").iterdir()] == ["tracklist.txt"]

    again(client, job_id)
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["again"] is None
    assert client.post(f"/api/jobs/{job_id}/find/revert").status_code == 400


def test_a_made_rip_is_idd_again_and_put_back_as_it_was_made(client, reviewed):
    job_id, _ = reviewed
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    made = wait(client, job_id, ("done", "failed"))
    made = client.post(f"/api/jobs/{job_id}/seen").json()
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    pick(client, job_id, REPRESS)
    assert again(client, job_id, ("review", "failed"))["status"] == "review"
    assert not client.get(f"/api/jobs/{job_id}/plan").json()["made"]
    back = client.post(f"/api/jobs/{job_id}/find/revert").json()
    assert {**back, "updated": ""} == {**made, "updated": ""} and back["status"] == "done"
    assert client.get(f"/api/jobs/{job_id}/plan").json() == plan and plan["made"]


def test_idd_again_and_failed_the_rip_is_as_it_was_and_says_why(client, reviewed):
    """The release info tried waits, so it can be tried again; taken back, nothing's said of it any more."""
    job_id, before = reviewed
    was, text = client.get(f"/api/jobs/{job_id}").json(), info(client, job_id)
    client.app.state.jobs.update(job_id, fit=None)
    pick(client, job_id, UNREAD)
    wait_checked(client, job_id)
    job = again(client, job_id)
    assert job["status"] == "review" and job["error"] is None and job["again"]["state"] == "failed"
    assert UNREAD in job["again"]["why"]
    assert client.get(f"/api/jobs/{job_id}/plan").json() == before and info(client, job_id) == text
    assert again(client, job_id)["again"]["state"] == "failed"                 # (with the same again)
    assert client.post(f"/api/jobs/{job_id}/find/revert").status_code == 400
    job = pick(client, job_id, None)
    assert {**job, "updated": ""} == {**was, "updated": ""}


def wait_checked(client, job_id, timeout=30):
    """Until the release picked has been checked against the recording."""
    t0 = time.time()
    while (fit := client.get(f"/api/jobs/{job_id}").json()["fit"]) and fit["state"] == "checking":
        assert time.time() - t0 < timeout
        time.sleep(0.05)
    return fit


def test_idd_again_and_stopped_the_rip_is_as_it_was(client, reviewed, monkeypatch):
    """Stopped as it runs, while it waits its turn, and by Leadertape quitting."""
    from leadertape.server.jobs import JobManager
    job_id, before = reviewed
    jobs, text = client.app.state.jobs, info(client, job_id)

    def as_it_was(of=jobs) -> dict:
        job = of.get(job_id)
        assert job.status == "review" and json.loads(json.dumps(of.plan(job_id).to_dict())) == plan
        assert info(client, job_id) == text and (of.folder(job_id) / "tracklist" / "next.txt").read_text() == REPRESS
        return job.again

    plan = json.loads(json.dumps(jobs.plan(job_id).to_dict()))
    pick(client, job_id, REPRESS)
    jobs.hold = lambda: True
    assert client.post(f"/api/jobs/{job_id}/find").json()["status"] == "queued"
    for refused in (client.put(f"/api/jobs/{job_id}/tracklist", json={"text": REPRESS}), client.post(f"/api/jobs/{job_id}/find"),
                    client.patch(f"/api/jobs/{job_id}/plan", json={"make": {1: True}})):
        assert refused.status_code == 400
    assert client.post(f"/api/jobs/{job_id}/cancel").json()["status"] == "review"
    assert as_it_was().state == "stopped"

    held = threading.Event()
    monkeypatch.setattr("leadertape.rip.pipeline.tracklist_text", lambda opts: held.set() or [
        (time.sleep(0.02), events.emit("log", "TEST")) for _ in range(2000)])
    jobs.hold = lambda: False
    assert client.post(f"/api/jobs/{job_id}/find").status_code == 200
    assert held.wait(30)
    client.post(f"/api/jobs/{job_id}/cancel")
    wait(client, job_id, ("review", "failed", "recorded"))
    assert as_it_was().state == "stopped"

    jobs.hold = lambda: True
    assert client.post(f"/api/jobs/{job_id}/find").status_code == 200
    other = JobManager(jobs.root, jobs.files)                      # (as Leadertape started again finds it)
    other.stop()
    assert as_it_was(other).state == "failed" and as_it_was(other).why == "Leadertape stopped while this was running."
    jobs.hold = lambda: False


def test_tracks_arent_idd_again_without_the_recording_or_while_the_rip_runs(client, reviewed):
    job_id, before = reviewed
    jobs = client.app.state.jobs
    pick(client, job_id, REPRESS)
    recording = Path(jobs.get(job_id).recording)
    recording.rename(recording.with_name("gone.aif"))
    r = client.post(f"/api/jobs/{job_id}/find")
    assert r.status_code == 400 and r.json()["detail"] == "Can't find “TEST recording.aif”."
    recording.with_name("gone.aif").rename(recording)
    jobs.hold = lambda: True
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    for r in (client.post(f"/api/jobs/{job_id}/find"), client.put(f"/api/jobs/{job_id}/tracklist", json={"text": REPRESS})):
        assert r.status_code == 400 and r.json()["detail"].startswith("Wait for the files to be made, or stop it")
    client.post(f"/api/jobs/{job_id}/cancel")
    # A make that was stopped: its tracks can be ID'd again, and put back there's still a make to go on with.
    jobs.hold = lambda: False
    assert again(client, job_id, ("review",))["again"]["state"] == "done"
    back = client.post(f"/api/jobs/{job_id}/find/revert").json()
    assert (back["status"], back["stage"]) == ("cancelled", "render")
    assert client.get(f"/api/jobs/{job_id}/plan").json()["tracks"] == before["tracks"]


def test_which_of_the_releases_tracks_a_track_is(client):
    job_id = start(client)
    wait(client, job_id, ("review", "failed"))
    url = f"/api/jobs/{job_id}/plan"
    before = client.get(url).json()
    assert [t["release_track"] for t in before["tracks"]] == [0, 1]
    assert [t["title"] for t in before["releases"][0]["tracks"]] == ["First", "Second"]
    client.patch(url, json={"tags": {0: {"title": "Typed"}}})
    now = client.patch(url, json={"which": {0: 1}}).json()
    first = now["tracks"][0]
    assert (first["title"], first["release_track"], first["edited"]) == ("Second", 1, [])
    assert (first["starts_at"], first["ends_at"]) == (before["tracks"][0]["starts_at"], before["tracks"][0]["ends_at"])
    assert first["vs_release"] == pytest.approx(before["tracks"][0]["vs_release"] + 15) and now["tracks"][1] == before["tracks"][1]
    assert [m["title"] for m in now["releases"][0]["missing"]] == ["First"]
    undone = client.patch(url, json={"which": {0: 0}, "tags": {0: {"title": "Typed"}}}).json()
    assert undone["tracks"][0]["title"] == "Typed" and undone["tracks"][0]["edited"] == ["title"]
    none = client.patch(url, json={"which": {0: None}, "tags": {0: {"title": ""}}}).json()["tracks"][0]
    assert none["extra"] and none["release_track"] is None and none["vs_release"] is None
    assert client.patch(url, json={"which": {0: 5}}).status_code == 400
