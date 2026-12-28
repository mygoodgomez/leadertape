"""A rip's recordings, by the API: the next side recorded into it, or a file added; taken out, put in another order, moved
and found again; and side B started again while it records (server/jobs.py, server/recorder.py)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape.server.app import create_app
from leadertape.sound import audio

import takes as T
from conftest import offline, recorded, stop_jobs
from api_client import BOTH_SIDES, SIDE_A, TOKEN, in_folder, wait
from test_record import rip_after_find_tracks, server, write  # noqa: F401

@pytest.fixture
def app(tmp_path):
    """The Mac app's engine, which is handed files' paths."""
    app = create_app(tmp_path / "inbox", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN, app_shell=True,
                     services=lambda opts: offline(), fake_input={"file": None})
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        yield c
    stop_jobs(app.state.jobs)


def rip_of(app, file: Path, text: str | None = BOTH_SIDES) -> str:
    r = app.post("/api/inbox/local", json={"path": str(file), "tracklist_text": text})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def add(app, rip: str, file: Path) -> dict:
    r = app.post(f"/api/jobs/{rip}/recordings", json={"recording": str(file)})
    assert r.status_code == 200, r.text
    return r.json()


def names(job: dict) -> list[str]:
    return [r["name"] for r in job["recordings"]]


def tracks(app, rip: str) -> list[str]:
    return [t["title"] for t in app.get(f"/api/jobs/{rip}/plan").json()["tracks"]]


def id_d(app, rip: str) -> dict:
    job = wait(app, rip, ("review", "failed"))
    assert job["status"] == "review", job["error"]
    return job


def test_the_next_side_is_added_and_its_tracks_are_id_d_with_it(app, side_files):
    """A file added to a rip whose tracks are ID'd waits, and changes nothing, until ID tracks takes it in; what was set by
    hand is kept, and reverting that leaves the recording in the rip."""
    a, b = side_files
    rip = rip_of(app, a, SIDE_A)
    assert not id_d(app, rip)["recordings_changed"]
    assert app.patch(f"/api/jobs/{rip}/plan", json={"trims": {"0": {"start": 6.5}}}).status_code == 200
    job = add(app, rip, b)
    assert names(job) == ["TEST side A.aif", "TEST side B.aif"] and job["status"] == "review" and job["recordings_changed"]
    assert job["length"] == pytest.approx(87 + 85, abs=0.1) and not any(r["ours"] or r["missing"] for r in job["recordings"])
    assert tracks(app, rip) == ["First", "Second"]
    # The files are made from the side that was ID'd, as before.
    app.put(f"/api/jobs/{rip}/tracklist", json={"text": BOTH_SIDES})
    assert app.post(f"/api/jobs/{rip}/find").status_code == 200
    job = id_d(app, rip)
    assert not job["recordings_changed"] and job["again"]["state"] == "done" and job["again"]["kept_edges"]
    plan = app.get(f"/api/jobs/{rip}/plan").json()
    assert [t["title"] for t in plan["tracks"]] == ["First", "Second", "Third", "Fourth"]
    assert plan["tracks"][0]["starts_at"] == 6.5 and [r["name"] for r in plan["recordings"]] == names(job)
    second = plan["recordings"][1]["at"]
    assert plan["tracks"][1]["ends_at"] <= second <= plan["tracks"][2]["starts_at"]
    assert plan["duration"] == pytest.approx(second + 85, abs=0.1)
    # Reverted, side B is still in the rip, waiting again.
    job = app.post(f"/api/jobs/{rip}/find/revert").json()
    assert names(job) == ["TEST side A.aif", "TEST side B.aif"] and job["recordings_changed"]
    assert tracks(app, rip) == ["First", "Second"]


def test_a_file_that_can_t_be_added_is_said(app, side_files, tmp_path):
    a, b = side_files
    rip = rip_of(app, a, None)

    def refused(path) -> str:
        r = app.post(f"/api/jobs/{rip}/recordings", json={"recording": str(path)})
        assert r.status_code == 400, r.text
        return r.json()["detail"]
    assert refused(a) == "“TEST side A.aif” is in this rip already."
    broken = tmp_path / "TEST broken.wav"
    broken.write_bytes(b"TEST not audio")
    assert refused(broken) == "“TEST broken.wav” can't be read as a recording."
    assert refused(tmp_path / "TEST gone.wav").startswith("There's no recording “TEST gone.wav”")
    assert "isn't a file Leadertape can use" in refused("notes.txt")
    assert names(app.get(f"/api/jobs/{rip}").json()) == ["TEST side A.aif"]


def test_before_the_tracks_are_id_d_all_of_them_are_one_recording_to_play(app, side_files):
    """Each is there by itself too."""
    rip = rip_of(app, side_files[0], None)
    job = add(app, rip, side_files[1])
    assert job["status"] == "recorded" and not job["recordings_changed"]
    whole = app.get(f"/api/jobs/{rip}/peaks")
    each = [app.get(f"/api/jobs/{rip}/peaks", params={"n": n}) for n in (0, 1)]
    per = int(whole.headers["x-peaks-per-second"])
    assert len(each[0].content) == 2 * 87 * per and len(each[1].content) == 2 * 85 * per
    assert whole.content == each[0].content + each[1].content                  # (87 s: the next starts just there)
    assert [app.get(f"/api/jobs/{rip}/recording", params={"n": n}).json()["duration"] for n in (0, 1)] == [87, 85]
    assert app.get(f"/api/jobs/{rip}/recording", params={"n": 2}).status_code == 404
    for params in ({"start": 80, "end": 100}, {"start": 0, "end": 20, "n": 1}):
        assert app.get(f"/api/jobs/{rip}/audio", params=params).status_code == 200


def test_they_can_be_put_in_another_order_and_taken_out(app, side_files):
    """The files stay where they are."""
    a, b = side_files
    rip = rip_of(app, b, None)
    add(app, rip, a)

    def arrange(*paths):
        return app.put(f"/api/jobs/{rip}/recordings", json={"recordings": [str(p) for p in paths]})
    assert names(arrange(a, b).json()) == ["TEST side A.aif", "TEST side B.aif"]
    app.put(f"/api/jobs/{rip}/tracklist", json={"text": BOTH_SIDES})
    app.post(f"/api/jobs/{rip}/find")
    assert not id_d(app, rip)["recordings_changed"] and tracks(app, rip) == ["First", "Second", "Third", "Fourth"]
    job = arrange(b, a).json()                                                 # (turned round: ID tracks sees to it)
    assert job["recordings_changed"] and not arrange(a, b).json()["recordings_changed"]
    assert names(arrange(b).json()) == ["TEST side B.aif"] and a.is_file()
    assert arrange().json()["detail"] == "A rip needs a recording: delete the rip instead."
    assert arrange(a, b).json()["detail"] == "The rip's recordings have changed since: try again."
    assert names(add(app, rip, a)) == ["TEST side B.aif", "TEST side A.aif"]   # (added again, it's the last)


def test_a_missing_one_is_said_by_name_and_the_other_still_plays(app, side_files, tmp_path):
    a, b = side_files
    rip = rip_of(app, a)
    assert "ran out after 2 of 4 tracks" in wait(app, rip, ("review", "failed"))["error"]     # (side B's aren't there yet)
    add(app, rip, b)
    app.post(f"/api/jobs/{rip}/find")
    id_d(app, rip)
    second = app.get(f"/api/jobs/{rip}/plan").json()["recordings"][1]["at"]
    moved = tmp_path / "TEST moved.aif"
    b.rename(moved)
    job = app.get(f"/api/jobs/{rip}").json()
    assert job["missing"] and [r["missing"] for r in job["recordings"]] == [False, True]
    assert app.get(f"/api/jobs/{rip}/audio", params={"start": 8, "end": 12}).status_code == 200
    for start in (second - 2, second + 5):
        r = app.get(f"/api/jobs/{rip}/audio", params={"start": start, "end": start + 4, "variant": "cleaned"})
        assert r.status_code == 404 and r.json()["detail"] == "Can't find “TEST side B.aif”."
    assert app.post(f"/api/jobs/{rip}/render").json()["detail"] == "Can't find “TEST side B.aif”."
    # Locate: the one that's missing, wherever it is now, and not another.
    assert app.post(f"/api/jobs/{rip}/locate", json={"path": str(a)}).json()["detail"] == "That's a different recording."
    job = app.post(f"/api/jobs/{rip}/locate", json={"path": str(moved)}).json()
    assert names(job) == ["TEST side A.aif", "TEST moved.aif"] and not job["missing"] and not job["recordings_changed"]
    assert app.get(f"/api/jobs/{rip}/audio", params={"start": second + 5, "end": second + 9}).status_code == 200
    assert app.post(f"/api/jobs/{rip}/render").status_code == 200
    assert wait(app, rip, ("done", "failed"))["status"] == "done"


def test_a_deleted_rip_takes_only_the_recordings_leadertape_wrote(app, side_files, tmp_path, trash):
    a, b = side_files
    rip = rip_of(app, a, None)
    saved = app.post("/api/inbox", files=[("files", (b.name, b.read_bytes(), "audio/aiff"))]).json()["saved"][0]
    job = add(app, rip, Path(saved))
    assert [r["ours"] for r in job["recordings"]] == [False, True] and not job["ours"]
    copy = tmp_path / "inbox" / saved
    assert copy.is_file() and app.delete(f"/api/jobs/{rip}").status_code == 200
    assert a.is_file() and b.is_file() and in_folder(trash) == sorted([rip, saved])


# --- recorded ---------------------------------------------------------------------------------------------------------

def played(server, tmp_path, name: str, *parts, speed: float | None = None):  # noqa: F811
    server.fake.clear()
    server.fake.update(file=str(write(tmp_path / name, T.take(*parts))), **({"speed": speed} if speed else {}))


FOUR = "Artist: TEST Artist\nAlbum: TEST EP\nLookup: none\n\nA1 First 0:35\nA2 Second 0:35\nB1 Third 0:30\nB2 Fourth 0:30\n"


@pytest.mark.parametrize("text, first, called", [
    ("Lookup: none\n", "review", ["A1", "A2", "B1", "B2"]),
    (FOUR, "failed", ["First", "Second", "Third", "Fourth"])])           # (side A by itself hasn't all it says is there)
def test_the_next_side_is_recorded_into_the_rip(server, tmp_path, text, first, called):  # noqa: F811
    """It's the same rip, whose tracks are ID'd again by themselves, with both."""
    played(server, tmp_path, "a.wav", T.up(3), *T.side(music_secs=35), T.groove(4))
    rip = server.post("/api/record", json={"tracklist_text": text}).json()["job"]
    server.recorder.wait(60)
    assert rip_after_find_tracks(server, rip)["status"] == first
    played(server, tmp_path, "b.wav", T.up(2), *T.side(music_secs=30), T.groove(4), speed=30)
    assert server.post("/api/record", json={"job": rip}).status_code == 200
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "recording" and job["next_side"] and len(job["recordings"]) == 2
    status = server.recorder.wait(60)
    assert status["result"]["job"] == rip and not status["result"]["next_side"]
    job = rip_after_find_tracks(server, rip)
    assert job["status"] == "review" and not job["recordings_changed"] and not job["next_side"], job["error"]
    assert (job["again"]["state"] == "done") if first == "review" else job["again"] is None
    assert job["recorded_here"] and all(r["ours"] for r in job["recordings"])
    assert len(server.get("/api/jobs").json()) == 1
    plan = server.get(f"/api/jobs/{rip}/plan").json()
    assert [(t["title"] or t["called"], t["starts_at"] >= plan["recordings"][1]["at"]) for t in plan["tracks"]] == [
        *zip(called, (False, False, True, True))]


def test_a_next_side_thrown_away_leaves_the_rip_as_it_was(server, tmp_path):  # noqa: F811
    played(server, tmp_path, "a.wav", T.up(3), *T.side(music_secs=35), T.groove(4))
    rip = server.post("/api/record", json={"tracklist_text": SIDE_A.replace("0:20", "0:35")}).json()["job"]
    server.recorder.wait(60)
    was = rip_after_find_tracks(server, rip)
    played(server, tmp_path, "b.wav", T.up(2), *T.side(music_secs=30), speed=4)
    server.post("/api/record", json={"job": rip})
    recorded(server.recorder, 3)
    server.post("/api/record/discard")
    server.recorder.wait(30)
    now = server.get(f"/api/jobs/{rip}").json()
    assert {k: v for k, v in now.items() if k != "updated"} == {k: v for k, v in was.items() if k != "updated"}
    assert [f.name for f in server.inbox.iterdir()] == [was["recordings"][0]["name"]]


def test_side_b_started_again_keeps_side_a(server, tmp_path, trash):
    """What was recorded up to where the needle was dropped on side B is the rip's recording, the whole of it goes to the
    Trash, and ID tracks waits for side B to be recorded again."""
    a = (T.up(3), *T.side(music_secs=35), T.groove(25, seed=9), T.up(8))
    played(server, tmp_path, "both.wav", *a, *T.side(music_secs=30), speed=30)
    rip = server.post("/api/record", json={"tracklist_text": FOUR}).json()["job"]
    recorded(server.recorder, len(T.take(*a)) / T.SR + 14, 60)
    first, second = server.recorder.status()["drops"]
    assert server.post("/api/record/side-again", json={"at": first["at"]}).status_code == 400       # (no side before it)
    r = server.post("/api/record/side-again", json={"at": second["at"]})
    assert r.status_code == 200 and r.json()["phase"] == "stopping", r.text
    status = server.recorder.wait(60)
    assert status["error"] is None and status["result"]["next_side"] and status["result"]["problem"] is None
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "recorded" and job["tracklist"] and len(job["recordings"]) == 1
    kept = Path(job["recording"])
    assert kept.suffix == ".flac" and audio.probe(kept)["duration"] == pytest.approx(second["at"] - 0.5, abs=0.01)
    assert server.app.state.jobs.get(rip).recordings[0].drops == [first]
    (whole,) = in_folder(trash)
    assert whole.endswith("(whole).wav") and audio.probe(trash / whole)["duration"] > second["at"] + 5
    assert in_folder(server.inbox) == [kept.name]                                                    # nothing left hidden
    # Side B again: both are ID'd.
    played(server, tmp_path, "b.wav", T.up(2), *T.side(music_secs=30), T.groove(4))
    server.post("/api/record", json={"job": rip})
    server.recorder.wait(60)
    job = rip_after_find_tracks(server, rip)
    assert job["status"] == "review", job["error"]
    assert [t["title"] for t in server.get(f"/api/jobs/{rip}/plan").json()["tracks"]] == ["First", "Second", "Third", "Fourth"]


def test_leadertape_stopping_while_the_next_side_records_keeps_both(server, tmp_path):  # noqa: F811
    """What was recorded of it is the rip's second recording, and the rip's as it was, with that waiting."""
    played(server, tmp_path, "a.wav", T.up(3), *T.side(music_secs=35), T.groove(4))
    rip = server.post("/api/record", json={"tracklist_text": SIDE_A.replace("0:20", "0:35")}).json()["job"]
    server.recorder.wait(60)
    rip_after_find_tracks(server, rip)
    played(server, tmp_path, "b.wav", T.up(2), *T.side(music_secs=30), speed=4)
    server.post("/api/record", json={"job": rip})
    recorded(server.recorder, 6)
    server.recorder.proc.kill()                                  # (as a crash of the recorder: its take is settled at once)
    server.recorder.wait(60)
    job = server.get(f"/api/jobs/{rip}").json()
    assert job["status"] == "review" and job["recordings_changed"] and "stopped unexpectedly" in job["take_problem"]
    assert len(job["recordings"]) == 2 and 2 < job["recordings"][1]["length"] < 40 and job["recordings"][1]["ours"]
    saved = json.loads((tmp_path / "home" / "jobs" / rip / "job.json").read_text())
    assert saved["before_take"] is None
