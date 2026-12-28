"""What the page is told about a plan (server/views.py), called directly on a saved plan: no server."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from leadertape.rip.plan import Plan
from leadertape.server import schemas, views
from leadertape.sound import track_edges

SAVED = Path(__file__).parent / "fixtures" / "plan-v8.json"


@pytest.fixture
def plan():
    """A saved plan of two tracks, its files not made."""
    return Plan.from_dict(json.loads(SAVED.read_text()))


def test_the_views_need_no_server():
    """They can be imported with no FastAPI, and none of the server's own modules that use it."""
    code = ("import sys, leadertape.server.views\n"
            "print([m for m in ('fastapi', 'starlette', 'uvicorn', 'leadertape.server.app') if m in sys.modules])")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.stdout.strip() == "[]", r.stderr


def test_a_plan_as_the_page_shows_it(plan, tmp_path):
    page = views.summarise(plan, "TEST-rip", tmp_path)
    schemas.Plan.model_validate(page)                   # the shape /api/jobs/{id}/plan answers with
    assert page["recording"] == "TEST recording.aif" and not page["made"]
    assert [(t["index"], t["title"], t["file"]) for t in page["tracks"]] == [
        (i, it.out_title, None) for i, it in enumerate(plan.items)]
    assert page["cleanup"] == views.plain_cleanup(plan)
    assert [t["split_after"] for t in page["tracks"]] == [views.split_info(plan, 0), None]
    # Where the first file goes is in the folder files go in now, not the one the plan was saved with.
    assert Path(page["first_file"]).is_relative_to(tmp_path)


def test_a_track_left_out_and_a_release_with_no_genre(plan, tmp_path):
    page = views.summarise(plan, "TEST-rip", tmp_path)
    assert [t["make"] for t in page["tracks"]] == [True, True] and "First" in page["first_file"]
    (release,) = plan.releases.values()
    release.genre, release.style_hints = "", ["Electronic", "Experimental", "Deep House", "Dub Techno", "Leftfield"]
    plan.set_make(0, False)
    page = views.summarise(plan, "TEST-rip", tmp_path)
    schemas.Plan.model_validate(page)
    assert [t["make"] for t in page["tracks"]] == [False, True] and "Second" in page["first_file"]
    assert page["releases"][0]["genre_ideas"] == ["House", "Techno", "Experimental"]
    release.genre = "Techno"
    assert views.summarise(plan, "TEST-rip", tmp_path)["releases"][0]["genre_ideas"] == []


def test_the_split_after_a_track(plan):
    split = views.split_info(plan, 0)
    assert split["time"] == 63.5 and not split["flagged"] and split["doubt"] is None and not split["moved"]
    assert split["candidates"] == [42.66, 58.74, 61.4]          # the others it could go to, in order
    plan.report.doubt(plan.items[0].id, 63.5, "TEST doubt")
    plan.overrides[plan.items[0].id] = 63.5
    split = views.split_info(plan, 0)
    assert split["flagged"] and split["doubt"] == "TEST doubt" and split["moved"]
    assert views.split_info(plan, 1) is None                    # nothing after the last


def test_the_cleanup_in_words(plan):
    assert views.plain_cleanup(plan) == [
        "Click repair (normal)", "Crackle repair (gentle)", "Rumble filter (below 20 Hz)", "Hiss reduction (8 dB)",
        "Off-centre wow corrected on side A", "The turntable's speed corrected (+0.42%)"]
    plan.stages, plan.options.clean, plan.options.fix_wow, plan.options.fix_speed = [], None, False, False
    assert views.plain_cleanup(plan) == []


def test_made_files_of_the_same_name_are_told_apart(plan, tmp_path):
    """By the folder each is in, as the page names them."""
    first, second = tmp_path / "TEST EP" / "TEST.mp3", tmp_path / "TEST LP" / "TEST.mp3"
    plan.items[0].files, plan.items[1].files = {"mp3": first}, {"mp3": second}
    assert views.made_files(plan) == {"TEST.mp3": (0, first), "TEST LP › TEST.mp3": (1, second)}


def test_the_places_to_listen(plan, monkeypatch):
    """The intro, then the quietest and the loudest 20 s of the music, never of the gap between the tracks."""
    db = np.full(int(plan.info["duration"] * track_edges.FPS), -20.0)
    second = plan.items[1].segment.music_start
    db[int(61 * track_edges.FPS):int(second * track_edges.FPS)] = -80           # the gap: quieter than any music
    db[int(10 * track_edges.FPS):int(30 * track_edges.FPS)] = -40
    db[int((second + 10) * track_edges.FPS):int((second + 30) * track_edges.FPS)] = -5
    monkeypatch.setattr(Plan, "level_db", lambda self: db)
    spots = {s["label"]: s for s in views.listening_spots(plan)}
    assert list(spots) == ["The intro", "The quietest passage", "The loudest part"]
    assert spots["The intro"]["start"] == 0
    assert spots["The quietest passage"]["start"] == pytest.approx(10, abs=0.1)
    assert spots["The loudest part"]["start"] == pytest.approx(second + 10, abs=0.1)
    assert all(s["end"] - s["start"] == pytest.approx(20) for s in spots.values())
