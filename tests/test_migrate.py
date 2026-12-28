"""Saved rips and settings keep opening: each saved format version since the first release's has a frozen example in
tests/fixtures/. And a Leadertape that meets what a newer one saved, or a rip from before the first release, says so,
and leaves it as it is."""

import ast
import contextlib
import dataclasses
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leadertape import LeadertapeError, folders, paths
from leadertape.rip import migrate
from leadertape.rip.plan import Plan
from leadertape.server.app import create_app
from leadertape.server.job import Job

from conftest import offline, stop_jobs

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "TEST-token"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def test_the_first_releases_plan_loads():
    plan = Plan.from_dict(fixture("plan-v3.json"))
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[1].track is not None and plan.to_dict()["version"] == migrate.PLAN_VERSION
    assert plan.options.output.formats == ["aiff", "mp3"] and plan.options.output.archive
    # Saved again, it's the current format and loads the same.
    again = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again.to_dict() == plan.to_dict()


def test_upgrades_run_in_order(monkeypatch):
    monkeypatch.setattr(migrate, "PLAN_VERSION", 3)
    monkeypatch.setattr(migrate, "PLAN", {1: lambda d: {**d, "a": 1}, 2: lambda d: {**d, "b": d["a"] + 1}})
    assert migrate.upgrade({"version": 1}, 3, migrate.PLAN, "plan") == {"version": 3, "a": 1, "b": 2}


def test_newer_and_broken_formats_are_refused():
    with pytest.raises(migrate.Newer, match="^This plan was saved by a newer version of Leadertape. Update Leadertape "
                                            "to open it.$"):
        migrate.upgrade({"version": 99}, 1, {}, "plan")
    with pytest.raises(migrate.Older, match="^This rip was saved before Leadertape 0.5.0, the first release, so this "
                                            "version can't open it. Leadertape 1.2.0 still can.$"):
        migrate.upgrade({"version": 2}, 8, migrate.PLAN, "rip", 3)
    with pytest.raises(LeadertapeError, match="No upgrade"):
        migrate.upgrade({"version": 1}, 2, {}, "plan")
    with pytest.raises(LeadertapeError, match="unknown version"):
        migrate.upgrade({"version": "x"}, 1, {}, "plan")


def test_the_current_version_has_a_fixture():
    """Bumping a version means adding its upgrade and a fixture of the new format."""
    assert (FIXTURES / f"plan-v{migrate.PLAN_VERSION}.json").exists()
    assert (FIXTURES / f"job-v{migrate.JOB_VERSION}.json").exists()
    assert (FIXTURES / f"settings-v{migrate.SETTINGS_VERSION}.json").exists()
    assert set(migrate.PLAN) == set(range(migrate.PLAN_OLDEST, migrate.PLAN_VERSION))
    assert set(migrate.JOB) == set(range(migrate.JOB_OLDEST, migrate.JOB_VERSION))
    assert set(migrate.SETTINGS) == set(range(1, migrate.SETTINGS_VERSION))


def test_the_oldest_formats_read_are_the_first_releases():
    """0.5.0 wrote plan 3 and job 7: there's a fixture of every version since, and none from before."""
    assert (migrate.PLAN_OLDEST, migrate.JOB_OLDEST) == (3, 7)
    assert [f.name for f in fixtures("plan")] == [f"plan-v{n}.json" for n in range(3, migrate.PLAN_VERSION + 1)]
    assert [f.name for f in fixtures("job")] == [f"job-v{n}.json" for n in range(7, migrate.JOB_VERSION + 1)]


def test_places_are_moved_for_tests(tmp_path):
    for place in (paths.home(), paths.cache(), paths.env_file()):
        assert paths.CHECKOUT not in place.parents and "Library" not in place.parts, place


def test_a_rip_waiting_for_its_release_info_loads_as_saved():
    d = {**fixture("job-v7.json"), "status": "recorded", "recorded_here": True}
    d["settings"]["output"] = {**d["settings"]["output"], "formats": ["flac"], "level": "as-recorded"}
    job = Job.from_dict(d)
    assert job.status == "recorded" and job.tracklist is None and job.recorded_here and job.length == 1234.5
    assert job.settings.output.formats == ["flac"] and job.settings.output.level == "as-recorded"


# --- the upgrades keep their own values --------------------------------------------------------------------------
#
# What an old plan becomes is written out here, value for value and word for word, not worked out from the cleanup as
# it is now: retuning a level, or wording a stage another way, must leave these as they are. If one fails after such
# a change, it's the upgrade that has to be put right, not the test.

def same(a, b) -> bool:
    """The same as JSON: 8 isn't 8.0, and the order of a document's keys doesn't matter."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def upgraded(d: dict, to: int = 8) -> dict:
    """`d` as plan version `to`: 8 for the upgrades up to it (version 9's own tests are below)."""
    return migrate.upgrade(d, to, migrate.PLAN, "rip", migrate.PLAN_OLDEST)


@pytest.mark.parametrize("name", ["plan-v3.json", "plan-v4.json"])
def test_a_plan_from_before_the_cleanup_changed_becomes_exactly_this(name):
    """The whole plan: its stages and its report's chain are these, what later versions added is empty or off, and
    everything else is as it was."""
    d = fixture(name)
    stages = [{"step": "declick", "engine": "targeted", "params": {"k": 20.0}},
              {"step": "decrackle", "engine": "crackle", "params": {"k": 7.0}},
              {"step": "derumble", "engine": "fir", "params": {"cutoff_hz": 20, "order": 8}},
              {"step": "dehiss", "engine": "hiss", "params": {"nr": 8.0}}]
    chain = ["declick (Leadertape: k 20.0)", "decrackle (Leadertape: k 7.0)",
             "derumble (Leadertape: cutoff_hz 20, order 8)", "dehiss (Leadertape: nr 8.0)",
             "noise profile learned from 0:01–0:03"]
    assert same(upgraded(fixture(name)), {
        **d, "version": 8, "stages": stages, "report": {**d["report"], "chain": chain}, "marks": [], "wow": [],
        "speed_readings": [], "options": {**d["options"], "fix_wow": False, "fix_speed": False, "speed": None}})


@pytest.mark.parametrize("db, k", [(24.0, 28.0), (20.0, 20.0), (16.0, 14.0),       # gentle, normal, strong
                                   (30.0, 28.0), (22.1, 28.0), (22.0, 28.0), (21.9, 20.0), (18.0, 20.0), (17.9, 14.0),
                                   (10.0, 14.0), (24, 28.0)])
def test_a_plan_from_before_the_new_declick_keeps_its_level(db, k):
    """Version 4's declick has levels of another kind (`k`): a plan set to declick keeps its level by name (the nearest,
    for a threshold that was none of them), and its report's chain line follows."""
    d = fixture("plan-v3.json")
    d["stages"][0]["params"] = {"threshold_db": db}
    d["report"]["chain"][0] = f"declick (Leadertape: threshold_db {db})"
    new = upgraded(d)
    assert same(new["stages"][0], {"step": "declick", "engine": "targeted", "params": {"k": k}})
    assert new["report"]["chain"][0] == f"declick (Leadertape: k {k})"
    plan = Plan.from_dict(d)
    assert plan.stages[0].params == {"k": k} and plan.report.chain == new["report"]["chain"]


@pytest.mark.parametrize("name", ["plan-v3.json", "plan-v4.json"])
@pytest.mark.parametrize("params, was, nr", [({"nr": 3.0, "gs": 8}, "nr 3.0, gs 8", 3.0),
                                             ({"nr": 6.0, "gs": 8}, "nr 6.0, gs 8", 6.0),
                                             ({"nr": 10, "gs": 8}, "nr 10, gs 8", 10.0),
                                             ({"nr": 12.0, "gs": 8}, "nr 12.0, gs 8", 12.0), ({"gs": 8}, "gs 8", 8.0)])
@pytest.mark.parametrize("gap", [True, False])
def test_a_plan_from_before_leadertapes_own_dehiss_keeps_its_db(name, params, was, nr, gap):
    """Version 5's dehiss is Leadertape's own with a stretch of groove noise to learn from, and ffmpeg's without, at
    the dB it had either way."""
    d = fixture(name)
    d["stages"][3]["params"] = params
    d["report"]["chain"][3] = f"dehiss (ffmpeg: {was})"
    if not gap:
        d["gap"] = None
    new = upgraded(d)
    assert same(new["stages"][3], {"step": "dehiss", "engine": "hiss", "params": {"nr": nr}} if gap else
                {"step": "dehiss", "engine": "ffmpeg", "params": {"nr": nr, "gs": 8}})
    assert new["report"]["chain"][3] == (f"dehiss (Leadertape: nr {nr})" if gap else f"dehiss (ffmpeg: nr {nr}, gs 8)")


def test_a_plan_with_no_cleanup_only_gets_what_was_added():
    d = {**fixture("plan-v3.json"), "stages": [], "gap": None}
    d["options"]["clean"], d["report"]["chain"] = None, []
    new = upgraded(d)
    assert new["stages"] == [] and new["report"] == d["report"]


def test_the_upgrades_take_nothing_from_the_engine():
    """migrate.py has its own copy of every value and word it writes: an import of clean, clicks or any other of
    Leadertape's modules, at its top or in one of its functions, would let a change there alter what an old rip
    becomes. (Its one import is the error every message to the person is raised as.)"""
    ours = set()
    for node in ast.walk(ast.parse(Path(migrate.__file__).read_text())):
        if isinstance(node, ast.Import):
            ours |= {a.name for a in node.names if a.name.split(".")[0] == "leadertape"}
        elif isinstance(node, ast.ImportFrom) and (node.level or node.module.split(".")[0] == "leadertape"):
            ours |= {f"{'.' * node.level}{node.module or ''}:{a.name}" for a in node.names}
    assert ours == {"..:LeadertapeError"}


def test_the_current_plan_fixture_loads_as_saved():
    d = fixture(f"plan-v{migrate.PLAN_VERSION}.json")
    plan = Plan.from_dict(d)
    assert [s.engine for s in plan.stages] == ["targeted", "crackle", "fir", "hiss"]
    assert plan.to_dict() == d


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
    assert now.time_map(0).wow == side and now.to_dict()["measured"]["sides"][0]["wow"] == fixture("plan-v7.json")["wow"][0]


def test_a_plan_from_before_the_speed_was_measured_has_no_readings_and_doesnt_correct_it():
    plan = Plan.from_dict(fixture("plan-v7.json"))
    assert plan.speed_readings == [] and not plan.options.fix_speed and plan.options.speed is None
    assert plan.time_map(0).speed == 1.0 and plan.speed_fix(0) is None       # (its wow, alone)
    now = Plan.from_dict(fixture("plan-v8.json"))
    (r,) = now.speed_readings
    assert r.side == "A" and r.fixable and r.span == (0.78, 109.22) and now.options.fix_speed
    assert now.time_map(0).speed == r.speed and now.time_map(0).wow == now.wow[0]    # one map, both corrected
    assert now.to_dict()["measured"]["sides"][0]["speed"] == fixture("plan-v8.json")["speed_readings"][0]


def test_a_rip_loads_as_saved():
    d = fixture("job-v7.json")
    job = Job.from_dict(dict(d))
    assert job.checksum == d["checksum"] and job.recording == d["recording"] and not job.ours


# --- version 9: ids, and the four parts --------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["reviewed-1.0.1.json", "reviewed-1.2.0.json"])
def test_a_rip_reviewed_in_an_older_leadertape_reads_as_it_did(name):
    """A rip as 1.0.1 and 1.2.0 saved it, ID'd and reviewed (a start, an end and a track change set by hand, tags,
    cleanup of two of the tracks, EQ, a click marked, checks dealt with), and what its page was told then: this
    Leadertape tells it the same of it, to the last digit, and does once it's saved it again."""
    from leadertape.server.views import summarise
    was = fixture(name)

    def told(plan: Plan) -> dict:
        page = json.loads(json.dumps(summarise(plan, "TEST", Path("/TEST/out")), default=sorted))
        for c in page["checks"]:                       # what a page is told now that it wasn't then
            assert c.pop("id") and {"release", "about"} <= set(c)
            del c["release"], c["about"]
            assert c.pop("fix") is None                # (what it measured of a fault wasn't kept)
        for t in page["tracks"]:
            assert t.pop("make") and t.pop("gap", None) is None and t.pop("split") is None
            assert t.pop("id") and t.pop("called") == str(t["position"] or t["number"] or t["index"] + 1)
            assert not t.pop("runs_on") and t.pop("can_run_on") in (True, False)
            assert not t.pop("split_off") and not t.pop("extra") and t.pop("joined") == [] and t.pop("can_join") in (True, False)
            which, of = t.pop("release_track"), next(r for r in page["releases"] if r["id"] == t["release"])
            assert which is None or "tracks" not in of or of["tracks"][which]["number"] == t["number"]
        for r in page["releases"]:
            r.pop("genre_ideas"), r.pop("tracks")
        del page["settings"]["levels"]
        assert page["settings"].pop("fixes") == []
        assert page.pop("kept") == []                  # (no make of it was stopped)
        (recording,) = page.pop("recordings")          # (it was of one, which is where it was on the one timeline)
        assert (recording["name"], recording["at"], recording["length"]) == (page["recording"], 0.0, page["duration"])
        assert page.pop("one_file") is None and page["settings"]["output"].pop("one_file") is False
        assert not page["arrangement"]["cuts"] and not page.pop("arrangement")["joined"]
        for k in ("wow", "speed"):
            for new in ("said", "fine"):
                page["settings"][k].pop(new)
        return page

    page = was["page"]
    # But for how far off the third track's length is: said in whole seconds now, without its two lengths again.
    old = "“Third” may be cut off: it stops abruptly and is 6.7 s shorter than the release (0:23 against 0:30)."
    new = "“Third”: stops abruptly, 7 s shorter than the release."
    (cut,), third = [c for c in page["checks"] if c["kind"] == "cut_off"], page["tracks"][2]
    assert cut["text"] == third["cut_off"] == old and third["checks"] == [old]
    cut["text"], third["cut_off"], third["checks"] = new, new, [new]
    if name == "reviewed-1.0.1.json":       # what its page was told that it isn't now (previews), or not yet, and its
        for t in page["tracks"]:            # declick, which plan version 4 changed: not this version's doing
            del t["found_by_preview"], t["has_preview"]
        page["marks"], page["chain"][0] = [], "declick (Leadertape: k 14.0)"
        page["settings"] |= {k: told(Plan.from_dict(was["plan"]))["settings"][k] for k in ("wow", "speed")}
    else:                                   # a wow that couldn't be measured says so, not that there's none
        page["settings"]["wow"]["why"] = ("The wow couldn't be measured on every side: there was too little held music to "
                                          "tell from, or the music's own pitch moves got in the way.")
    plan = Plan.from_dict(was["plan"])
    now = told(plan)
    assert now == page
    assert told(Plan.from_dict(json.loads(json.dumps(plan.to_dict())))) == now
    # What was dealt with stays so, though it's found again: the change after the first track, and where the last ends.
    first, *_, last = plan.items
    assert {f"cut_off:{last.id}", f"cut_off:{first.id}"} <= plan.report.settled
    assert any(i.startswith("split:") for i in plan.report.settled)


def test_version_9_keeps_what_was_set_by_hand_by_id():
    """Every place-keyed thing of version 8, written out as version 9 has it."""
    d = fixture("plan-v8.json")
    d["overrides"] = {"0": 63.123456789012345}
    d["items"][1] |= {"trim_in": 64.00000000000001, "trim_out": 100.1, "tags": {"title": "Second (Edit)"}}
    d["options"]["start"], d["options"]["clean"]["tracks"] = 0.1, [2]
    d["report"]["settled"] = [["cut_off", 1], ["split", 0], ["tracklist", 0], ["not_found", 0]]
    d["releases"]["TEST Artist — TEST EP"]["art_file"] = "/TEST/cover.png"
    d["marks"] = [{"at": 20.0, "search": [19.9, 20.1], "found": None, "version": 1}]
    new = upgraded(d, 9)
    assert list(new) == ["measured", "decided", "derived", "made", "version"]
    first, second = "TEST Artist — TEST EP | First", "TEST Artist — TEST EP | Second"
    decided = new["decided"]
    assert decided["splits"] == {first: 63.123456789012345}                    # (as it was, to the last digit)
    assert decided["trims"] == {second: {"start": 64.00000000000001, "end": 100.1}}
    assert decided["tags"] == {second: {"title": "Second (Edit)"}} and decided["marks"] == d["marks"]
    assert decided["options"] == {k: v for k, v in d["options"].items() if k not in ("audio", "clean")} | {
        "clean": {**d["options"]["clean"], "tracks": [second]}}
    assert decided["releases"] == {"TEST Artist — TEST EP": {"art_file": "/TEST/cover.png"}}
    assert decided["settled"] == [f"cut_off:{second}", "split:63.600", f"tracklist:{first}:recorded",
                                  f"tracklist:{first}:release"]
    assert new["derived"]["segments"] == {first: d["items"][0]["segment"], second: d["items"][1]["segment"]}
    assert [t["id"] for t in new["measured"]["tracks"]] == [first, second]
    assert new["measured"]["recordings"] == [{
        "path": d["recording"], "checksum": d["checksum"], "length": 111.0, "sample_rate": 48000, "channels": 2,
        "bits": None, "codec": "", "at": 0.0, "named": "TEST recording.aif"}]
    (side,) = new["measured"]["sides"]
    assert (side["wow"], side["speed"], side["id"]) == (d["wow"][0], d["speed_readings"][0], "A")
    assert [t["side"] for t in new["measured"]["tracks"]] == ["A", "A"]
    assert "/TEST/cache" not in json.dumps(new)


def test_version_10_has_which_tracks_are_left_out_and_says_a_length_once():
    """A plan saved before a track could be left out has every one ticked. A check on a track's length says how far off it
    is in whole seconds, as its row has the two lengths; nothing else about it changes, its id least of all. Its
    recording's samples' checksum isn't known, and what was wrong with the setup can't be fixed in its files."""
    d = fixture("plan-v9.json")
    first, second = (t["id"] for t in d["measured"]["tracks"])
    segments = d["derived"]["segments"]
    segments[first] |= {"cut_start": 1.0, "cut_end": 387.9, "reference": 314.1}
    segments[second] |= {"cut_start": 400.0, "cut_end": 500.0, "reference": 119.5}
    check = {"kind": "cut_off", "at": None, "about": "", "release": None, "made": False}
    d["derived"]["cut_off"] = [
        {"place": 0, "id": f"cut_off:{first}", "track": first, **check, "text":
         "“First” is 72.8 s longer than the release (6:27 against 5:14); it may include part of another track."},
        {"place": 1, "id": f"cut_off:{second}", "track": second, **check, "text":
         "“Second” may be cut off: it stops abruptly and is 19.5 s shorter than the release (1:40 against 2:00)."}]
    was = json.loads(json.dumps(d))
    new = upgraded(d, 10)
    [recording] = was["measured"]["recordings"]
    for m in was["decided"]["marks"]:
        m["recording"] = recording["checksum"]                                 # (a rip can have several: it was the one's)
    assert new["decided"] == {**was["decided"], "runs_on": {}, "make": {}, "cuts": [], "joined": [], "which": {},
                              "options": {**was["decided"]["options"], "fixes": [],
                                          "output": {**was["decided"]["options"]["output"], "one_file": False}}}
    assert new["derived"].pop("order") == [[first], [second]]                  # (none split, and none joined)
    assert [c.pop("text") for c in new["derived"]["checks"]] == [
        "“First”: 72 s longer than the release.", "“Second”: stops abruptly, 19 s shorter than the release."]
    for c in was["derived"]["cut_off"]:
        del c["text"]
    was["derived"]["checks"] = was["derived"].pop("cut_off")                   # (there's another kind that's derived)
    was["derived"]["cleaning"] = [{k: was["derived"].pop(k) for k in ("stages", "gap", "noise")}]     # (each recording's)
    for seg in was["derived"]["segments"].values():
        seg["runs_on"] = False                                                 # (whether the music does isn't known)
    was["measured"]["recordings"][0]["samples"] = None
    was["measured"]["faults"] = []
    was["measured"]["recorded"] = None                                         # (when it was made is known to the day)
    for t in was["measured"]["tracks"]:
        t["change"] = t["split"] = None                                        # (every record was a release, with no splits)
    assert new["derived"] == was["derived"] and new["measured"] == was["measured"] and new["made"] == was["made"]
    plan = Plan.from_dict(fixture("plan-v9.json"))
    assert [it.make for it in plan.items] == [True, True]
    plan.set_make(1, False)
    saved = json.loads(json.dumps(plan.to_dict()))
    assert saved["decided"]["make"] == {second: False}
    assert [it.make for it in Plan.from_dict(saved).items] == [True, False]


def test_an_edit_that_fits_no_track_lands_on_none():
    """A damaged plan, with edits of tracks and track changes it hasn't got: it opens, without them, and those that do
    fit are kept."""
    d = fixture("plan-v8.json")
    d["overrides"] = {"0": 63.4, "1": 90.0, "7": 12.0, "-1": 3.0}
    d["report"]["settled"] = [["cut_off", 9], ["split", 1], ["split", 5], ["cut_off", -1], ["cut_off", 0]]
    d["options"]["clean"]["tracks"] = [2, 8]
    plan = Plan.from_dict(d)
    first, second = plan.items
    assert plan.overrides == {first.id: 63.4} and plan.report.settled == {f"cut_off:{first.id}"}
    assert plan.options.clean.tracks == {2} and first.trim_in is second.trim_in is None
    d["options"]["clean"]["tracks"] = [8]                   # none of the tracks there are: still none, not all of them
    plan = Plan.from_dict(json.loads(json.dumps(Plan.from_dict(d).to_dict())))
    assert plan.options.clean.tracks and not plan.options.clean.tracks & {1, 2}


def test_tracks_and_checks_alike_are_told_apart():
    """Version 8 kept a line once however many tracks it was true of, with the first of them. Two tracks of one title,
    both perhaps cut off, both with the change after them to check: each check is its own track's."""
    d = fixture("plan-v8.json")
    release = d["releases"]["TEST Artist — TEST EP"]
    for t, it in zip(release["tracks"], d["items"]):
        t["title"] = it["title"] = "Untitled"
    third = json.loads(json.dumps(d["items"][1]))
    d["items"][1]["segment"]["split_after"] = {"time": 110.0, "level": -70.0}
    d["items"].append({**third, "track": None})
    cut, doubt = "“Untitled” may be cut off: TEST.", "Check the change from “Untitled” to “Untitled” at 1:03: TEST."
    d["report"] |= {"warnings": [cut, "“Untitled” may be cut off: TEST, another."], "uncertain": [doubt],
                    "cut_off": {"0": cut, "1": "“Untitled” may be cut off: TEST, another."}, "split_doubts": {"0": doubt},
                    "checks": {cut: {"kind": "cut_off", "track": 1, "made": False, "at": None},
                               "“Untitled” may be cut off: TEST, another.": {"kind": "cut_off", "track": 1, "made": False,
                                                                            "at": None},
                               doubt: {"kind": "split", "track": 0, "made": False, "at": None}}}
    plan = Plan.from_dict(d)
    one, two, off = (it.id for it in plan.items)
    assert (one, two, off) == ("TEST Artist — TEST EP | Untitled", "TEST Artist — TEST EP | Untitled (2)",
                               "TEST Artist — TEST EP | Untitled (not on it)")
    assert [(c.kind, c.track) for c in plan.to_check()] == [("split", one), ("cut_off", one), ("cut_off", two)]
    assert len({c.id for c in plan.report.checks}) == 3
    plan.dismiss(f"cut_off:{two}")
    assert [(c.kind, c.track) for c in plan.to_check()] == [("split", one), ("cut_off", one)]


def test_a_check_about_one_of_two_releases_of_a_name_is_its_own():
    """A release that's in the tracklist twice said the same thing twice: each is about its own."""
    d = fixture("plan-v8.json")
    key = "TEST Artist — TEST EP"
    d["releases"][f"{key} ·"] = json.loads(json.dumps(d["releases"][key]))
    d["items"][1]["release_id"] = d["items"][1]["track"]["release_id"] = f"{key} ·"
    genre = "No genre for TEST Artist – TEST EP: set one under Edit release info, or add a Genre: line."
    d["report"] |= {"warnings": [genre, genre], "checks": {genre: {"kind": "release", "track": None, "made": False,
                                                                 "at": None}}}
    plan = Plan.from_dict(d)
    assert [c.release for c in plan.to_check()] == [key, f"{key} ·"]
    plan.set_tags(1, genre="Techno")
    assert [c.release for c in plan.to_check()] == [key]


def test_a_makes_own_checks_are_told_from_the_plans():
    """The plan's result had the plan's checks too: they're the same ones, by id, and what the make raised is its own."""
    d = fixture("plan-v8.json")
    genre = "No genre for TEST Artist – TEST EP: set one under Edit release info, or add a Genre: line."
    cover = "No cover found for TEST EP: choose one under Edit release info."
    said = {genre: {"kind": "release", "track": None, "made": False, "at": None}}
    d["report"] |= {"warnings": [genre], "checks": said}
    d["result"] = {**d["report"], "warnings": [genre, cover],
                   "checks": {**said, cover: {"kind": "art", "track": None, "made": True, "at": None}}}
    plan = Plan.from_dict(d)
    assert [(c.text, c.release) for c in plan.to_check()] == [(genre, "TEST Artist — TEST EP"),
                                                             (cover, "TEST Artist — TEST EP")]
    plan.set_cover("TEST Artist — TEST EP", Path("/TEST/cover.png"))
    assert [c.text for c in plan.to_check()] == [genre]
    plan.set_tags(0, genre="Techno")
    assert plan.to_check() == [] and plan.result.warnings == []


def test_version_8_of_a_rip_is_of_a_list_of_recordings():
    """Version 7's one recording, with its checksum and length, is a list of one; a rip with no take yet has none. What
    the page is told of it is as it was."""
    d = fixture("job-v7.json")
    new = migrate.upgrade(d, 8, migrate.JOB, "rip", migrate.JOB_OLDEST)
    assert new["recordings"] == [{"path": d["recording"], "checksum": d["checksum"], "length": 1234.5,
                                  "sample_rate": None, "at": 0.0}]
    assert not {"recording", "checksum", "length", "screenshot"} & set(new) and new["unread"] is None
    kept = set(d) - {"recording", "checksum", "length", "screenshot", "version"}
    assert {k: new[k] for k in kept} == {k: d[k] for k in kept}
    waiting = {**d, "status": "new", "recording": None, "checksum": None, "length": None, "screenshot": "TEST.png"}
    job = Job.from_dict(waiting)
    assert job.recordings == [] and (job.recording, job.checksum, job.length, job.unread) == (None, None, None, "TEST.png")


def test_version_9_of_a_rip_has_its_recordings_samples_checksum():
    """Not known for a rip from before it was kept, nor what the recorder heard of the needle; with nothing to say of its
    file, no splits set while it recorded, and its tracks weren't ID'd again; no next side of it was being recorded, and
    whether Leadertape wrote its recording is the recording's; all else is as it was."""
    d = {**fixture("job-v8.json"), "ours": True}
    new = migrate.upgrade(d, 9, migrate.JOB, "rip", migrate.JOB_OLDEST)
    was = {k: v for k, v in d.items() if k not in ("ours", "recorded_here")}
    assert new == {**was, "version": 9, "again": None, "before_take": None, "settings": {
        **d["settings"], "output": {**d["settings"]["output"], "one_file": False}}, "recordings": [{
            **d["recordings"][0], "samples": None, "note": None, "drops": None, "splits": [], "ours": True, "recorded_here": False}]}
    job = Job.from_dict(d)
    assert (job.recordings[0].samples, job.recording_note) == (None, None)
    waiting = migrate.upgrade({**d, "recordings": []}, 9, migrate.JOB, "rip", migrate.JOB_OLDEST)
    assert waiting["recordings"] == []


def test_the_page_is_told_of_a_rip_what_it_was(tmp_path):
    """The API's rip has its recording, checksum, length and screenshot as version 7 kept them, and that one in its list."""
    d = fixture("job-v7.json")
    put_rip(tmp_path / "home", "OLD-1", d)
    with server(tmp_path) as c:
        page = c.get("/api/jobs/OLD-1").json()
    assert {k: page[k] for k in d if k not in ("id", "version", "settings")} == {
        k: v for k, v in d.items() if k not in ("id", "version", "settings")}
    assert [r["path"] for r in page["recordings"]] == [d["recording"]] and "unread" not in page
    assert not page["recordings_changed"] and not page["next_side"]


# --- each direction, for rips and for settings ------------------------------------------------------------------
#
# A newer Leadertape opens what any older one saved; an older one that meets what a newer one saved says so and
# leaves it as it is, rather than guessing at it (docs/mac-app.md, “Rips and settings across versions”: "Old rips open
# in new versions, always", back to the first release's). The words the person reads are written out here, so changing
# them is seen to.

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
    assert "match" not in saved["measured"]["tracks"][0]
    assert "clip_url" not in next(iter(saved["measured"]["releases"].values()))["tracks"][0]
    assert next(iter(plan.releases.values())).source == "apple"
    assert [(c.text, c.kind, c.track) for c in plan.to_check()] == [(no_match, "not_found", plan.items[1].id)]
    assert d["report"]["warnings"][1] in plan.notes()
    # The page gets them as they were, for "No match" and "No preview".
    from leadertape.server.views import summarise
    page = summarise(plan, "OLD", tmp_path)
    assert [(c["text"], c["kind"]) for c in page["checks"]] == [(no_match, "not_found")]
    assert d["report"]["warnings"][1] in page["notes"]


# A rip's folder of each version, as that version left it: its job.json, and its plan once its tracks were ID'd
# (with the plan its files were made from, once they were).
OLD_RIPS = {"OLD-0": ("job-v7.json", None, "recorded"), "OLD-3": ("job-v7.json", "plan-v3.json", "review"),
            "OLD-33": ("job-v7.json", "plan-v3.json", "done"), "OLD-4": ("job-v7.json", "plan-v4.json", "review"),
            "OLD-5": ("job-v7.json", "plan-v5.json", "review"), "OLD-6": ("job-v7.json", "plan-v6.json", "done"),
            "OLD-7": ("job-v7.json", "plan-v7.json", "review"), "OLD-8": ("job-v7.json", "plan-v8.json", "review"),
            "OLD-9": ("job-v8.json", "plan-v9.json", "review"), "OLD-10": ("job-v9.json", "plan-v10.json", "review")}
SAID = "This rip was saved by a newer version of Leadertape. Update Leadertape to open it."


def of(job: dict) -> dict:
    """`job` with the "recording" given for it, where its version keeps it: in its list of recordings, since 8 (and whether
    it's `ours`, since 9)."""
    if not isinstance(job.get("version"), int) or job["version"] < 8 or "recording" not in job:
        return job
    return {**{k: v for k, v in job.items() if k != "recording"},
            "recordings": [{**job["recordings"][0], "path": job["recording"],
                            **({"ours": job.get("ours", False)} if job["version"] >= 9 else {})}]}


def put_rip(home: Path, rip: str, job: dict, plan: dict | None = None, made: bool = False) -> Path:
    folder = home / "jobs" / rip
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({**of(job), "id": rip}, indent=1))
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
    assert {job for job, _, _ in OLD_RIPS.values()} == {f.name for f in fixtures("job")}         # (a new one goes here)
    assert {plan for _, plan, _ in OLD_RIPS.values() if plan} == {f.name for f in fixtures("plan")}
    for rip, (job, plan, status) in OLD_RIPS.items():
        put_rip(tmp_path / "home", rip, {**fixture(job), "status": status}, plan and fixture(plan),
                made=status == "done")
    with server(tmp_path) as c:
        now = c.get("/api/activity").json()
        assert now["rips"] == len(OLD_RIPS) and now["left_alone"] == []
        assert {r["id"] for r in now["recent"]} | {r["id"] for r in c.get("/api/jobs").json()} == set(OLD_RIPS)
        for rip, (_, plan, _) in OLD_RIPS.items():
            r = c.get(f"/api/jobs/{rip}")
            assert r.status_code == 200 and r.json()["version"] == migrate.JOB_VERSION, (rip, r.text)
            r = c.get(f"/api/jobs/{rip}/plan")
            assert r.status_code == (200 if plan else 404), (rip, r.text)
            if plan:
                # (Those of versions 9 and 10 are reviewed: in 10's, the first is split in two, and the second, which the
                # release doesn't have after all, joined to what was split off it.)
                titles = {"plan-v9.json": ["First (Edit)", "Second"], "plan-v10.json": ["First (Edit)", "1b"]}
                assert [t["title"] for t in r.json()["tracks"]] == titles.get(plan, ["First", "Second"])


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


TOO_OLD = ("This rip was saved before Leadertape 0.5.0, the first release, so this version can't open it. Leadertape "
           "1.2.0 still can.")


def older(d: dict, version: int | None) -> dict:
    """`d` as a Leadertape from before the first release saved it: an earlier version, or (None) none written."""
    return {k: v for k, v in {**d, "version": version}.items() if v is not None or k != "version"}


@pytest.mark.parametrize("version", [None, 1, 5, 6])
def test_a_rip_from_before_the_first_release_is_left_as_it_is(tmp_path, version):
    """A rip from before 0.5.0 (its job.json): Leadertape starts all the same, lists the others, says under the title
    bar that it leaves it out, and why, and won't open it or change it. Nothing in its folder changes, even for one
    left running."""
    home = tmp_path / "home"
    put_rip(home, "NOW-1", fixture("job-v7.json"), fixture("plan-v8.json"))
    folder = put_rip(home, "OLDER-1", older({**fixture("job-v7.json"), "status": "analysing"}, version),
                     older(fixture("plan-v3.json"), 2), made=True)
    before = contents(folder)
    with server(tmp_path) as c:
        now = c.get("/api/activity?rip=OLDER-1").json()
        assert now["rips"] == 1 and [r["id"] for r in now["recent"]] == ["NOW-1"] and now["open"] is None
        assert now["left_alone"] == ["A rip was saved before Leadertape 0.5.0, the first release, so this version "
                                     "leaves it out. Leadertape 1.2.0 can still open it."]
        assert [j["id"] for j in c.get("/api/jobs").json()] == ["NOW-1"]
        for method, url, body in (("GET", "", None), ("GET", "/plan", None), ("GET", "/report", None),
                                  ("GET", "/events", None), ("GET", "/tracklist", None), ("DELETE", "", None),
                                  ("POST", "/render", None), ("POST", "/retry", None), ("POST", "/cancel", None),
                                  ("POST", "/seen", None), ("POST", "/find", None), ("POST", "/again", None),
                                  ("PUT", "/tracklist", {"text": "TEST"}), ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/OLDER-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, TOO_OLD), (method, url)
        put_rip(home, "OLDER-2", older(fixture("job-v7.json"), version))
        assert c.get("/api/activity").json()["left_alone"] == [
            "2 rips were saved before Leadertape 0.5.0, the first release, so this version leaves them out. Leadertape "
            "1.2.0 can still open them."]
    assert contents(folder) == before


@pytest.mark.parametrize("version", [None, 1, 2])
def test_a_rips_plan_from_before_the_first_release_is_left_as_it_is(tmp_path, version):
    """A rip whose job.json was saved since, but not its plan: it's listed; its plan, and so its review, its edits and
    its make, say why they can't be had, and change nothing."""
    recording = tmp_path / "TEST side A.wav"
    recording.write_bytes(b"TEST")
    job = {**fixture("job-v7.json"), "status": "review", "recording": str(recording)}
    folder = put_rip(tmp_path / "home", "NOW-1", job, older(fixture("plan-v3.json"), version), made=True)
    before = contents(folder)
    with server(tmp_path) as c:
        now = c.get("/api/activity").json()
        assert now["rips"] == 1 and now["left_alone"] == []
        assert c.get("/api/jobs/NOW-1").json()["status"] == "review"
        for method, url, body in (("GET", "/plan", None), ("GET", "/report", None), ("POST", "/render", None),
                                  ("PATCH", "/plan", {"dismiss": ["TEST"]})):
            r = c.request(method, f"/api/jobs/NOW-1{url}", json=body)
            assert (r.status_code, r.json()["detail"]) == (400, TOO_OLD), (method, url)
    assert contents(folder) == before


def test_the_plan_files_were_made_from_before_the_first_release_is_left_as_it_is(tmp_path, monkeypatch):
    """A rip from before the first release, edited since, has a plan of now and the one its files were made from as it
    was. Its review opens; its report says why it can't be had; finding its moved recording leaves that plan alone;
    and making the files again keeps it beside the new one."""
    monkeypatch.setattr("leadertape.rip.recording_cache.recording_checksum", lambda p: "TEST checksum")
    job = {**fixture("job-v7.json"), "status": "done", "recording": str(tmp_path / "gone.wav"),
           "checksum": "TEST checksum"}
    folder = put_rip(tmp_path / "home", "NOW-1", job, fixture("plan-v8.json"))
    made = folder / "plan-made.json"
    made.write_text(json.dumps(older(fixture("plan-v3.json"), 2), indent=1))
    before = made.read_bytes()
    with server(tmp_path) as c:
        assert c.get("/api/jobs/NOW-1/plan").status_code == 200
        r = c.get("/api/jobs/NOW-1/report/data")
        assert (r.status_code, r.json()["detail"]) == (400, TOO_OLD)
        jobs, moved = c.app.state.jobs, recording_in(tmp_path)
        jobs.locate("NOW-1", moved)
        assert jobs.get("NOW-1").recording == str(moved) and jobs.plan("NOW-1").recording == moved
        assert made.read_bytes() == before
        jobs.write_plan(jobs.plan("NOW-1"), made)
        assert jobs.made_plan("NOW-1").recording == moved
    assert (folder / "plan-made (unreadable).json").read_bytes() == before


def test_a_recording_a_rip_from_before_the_first_release_uses_stays_when_another_is_deleted(tmp_path, monkeypatch):
    """Deleting a rip puts the recording Leadertape wrote for it in the Trash, unless another rip uses it. One from
    before the first release may name its recording by its name alone: one of that name stays."""
    trashed = []
    monkeypatch.setattr("leadertape.inputs.trash", lambda p: trashed.append(p) or (
        shutil.rmtree(p) if p.is_dir() else p.unlink()))
    first = recording_in(tmp_path)
    second = first.with_name("TEST side B.wav")
    second.write_bytes(b"TEST")
    home = tmp_path / "home"
    for rip, recording in (("NOW-1", first), ("NOW-2", second)):
        put_rip(home, rip, {**fixture("job-v7.json"), "recording": str(recording), "ours": True})
    put_rip(home, "OLDER-1", older({**fixture("job-v7.json"), "recording": first.name}, 5))
    with server(tmp_path) as c:
        assert c.delete("/api/jobs/NOW-1").status_code == 200
        assert first.is_file() and trashed == [home / "jobs" / "NOW-1"]
        assert c.delete("/api/jobs/NOW-2").status_code == 200
        assert first.is_file() and trashed[1:] == [second, home / "jobs" / "NOW-2"]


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
    last, with every setting) reads as it always did, and is saved again as this version, with all it had.
    Recordings stay WAVs, as they were, until the person chooses."""
    from leadertape.server import schemas
    kept = in_tmp(tmp_path, fixture(name))
    assert "version" not in kept
    path = settings_file(tmp_path, kept)
    with server(tmp_path, chosen=True) as c:
        s = c.get("/api/settings").json()
        read = schemas.Defaults(**kept, keep_as="wav").model_dump()     # as it was read before it had a version
        mine = {"output", "recordings_folder", "files_folder"}         # (the page is told more of these)
        assert {k: s[k] for k in read if k not in mine} == {k: v for k, v in read.items() if k not in mine}
        assert s["output"] == {**s["output"], **read["output"]}
        assert s["recordings_folder"] == kept.get("recordings_folder", str(paths.recordings()))
        assert s["files_folder"] == kept.get("files_folder", str(paths.files()))
        assert c.get("/api/activity").json()["left_alone"] == []
        assert c.put("/api/settings", json={"loud_target": -12}).status_code == 200
    saved = json.loads(path.read_text())
    assert saved == {**schemas.Defaults(**kept, keep_as="wav").model_dump(), "loud_target": -12, "version": migrate.SETTINGS_VERSION}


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
    return json.dumps(of({**fixture(f"job-v{migrate.JOB_VERSION}.json"), "id": rip, "status": "review",
                          "recording": str(recording)}), indent=1)


def cut_short(text: str) -> str:
    """`text` as a write cut short might leave it: some way past the recording's line."""
    return text[:text.index("\n", text.index('"path"')) + 20]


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
    plan = fixture(f"plan-v{migrate.PLAN_VERSION}.json")
    plan["measured"]["recordings"][0]["path"] = str(recording)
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


def test_where_an_older_rip_that_cant_be_read_has_its_recording_is_told_too(tmp_path):
    """The same of one whose files are as 1.2.0 wrote them."""
    from leadertape.server.left_alone import recording_of
    text = json.dumps({**fixture("job-v7.json"), "recording": "/TEST/a “side”.wav"}, indent=1)
    folder = put_rip(tmp_path, "OLD-1", {}, {**fixture("plan-v8.json"), "recording": "/TEST/b.wav"})
    (folder / "job.json").write_text(text[:text.index("screenshot")])
    assert recording_of(folder) == Path("/TEST/a “side”.wav")
    (folder / "job.json").write_text("")
    assert recording_of(folder) == Path("/TEST/b.wav")


def test_folders_that_arent_rips_are_passed_over_without_a_word(tmp_path, monkeypatch):
    """Not every folder in the rips' folder is a rip's: one of the person's, one with no job.json (a rip whose first
    save didn't finish: only job.json.tmp), a file, or a rip just put in the Trash, gone between being listed and
    read. Nothing's said of those."""
    from leadertape.server.left_alone import recording_of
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
    assert recording_of(home / "jobs" / "TEST-2") is None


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
    third = first.with_name("TEST side C.wav")
    third.write_bytes(b"TEST")
    for rip, recording in (("NOW-1", first), ("NOW-2", second), ("NOW-3", third)):
        put_rip(home, rip, {**fixture(f"job-v{migrate.JOB_VERSION}.json"), "recording": str(recording), "ours": True})
    broken = home / "jobs" / "BROKEN-1"
    broken.mkdir()
    (broken / "job.json").write_text("")                                   # (nothing says which it uses)
    with server(tmp_path) as c:
        assert c.delete("/api/jobs/NOW-1").status_code == 200
        assert first.is_file() and trashed == [home / "jobs" / "NOW-1"]
        (broken / "job.json").write_text(cut_short(job_text(first)))     # (cut in its list: it could have another)
        assert c.delete("/api/jobs/NOW-3").status_code == 200
        assert third.is_file() and trashed[1:] == [home / "jobs" / "NOW-3"]
        text = job_text(first)
        (broken / "job.json").write_text(text[:text.index('"unread"')])  # (it names the first, and no other: the second goes)
        assert c.delete("/api/jobs/NOW-2").status_code == 200
        assert first.is_file() and not second.exists() and trashed[2:] == [second, home / "jobs" / "NOW-2"]


def test_a_plan_from_before_marked_clicks_has_none():
    """Version 6 keeps the clicks marked by hand. A version 5 plan reads with none, and cleans as it did."""
    plan = Plan.from_dict(fixture("plan-v5.json"))
    assert plan.marks == [] and plan.to_dict()["version"] == migrate.PLAN_VERSION and plan.marked() == []
