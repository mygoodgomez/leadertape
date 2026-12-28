"""A mix, whose tracklist gives the time each track starts: from the list to the files (rip/mixes.py, and what's made of it in
rip/release_info.py). On synthetic TEST recordings. How the list is read is in tests/test_tracklist.py."""

import json

import pytest

from leadertape import LeadertapeError, events
from leadertape.rip import pipeline, release_info
from leadertape.rip.plan import Plan, Report

from conftest import GROOVE, UP, make_recording, offline

# Music from 7 s, with no gap: it changes at 47.6, 98.4 and 140.2 s, and stops at 180.2 s.
PARTS = ((3, *UP), (4, *GROOVE), (40.6, 0.3, 220), (50.8, 0.3, 1500), (41.8, 0.3, 330), (40, 0.3, 900), (22, *GROOVE))
TRACKS = "0:00 Halden Ross – Tannoy\n0:41 Mira Okonjo – ID\n1:31 Halden Ross – Quiet Hours\n2:13 Tessel & Vane – ID\n"
MIX = f"Delmar Quist – Live at Ferric\nLookup: none\n{TRACKS}"
STARTS = (7, 47.6, 98.4, 140.2)


@pytest.fixture(scope="module")
def mix(tmp_path_factory):
    return make_recording(tmp_path_factory.mktemp("mixes") / "TEST mix.aif", PARTS)


def ided(rec, text, tmp_path, *more) -> Plan:
    """The plan ID tracks makes, as it's saved and opened again."""
    opts = pipeline.Options(audio=rec, more=list(more), tracklist_text=text, notify=False, out_root=tmp_path / "out")
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline())
    return Plan.from_dict(json.loads(json.dumps(plan.to_dict())))


def starts(plan) -> list[float]:
    return [plan.offset + it.segment.cut_start for it in plan.items]


def test_each_track_starts_at_its_time_and_runs_straight_into_the_next(mix, tmp_path):
    """At the change in the music nearest it, as it's automatic; and there's nothing to check about where."""
    plan = ided(mix, MIX, tmp_path)
    assert starts(plan)[1:] == pytest.approx(STARTS[1:], abs=0.3)
    assert starts(plan)[0] == pytest.approx(STARTS[0], abs=0.5)
    assert [plan.runs_on(i) for i in range(4)] == [True, True, True, False]
    for a, b in zip(plan.items, plan.items[1:]):
        assert a.segment.cut_end == b.segment.cut_start
    assert all(it.trim_in is None and it.trim_out is None for it in plan.items) and not plan.overrides
    assert not [c for c in plan.to_check() if c.kind in ("split", "tracklist", "cut_off") and c.track != plan.items[-1].id]
    # Its tracks are by whoever its list says, two of them of one name.
    assert [(it.out_artist, it.out_title) for it in plan.items] == [
        ("Halden Ross", "Tannoy"), ("Mira Okonjo", "ID"), ("Halden Ross", "Quiet Hours"), ("Tessel & Vane", "ID")]
    assert [(r.artist, r.album) for r in plan.releases.values()] == [("Delmar Quist", "Live at Ferric")]


def test_a_start_with_no_change_near_it_is_where_the_list_says(mix, tmp_path):
    plan = ided(mix, MIX.replace("1:31", "1:11"), tmp_path)
    assert starts(plan)[2] == pytest.approx(starts(plan)[0] + 71, abs=0.3) and plan.runs_on(1) and plan.runs_on(2)


def test_a_start_can_be_moved_and_a_track_split_like_any_other(mix, tmp_path):
    plan = ided(mix, MIX, tmp_path)
    plan.move_split(0, 46.0)                              # (as the page does, for a start put before where it was)
    plan.set_trim(1, start=46.0)
    assert starts(plan)[1] == 46.0 and plan.items[0].segment.cut_end + plan.offset == 46.0 and plan.runs_on(0)
    plan.set_trim(1, start=50.0)
    assert starts(plan)[1] == 50.0 and plan.items[0].segment.cut_end + plan.offset == 50.0
    plan.split(2, 120.0)
    assert len(plan.items) == 5 and starts(plan)[3] == 120.0 and starts(plan)[4] == pytest.approx(140.2, abs=0.3)
    assert plan.runs_on(3) and starts(Plan.from_dict(plan.to_dict())) == starts(plan)


def test_a_list_longer_than_the_recording_is_said(mix, tmp_path):
    with pytest.raises(LeadertapeError, match="shorter than the tracklist: “ID” starts at 5:13, and there's 2:5"):
        ided(mix, MIX.replace("2:13", "5:13"), tmp_path)


def test_a_mix_recorded_one_side_at_a_time(tmp_path):
    """Its times go on through both: the side it's turned over at starts where its recording's music does."""
    a = make_recording(tmp_path / "TEST side A.aif", PARTS[:4] + ((22, *GROOVE),))
    b = make_recording(tmp_path / "TEST side B.aif", ((5, *GROOVE), *PARTS[4:]))
    plan = ided(a, MIX, tmp_path, b)
    assert [plan.source_of(it).n for it in plan.items] == [0, 0, 1, 1]
    own = [plan.source_of(it).own(it.segment.cut_start) for it in plan.items]
    assert own[1] == pytest.approx(47.6, abs=0.3) and own[2:] == pytest.approx([5, 46.8], abs=0.5)
    assert [plan.runs_on(i) for i in range(4)] == [True, False, True, False]


def found(text, *catalogs):
    groups, releases = release_info.find_releases(text, Report(), offline(catalogs=list(catalogs)))
    return groups, list(releases.values())


def test_a_mix_is_one_release_whoever_its_tracks_are_by():
    """In the order it's typed, and with nobody's name on it that nobody gave it."""
    [g], [rel] = found(f"Live at Ferric\n{TRACKS}")
    assert [it.title for it in g.items] == ["Tannoy", "ID", "Quiet Hours", "ID"] and (rel.artist, rel.album) == ("Various", "Live at Ferric")
    [g], [rel] = found(TRACKS, NeverAsked())
    assert (rel.artist, rel.album, len(g.items)) == ("", "", 4)
    [g], _ = found(MIX, NeverAsked())
    assert [it.starts for it in g.items] == [0, 41, 91, 133] and [it.listed for it in g.items] == [None] * 4


def test_a_mix_is_looked_up_as_any_typed_list_is():
    catalog = Asked()
    found(MIX.replace("Lookup: none\n", ""), catalog)
    assert catalog.asked == [("Delmar Quist", "Live at Ferric", ["Tannoy", "ID", "Quiet Hours", "ID"])]


class Asked:
    name, label, searchable = "musicbrainz", "MusicBrainz", True

    def __init__(self):
        self.asked = []

    def find(self, artist, album, titles, catno=""):
        self.asked.append((artist, album, titles))


class NeverAsked(Asked):
    def find(self, *a):
        raise AssertionError("it was looked up")
