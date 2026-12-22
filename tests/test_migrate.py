"""Saved rips and settings keep opening: each saved format version has a frozen example in tests/fixtures/. And
an older Leadertape that meets what a newer one saved says so, and leaves it as it is."""

import contextlib
import dataclasses
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import LeadertapeError, folders, migrate, paths
from leadertape.plan import Plan
from leadertape.server.app import create_app
from leadertape.server.jobs import Job

from conftest import offline, stop_jobs

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "TEST-token"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def test_every_plan_version_loads():
    plan = Plan.from_dict(fixture("plan-v1.json"))
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[1].track is not None and plan.version == migrate.PLAN_VERSION
    # Saved again, it's the current format and loads the same.
    again = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again.to_dict() == plan.to_dict()


def test_every_job_version_loads():
    d = fixture("job-v1.json")
    assert "version" not in d and "claude" in d["settings"]     # saved before versions existed, with Claude
    job = Job.from_dict(d)
    assert job.status == "review" and job.version == migrate.JOB_VERSION and not hasattr(job.settings, "claude")
    job = Job.from_dict(fixture("job-v2.json"))
    assert job.version == migrate.JOB_VERSION and job.settings.clean


def test_a_rip_edited_after_its_files_were_made_is_done():
    """Up to version 4, an edit put a made rip back to review; now it stays made, so those go back to done (and
    open to their review). One whose files were never made still waits on the person."""
    d = {**fixture("job-v4.json"), "status": "review", "stage": "render", "out_dir": "/TEST/Vinyl Rips 2026-12-06"}
    job = Job.from_dict(d)
    assert job.status == "done" and job.made_seen
    assert Job.from_dict({**d, "stage": "analyse", "out_dir": None}).status == "review"
    assert Job.from_dict({**d, "status": "cancelled"}).status == "cancelled"
    assert Job.from_dict(fixture("job-v5.json")).status == "done"


def test_a_job_from_before_the_folders_has_its_recordings_whole_path():
    """Up to version 5 a recording was a name in the to-process folder, where Leadertape had put it."""
    d = fixture("job-v5.json")
    job = Job.from_dict(d)
    assert job.recording == str(paths.to_process() / d["recording"]) and job.ours
    assert Job.from_dict({**d, "recording": None}).recording is None               # waiting for its take
    d = fixture("job-v6.json")
    assert Job.from_dict(d).recording == d["recording"] and Job.from_dict({**d, "ours": False}).ours is False


def test_upgrades_run_in_order(monkeypatch):
    monkeypatch.setattr(migrate, "PLAN_VERSION", 3)
    monkeypatch.setattr(migrate, "PLAN", {1: lambda d: {**d, "a": 1}, 2: lambda d: {**d, "b": d["a"] + 1}})
    assert migrate.upgrade({"version": 1}, 3, migrate.PLAN, "plan") == {"version": 3, "a": 1, "b": 2}


def test_newer_and_broken_formats_are_refused():
    with pytest.raises(migrate.Newer, match="^This plan was saved by a newer version of Leadertape. Update Leadertape "
                                            "to open it.$"):
        migrate.upgrade({"version": 99}, 1, {}, "plan")
    with pytest.raises(LeadertapeError, match="No upgrade"):
        migrate.upgrade({"version": 1}, 2, {}, "plan")
    with pytest.raises(LeadertapeError, match="unknown version"):
        migrate.upgrade({"version": "x"}, 1, {}, "plan")


def test_the_current_version_has_a_fixture():
    """Bumping a version means adding its upgrade and a fixture of the new format."""
    assert (FIXTURES / f"plan-v{migrate.PLAN_VERSION}.json").exists()
    assert (FIXTURES / f"job-v{migrate.JOB_VERSION}.json").exists()
    assert (FIXTURES / f"settings-v{migrate.SETTINGS_VERSION}.json").exists()
    assert set(migrate.PLAN) == set(range(1, migrate.PLAN_VERSION))
    assert set(migrate.JOB) == set(range(1, migrate.JOB_VERSION))
    assert set(migrate.SETTINGS) == set(range(1, migrate.SETTINGS_VERSION))


def test_places_are_moved_for_tests(tmp_path):
    for place in (paths.home(), paths.cache(), paths.env_file()):
        assert paths.CHECKOUT not in place.parents and "Library" not in place.parts, place


def test_a_plan_from_before_formats_makes_mp3s():
    d = fixture("plan-v1.json")
    assert "output" not in d["options"]
    d["items"][0]["file"] = "/somewhere/TEST Artist - First.mp3"
    plan = Plan.from_dict(d)
    assert plan.options.output.formats == ["mp3"] and plan.options.output.level == "peak"
    assert plan.items[0].files == {"mp3": Path("/somewhere/TEST Artist - First.mp3")}
    assert plan.items[0].file == Path("/somewhere/TEST Artist - First.mp3") and plan.items[1].files == {}
    v2 = Plan.from_dict(fixture("plan-v2.json"))
    assert v2.options.output.formats == ["aiff", "mp3"] and v2.options.output.archive


def test_a_job_from_before_formats_makes_mp3s():
    job = Job.from_dict(fixture("job-v2.json"))
    assert job.settings.output.formats == ["mp3"] and job.files_word == "MP3s"
    job = Job.from_dict(fixture("job-v3.json"))
    assert job.settings.output.formats == ["flac"] and job.settings.output.level == "as-recorded"


def test_a_rip_from_before_takes_were_its_own_was_not_recorded_here():
    job = Job.from_dict(fixture("job-v3.json"))
    assert not job.recorded_here and job.length is None and job.take_problem is None
    job = Job.from_dict(fixture("job-v4.json"))
    assert job.status == "recorded" and job.tracklist is None and job.recorded_here and job.length == 1234.5


def test_a_plan_set_to_a_plugins_decrackle_uses_leadertapes_own():
    """Before 3, decrackle was a plugin (or ffmpeg's stand-in, folded into dehiss), with a backend to choose."""
    d = fixture("plan-v2.json")
    d["options"]["clean"] = {"derumble": False, "declick": None, "decrackle": "strong", "dehiss": 6.0,
                             "mono_bass": None, "backend": "auto", "tracks": [2]}
    d["stages"] = [{"step": "decrackle", "engine": "plugin",
                    "params": {"vst3": "/Library/Audio/Plug-Ins/VST3/Decrackler.vst3", "quality": "High",
                               "strength": 5.0}},
                   {"step": "dehiss", "engine": "ffmpeg", "params": {"nr": 6.0, "gs": 8}}]
    d["gap"] = [1.0, 3.0]
    d["report"]["chain"] = ["decrackle (Decrackler: quality High, strength 5.0)", "dehiss (ffmpeg: nr 6.0, gs 8)",
                            "noise profile learned from 0:01–0:03", "cleaned tracks: 2"]
    plan = Plan.from_dict(d)
    assert [(s.step, s.engine) for s in plan.stages] == [("decrackle", "crackle"), ("dehiss", "hiss")]
    assert plan.options.clean.decrackle == "strong" and plan.options.clean.tracks == {2}
    assert plan.gap == (1.0, 3.0)
    assert plan.report.chain[0].startswith("decrackle (Leadertape") and plan.report.chain[2:] == [
        "noise profile learned from 0:01–0:03", "cleaned tracks: 2"]

    # The stand-in alone needed a noise profile; Leadertape's decrackle doesn't.
    d["options"]["clean"] = {"decrackle": "gentle", "backend": "ffmpeg"}
    d["stages"] = [{"step": "decrackle", "engine": "ffmpeg", "params": {"nr": 4, "gs": 8}}]
    d["report"]["chain"] = ["decrackle (ffmpeg: nr 4, gs 8)", "noise profile learned from 0:01–0:03"]
    d["report"]["cleanup_notes"] = ["ffmpeg has no real decrackler, so gentle surface-noise reduction (afftdn) "
                                    "stood in for one."]
    plan = Plan.from_dict(d)
    assert [s.engine for s in plan.stages] == ["crackle"] and plan.gap is None
    assert len(plan.report.chain) == 1 and plan.report.cleanup_notes == []


@pytest.mark.parametrize("db, level", [(24.0, "gentle"), (20.0, "normal"), (16.0, "strong")])
def test_a_plan_from_before_the_new_declick_keeps_its_level(db, level):
    """Version 4's declick has levels of another kind (`k`): a plan set to declick keeps its level by name, and its
    report's chain line follows."""
    from leadertape import clicks
    d = fixture("plan-v3.json")
    d["stages"] = [{**s, "params": {"threshold_db": db}} if s["step"] == "declick" else s for s in d["stages"]]
    d["report"]["chain"] = [f"declick (Leadertape: threshold_db {db})" if line.startswith("declick (") else line
                            for line in d["report"]["chain"]]
    plan = Plan.from_dict(d)
    stage = next(s for s in plan.stages if s.step == "declick")
    assert stage.params == {"k": clicks.LEVELS[level]}
    assert f"declick (Leadertape: k {clicks.LEVELS[level]})" in plan.report.chain
    assert not any("threshold_db" in line for line in plan.report.chain)


def test_the_current_plan_fixture_loads_as_saved():
    d = fixture(f"plan-v{migrate.PLAN_VERSION}.json")
    plan = Plan.from_dict(d)
    assert [s.engine for s in plan.stages] == ["targeted", "crackle", "fir", "hiss"]
    assert plan.to_dict()["stages"] == d["stages"] and plan.report.chain == d["report"]["chain"]


def test_a_plan_from_before_leadertapes_own_dehiss_uses_it():
    """Version 5's dehiss is Leadertape's own, learned from the plan's stretch of groove noise: a plan set to
    dehiss moves to it, at the dB it had, and its report's chain line follows. One with no stretch keeps afftdn,
    with its built-in profile."""
    d = fixture("plan-v4.json")
    plan = Plan.from_dict(d)
    assert plan.stages[-1].engine == "hiss" and plan.stages[-1].params == {"nr": 8.0} and plan.gap == (1.0, 3.0)
    assert "dehiss (Leadertape: nr 8.0)" in plan.report.chain and "noise profile learned from 0:01–0:03" in plan.report.chain
    assert not any(line.startswith("dehiss (ffmpeg") for line in plan.report.chain)
    d["gap"] = None
    d["stages"][-1]["params"]["nr"] = 6.0
    d["report"]["chain"] = [line.replace("nr 8.0", "nr 6.0") for line in d["report"]["chain"]]
    plan = Plan.from_dict(d)
    assert plan.stages[-1].engine == "ffmpeg" and plan.stages[-1].params == {"nr": 6.0, "gs": 8}
    assert "dehiss (ffmpeg: nr 6.0, gs 8)" in plan.report.chain


def test_a_plan_from_before_the_wow_was_measured_has_no_readings_and_doesnt_correct_it():
    for name in ("plan-v3.json", "plan-v4.json", "plan-v6.json"):
        plan = Plan.from_dict(fixture(name))
        assert plan.wow == [] and not plan.options.fix_wow and plan.time_map(0) is None
    now = Plan.from_dict(fixture("plan-v7.json"))
    (side,) = now.wow
    assert side.side == "A" and side.fixable and now.options.fix_wow
    assert now.time_map(0).wow == side and now.to_dict()["wow"] == fixture("plan-v7.json")["wow"]


def test_a_plan_from_before_the_speed_was_measured_has_no_readings_and_doesnt_correct_it():
    plan = Plan.from_dict(fixture("plan-v7.json"))
    assert plan.speed_readings == [] and not plan.options.fix_speed and plan.options.speed is None
    assert plan.time_map(0).speed == 1.0 and plan.speed_fix(0) is None       # (its wow, alone)
    now = Plan.from_dict(fixture("plan-v8.json"))
    (r,) = now.speed_readings
    assert r.side == "A" and r.fixable and r.span == (0.78, 109.22) and now.options.fix_speed
    assert now.time_map(0).speed == r.speed and now.time_map(0).wow == now.wow[0]    # one map, both corrected
    assert now.to_dict()["speed_readings"] == fixture("plan-v8.json")["speed_readings"]


def test_a_rip_from_before_its_checksum_was_kept_has_none():
    """Version 7 keeps the recording's checksum on the rip, for "Locate…". An older rip has none (its plan's is
    used, once its tracks are ID'd); a current one loads as saved."""
    job = Job.from_dict(fixture("job-v6.json"))
    assert job.checksum is None and job.version == migrate.JOB_VERSION
    d = fixture("job-v7.json")
    job = Job.from_dict(dict(d))
    assert job.checksum == d["checksum"] and job.recording == d["recording"] and not job.ours


# --- each direction, for rips and for settings ------------------------------------------------------------------
#
# A newer Leadertape opens what any older one saved; an older one that meets what a newer one saved says so and
# leaves it as it is, rather than guessing at it (docs/mac-app.md, “Rips and settings across versions”: "Old rips open
# in new versions, always"). The words the person reads are written out here, so changing them is seen to.

def fixtures(kind: str) -> list[Path]:
    """Every saved example of `kind` (job, plan, settings), oldest first."""
    return sorted(FIXTURES.glob(f"{kind}-v*.json"), key=lambda f: (int(re.match(r"[a-z]+-v(\d+)", f.stem)[1]), f.name))


@pytest.mark.parametrize("name", [f.name for f in fixtures("job")])
def test_every_saved_rip_loads_and_is_saved_as_this_version(name):
    job = Job.from_dict(fixture(name))
    saved = json.loads(json.dumps(dataclasses.asdict(job)))
    assert saved["version"] == migrate.JOB_VERSION and Job.from_dict(saved) == job


@pytest.mark.parametrize("name", [f.name for f in fixtures("plan")])
def test_every_saved_plan_loads_and_is_saved_as_this_version(name):
    plan = Plan.from_dict(fixture(name))
    saved = json.loads(json.dumps(plan.to_dict()))
    assert saved["version"] == migrate.PLAN_VERSION and Plan.from_dict(saved).to_dict() == saved


def test_a_plan_that_matched_previews_still_opens(tmp_path):
    """Before previews were removed, a plan kept where each track's preview was found (`match`), its preview's link
    (`clip_url`) and a release from Apple Music, with checks about them: "No match" (not_found) and "No preview"
    (preview). It opens as it was: what it kept about previews is let go, and its checks read as they did."""
    d = fixture("plan-v3.json")
    d["items"][0]["match"] = {"time": 1.2, "score": 0.83, "runner_up": 0.21}
    d["items"][1]["match"] = {"time": 52.0, "score": 0.31, "runner_up": 0.29}
    for t in next(iter(d["releases"].values()))["tracks"]:
        t["clip_url"] = "https://TEST.test/preview.m4a"
    next(iter(d["releases"].values()))["source"] = "apple"
    no_match = "“Second”'s preview wasn't found in the recording (score 0.31): check it's the right track."
    d["report"]["warnings"] = [no_match, "No preview audio for “First”, so its identity and order aren't checked."]
    d["report"]["checks"] = {no_match: {"kind": "not_found", "track": 1, "made": False, "at": None},
                             d["report"]["warnings"][1]: {"kind": "preview", "track": 0, "made": False, "at": None}}
    plan = Plan.from_dict(d)
    saved = plan.to_dict()
    assert "match" not in saved["items"][0] and "clip_url" not in next(iter(saved["releases"].values()))["tracks"][0]
    assert next(iter(plan.releases.values())).source == "apple"
    assert [(t, c.kind, c.track) for t, c in plan.to_check()] == [(no_match, "not_found", 1)]
    assert d["report"]["warnings"][1] in plan.notes()
    # The page gets them as they were, for "No match" and "No preview".
    from leadertape.server.views import summarise
    page = summarise(plan, "OLD", tmp_path)
    assert [(c["text"], c["kind"]) for c in page["checks"]] == [(no_match, "not_found")]
    assert d["report"]["warnings"][1] in page["notes"]


# A rip's folder of each version, as that version left it: its job.json, and its plan once its tracks were ID'd
# (with the plan its files were made from, once they were).
OLD_RIPS = {"OLD-1": ("job-v1.json", "plan-v1.json"), "OLD-2": ("job-v2.json", "plan-v2.json"),
            "OLD-3": ("job-v3.json", "plan-v2.json"), "OLD-4": ("job-v4.json", None),
            "OLD-5": ("job-v5.json", "plan-v2.json"), "OLD-6": ("job-v6.json", "plan-v3.json"),
            "OLD-7": ("job-v7.json", "plan-v3.json")}
SAID = "This rip was saved by a newer version of Leadertape. Update Leadertape to open it."


def put_rip(home: Path, rip: str, job: dict, plan: dict | None = None, made: bool = False) -> Path:
    folder = home / "jobs" / rip
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({**job, "id": rip}, indent=1))
    for name in ("plan.json", "plan-made.json") if made else ("plan.json",):
        if plan:
            (folder / name).write_text(json.dumps(plan, indent=1))
    return folder


def newer(d: dict) -> dict:
    """`d` as the next version could save it: a version this Leadertape doesn't know, with something new in it."""
    return {**d, "version": d["version"] + 1, "TEST_new_in_that_version": {"what": ["this one can't tell"]}}


def contents(folder: Path) -> dict:
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@contextlib.contextmanager
def server(tmp_path: Path, chosen: bool = False):
    """A server of the rips and settings in tmp_path/home. `chosen`: its folders are the ones Settings chooses, rather
    than given for the run (`leadertape serve --folder`, `--out`)."""
    given = (None, None) if chosen else (tmp_path / "inbox", tmp_path / "out")
    app = create_app(*given, home=tmp_path / "home", notify=False, token=TOKEN, services=lambda opts: offline())
    try:
        with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
            yield c
    finally:
        stop_jobs(app.state.jobs)


def test_a_rip_of_every_version_opens(tmp_path):
    assert sorted(job for job, _ in OLD_RIPS.values()) == [f.name for f in fixtures("job")]   # (a new one goes here)
    for rip, (job, plan) in OLD_RIPS.items():
        put_rip(tmp_path / "home", rip, fixture(job), plan and fixture(plan), made=fixture(job)["status"] == "done")
    with server(tmp_path) as c:
        now = c.get("/api/activity").json()
        assert now["rips"] == len(OLD_RIPS) and now["left_alone"] == []
        assert {r["id"] for r in now["recent"]} | {r["id"] for r in c.get("/api/jobs").json()} == set(OLD_RIPS)
        for rip, (job, plan) in OLD_RIPS.items():
            r = c.get(f"/api/jobs/{rip}")
            assert r.status_code == 200 and r.json()["version"] == migrate.JOB_VERSION, (rip, r.text)
            r = c.get(f"/api/jobs/{rip}/plan")
            assert r.status_code == (200 if plan else 404), (rip, r.text)
            if plan:
                assert [t["title"] for t in r.json()["tracks"]] == ["First", "Second"]


def test_an_older_leadertape_leaves_a_newer_rip_as_it_is(tmp_path):
    """A rip a newer Leadertape saved (its job.json): this one starts all the same, lists the others, says under the
    title bar that it leaves it out, and won't open it or change it. Nothing in its folder changes, even for one
    left running, which a rip of this one's own would be marked stopped for."""
    home = tmp_path / "home"
    put_rip(home, "NOW-1", fixture(f"job-v{migrate.JOB_VERSION}.json"), fixture(f"plan-v{migrate.PLAN_VERSION}.json"))
    running = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "status": "analysing"}
    folder = put_rip(home, "NEWER-1", newer(running), newer(fixture(f"plan-v{migrate.PLAN_VERSION}.json")))
    before = contents(folder)
    with server(tmp_path) as c:
        now = c.get("/api/activity?rip=NEWER-1").json()
        assert now["rips"] == 1 and [r["id"] for r in now["recent"]] == ["NOW-1"] and now["open"] is None
        assert now["left_alone"] == ["A rip was saved by a newer version of Leadertape, so this one leaves it out. "
                                     "Update Leadertape to open it."]
        assert [j["id"] for j in c.get("/api/jobs").json()] == ["NOW-1"]
        for method, url, body in (("GET", "", None), ("GET", "/plan", None), ("GET", "/report", None),
                                  ("GET", "/events", None), ("GET", "/tracklist", None), ("DELETE", "", None),
                                  ("POST", "/render", None), ("POST", "/retry", None), ("POST", "/cancel", None),
                                  ("POST", "/seen", None), ("POST", "/find", None), ("POST", "/again", None),
                                  ("PUT", "/tracklist", {"text": "TEST"}), ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/NEWER-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, SAID), (method, url)
        put_rip(home, "NEWER-2", newer(fixture(f"job-v{migrate.JOB_VERSION}.json")))
        assert c.get("/api/activity").json()["left_alone"] == [
            "2 rips were saved by a newer version of Leadertape, so this one leaves them out. Update Leadertape to "
            "open them."]
    assert contents(folder) == before


def test_an_older_leadertape_leaves_a_rips_newer_plan_as_it_is(tmp_path):
    """A rip whose tracks a newer Leadertape ID'd: its job.json is one this Leadertape reads, its plan isn't. It's
    listed; its plan, and so its review, its edits and its make, say why they can't be had, and change nothing."""
    recording = tmp_path / "TEST side A.wav"
    recording.write_bytes(b"TEST")
    job = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "status": "review", "recording": str(recording)}
    folder = put_rip(tmp_path / "home", "NOW-1", job, newer(fixture(f"plan-v{migrate.PLAN_VERSION}.json")), made=True)
    before = contents(folder)
    with server(tmp_path) as c:
        assert c.get("/api/activity").json()["rips"] == 1
        assert c.get("/api/jobs/NOW-1").json()["status"] == "review"
        for method, url, body in (("GET", "/plan", None), ("GET", "/report", None), ("POST", "/render", None),
                                  ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/NOW-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, SAID), (method, url)
    assert contents(folder) == before


def test_a_recording_a_newer_rip_may_use_stays_when_a_rip_of_it_is_deleted(tmp_path, monkeypatch):
    """Deleting a rip puts the recording Leadertape wrote for it in the Trash, unless another rip uses it. A rip a
    newer Leadertape saved might: this one can't tell, so the recording stays."""
    trashed = []
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: trashed.append(p) or (
        shutil.rmtree(p) if p.is_dir() else p.unlink()))
    recording = tmp_path / "inbox" / "TEST take.wav"
    recording.parent.mkdir()
    recording.write_bytes(b"TEST")
    job = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "recording": str(recording), "ours": True}
    home = tmp_path / "home"
    put_rip(home, "NOW-1", job)
    put_rip(home, "NOW-2", job)
    put_rip(home, "NEWER-1", newer(job))
    with server(tmp_path) as c:
        assert c.delete("/api/jobs/NOW-1").status_code == 200
        assert recording.is_file() and trashed == [home / "jobs" / "NOW-1"]
        shutil.rmtree(home / "jobs" / "NEWER-1")
        assert c.delete("/api/jobs/NOW-2").status_code == 200              # (the last rip of it: it goes)
        assert not recording.exists() and trashed[1:] == [recording, home / "jobs" / "NOW-2"]


def settings_file(tmp_path: Path, d: dict | str) -> Path:
    path = tmp_path / "home" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(d if isinstance(d, str) else json.dumps(d, indent=1))
    return path


def in_tmp(tmp_path: Path, d: dict) -> dict:
    """Settings `d`, their folders in the test's own."""
    return {**d, **{k: str(tmp_path / Path(d[k]).name) for k in ("recordings_folder", "files_folder") if d.get(k)}}


@pytest.mark.parametrize("name", [f.name for f in fixtures("settings")])
def test_settings_from_before_they_had_a_version_read_as_they_did(tmp_path, name):
    """Every settings.json Leadertape wrote before settings had a version (the first, with Claude's model; the
    last, with every setting) reads as it always did, and is saved again as this version, with all it had."""
    from leadertape.server import schemas
    kept = in_tmp(tmp_path, fixture(name))
    assert "version" not in kept
    path = settings_file(tmp_path, kept)
    with server(tmp_path, chosen=True) as c:
        s = c.get("/api/settings").json()
        read = schemas.Defaults(**kept).model_dump()                    # as it was read before it had a version
        mine = {"output", "recordings_folder", "files_folder"}         # (the page is told more of these)
        assert {k: s[k] for k in read if k not in mine} == {k: v for k, v in read.items() if k not in mine}
        assert s["output"] == {**s["output"], **read["output"]}
        assert s["recordings_folder"] == kept.get("recordings_folder", str(paths.recordings()))
        assert s["files_folder"] == kept.get("files_folder", str(paths.files()))
        assert c.get("/api/activity").json()["left_alone"] == []
        assert c.put("/api/settings", json={"loud_target": -12}).status_code == 200
    saved = json.loads(path.read_text())
    assert saved == {**schemas.Defaults(**kept).model_dump(), "loud_target": -12, "version": migrate.SETTINGS_VERSION}


NEWER_SETTINGS = ("Settings were saved by a newer version of Leadertape, so this one goes by its defaults and leaves "
                  "them as they are. Update Leadertape to use them.")


def test_an_older_leadertape_leaves_newer_settings_as_they_are(tmp_path):
    """Settings a newer Leadertape saved: this one goes by its defaults, says so under the title bar, and won't
    change them. (The Discogs token isn't in them: it can still be changed.)"""
    kept = newer({**in_tmp(tmp_path, fixture(f"settings-v{migrate.SETTINGS_VERSION}.json")),
                  "version": migrate.SETTINGS_VERSION})
    path = settings_file(tmp_path, kept)
    before = path.read_bytes()
    with server(tmp_path, chosen=True) as c:
        s = c.get("/api/settings").json()
        assert s["clean"] == "none" and not s["loud"] and s["recordings_folder"] == str(paths.recordings())
        assert s["output"]["formats"] == ["mp3"] and s["record_device"] is None
        assert c.get("/api/activity").json()["left_alone"] == [NEWER_SETTINGS]
        r = c.put("/api/settings", json={"clean": "light"})
        assert (r.status_code, r.json()["detail"]) == (
            400, "Settings were saved by a newer version of Leadertape, so this one can't change them. Update "
                 "Leadertape to change them.")
        assert c.put("/api/settings", json={"discogs_token": "TEST-token"}).json()["discogs_token_set"]
    assert path.read_bytes() == before and not list(path.parent.glob(".settings.json.*.tmp"))


UNREADABLE = {"cut short": '{\n "clean": "light",\n "loud": tr', "not settings": "[1, 2]",
              "a value that isn't one": '{"clean": "TEST no such cleanup", "loud": true}',
              "a version that isn't one": '{"version": "TEST", "clean": "light"}', "not text": b"\xff\xfe\x00"}


@pytest.mark.parametrize("kind", UNREADABLE)
def test_settings_that_cant_be_read_are_kept_and_said_to_be(tmp_path, kind):
    """Settings that can't be read aren't passed over without a word and then written over: Leadertape goes by its
    defaults, says so under the title bar, and keeps the file. A change in Settings starts new ones, with the old
    file kept beside them (and one kept before is kept too)."""
    path = tmp_path / "home" / "settings.json"
    path.parent.mkdir(parents=True)
    broken = UNREADABLE[kind]
    path.write_bytes(broken if isinstance(broken, bytes) else broken.encode())
    before = path.read_bytes()
    said = (f"Leadertape can't read its settings, so it goes by its defaults, and keeps the file "
            f"({folders.shown(path)}) as it is. Changing a setting starts new ones, with the old file kept beside "
            "them as “settings (unreadable).json”.")
    with server(tmp_path) as c:
        assert c.get("/api/settings").json()["clean"] == "none"
        assert c.get("/api/activity").json()["left_alone"] == [said]
        assert c.put("/api/settings", json={"discogs_token": "TEST-token"}).status_code == 200   # (not in them)
        assert path.read_bytes() == before
        assert c.put("/api/settings", json={"clean": "light"}).json()["clean"] == "light"
        assert path.with_name("settings (unreadable).json").read_bytes() == before
        assert json.loads(path.read_text())["clean"] == "light" and c.get("/api/activity").json()["left_alone"] == []
        path.write_text("TEST")                                                 # broken again
        s = c.put("/api/settings", json={"loud": True}).json()
        assert s["loud"] and s["clean"] == "none"                               # (the defaults, and the change)
    assert path.with_name("settings (unreadable).json").read_bytes() == before
    assert path.with_name("settings (unreadable 2).json").read_text() == "TEST"


def test_the_command_line_says_when_it_cant_go_by_the_settings(tmp_path, monkeypatch, capsys):
    """The command line reads only the two folders from Settings: from settings a newer Leadertape saved, or that
    can't be read, it reads neither (the default ones are used), and says so, once."""
    monkeypatch.setattr(folders, "_told", set(), raising=False)
    path = paths.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"recordings_folder": str(tmp_path / "TEST Recordings")}))
    assert folders.recordings().path == tmp_path / "TEST Recordings" and capsys.readouterr().err == ""
    path.write_text(json.dumps({"recordings_folder": str(tmp_path / "TEST Recordings"), "version": 99}))
    assert folders.recordings().path == paths.recordings() and folders.recordings().path == paths.recordings()
    assert capsys.readouterr().err == f"Note: {NEWER_SETTINGS}\n"
    path.write_text("TEST")
    assert folders.files().path == paths.files()
    assert capsys.readouterr().err == (f"Note: Leadertape can't read its settings ({folders.shown(path)}), so it goes "
                                       "by the default folders.\n")


# --- a rip that can't be read ------------------------------------------------------------------------------------
#
# A rip's job.json, or its plan, cut short, emptied, or not a rip's at all: kept as it is (never written over), and
# said to be, under the title bar, with where its recording is when that can be told, so it can be ripped again. A
# folder that isn't a rip's is passed over without a word, as before.

def recording_in(tmp_path: Path) -> Path:
    recording = tmp_path / "TEST Recordings" / "TEST side A.wav"
    recording.parent.mkdir(parents=True, exist_ok=True)
    recording.write_bytes(b"TEST")
    return recording


def job_text(recording: Path, rip: str = "BROKEN-1") -> str:
    """A job.json, as Leadertape writes one (a key to a line), of a rip of `recording`."""
    return json.dumps({**fixture(f"job-v{migrate.JOB_VERSION}.json"), "id": rip, "status": "review",
                       "recording": str(recording)}, indent=1)


def cut_short(text: str) -> str:
    """`text` as a write cut short might leave it: some way past the recording's line."""
    return text[:text.index("\n", text.index('"recording"')) + 20]


UNREADABLE_RIPS = {"empty": "", "cut short": None, "not JSON": "TEST not a rip", "not text": b"\xff\xfe\x00",
                   "not a rip's": "[1, 2]", "a rip's, but not all of it": '{"status": "review", "tracks": 3}',
                   "a version that isn't one": '{"version": "TEST", "id": "BROKEN-1", "created": "TEST"}',
                   "an id that isn't one": '{"id": 7, "created": "2026-12-13T12:00:00"}'}


def unreadable_rip_said(folder: Path, recording: Path | None, this: bool = False) -> str:
    said = (f"Leadertape can't read {'this rip' if this else 'a rip, so it leaves it out'}, and keeps its file "
            f"({folders.shown(folder / 'job.json')}) as it is.")
    return said + (f" Its recording, “{recording.name}”, is in {folders.shown(recording.parent)}: drop it on New rip "
                   "to rip it again." if recording else "")


@pytest.mark.parametrize("kind", UNREADABLE_RIPS)
def test_a_rip_that_cant_be_read_is_kept_and_said_to_be(tmp_path, kind):
    """A rip whose job.json can't be read isn't passed over without a word: it's left out of the list, said under
    the title bar, and kept as it is. Opened by its address, it says why it can't be; nothing done to it changes a
    byte in its folder. Where its recording is, if what's left of the file says, so it can be ripped again."""
    home = tmp_path / "home"
    recording = recording_in(tmp_path)
    put_rip(home, "NOW-1", fixture(f"job-v{migrate.JOB_VERSION}.json"))
    folder = home / "jobs" / "BROKEN-1"
    folder.mkdir()
    broken = UNREADABLE_RIPS[kind] if UNREADABLE_RIPS[kind] is not None else cut_short(job_text(recording))
    (folder / "job.json").write_bytes(broken if isinstance(broken, bytes) else broken.encode())
    before = contents(folder)
    told = recording if kind == "cut short" else None
    with server(tmp_path) as c:
        now = c.get("/api/activity?rip=BROKEN-1").json()
        assert now["rips"] == 1 and [r["id"] for r in now["recent"]] == ["NOW-1"] and now["open"] is None
        assert now["left_alone"] == [unreadable_rip_said(folder, told)]
        assert [j["id"] for j in c.get("/api/jobs").json()] == ["NOW-1"]
        for method, url, body in (("GET", "", None), ("GET", "/plan", None), ("GET", "/report", None),
                                  ("GET", "/events", None), ("GET", "/tracklist", None), ("DELETE", "", None),
                                  ("POST", "/render", None), ("POST", "/retry", None), ("POST", "/cancel", None),
                                  ("POST", "/seen", None), ("POST", "/find", None), ("POST", "/again", None),
                                  ("PUT", "/tracklist", {"text": "TEST"}), ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/BROKEN-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, unreadable_rip_said(folder, told, this=True)), (
                method, url)
        # A new rip of its recording can be started: nothing says it's a rip already.
        assert c.post("/api/jobs", json={"recording": str(recording)}).status_code == 200
        assert c.get("/api/activity").json()["left_alone"] == [unreadable_rip_said(folder, told)]
    assert contents(folder) == before


def test_where_a_rip_that_cant_be_read_has_its_recording_is_said_if_it_can_be_told(tmp_path):
    """Its recording, from its plan when job.json is empty, or from the line naming it in what's left of job.json.
    Not said once it's gone from there, nor when nothing names it."""
    home = tmp_path / "home"
    recording = recording_in(tmp_path)
    plan = {**fixture(f"plan-v{migrate.PLAN_VERSION}.json"), "recording": str(recording)}
    empty = put_rip(home, "BROKEN-1", {}, plan)
    (empty / "job.json").write_text("")
    named = home / "jobs" / "BROKEN-2"
    named.mkdir()
    (named / "job.json").write_text(cut_short(job_text(recording.with_name("TEST side B.wav"), "BROKEN-2")))
    recording.with_name("TEST side B.wav").write_bytes(b"TEST")
    with server(tmp_path) as c:
        assert c.get("/api/activity").json()["left_alone"] == [
            unreadable_rip_said(empty, recording), unreadable_rip_said(named, recording.with_name("TEST side B.wav"))]
        recording.unlink()
        assert c.get("/api/activity").json()["left_alone"][0] == unreadable_rip_said(empty, None)


def test_folders_that_arent_rips_are_passed_over_without_a_word(tmp_path, monkeypatch):
    """Not every folder in the rips' folder is a rip's: one of the person's, one with no job.json (a rip whose first
    save didn't finish: only job.json.tmp), a file, or a rip just put in the Trash, gone between being listed and
    read. Nothing's said of those."""
    from leadertape.server import jobs
    home = tmp_path / "home"
    put_rip(home, "NOW-1", fixture(f"job-v{migrate.JOB_VERSION}.json"))
    (home / "jobs" / "TEST a folder of the person's" / "TEST inside").mkdir(parents=True)
    (home / "jobs" / "TEST-2").mkdir()
    (home / "jobs" / "TEST-2" / "job.json.tmp").write_text('{"id": "TEST-2", "crea')
    (home / "jobs" / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
    (home / "jobs" / "job.json").write_text("TEST")
    listed = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda p: [*listed(p), p / "TEST-TRASHED"] if p.name == "jobs" else listed(p))
    with server(tmp_path) as c:
        now = c.get("/api/activity").json()
        assert now["rips"] == 1 and now["left_alone"] == []
        assert c.get("/api/jobs/TEST-2").status_code == 404
    assert jobs.recording_of(home / "jobs" / "TEST-2") is None


TRACKS_UNREADABLE = {"empty": "", "cut short": None, "not JSON": "TEST", "not a plan": '{"TEST": 1}',
                     "a version that isn't one": '{"version": "TEST"}'}


def tracks_said(path: Path, name: str | None = None) -> str:
    return (f"Leadertape can't read the tracks of “{name}”, so it can't open them, and keeps their file "
            f"({folders.shown(path)}) as it is." if name else
            "Leadertape can't read this rip's tracks, so it can't open them, and keeps their file "
            f"({folders.shown(path)}) as it is.")


@pytest.mark.parametrize("kind", TRACKS_UNREADABLE)
def test_a_rips_tracks_that_cant_be_read_are_kept_and_said_to_be(tmp_path, kind):
    """A rip whose plan.json can't be read is listed (its job.json can be), and its page and the title bar say its
    tracks can't be read, where asking for them met a server error before. Its review,
    its edits and its make say so too, and change nothing. (The plan its files were made from, the same.)"""
    recording = recording_in(tmp_path)
    job = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "status": "done", "recording": str(recording),
           "title": "TEST Artist – TEST Album"}
    folder = put_rip(tmp_path / "home", "NOW-1", job)
    good = json.dumps(fixture(f"plan-v{migrate.PLAN_VERSION}.json"), indent=1)
    broken = TRACKS_UNREADABLE[kind] if TRACKS_UNREADABLE[kind] is not None else good[:len(good) // 2]
    (folder / "plan.json").write_text(broken)
    (folder / "plan-made.json").write_text(good)
    before = contents(folder)
    with server(tmp_path) as c:
        now = c.get("/api/activity").json()
        assert now["rips"] == 1 and now["left_alone"] == [tracks_said(folder / "plan.json", "TEST Artist – TEST Album")]
        assert c.get("/api/jobs/NOW-1").json()["status"] == "done"
        for method, url, body in (("GET", "/plan", None), ("POST", "/render", None),
                                  ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/NOW-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, tracks_said(folder / "plan.json")), (method, url)
        assert contents(folder) == before
        (folder / "plan.json").write_text(good)
        (folder / "plan-made.json").write_text(broken)
        assert c.get("/api/activity").json()["left_alone"] == []
        r = c.get("/api/jobs/NOW-1/report")
        assert (r.status_code, r.json()["detail"]) == (400, tracks_said(folder / "plan-made.json"))


def test_a_plan_that_cant_be_read_is_kept_beside_a_new_one(tmp_path):
    """A plan is written over only once it's been read: where one is written without (ID'ing tracks, and the plan the
    files are made from), one there that can't be read is kept beside it first, as each one before it was."""
    with server(tmp_path) as c:
        jobs = c.app.state.jobs
        folder = tmp_path / "TEST rip"
        folder.mkdir()
        plan = Plan.from_dict(fixture(f"plan-v{migrate.PLAN_VERSION}.json"))
        jobs.write_plan(plan, folder / "plan-made.json")                         # (none there)
        made = (folder / "plan-made.json").read_bytes()
        jobs.write_plan(plan, folder / "plan-made.json")                         # (one there that's read: replaced)
        assert sorted(p.name for p in folder.iterdir()) == ["plan-made.json"]
        for broken in ('{"items": [', b"\xff"):
            (folder / "plan-made.json").write_bytes(broken if isinstance(broken, bytes) else broken.encode())
            jobs.write_plan(plan, folder / "plan-made.json")
            assert (folder / "plan-made.json").read_bytes() == made
    assert (folder / "plan-made (unreadable).json").read_text() == '{"items": ['
    assert (folder / "plan-made (unreadable 2).json").read_bytes() == b"\xff"


def test_a_rip_and_its_plan_are_written_all_at_once(tmp_path, monkeypatch):
    """job.json and the plans are written to a file beside them, which then takes their place: a write cut short (the
    engine stopped, the Mac's power gone) leaves them as they were, never half-written."""
    from leadertape.server.jobs import MADE
    recording = recording_in(tmp_path)
    job = {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "status": "review", "recording": str(recording)}
    folder = put_rip(tmp_path / "home", "NOW-1", job, fixture(f"plan-v{migrate.PLAN_VERSION}.json"), made=True)
    with server(tmp_path) as c:
        jobs = c.app.state.jobs
        before = contents(folder)
        write = Path.write_text

        def cut_off(path, text, *args, **kwargs):              # half of it written, then the engine stops
            write(path, text[:len(text) // 2], *args, **kwargs)
            raise OSError("TEST stopped")

        monkeypatch.setattr(Path, "write_text", cut_off)
        for save in (lambda: jobs.save(jobs.get("NOW-1")), lambda: jobs.edit("NOW-1", lambda plan: None),
                     lambda: jobs.write_plan(jobs.plan("NOW-1"), folder / MADE)):
            with pytest.raises(OSError, match="TEST stopped"):
                save()
        monkeypatch.setattr(Path, "write_text", write)
        assert {p: b for p, b in contents(folder).items() if p.suffix == ".json"} == {
            p: b for p, b in before.items() if p.suffix == ".json"}
        assert c.get("/api/activity").json()["left_alone"] == []


def test_a_recording_a_rip_that_cant_be_read_may_use_stays_when_a_rip_of_it_is_deleted(tmp_path, monkeypatch):
    """Deleting a rip puts the recording Leadertape wrote for it in the Trash, unless another rip uses it. One whose
    job.json can't be read might: unless what's left of it names another recording, the recording stays."""
    trashed = []
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: trashed.append(p) or (
        shutil.rmtree(p) if p.is_dir() else p.unlink()))
    first, second = recording_in(tmp_path), recording_in(tmp_path).with_name("TEST side B.wav")
    second.write_bytes(b"TEST")
    home = tmp_path / "home"
    for rip, recording in (("NOW-1", first), ("NOW-2", second)):
        put_rip(home, rip, {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "recording": str(recording), "ours": True})
    broken = home / "jobs" / "BROKEN-1"
    broken.mkdir()
    (broken / "job.json").write_text("")                                   # (nothing says which it uses)
    with server(tmp_path) as c:
        assert c.delete("/api/jobs/NOW-1").status_code == 200
        assert first.is_file() and trashed == [home / "jobs" / "NOW-1"]
        (broken / "job.json").write_text(cut_short(job_text(first)))     # (it names the first: the second goes)
        assert c.delete("/api/jobs/NOW-2").status_code == 200
        assert first.is_file() and not second.exists() and trashed[1:] == [second, home / "jobs" / "NOW-2"]


def test_a_plan_from_before_marked_clicks_has_none():
    """Version 6 keeps the clicks marked by hand. A version 5 plan reads with none, and cleans as it did."""
    plan = Plan.from_dict(fixture("plan-v5.json"))
    assert plan.marks == [] and plan.version == migrate.PLAN_VERSION and plan.marked() == []
