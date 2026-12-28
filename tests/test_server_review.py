"""The web app's API for the review: a rip's plan changed, its waveform, what's listened to, clicks marked by hand."""

import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from leadertape import paths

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
