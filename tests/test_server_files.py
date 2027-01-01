"""The web app's API for making the files: what they're called, the make, the files made, the report."""

import json
import os
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pytest

from leadertape import LeadertapeError, events
from leadertape.server.written import would_write
from leadertape.sound import audio

from api_client import TRACKLIST, approve_replacement, start, wait


def test_a_stopped_make_tried_again_asks_about_files_not_its_own(client, monkeypatch):
    """A make stopped half-way leaves the track it finished; the one it was on, part-written, goes. (One that Leadertape
    was quit in leaves that too.) Trying it again doesn't ask about those, but asks about any other file of those names:
    one it hadn't got to, and one of its own that's been changed since. Never the report: that's Leadertape's, written
    anew."""
    from leadertape.rip import encoding
    real, hold = encoding._encode, threading.Event()
    hold.set()

    held_at, partial = ["First"], []

    def held(files, key, info, opts, tags, *a, **k):
        if tags.title == held_at[0] and hold.is_set():
            files[key].write_bytes(b"part-written")
            partial.append(files[key])
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                events.checkpoint()
                time.sleep(0.02)
        return real(files, key, info, opts, tags, *a, **k)
    monkeypatch.setattr(encoding, "_encode", held)
    jobs = client.app.state.jobs
    job_id = start(client, tracklist_text=TRACKLIST)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    (first, second), report = would_write(jobs.plan(job_id))
    first, second = first[0], second[0]

    def stop_at(track: int):
        on = (first, second)[track - 1]
        deadline = time.monotonic() + 60
        while not (partial and partial[-1].read_bytes() == b"part-written"
                   and jobs.get(job_id).track == track and jobs.get(job_id).step == "encode"):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        pending = partial.pop()
        assert pending.parent == on.parent and not on.exists()
        client.post(f"/api/jobs/{job_id}/cancel")
        assert wait(client, job_id, ("cancelled", "done", "failed"))["status"] == "cancelled"
        assert not pending.exists() and not on.exists()                                                   # only what's finished is left

    def retry(**body):
        return client.post(f"/api/jobs/{job_id}/retry", json=body)

    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    stop_at(1)
    assert not second.exists() and not report.exists()
    # A file of the person's where the make hadn't got to: asked about, and only that one. Not a file at the
    # report's name, whoever wrote it: that's Leadertape's.
    second.write_text("the person's own")
    report.write_text("the person's own")
    r = retry()
    assert r.status_code == 409 and r.json()["files"] == [second.name]
    assert jobs.get(job_id).status == "cancelled" and second.read_text() == "the person's own"
    # Moved out of the way: tried again, and stopped at the second track.
    second.unlink()
    held_at[0] = "Second"
    assert retry().status_code == 200
    stop_at(2)
    assert first.exists() and report.read_text() == "the person's own"           # (written once they're made)
    # The finished one changed since it was made (tagged again, say): the person's too now.
    with first.open("ab") as f:
        f.write(b"tagged again")
    assert retry().json()["files"] == [first.name]
    # A new file after Stop belongs to somebody else. An older interrupted make wrote in place.
    second.write_bytes(b"the person's file")
    assert retry().json()["files"] == [first.name, second.name]
    saved = jobs.folder(job_id) / "written.json"
    old = json.loads(saved.read_text())
    del old["staged"]
    saved.write_text(json.dumps(old))
    jobs.update(job_id, status="interrupted")
    second.write_bytes(b"part-written")
    assert retry().json()["files"] == [first.name]

    # Replace: made again, and stopped at the same place. Its own two files aren't asked about, and nor are they
    # when that one's stopped in turn while it waits, before it's written anything.
    second.unlink()
    assert approve_replacement(client, f"/api/jobs/{job_id}/retry").status_code == 200
    stop_at(2)
    jobs.hold = lambda: True
    try:
        assert retry().status_code == 200
        assert client.post(f"/api/jobs/{job_id}/cancel").json()["status"] == "cancelled"
    finally:
        jobs.hold = lambda: False
    hold.clear()
    assert retry().status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert second.read_bytes() != b"part-written"
    assert report.read_text() != "the person's own"                               # written anew, unasked
    # Made to the end, they're the person's: Make files asks about them all.
    assert client.post(f"/api/jobs/{job_id}/render").json()["files"] == [first.name, second.name]


@pytest.fixture(scope="module")
def cleaned_pair(tmp_path_factory):
    """The two tracks cleaned once per worker. Each stopped make gets a private copy of the cache."""
    return tmp_path_factory.mktemp("cleaned-pair")


@pytest.fixture
def stopped_make(client, monkeypatch, tmp_path, cleaned_pair):
    """A make stopped once its first track (of two) is made: the client, the rip's id, its tracks' files, and which
    tracks have been encoded since, by title (a list, filled in as they are)."""
    from leadertape.rip import encoding
    from leadertape.sound.cleanup import clean
    from conftest import make_recording
    real, go_on, encoded = encoding.encode_track, threading.Event(), []
    second = threading.Event()

    def held(it, *a, **k):
        if it.out_title.startswith("Second"):
            second.set()
            deadline = time.monotonic() + 60
            while not go_on.wait(0.02) and time.monotonic() < deadline:
                events.checkpoint()
        encoded.append(it.out_title)
        return real(it, *a, **k)
    monkeypatch.setattr(encoding, "encode_track", held)
    jobs = client.app.state.jobs
    # Two short tracks with the gap quieter than the end of the recording.
    rec = make_recording(tmp_path / "inbox" / "TEST short.aif", ((1, 0.0005, 0), (6, 0.3, 220), (3, 0.0001, 0),
                                                                 (6, 0.3, 330), (2, 0.0005, 0)))
    job_id = start(client, recording=rec.name, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:06\nA2  Second  0:06\n")
    assert (now := wait(client, job_id, ("review", "failed")))["status"] == "review", now["error"]
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"declick": "normal", "dehiss": 6},
                                                           "output": {"formats": ["mp3", "flac"]}})
    assert r.status_code == 200, r.text

    # Get the real declick and dehiss out of the timed wait for the encoder. Keep their counts for the report.
    plan = jobs.plan_to_make(job_id)
    on, = plan.sources
    by = plan.cleaning_of(on)
    cleaner = clean.Cleaner(on.path, cleaned_pair, by.stages, by.gap, [], by.noise)
    for it in plan.items:
        cleaner.span(on.own(it.segment.cut_start), on.own(it.segment.cut_end))
    shutil.copytree(cleaned_pair, on.cache, dirs_exist_ok=True)

    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    deadline = time.monotonic() + 60
    while not second.wait(0.02):
        now = jobs.get(job_id)
        assert now.status in ("queued", "rendering") and time.monotonic() < deadline, now
    now = jobs.get(job_id)
    assert now.track == 2 and now.step == "encode", now
    client.post(f"/api/jobs/{job_id}/cancel")
    assert wait(client, job_id, ("cancelled", "done", "failed"))["status"] == "cancelled"
    go_on.set()
    encoded.clear()
    return client, job_id, would_write(jobs.plan_to_make(job_id))[0], encoded


def made_as(client, job_id) -> dict:
    """The report of the rip's files as they're made, without what's different each time."""
    report = client.get(f"/api/jobs/{job_id}/report/data").json()
    return {k: v for k, v in report.items() if k not in ("made", "took")}


def test_a_stopped_make_goes_on_with_the_tracks_left(stopped_make):
    """The rest: only the track that wasn't made is, the first's files are the ones that were there, and the report has
    both, as it does when they're made in one go."""
    from leadertape.server.written import stamp
    client, job_id, (first, second), encoded = stopped_make
    jobs = client.app.state.jobs
    assert [f.exists() for f in (*first, *second)] == [True, True, False, False]       # what "Stop, keep 2 files" says
    assert client.get(f"/api/jobs/{job_id}/plan").json()["kept"] == [0]
    were = [stamp(f) for f in first]
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["Second"] and [stamp(f) for f in first] == were and all(f.exists() for f in second)
    assert client.get(f"/api/jobs/{job_id}/plan").json()["kept"] == []
    assert not (jobs.folder(job_id) / "written.json").exists()
    # The page follows a make by its events: both said to be made, the first at once, with its figures.
    said = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
    last = said[len(said) - [e["kind"] for e in reversed(said)].index("stage"):]
    made = [e for e in last if e["kind"] == "made"]
    assert [e["track"] for e in made] == [1, 2] and made[0]["lufs"] is not None and made[0]["clicks"] is not None
    assert last.index(made[0]) < next(i for i, e in enumerate(last) if e["track"] == 2)

    # Made in one go, the report says the same: every track's figures, the clicks counted over both, and the hiss.
    rest = made_as(client, job_id)
    assert approve_replacement(client, f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["Second", "First", "Second"]
    assert made_as(client, job_id) == rest


@pytest.mark.parametrize("change", [
    {"tags": {"0": {"title": "First (Edit)"}}}, {"tags": {"1": {"title": "Second (Edit)"}}}, {"eq": {"bell_db": 2.0}},
    {"trims": {"1": {"start": 10.5}}}, {"output": {"formats": ["mp3", "flac"], "mp3": "256"}},
], ids=["its title", "the other's title", "the EQ", "a start", "the bitrate"])
def test_a_stopped_make_is_made_whole_once_the_review_changes(stopped_make, change):
    client, job_id, _, encoded = stopped_make
    r = client.patch(f"/api/jobs/{job_id}/plan", json=change)
    assert r.status_code == 200, r.text
    assert r.json()["kept"] == []
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 200              # (its own files: not asked about)
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert len(encoded) == 2


def test_a_check_dismissed_changes_nothing_a_stopped_make_has_made(stopped_make):
    client, job_id, _, encoded = stopped_make
    jobs = client.app.state.jobs
    jobs.edit(job_id, lambda plan: plan.report.settled.add("speed"))
    assert client.get(f"/api/jobs/{job_id}/plan").json()["kept"] == [0]


def test_a_made_file_changed_since_the_stop_is_asked_about_and_made_again(stopped_make):
    """One of its two files changed (tagged again, say): the track isn't kept, and that file's asked about. One of them
    gone: made again, with nothing to ask."""
    client, job_id, (first, _), encoded = stopped_make
    was = first[1].read_bytes()
    first[1].write_bytes(was + b"tagged again")
    assert client.get(f"/api/jobs/{job_id}/plan").json()["kept"] == []
    r = client.post(f"/api/jobs/{job_id}/retry")
    assert r.status_code == 409 and r.json()["files"] == ["FLAC/TEST Artist - First.flac"] and encoded == []
    first[1].unlink()
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["First", "Second"]


def test_a_make_stopped_by_an_older_leadertape_is_made_whole(stopped_make):
    """1.3.0 kept which files were finished, not what the report needs of them."""
    client, job_id, _, encoded = stopped_make
    path = client.app.state.jobs.folder(job_id) / "written.json"
    path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k in ("made", "tracks")}))
    assert client.get(f"/api/jobs/{job_id}/plan").json()["kept"] == []
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["First", "Second"]


def test_output_settings_and_names(client):
    s = client.get("/api/settings").json()
    assert s["output"] == {"formats": ["mp3"], "mp3": "320", "bits": 24, "rate": "source", "level": "peak",
                           "name": "{artist} - {title}", "folder": "{album_artist} - {album}", "archive": False,
                           "one_file": False}
    assert s["files_folder"].endswith("out")
    cdj = {**s["output"], "formats": ["aiff", "aiff", "mp3"], "rate": "max48", "name": "{position} {artist} - {title}"}
    s = client.put("/api/settings", json={"output": cdj}).json()
    assert s["output"]["formats"] == ["aiff", "mp3"] and s["output"]["rate"] == "max48"
    assert s["making"] == "AIFF (24-bit, at most 48 kHz) and MP3 (320 kbps)"
    assert client.get("/api/settings").json()["output"] == s["output"]
    # Saving one setting keeps the rest (the page sends only what changed).
    kept = client.put("/api/settings", json={"clean": "light"}).json()
    assert kept["clean"] == "light" and kept["output"] == s["output"]
    for bad in ({"formats": []}, {"formats": ["ogg"]}, {"bits": 32}, {"name": "{artsit}"}, {"name": "{artist}/{title}"}):
        assert client.put("/api/settings", json={"output": {**cdj, **bad}}).status_code in (400, 422), bad
    # A new rip starts with what the page sends (it sends these, as it does the cleanup and loudness).
    job_id = start(client, tracklist_text=TRACKLIST, output=s["output"])
    job = wait(client, job_id, ("review", "failed"))
    assert job["status"] == "review" and job["files_word"] == "files"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["output"]["formats"] == ["aiff", "mp3"] and plan["files_word"] == "files"

    # The example is placed as the files will be: the first format's, in its own folder when there are several.
    names = {**cdj, "name": "{catno} - {artist} - {title}", "folder": "{label}/{album}"}
    ex = client.post("/api/names/example", json=names).json()
    out = s["files_folder"]                      # the whole path, from the folder the files go in
    assert ex == {"path": f"{out}/Tarn Records/Night Shift EP/AIFF/TARN 004 - Halden Ross - Tannoy.aiff", "problem": ""}
    ex = client.post("/api/names/example", json={"formats": ["alac"]}).json()
    assert ex["path"] == f"{out}/Halden Ross - Night Shift EP/Halden Ross - Tannoy.m4a"
    ex = client.post("/api/names/example", json={**names, "name": "{artist} - {titel}"}).json()
    assert "{titel}" in ex["problem"] and not ex["path"]


def test_output_edits_and_files_left_behind(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    first = client.get(f"/api/jobs/{job_id}/plan").json()
    assert first["files_word"] == "MP3s"
    assert (first["tracks"][0]["file"], first["tracks"][0]["format"]) == ("TEST Artist - First.mp3", "mp3")
    # The review's Output box sums it up: what's made, and where the first track's file goes.
    assert first["making"] == "MP3 (320 kbps)"
    out = client.get("/api/settings").json()["files_folder"]
    assert first["first_file"] == f"{out}/TEST Artist - TEST EP/TEST Artist - First.mp3"
    assert first["folder"] == f"{out}/TEST Artist - TEST EP"
    assert first["folders"] == [{"path": first["folder"], "file": "TEST Artist - First.mp3"}]
    # What's made is an edit like any other: the rip stays made, and the next make makes the new ones.
    flac = {**first["settings"]["output"], "formats": ["flac", "mp3"], "level": "as-recorded"}
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"output": flac}).json()
    assert plan["settings"]["output"]["level"] == "as-recorded" and plan["files_word"] == "files"
    assert plan["making"] == "FLAC (24-bit, the recording's rate) and MP3 (320 kbps)"
    assert plan["first_file"].endswith("/FLAC/TEST Artist - First.flac")
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"output": {**flac, "rate": "22050"}}).status_code in (400, 422)
    # New names for the tracks, but the report's is the same: not asked, made, and the report written anew.
    report = client.app.state.jobs.plan(job_id).report_file
    was = report.read_text()
    assert "FLAC" not in was
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert report.read_text() != was and "FLAC" in report.read_text()
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    track = plan["tracks"][0]
    assert (track["file"], track["format"]) == ("TEST Artist - First.mp3", "mp3")     # the one the page plays
    files = client.app.state.jobs.plan(job_id).items[0].files
    assert [(k, p.parent.name, p.name) for k, p in files.items()] == [
        ("flac", "FLAC", "TEST Artist - First.flac"), ("mp3", "MP3", "TEST Artist - First.mp3")]
    assert track["size"] == sum(p.stat().st_size for p in files.values())          # every format's, for Done
    assert first["tracks"][0]["size"] < track["size"]                                # (the MP3 alone, before)
    got = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac")
    assert got.status_code == 200 and got.headers["content-type"] == "audio/flac"
    # The MP3s made first, outside the formats' folders, are left as they were.
    out = Path(plan["folder"])
    assert all((out / f"TEST Artist - {t}.mp3").exists() for t in ("First", "Second"))


def count_reads(monkeypatch) -> list[str]:
    """The names of the files decoded from now on."""
    read = []
    decode = audio.decode_mono
    monkeypatch.setattr(audio, "decode_mono", lambda p, *a, **k: (read.append(Path(p).name), decode(p, *a, **k))[1])
    return read


def test_a_made_files_waveform_is_kept_until_its_made_again(client, monkeypatch):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    name = "TEST Artist - First.mp3"
    url = f"/api/jobs/{job_id}/files/{name}/peaks"
    assert client.get(url).status_code == 404                # not made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)

    # As the recording's peaks are sent, from the file's start.
    peaks = client.get(url)
    assert peaks.status_code == 200 and peaks.headers["x-peaks-offset"] == "0"
    assert peaks.headers["x-peaks-per-second"] == "100" and peaks.headers["x-peaks-range-db"] == "96.0"
    assert -96 <= float(peaks.headers["x-peaks-noise-db"]) < -40
    # A pair every 1/100 s of the file. Its length is the stretch it was made from, not ffprobe's: before
    # FFmpeg 8, ffprobe counts an MP3's encoder delay and padding too, about 25 ms more than it decodes to.
    def made_length() -> float:
        seg = client.app.state.jobs.plan(job_id).items[0].segment
        return seg.cut_end - seg.cut_start
    assert len(peaks.content) / 2 == pytest.approx(made_length() * 100, abs=1)
    # Only for a file the plan lists.
    for other in ("TEST Artist - Third.mp3", "..%2Fjob.json", "plan.json"):
        assert client.get(f"/api/jobs/{job_id}/files/{other}/peaks").status_code == 404, other
    # Asked again, they come from the cache: the file isn't read again.
    assert client.get(url).content == peaks.content and read == [name]

    # Made again after an edit, the file's peaks are worked out again.
    client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert approve_replacement(client, f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    again = client.get(url)
    assert [n for n in read if n == name] == [name, name]
    assert len(again.content) / 2 == pytest.approx(made_length() * 100, abs=1)
    assert len(again.content) / 2 == pytest.approx(1500, abs=5)      # 5 s to 20 s


def test_a_tracks_formats_share_one_waveform(client, monkeypatch):
    output = {**client.get("/api/settings").json()["output"], "formats": ["flac", "mp3"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)
    flac = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac/peaks")
    mp3 = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.mp3/peaks")
    assert flac.status_code == mp3.status_code == 200
    assert mp3.content == flac.content and read == ["TEST Artist - First.flac"]
    # Each track has its own.
    second = client.get(f"/api/jobs/{job_id}/files/TEST Artist - Second.mp3/peaks")
    assert len(second.content) < len(flac.content) and read == ["TEST Artist - First.flac", "TEST Artist - Second.mp3"]


def test_a_made_files_levels_are_kept_as_its_waveform_is(client, monkeypatch):
    """A made file's levels, for its play button's meter: low, mid and high, 20 frames a second from its start, worked
    out once for a track's formats and kept until it's made again. And the same for a track played while the rest
    are made."""
    output = {**client.get("/api/settings").json()["output"], "formats": ["flac", "mp3"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/files/TEST Artist - First.mp3/levels"
    assert client.get(url).status_code == 404                # not made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    read = count_reads(monkeypatch)

    levels = client.get(url)
    assert levels.status_code == 200 and levels.headers["x-levels-per-second"] == "20"
    seg = client.app.state.jobs.plan(job_id).items[0].segment
    frames = np.frombuffer(levels.content, np.int8).reshape(-1, 3)
    assert len(frames) == pytest.approx((seg.cut_end - seg.cut_start) * 20, abs=2)
    # The synthetic track has something in every band, nothing louder than full scale, and silence before its start.
    assert (frames[len(frames) // 2] > -80).all() and (frames <= 0).all() and (frames[0] == -127).all()
    # Only for a file the plan lists; a track's formats share them, read once.
    for other in ("TEST Artist - Third.mp3", "..%2Fjob.json", "plan.json"):
        assert client.get(f"/api/jobs/{job_id}/files/{other}/levels").status_code == 404, other
    flac = client.get(f"/api/jobs/{job_id}/files/TEST Artist - First.flac/levels")
    assert flac.content == levels.content and client.get(url).content == levels.content
    assert read == ["TEST Artist - First.mp3"]

    # While the rest are made: the levels of the file /made/{index} plays, from the same place.
    assert client.get(f"/api/jobs/{job_id}/made/0/levels").status_code == 404          # (done: it's in the plan now)
    jobs = client.app.state.jobs
    jobs.update(job_id, status="rendering", stage="render", step="encode", track=2)
    try:
        assert client.get(f"/api/jobs/{job_id}/made/0/levels").content == levels.content
        assert client.get(f"/api/jobs/{job_id}/made/1/levels").status_code == 404        # being made
    finally:
        jobs.update(job_id, status="done", step=None)
    assert read == ["TEST Artist - First.mp3"]


def test_making_the_files_says_how_far_it_has_got(client, monkeypatch):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    saved = []
    update = jobs.update
    monkeypatch.setattr(jobs, "update", lambda i, **c: (saved.append(c), update(i, **c))[1])
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "done", job["error"]
    assert job["track"] is None and job["overall"] is None
    # The track being made, and how far the whole make is, saved as it goes (never going back).
    assert [c["track"] for c in saved if "step" in c and c.get("track")] == [1, 2]
    overall = [c["overall"] for c in saved if c.get("overall") is not None]
    assert overall and overall == sorted(overall) and overall[-1] > 0.5
    # Not in the log, which the page replays.
    lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
    assert not any(e["kind"] == "progress" for e in lines)
    assert [e["track"] for e in lines if e["kind"] == "step" and e["track"]] == [1, 2]
    # Each track as it's made, with its loudness (no cleanup here, so no clicks), for the page's rows.
    made = [e for e in lines if e["kind"] == "made"]
    assert [e["track"] for e in made] == [1, 2] and all(e["lufs"] is not None and e["clicks"] is None for e in made)


def test_the_files_made_are_exports(client, tmp_path):
    """Once made, the files are the person's: the rip shows its success screen once (`made_seen`), and stays made
    whatever's edited after. Make files asks before replacing files of the same names, looking on disk at that
    moment: refused without `replace`, with their names; with it, made."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    # Into an empty folder: nothing asked.
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "done" and not job["made_seen"]
    # The page shows the success screen and says so: from then on, the rip opens to its review.
    assert client.post(f"/api/jobs/{job_id}/seen").json()["made_seen"]
    assert client.get(f"/api/jobs/{job_id}").json()["made_seen"]
    # An edit leaves it made.
    client.patch(f"/api/jobs/{job_id}/plan", json={"trims": {"0": {"start": 5.0, "end": 20.0}}})
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"

    # Made again over the files: asked first, with their names, where they are as the page writes it.
    r = client.post(f"/api/jobs/{job_id}/render")
    assert r.status_code == 409
    there = r.json()
    plan = jobs.plan(job_id)
    out, files = plan.out_dir, tmp_path / "out"
    assert there["files"] == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]      # the tracks, not the report
    assert there["path"] == str(out) == str(files / "TEST Artist - TEST EP")
    assert there["detail"] == f"2 files with these names are already in {out}."
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"          # nothing queued
    # Asked on disk, now: a file moved away isn't asked about.
    (out / "TEST Artist - Second.mp3").rename(out.parent / "TEST moved.mp3")
    current = client.post(f"/api/jobs/{job_id}/render").json()
    assert current.pop("confirmation")
    assert current == {
        "detail": f"1 file with this name is already in {out}.", "path": str(out), "files": ["TEST Artist - First.mp3"]}
    # Replace: made, and the success screen is to be shown again.
    r = approve_replacement(client, f"/api/jobs/{job_id}/render")
    assert r.status_code == 200 and not r.json()["made_seen"]
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert (out / "TEST Artist - Second.mp3").exists()
    # With only the report there (the tracks moved or deleted by the person), nothing asked: the report's written
    # anew, whoever wrote it.
    report = plan.report_file
    for f in out.glob("*.mp3"):
        f.unlink()
    report.write_text("the person's own")
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert report.read_text().startswith("# ") and (out / "TEST Artist - First.mp3").exists()
    # With nothing of the same names there (moved or deleted by the person), nothing asked.
    for f in list(out.iterdir()):
        f.unlink()
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    # A rip made before `made_seen` was kept opens to its review, as its success screen is long past.
    data = json.loads((jobs.folder(job_id) / "job.json").read_text())
    assert not data.pop("made_seen")
    (jobs.folder(job_id) / "job.json").write_text(json.dumps(data))
    assert client.get(f"/api/jobs/{job_id}").json()["made_seen"]


def test_only_a_finished_rips_success_screen_is_seen(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.app.state.jobs.get(job_id).made_seen          # (nothing made: there's nothing to show)
    client.app.state.jobs.update(job_id, made_seen=False)
    assert not client.post(f"/api/jobs/{job_id}/seen").json()["made_seen"]


def test_a_made_file_is_shown_in_the_finder(client, monkeypatch):
    """The folder line shows the first file in the Finder, selected; a file's own menu shows that one. Only a
    file the plan lists."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    reveal = f"/api/jobs/{job_id}/reveal"
    assert client.post(reveal).status_code == 404                     # nothing made yet
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    out = client.app.state.jobs.plan(job_id).out_dir
    first, second = out / "TEST Artist - First.mp3", out / "TEST Artist - Second.mp3"

    # No name: the first file. A name: that one.
    r = client.post(reveal)
    assert r.status_code == 200 and r.json()["opened"] == str(first) and shown == [first]
    assert client.post(reveal, json={}).json()["opened"] == str(first)
    r = client.post(reveal, json={"name": second.name})
    assert r.status_code == 200 and shown[-1] == second
    # Only a file the plan lists: not another name, a path out of the folder, the rip's own files or the report.
    for other in ("TEST Artist - Third.mp3", "../job.json", "plan.json", "TEST Artist - TEST EP - Leadertape report.md"):
        assert client.post(reveal, json={"name": other}).status_code == 404, other
    assert len(shown) == 3
    assert client.post("/api/jobs/no-such-rip/reveal").status_code == 404

    # The files are the person's, to move: the first one gone, the folder line shows the next one there; a gone
    # file named is a 404; none left, their folder; that gone too, it says so.
    first.rename(out.parent / "TEST moved.mp3")
    assert client.post(reveal).json()["opened"] == str(second)
    assert client.post(reveal, json={"name": first.name}).status_code == 404
    second.unlink()
    assert client.post(reveal).json()["opened"] == str(out)
    shutil.rmtree(out)
    r = client.post(reveal)
    assert r.status_code == 400 and "aren't there" in r.json()["detail"]


def test_a_rips_files_are_shown_together_in_the_finder(client, monkeypatch, tmp_path):
    """The review's "Made" line shows the folder the files went in, with all of the rip's in it selected: with one
    release, its files; with a folder for each release, those folders. Only those still there; none, the folder;
    that gone too, it says so. `open -R` (a browser) selects the first."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append([Path(f) for f in p]))
    reveal = lambda job_id: client.post(f"/api/jobs/{job_id}/reveal", json={"all": True})  # noqa: E731
    one = start(client)
    assert wait(client, one, ("review", "failed"))["status"] == "review"
    assert reveal(one).status_code == 404                              # nothing made yet
    assert client.post(f"/api/jobs/{one}/render").status_code == 200
    assert wait(client, one, ("done", "failed"))["status"] == "done"
    out = client.app.state.jobs.plan(one).out_dir
    first, second = out / "TEST Artist - First.mp3", out / "TEST Artist - Second.mp3"
    r = reveal(one)
    assert r.status_code == 200 and r.json()["opened"] == str(first) and shown == [[first, second]]
    first.unlink()
    assert reveal(one).json()["opened"] == str(second) and shown[-1] == [second]
    second.unlink()
    assert reveal(one).json()["opened"] == str(out) and shown[-1] == [out]
    shutil.rmtree(out)
    r = reveal(one)
    assert r.status_code == 400 and "aren't there" in r.json()["detail"] and len(shown) == 3

    two = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\n"
                                       "Artist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n")
    assert wait(client, two, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{two}/render").status_code == 200
    assert wait(client, two, ("done", "failed"))["status"] == "done"
    ep, lp = (tmp_path / "out" / f"TEST Artist - {album}" for album in ("TEST EP", "TEST LP"))
    assert client.get(f"/api/jobs/{two}/plan").json()["folder"] == str(tmp_path / "out")
    r = reveal(two)
    assert r.status_code == 200 and r.json()["opened"] == str(ep) and shown[-1] == [ep, lp]


def test_a_file_making_would_replace_is_shown_in_the_finder(client, monkeypatch):
    """The question before replacing files shows each of those it lists, and their folder, in the Finder: whatever
    they are, as a rip that has made nothing yet may ask about files that were there before it."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
    output = {**client.get("/api/settings").json()["output"], "formats": ["mp3", "flac"]}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs, render, reveal = client.app.state.jobs, f"/api/jobs/{job_id}/render", f"/api/jobs/{job_id}/reveal"
    plan = jobs.plan(job_id)
    tracks, report = would_write(plan)
    theirs = [tracks[0][1], tracks[1][0]]                      # in two formats' folders
    for f in (*theirs, report):                                # (and the report beside them, which isn't asked about)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("the person's own")
    names = client.post(render).json()["files"]
    assert len(names) == 2
    for name, f in zip(names, theirs):
        r = client.post(reveal, json={"there": True, "name": name})
        assert r.status_code == 200 and shown[-1] == f, name
    # No name (the folder): its first file, selected.
    assert client.post(reveal, json={"there": True}).json()["opened"] == str(theirs[0])
    # Only what making would write; and nothing has been made, so without `there` there's nothing to show.
    for other in ("../job.json", str(report), report.name, "something else.mp3"):
        assert client.post(reveal, json={"there": True, "name": other}).status_code == 404, other
    assert client.post(reveal, json={"name": names[0]}).status_code == 404
    # Moved away since it was asked about: it says so.
    theirs[1].unlink()
    r = client.post(reveal, json={"there": True, "name": names[1]})
    assert r.status_code == 404 and r.json()["detail"] == f"“{theirs[1].name}” isn't there any more."
    assert len(shown) == 3


def test_the_cue_sheet_beside_the_recording_isnt_asked_about(client, tmp_path):
    """The cue sheet and the splits go beside the recording, with no FLAC anywhere. They're Leadertape's own, so
    making again doesn't ask about them: only about the tracks' files."""
    output = {**client.get("/api/settings").json()["output"], "archive": True}
    job_id = start(client, tracklist_text=TRACKLIST, output=output)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert sorted(p.name for p in (tmp_path / "inbox").iterdir()) == [
        "TEST recording - splits.json", "TEST recording.aif", "TEST recording.cue"]
    assert not list(tmp_path.rglob("*.flac"))
    names = client.post(f"/api/jobs/{job_id}/render").json()["files"]
    assert names == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]


def test_the_whole_rip_as_one_file(client, monkeypatch, tmp_path):
    """Off unless it's asked for. On, it's one more file, after the tracks: in the plan with its figures, played and shown in
    the Finder as they are, its cue sheet beside it. A later make replaces that make's own without asking, but not one changed
    since, or one that was there before."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda *p: shown.append([Path(f).name for f in p]))
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    plan = client.get(f"{url}/plan").json()
    assert plan["one_file"] is None and plan["settings"]["output"]["one_file"] is False
    output = {**plan["settings"]["output"], "one_file": True}
    plan = client.patch(f"{url}/plan", json={"output": output}).json()
    whole = plan["one_file"]
    assert (whole["title"], whole["files"], whole["file"], whole["left_in"], whole["why_not"]) == (
        "TEST EP, as one file", 1, None, [], None)
    assert whole["length"] == pytest.approx(plan["tracks"][1]["ends_at"] - plan["tracks"][0]["starts_at"], abs=0.001)

    there = tmp_path / "out" / "TEST Artist - TEST EP" / "TEST EP.cue"
    there.parent.mkdir(parents=True)
    there.write_text("the person's own")
    assert client.post(f"{url}/render").json()["files"] == ["TEST EP.cue"]
    assert approve_replacement(client, f"{url}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    whole = client.get(f"{url}/plan").json()["one_file"]
    file = there.with_name("TEST EP.mp3")
    assert whole["file"] == file.name and whole["size"] == file.stat().st_size and whole["lufs"] < 0
    assert there.read_text().count("INDEX 01") == 2
    for what in ("", "/peaks", "/levels"):
        assert client.get(f"{url}/files/{file.name}{what}").status_code == 200
    client.post(f"{url}/reveal", json={"name": file.name})
    client.post(f"{url}/reveal", json={"all": True})
    assert shown == [[file.name], ["TEST Artist - First.mp3", "TEST Artist - Second.mp3", file.name]]
    assert any("one file" in note for note in client.get(f"{url}/report/data").json()["notes"])

    tracks = ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]
    assert client.post(f"{url}/render").json()["files"] == tracks
    file.write_bytes(file.read_bytes() + b"TEST")
    later = file.stat().st_mtime + 5
    os.utime(file, (later, later))
    assert client.post(f"{url}/render").json()["files"] == [*tracks, file.name]


def test_a_make_stopped_at_the_whole_rip_keeps_the_tracks(client, monkeypatch):
    """Stopped after the tracks: they're kept, and only it is made. Switched off then, there's nothing left to make."""
    from leadertape.rip import encoding
    real, go_on, encoded = encoding.encode_track, threading.Event(), []

    def held(it, *a, **k):
        deadline = time.monotonic() + 60
        while "one file" in it.out_title and not go_on.wait(0.02) and time.monotonic() < deadline:
            events.checkpoint()
        encoded.append(it.out_title)
        return real(it, *a, **k)
    monkeypatch.setattr(encoding, "encode_track", held)
    jobs = client.app.state.jobs
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url, output = f"/api/jobs/{job_id}", client.get("/api/settings").json()["output"]
    assert client.patch(f"{url}/plan", json={"output": {**output, "one_file": True}}).status_code == 200
    assert client.post(f"{url}/render").status_code == 200
    deadline = time.monotonic() + 60
    while jobs.get(job_id).track != 3:
        assert jobs.get(job_id).status in ("queued", "rendering") and time.monotonic() < deadline
        time.sleep(0.02)
    client.post(f"{url}/cancel")
    assert wait(client, job_id, ("cancelled", "done", "failed"))["status"] == "cancelled"
    assert client.get(f"{url}/plan").json()["kept"] == [0, 1]
    assert client.patch(f"{url}/plan", json={"output": output}).json()["kept"] == [0, 1]
    assert client.patch(f"{url}/plan", json={"output": {**output, "one_file": True}}).json()["kept"] == [0, 1]
    encoded.clear()
    go_on.set()
    assert client.post(f"{url}/retry").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["TEST EP, as one file"] and client.get(f"{url}/plan").json()["one_file"]["file"] == "TEST EP.mp3"


def test_a_make_starts_its_run_in_the_log_as_its_queued(client):
    """Queued behind something (here, as while a take records), a make has its own run in the log already, so
    the last make's tracks aren't read as this one's: nor if it's stopped before it starts."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    jobs = client.app.state.jobs
    jobs.hold = lambda: True
    try:
        assert approve_replacement(client, f"/api/jobs/{job_id}/render").json()["status"] == "queued"
        lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
        assert any(e["kind"] == "made" for e in lines)                 # the first make's
        assert (lines[-1]["kind"], lines[-1]["text"]) == ("stage", "render")
        job = client.post(f"/api/jobs/{job_id}/cancel").json()
        assert (job["status"], job["track"]) == ("cancelled", None)
        lines = [json.loads(line) for line in jobs.events_file(job_id).read_text().splitlines()]
        assert lines[-1]["kind"] == "stage"                             # nothing made since
    finally:
        jobs.hold = lambda: False


def test_a_tracks_bar_isnt_emptied_when_making_follows_cleaning(client, monkeypatch):
    """Cleaning and making a track share its bar: making it carries on from where cleaning got to. Only a new
    track starts empty."""
    client.put("/api/settings", json={"clean": "light"})
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    saved = []
    update = jobs.update
    monkeypatch.setattr(jobs, "update", lambda i, **c: (saved.append(c), update(i, **c))[1])
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    steps = [(c["step"], c["track"], "fraction" in c) for c in saved if "step" in c and c.get("track")]
    assert steps == [("clean", 1, True), ("encode", 1, False), ("clean", 2, True), ("encode", 2, False)]

    # A track can be played as soon as it's made, while the rest are made.
    assert client.get(f"/api/jobs/{job_id}/made/0").status_code == 404         # (done: it's in the plan now)
    jobs.update(job_id, status="rendering", stage="render", step="encode", track=2)
    r = client.get(f"/api/jobs/{job_id}/made/0")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and len(r.content) > 100_000
    assert client.get(f"/api/jobs/{job_id}/made/1").status_code == 404        # being made
    jobs.update(job_id, status="done", step=None)


def test_the_report_as_data_says_what_the_markdown_says(client):
    """View report lays out the report the files were made with, from data gathered as the Markdown file's is; the
    Markdown downloads under its own name. Changes after the make don't change either."""
    from urllib.parse import unquote
    from leadertape.rip import reporting
    job_id = start(client, tracklist_text=TRACKLIST.replace("TEST Artist", "TEST Artïst"))
    wait(client, job_id, ("review",))
    assert client.get(f"/api/jobs/{job_id}/report/data").status_code == 404      # nothing made yet
    assert client.get(f"/api/jobs/{job_id}/report").status_code == 404
    client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True}})     # so it has a cleanup section
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"

    data = client.get(f"/api/jobs/{job_id}/report/data").json()
    md = client.get(f"/api/jobs/{job_id}/report")
    name = "TEST Artïst - TEST EP - Leadertape report.md"
    assert data["name"] == name
    kind, _, given = md.headers["content-disposition"].partition("; filename*=utf-8''")
    assert kind == "attachment" and unquote(given) == name
    # The same words: the Markdown is written from the same data, gathered from the plan the files were made with.
    made = client.app.state.jobs.made_plan(job_id)
    assert reporting.render_report(made, dry_run=False, report=made.result) == md.text
    assert [t["files"] for t in data["tracks"]] == [["TEST Artïst - First.mp3"], ["TEST Artïst - Second.mp3"]]
    for line in data["to_check"] + data["notes"] + data["cleanup"]["steps"] + data["closing"]:
        assert line in md.text
    assert data["releases"] == [{"artist": "TEST Artïst", "album": "TEST EP", "year": "", "genre": data["releases"][0]["genre"],
                                 "total": 0, "art_url": None}]

    # A tag changed and a check ticked off after the make: the rip stays made, and the report isn't changed.
    client.patch(f"/api/jobs/{job_id}/plan", json={"tags": {"0": {"title": "First (Edit)"}}})
    if checks := client.get(f"/api/jobs/{job_id}/plan").json()["checks"]:
        assert client.patch(f"/api/jobs/{job_id}/plan", json={"dismiss": [checks[0]["id"]]}).status_code == 200
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    assert client.get(f"/api/jobs/{job_id}/report/data").json() == data
    assert client.get(f"/api/jobs/{job_id}/report").text == md.text


def test_the_same_title_on_two_releases_is_two_files(client, monkeypatch, tmp_path):
    """Each release's files go in its own folder, so two can have one name: the page tells them apart, to play, and
    to show in the Finder; and Make files names each with its folder."""
    shown = []
    monkeypatch.setattr("leadertape.inputs.reveal", lambda p: shown.append(Path(p)))
    job_id = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\n"
                                          "Artist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    ep, lp = (tmp_path / "out" / f"TEST Artist - {album}" for album in ("TEST EP", "TEST LP"))
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    names = [t["file"] for t in plan["tracks"]]
    assert names == ["TEST Artist - Same.mp3", "TEST Artist - TEST LP › TEST Artist - Same.mp3"]
    assert plan["folder"] == str(tmp_path / "out")
    assert plan["folders"] == [{"path": str(ep), "file": names[0]}, {"path": str(lp), "file": names[1]}]
    for name, folder in zip(names, (ep, lp)):
        url = f"/api/jobs/{job_id}/files/{quote(name)}"
        assert client.get(url).content == (folder / "TEST Artist - Same.mp3").read_bytes()
        assert client.get(f"{url}/peaks").status_code == 200
        client.post(f"/api/jobs/{job_id}/reveal", json={"name": name})
        assert shown[-1] == folder / "TEST Artist - Same.mp3"
    there = client.post(f"/api/jobs/{job_id}/render").json()
    assert there["path"] == str(tmp_path / "out") and there["files"][:2] == [
        "TEST Artist - TEST EP/TEST Artist - Same.mp3", "TEST Artist - TEST LP/TEST Artist - Same.mp3"]


@pytest.mark.parametrize("error", [
    OSError(28, "No space left on device", "First.mp3"),
    LeadertapeError("ffmpeg failed: av_interleaved_write_frame(): No space left on device\nError writing trailer"),
])
def test_a_full_disk_is_said_as_one(client, monkeypatch, error):
    """A make the disk filled up under says that, whether it was Leadertape writing or ffmpeg; what either said is in the
    rip's log."""
    from leadertape.rip import encoding
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"

    def full(*a, **k):
        raise error
    monkeypatch.setattr(encoding, "encode_track", full)
    client.post(f"/api/jobs/{job_id}/render")
    assert wait(client, job_id, ("done", "failed"))["error"] == "the disk filled up"
    with client.stream("GET", f"/api/jobs/{job_id}/events") as r:
        assert "No space left on device" in "".join(r.iter_text())


@pytest.mark.parametrize("error, says", [
    (OSError(28, "No space left on device", "First.mp3"), "No space left on device"),
    (LeadertapeError("There's no sound in it."), "There's no sound in it."),
    (ValueError("a bug"), "Traceback"),
    (events.Cancelled("Cancelled."), "Stopped."),
], ids=["disk full", "said", "bug", "stopped"])
def test_why_a_make_ended_is_in_its_log_by_the_time_it_has(client, monkeypatch, error, says):
    """Once a rip is failed or stopped its log is whole: whoever sees that it is, and reads the log then, reads why."""
    from leadertape.rip import encoding
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    real, then = jobs.update, []

    def update(id_, **changes):
        if changes.get("status") in ("failed", "cancelled"):
            then.append(jobs.events_file(id_).read_text())
        return real(id_, **changes)

    def ends(*a, **k):
        raise error
    monkeypatch.setattr(jobs, "update", update)
    monkeypatch.setattr(encoding, "encode_track", ends)
    client.post(f"/api/jobs/{job_id}/render")
    wait(client, job_id, ("done", "failed", "cancelled"))
    assert len(then) == 1 and says in then[0]


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_replace_cannot_write_through_a_link_to_the_recording(client, link):
    from leadertape import inputs

    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    assert client.patch(f"{url}/plan", json={"output": {"formats": ["aiff"]}, "eq": {"high_shelf_db": -3}}).status_code == 200
    plan = client.app.state.jobs.plan_to_make(job_id)
    (first,), (second,) = would_write(plan)[0]
    second.parent.mkdir(parents=True, exist_ok=True)
    if link == "symlink":
        second.symlink_to(plan.recording)
    else:
        second.hardlink_to(plan.recording)
    for replace in (False, True):
        response = client.post(f"{url}/render", json={"replace": replace})
        assert response.status_code == 400 and second.name in response.json()["detail"]
        assert not first.exists() and second.samefile(plan.recording) and second.is_symlink() == (link == "symlink")
        assert inputs.sha256(plan.recording) == plan.checksum


def test_a_link_to_the_recording_appears_while_waiting(client):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    plan = jobs.plan_to_make(job_id)
    (first,), (second,) = would_write(plan)[0]
    url = f"/api/jobs/{job_id}"
    jobs.hold = lambda: True
    try:
        assert client.post(f"{url}/render").json()["status"] == "queued"
        second.parent.mkdir(parents=True, exist_ok=True)
        second.hardlink_to(plan.recording)
    finally:
        jobs.hold = lambda: False
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "failed" and second.name in job["error"]
    assert client.post(f"{url}/retry", json={"replace": True}).status_code == 400
    assert not first.exists() and second.samefile(plan.recording)


def test_making_the_rest_needs_the_recording_that_was_reviewed(stopped_make):
    from leadertape import inputs

    client, job_id, (first, second), encoded = stopped_make
    url = f"/api/jobs/{job_id}"
    recording = client.app.state.jobs.plan(job_id).recording
    original, when = recording.read_bytes(), recording.stat()
    before = [inputs.sha256(f) for f in first]
    at = len(original) // 2
    recording.write_bytes(original[:at] + bytes([original[at] ^ 1]) + original[at + 1:])
    os.utime(recording, ns=(when.st_atime_ns, when.st_mtime_ns))
    assert client.post(f"{url}/retry", json={"replace": True}).status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "failed" and recording.name in job["error"]
    assert encoded == [] and not any(f.exists() for f in second)
    assert client.get(f"{url}/plan").json()["kept"] == [0]
    assert [inputs.sha256(f) for f in first] == before
    recording.write_bytes(original)
    assert client.post(f"{url}/retry").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    assert encoded == ["Second"] and [inputs.sha256(f) for f in first] == before


def test_a_change_to_side_b_while_queued_stops_side_a_too(client, side_files, tmp_path, monkeypatch):
    from api_client import BOTH_SIDES

    a, b = [Path(shutil.copy(f, tmp_path / "inbox")) for f in side_files]
    job_id = start(client, recording=a.name)
    url = f"/api/jobs/{job_id}"
    assert client.post(f"{url}/recordings", json={"recording": b.name}).status_code == 200
    assert client.put(f"{url}/tracklist", json={"text": BOTH_SIDES}).status_code == 200
    assert client.post(f"{url}/find").status_code == 200
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs = client.app.state.jobs
    plan = jobs.plan_to_make(job_id)
    encoded = []
    monkeypatch.setattr("leadertape.rip.encoding.encode_track", lambda it, *a, **k: encoded.append(it.out_title))
    jobs.hold = lambda: True
    try:
        assert client.post(f"{url}/render").json()["status"] == "queued"
        shutil.copyfile(a, b)
    finally:
        jobs.hold = lambda: False
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "failed" and b.name in job["error"]
    assert encoded == [] and not plan.out_dir.exists() and not plan.report_file.exists()


@pytest.mark.parametrize("failure", ["encode", "tag", "tag-free", "stop", "rename", "together", "whole"])
def test_replacement_keeps_complete_files(client, tmp_path, monkeypatch, failure):
    import errno
    import mutagen
    from leadertape.rip import encoding, tagging

    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    settings = {"output": {"formats": ["flac", "mp3"], "one_file": failure == "whole"}}
    if failure == "together":
        settings["runs_on"] = {"0": True}
    assert client.patch(f"{url}/plan", json=settings).status_code == 200
    jobs = client.app.state.jobs
    plan = jobs.plan_to_make(job_id)
    tracks, report = would_write(plan)
    target = tracks[-1][::2] if failure == "whole" else tracks[1] if failure == "rename" else tracks[0]
    assert len(target) == 2
    if failure != "tag-free":
        for path in target:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"old file")
    real_tag, real_replace = tagging.write, Path.replace
    tagged = []

    def fail(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    def tag(path, tags):
        tagged.append(tags.title)
        real_tag(path, tags)
        if len(tagged) == (6 if failure == "whole" else 2):
            if failure == "stop":
                jobs.cancel(job_id)
            elif failure != "rename":
                fail()

    def rename(path, dest):
        if dest == target[1]:
            fail()
        return real_replace(path, dest)

    with monkeypatch.context() as patch:
        if failure == "encode":
            patch.setattr(encoding, "_encode", fail)
        elif failure == "rename":
            patch.setattr(Path, "replace", rename)
        patch.setattr(tagging, "write", tag)
        result = client.post(f"{url}/render") if failure == "tag-free" else approve_replacement(client, f"{url}/render")
        assert result.status_code == 200
        job = wait(client, job_id, ("failed", "cancelled", "done"))
        assert job["status"] == ("cancelled" if failure == "stop" else "failed")
        if failure != "stop":
            assert job["error"] == "the disk filled up"
    assert not report.exists() and not list(tmp_path.rglob(".leadertape-*"))
    if failure == "tag-free":
        assert not any(p.exists() for p in target)
    elif failure == "rename":
        assert mutagen.File(target[0])["title"] == ["Second"] and target[1].read_bytes() == b"old file"
        assert client.get(f"{url}/plan").json()["kept"] == [0]
        before = [p.stat().st_mtime_ns for p in tracks[0]]
        assert approve_replacement(client, f"{url}/retry").status_code == 200
        assert wait(client, job_id, ("done", "failed"))["status"] == "done"
        assert [p.stat().st_mtime_ns for p in tracks[0]] == before
        assert str(mutagen.File(target[1])["TIT2"]) == "Second"
        assert not list(tmp_path.rglob(".leadertape-*"))
    else:
        assert all(p.read_bytes() == b"old file" for p in target)


@pytest.mark.parametrize("requeue", [False, True])
def test_two_waiting_rips_cannot_overwrite_each_other(client, requeue):
    import mutagen

    jobs = client.app.state.jobs
    first, second = [start(client, tracklist_text=f"Year: {year}\n{TRACKLIST}") for year in (1990, 2001)]
    for job_id in (first, second):
        assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs.hold = lambda: True
    try:
        if requeue:
            assert client.post(f"/api/jobs/{second}/render").json()["status"] == "queued"
        assert client.post(f"/api/jobs/{first}/render").json()["status"] == "queued"
        if requeue:
            # Stopping the earlier turn gives it up, even while a recording holds the queue.
            assert client.post(f"/api/jobs/{second}/cancel").json()["status"] == "cancelled"
        action = "retry" if requeue else "render"
        assert client.post(f"/api/jobs/{second}/{action}").json()["status"] == "queued"
    finally:
        jobs.hold = lambda: False
    assert wait(client, first, ("done", "failed"))["status"] == "done"
    blocked = wait(client, second, ("done", "failed"))
    tracks, _ = would_write(jobs.plan_to_make(first))
    assert blocked["status"] == "failed" and any(files[0].name in blocked["error"] for files in tracks)
    for path, in tracks:
        assert str(mutagen.File(path)["TDRC"]) == "1990"
        path.rename(path.with_suffix(".old"))
    assert client.post(f"/api/jobs/{second}/retry").status_code == 200
    assert wait(client, second, ("done", "failed"))["status"] == "done"
    assert str(mutagen.File(tracks[0][0])["TDRC"]) == "2001"


def test_a_folder_redirected_while_waiting_is_not_the_folder_chosen(client, tmp_path):
    jobs = client.app.state.jobs
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = jobs.plan_to_make(job_id)
    elsewhere = tmp_path / "TEST elsewhere"
    elsewhere.mkdir()
    jobs.hold = lambda: True
    try:
        assert client.post(f"/api/jobs/{job_id}/render").json()["status"] == "queued"
        plan.folder.symlink_to(elsewhere, target_is_directory=True)
    finally:
        jobs.hold = lambda: False
    job = wait(client, job_id, ("failed", "done"))
    assert job["status"] == "failed" and plan.folder.name in job["error"]
    assert not list(elsewhere.iterdir())


def test_file_changed_during_tagging_is_left_alone_in_every_format(client, monkeypatch):
    from leadertape.rip import tagging

    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    assert client.patch(f"{url}/plan", json={"output": {"formats": ["flac", "mp3"]}}).status_code == 200
    plan = client.app.state.jobs.plan_to_make(job_id)
    (flac, mp3), _ = would_write(plan)[0]
    for path in (flac, mp3):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"old")
    write = tagging.write

    def change(path, tags):
        write(path, tags)
        if path.suffix == ".mp3":
            mp3.write_bytes(b"new tags")

    monkeypatch.setattr(tagging, "write", change)
    assert approve_replacement(client, f"{url}/render").status_code == 200
    job = wait(client, job_id, ("failed", "done"))
    assert job["status"] == "failed" and mp3.name in job["error"]
    assert flac.read_bytes() == b"old" and mp3.read_bytes() == b"new tags"
    assert not list(plan.folder.rglob(".leadertape-*"))
    assert client.post(f"{url}/retry").status_code == 409


def test_a_link_at_the_report_name_during_a_make_cannot_truncate_the_recording(client, monkeypatch):
    from leadertape import inputs
    from leadertape.rip import tagging

    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.app.state.jobs.plan_to_make(job_id)
    write = tagging.write

    def link(path, tags):
        write(path, tags)
        if tags.title == "Second":
            plan.report_file.hardlink_to(plan.recording)

    monkeypatch.setattr(tagging, "write", link)
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    job = wait(client, job_id, ("done", "failed"))
    assert inputs.sha256(plan.recording) == plan.checksum
    assert job["status"] == "failed" and plan.report_file.name in job["error"]
    assert plan.report_file.samefile(plan.recording)


@pytest.mark.parametrize("change", ["appeared", "replaced", "moved", "gone"])
def test_replace_only_covers_the_files_shown(client, tmp_path, change):
    jobs = client.app.state.jobs
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/render"
    ((a,), (b,)), report = would_write(jobs.plan_to_make(job_id))
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_bytes(b"old")
    ask = client.post(url, json={"replace": True})
    assert ask.status_code == 409
    answer = {"confirmation": ask.json()["confirmation"]}

    def change_files():
        if change == "appeared":
            b.write_bytes(b"new")
        elif change == "replaced":
            when = a.stat()
            other = a.with_suffix(".other")
            other.write_bytes(b"new")
            os.utime(other, ns=(when.st_atime_ns, when.st_mtime_ns))
            other.replace(a)
        elif change == "moved":
            jobs.files.given = tmp_path / "elsewhere"
        else:
            a.unlink()

    change_files()
    fresh = client.post(url, json=answer)
    if change == "gone":
        assert fresh.status_code == 200
        assert wait(client, job_id, ("done", "failed"))["status"] == "done"
        return
    if change == "moved":
        assert fresh.status_code == 400 and "elsewhere" in fresh.json()["detail"]
        jobs.files.given = tmp_path / "out"
    else:
        assert fresh.status_code == 409 and fresh.json()["confirmation"] != answer["confirmation"]
        assert fresh.json()["files"] == ([a.name, b.name] if change == "appeared" else [a.name])
    assert a.read_bytes() == (b"new" if change == "replaced" else b"old")
    if change == "appeared":
        assert b.read_bytes() == b"new"
        b.unlink()
    jobs.hold = lambda: True
    try:
        assert approve_replacement(client, url).json()["status"] == "queued"
        change_files()
    finally:
        jobs.hold = lambda: False
    failed = wait(client, job_id, ("failed", "done"))
    assert failed["status"] == "failed" and not report.exists()
    assert a.read_bytes() == (b"new" if change == "replaced" else b"old")
    if change == "appeared":
        assert b.read_bytes() == b"new"
    if change == "moved":
        assert not list(jobs.files.path.rglob("*.mp3"))
    else:
        assert client.post(f"/api/jobs/{job_id}/retry", json=answer).status_code == 409


def test_a_replacement_removed_after_approval_stops_the_retry_too(client):
    jobs = client.app.state.jobs
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}"
    ((first,), (second,)), report = would_write(jobs.plan_to_make(job_id))
    first.parent.mkdir(parents=True, exist_ok=True)
    second.write_bytes(b"old")
    jobs.hold = lambda: True
    try:
        assert approve_replacement(client, f"{url}/render").status_code == 200
        assert client.post(f"{url}/cancel").json()["status"] == "cancelled"
        ask = client.post(f"{url}/retry").json()
        second.write_bytes(b"changed")
        again = client.post(f"{url}/retry", json={"confirmation": ask["confirmation"]})
        assert again.status_code == 409 and second.read_bytes() == b"changed"
        assert client.post(f"{url}/retry", json={"confirmation": again.json()["confirmation"]}).status_code == 200
        second.unlink()
    finally:
        jobs.hold = lambda: False
    job = wait(client, job_id, ("done", "failed"))
    assert job["status"] == "failed" and second.name in job["error"]
    assert not any(f.exists() for f in (first, second, report))


def test_waiting_rips_in_different_album_folders_run_in_turn(client):
    jobs = client.app.state.jobs
    ids = [start(client, tracklist_text=TRACKLIST.replace("TEST EP", name)) for name in ("TEST A", "TEST B")]
    for job_id in ids:
        assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    jobs.hold = lambda: True
    try:
        for job_id in ids:
            assert client.post(f"/api/jobs/{job_id}/render").json()["status"] == "queued"
    finally:
        jobs.hold = lambda: False
    for job_id in ids:
        assert wait(client, job_id, ("done", "failed"))["status"] == "done"
        assert all(it.file.is_file() for it in jobs.plan(job_id).items)
    assert jobs.plan(ids[0]).folder != jobs.plan(ids[1]).folder
