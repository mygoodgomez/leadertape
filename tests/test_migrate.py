"""Saved rips keep opening: each saved format version has a frozen example in tests/fixtures/."""

import json
from pathlib import Path

import pytest

from leadertape import LeadertapeError, migrate, paths
from leadertape.plan import Plan
from leadertape.server.jobs import Job

FIXTURES = Path(__file__).parent / "fixtures"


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
    with pytest.raises(LeadertapeError, match="newer Leadertape"):
        migrate.upgrade({"version": 99}, 1, {}, "plan")
    with pytest.raises(LeadertapeError, match="No upgrade"):
        migrate.upgrade({"version": 1}, 2, {}, "plan")
    with pytest.raises(LeadertapeError, match="unknown version"):
        migrate.upgrade({"version": "x"}, 1, {}, "plan")


def test_the_current_version_has_a_fixture():
    """Bumping a version means adding its upgrade and a fixture of the new format."""
    assert (FIXTURES / f"plan-v{migrate.PLAN_VERSION}.json").exists()
    assert (FIXTURES / f"job-v{migrate.JOB_VERSION}.json").exists()
    assert set(migrate.PLAN) == set(range(1, migrate.PLAN_VERSION))
    assert set(migrate.JOB) == set(range(1, migrate.JOB_VERSION))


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


def test_a_plan_set_to_plugin_decrackle_uses_leadertapes_own():
    """Before 3, decrackle was a decrackle plugin (or ffmpeg's stand-in, folded into dehiss), with a backend to choose."""
    d = fixture("plan-v2.json")
    d["options"]["clean"] = {"derumble": False, "declick": None, "decrackle": "strong", "dehiss": 6.0,
                             "mono_bass": None, "backend": "auto", "tracks": [2]}
    d["stages"] = [{"step": "decrackle", "engine": "plugin",
                    "params": {"vst3": "/Library/Audio/Plug-Ins/VST3/Decrackle.vst3", "quality": "High",
                               "strength": 5.0}},
                   {"step": "dehiss", "engine": "ffmpeg", "params": {"nr": 6.0, "gs": 8}}]
    d["gap"] = [1.0, 3.0]
    d["report"]["chain"] = ["decrackle (a decrackle plugin: quality High, strength 5.0)", "dehiss (ffmpeg: nr 6.0, gs 8)",
                            "noise profile learned from 0:01–0:03", "cleaned tracks: 2"]
    plan = Plan.from_dict(d)
    assert [(s.step, s.engine) for s in plan.stages] == [("decrackle", "crackle"), ("dehiss", "ffmpeg")]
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


def test_the_current_plan_fixture_loads_as_saved():
    d = fixture(f"plan-v{migrate.PLAN_VERSION}.json")
    plan = Plan.from_dict(d)
    assert [s.engine for s in plan.stages] == ["targeted", "crackle", "fir", "ffmpeg"]
    assert plan.to_dict()["stages"] == d["stages"] and plan.report.chain == d["report"]["chain"]


def test_a_rip_from_before_its_checksum_was_kept_has_none():
    """Version 7 keeps the recording's checksum on the rip, for "Locate…". An older rip has none (its plan's is
    used, once its tracks are ID'd); a current one loads as saved."""
    job = Job.from_dict(fixture("job-v6.json"))
    assert job.checksum is None and job.version == migrate.JOB_VERSION
    d = fixture("job-v7.json")
    job = Job.from_dict(dict(d))
    assert job.checksum == d["checksum"] and job.recording == d["recording"] and not job.ours
