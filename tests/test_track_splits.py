"""The splits set while recording, from the rip they're kept with to the plan ID tracks makes with them: what each led to,
one that led to nothing, and the changes they decided staying put (rip/pipeline.py's `by_splits`). On synthetic TEST
recordings. Where a split puts a change is in tests/sound/test_splits.py."""

import json
from pathlib import Path

import pytest

from leadertape import events
from leadertape.rip import again, pipeline
from leadertape.rip.plan import Plan
from leadertape.rip.unreleased import Known, known_of
from leadertape.server.views import summarise

from conftest import GROOVE, TWO_SIDES, UP, make_recording, offline

NO_RELEASE = "Lookup: none\n"
# One side: music at 7–47, a breakdown as quiet as the groove, 48.2–88; 91–131 s.
BREAKDOWN = ((3, *UP), (4, *GROOVE), (40, 0.3, 220), (1.2, *GROOVE), (40, 0.3, 220), (3, *GROOVE), (40, 0.3, 330), (22, *GROOVE))
# One side whose second track runs into its third: music at 7–57, 60–110–160 s.
RUNS_ON = ((3, *UP), (4, *GROOVE), (50, 0.3, 220), (3, *GROOVE), (50, 0.3, 330), (50, 0.3, 1500), (22, *GROOVE))


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    root = tmp_path_factory.mktemp("splits")
    return {name: make_recording(root / f"TEST {name} [2026-12-08 184012].aif", parts)
            for name, parts in (("two sides", TWO_SIDES), ("breakdown", BREAKDOWN), ("runs on", RUNS_ON))}


def ided(rec: Path, text: str, tmp_path: Path, *splits: float, before: Plan | None = None) -> Plan:
    """The plan ID tracks makes with splits set at these times, as it's saved and opened again."""
    opts = pipeline.Options(audio=rec, tracklist_text=text, notify=False, out_root=tmp_path / "out")
    known = Known(None, *(known_of(before) if before else ([], [])), list(splits))
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline(), known)
    return Plan.from_dict(json.loads(json.dumps(plan.to_dict())))


def starts(plan: Plan) -> list[int]:
    return [round(plan.offset + it.segment.music_start) for it in plan.items]


def asked(plan: Plan) -> list:
    """The things to check about which tracks there are."""
    return [c for c in plan.to_check() if c.kind in ("split", "tracklist")]


def unused(plan: Plan) -> list[tuple[str, float]]:
    return [(c.text, c.at) for c in plan.to_check() if "wasn't used" in c.text]


def test_with_splits_the_real_tracks_are_found_past_a_quiet_breakdown(recordings, tmp_path):
    """Without them, the breakdown is a track change to check."""
    alone = ided(recordings["breakdown"], NO_RELEASE, tmp_path)
    assert starts(alone) == [7, 48, 91]
    [check] = asked(alone)
    assert check.kind == "split" and "may be a break in one track" in check.text
    plan = ided(recordings["breakdown"], NO_RELEASE, tmp_path, 7.6, 92.0)
    assert starts(plan) == [7, 91] and [it.split for it in plan.items] == [7.6, 92.0]
    [check] = asked(plan)                              # (only said, in case it was missed)
    assert check.kind == "tracklist" and check.text.startswith("“1” may be two tracks: it's quiet at 0:4")


def test_with_no_gap_a_split_finds_where_one_track_runs_into_the_next(recordings, tmp_path):
    assert starts(ided(recordings["runs on"], NO_RELEASE, tmp_path)) == [7, 60]
    plan = ided(recordings["runs on"], NO_RELEASE, tmp_path, 111.2)
    assert starts(plan) == [7, 60, 110] and [it.split for it in plan.items] == [None, None, 111.2]
    assert unused(plan) == []


LISTED = "TEST Artist – TEST EP\nLookup: none\nFirst {}\nSecond {}\nThird {}\n"


@pytest.mark.parametrize("lengths", [("0:50", "0:52", "0:47"), ("", "", "")], ids=["lengths", "no lengths"])
def test_a_change_that_a_split_decided_stays_where_it_is(recordings, tmp_path, lengths):
    """With a tracklist, the tracks are placed again after each edit, from their lengths or the gaps alone, which put the
    change somewhere else."""
    text = LISTED.format(*lengths)
    plan = ided(recordings["runs on"], text, tmp_path, 111.2)
    assert starts(plan) == [7, 60, 110]
    plan.set_trim(0, start=6.0)
    plan.split(0, 25.0)
    plan.join(0)
    assert starts(plan) == [7, 60, 110]
    plan.set_trim(2, start=112.0)                      # (moved by hand, and put back to Auto)
    plan.set_trim(2, start=None)
    assert starts(plan) == [7, 60, 110]


def test_a_split_that_led_to_nothing_is_said(recordings, tmp_path):
    """Everything else is as it is without it."""
    alone = ided(recordings["two sides"], NO_RELEASE, tmp_path)
    plan = ided(recordings["two sides"], NO_RELEASE, tmp_path, 51.0, 70.0, 126.4)
    assert [it.segment for it in plan.items] == [it.segment for it in alone.items]
    assert [it.split for it in plan.items] == [None, 51.0, 126.4, None]
    assert unused(plan) == [("The split you set at 1:10 wasn't used: there's no track change near it. If there is one, split the "
                             "track there.", 70.0)]
    page = summarise(plan, "TEST", tmp_path)
    [said] = [c for c in page["checks"] if c["kind"] in ("split", "tracklist")]
    assert (said["track"], said["at"], said["kind"]) == (1, 70.0, "tracklist")
    assert [t["split"] for t in page["tracks"]] == [None, 51.0, 126.4, None]


def test_from_partway_through_the_recording(recordings, tmp_path):
    """The times are the recording's, whatever's left out at its start."""
    opts = pipeline.Options(audio=recordings["runs on"], tracklist_text=NO_RELEASE, notify=False, out_root=tmp_path / "out", start=58.5)
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline(), Known(splits=[8.0, 61.0, 111.2]))
    assert starts(plan) == [60, 110] and [t["split"] for t in summarise(plan, "TEST", tmp_path)["tracks"]] == [61.0, 111.2]
    assert unused(plan) == []


def test_tracks_joined_where_a_split_was_stay_joined(recordings, tmp_path):
    """ID'd again, the split there isn't used, and there's nothing to say of it."""
    plan = ided(recordings["runs on"], NO_RELEASE, tmp_path, 111.2)
    plan.join(1)
    new = ided(recordings["runs on"], NO_RELEASE, tmp_path, 111.2, before=plan)
    again.keep(plan, new)
    assert starts(new) == [7, 60] and unused(new) == []


def test_the_half_split_off_a_track_has_no_split(recordings, tmp_path):
    plan = ided(recordings["two sides"], NO_RELEASE, tmp_path, 51.0)
    plan.split(1, 70.0)
    assert [t["split"] for t in summarise(plan, "TEST", tmp_path)["tracks"]] == [None, 51.0, None, None, None]
