"""A record that isn't released: `Lookup: none`, its tracks found from the gaps and called by their places on it
(rip/unreleased.py), and what's made of them. And a typed list that's used as it is. On synthetic TEST recordings, with a
catalog that fails the test if it's asked for anything."""

import json
import shutil
from pathlib import Path

import mutagen
import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.rip import again, pipeline
from leadertape.rip.plan import Plan
from leadertape.rip.unreleased import Known, known_of
from leadertape.server.jobs import JobManager
from leadertape.server.views import summarise
from leadertape.sound import needle

from conftest import GROOVE, TWO_SIDES, UP, make_recording, offline

NO_RELEASE = "Lookup: none\n"
# One side, whose needle's lifted 35 s in and put back at its start: music at 7–42, 55–95, 98–138 s.
LIFTED = ((3, *UP), (4, *GROOVE), (35, 0.3, 220), (8, *UP), (5, *GROOVE), (40, 0.3, 220), (3, *GROOVE), (40, 0.3, 330),
          (22, *GROOVE))


class Asked:
    """A catalog that isn't to be asked."""
    name, label, searchable = "musicbrainz", "TEST MusicBrainz", True

    def __getattr__(self, what):
        raise AssertionError(f"a catalog was asked: {what}")


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    root = tmp_path_factory.mktemp("unreleased")
    return {name: make_recording(root / f"TEST {name} [2026-12-08 184012].aif", parts)
            for name, parts in (("two sides", TWO_SIDES), ("lifted", LIFTED))}


def ided(rec: Path, text: str, tmp_path: Path, known: Known | None = None) -> Plan:
    """The plan ID tracks makes, as it's saved and opened again."""
    opts = pipeline.Options(audio=rec, tracklist_text=text, notify=False, out_root=tmp_path / "out")
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline([Asked()]), known)
    return Plan.from_dict(json.loads(json.dumps(plan.to_dict())))


@pytest.fixture(scope="module")
def saved(recordings, tmp_path_factory):
    """The two sides, ID'd once with no count: the plan as saved, and the cache it's opened with."""
    root = tmp_path_factory.mktemp("ided")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LEADERTAPE_HOME", str(root / "home"))
        mp.setenv("LEADERTAPE_CACHE", str(root / "cache"))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        return json.dumps(ided(recordings["two sides"], NO_RELEASE, root).to_dict()), root / "cache"


@pytest.fixture
def plan(saved, tmp_path):
    shutil.copytree(saved[1], paths.cache(), dirs_exist_ok=True)
    plan = Plan.from_dict(json.loads(saved[0]))
    plan.options.out_root = tmp_path / "out"
    return plan


def called(plan: Plan) -> list[str]:
    return [it.out_title for it in plan.items]


def music(plan: Plan) -> list[tuple[int, int]]:
    return [(round(it.segment.music_start), round(it.segment.music_end)) for it in plan.items]


# --- which side it's on -------------------------------------------------------------------------------------------

SIDES = json.loads((Path(__file__).parent / "fixtures" / "sides.json").read_text())["cases"]


@pytest.mark.parametrize("case", SIDES, ids=[c["name"] for c in SIDES])
def test_which_side_a_needle_drop_is_on(case):
    """The page reads the same cases (web/src/sides.test.ts)."""
    drops = [needle.Drop(*d) for d in case["drops"]]
    assert [[drops.index(d) for d in side] for side in needle.sides(drops)] == case["sides"]


# --- finding them -------------------------------------------------------------------------------------------------

def test_tracks_are_found_from_the_gaps_and_called_by_their_places(plan):
    assert called(plan) == [it.position for it in plan.items] == ["A1", "A2", "B1", "B2"]
    assert music(plan) == [(7, 47), (50, 90), (126, 166), (169, 204)]
    assert [(s.id, s.name) for s in plan.sides] == [("A", "A"), ("B", "B")]


@pytest.mark.parametrize("count, names", [(4, ["A1", "A2", "B1", "B2"]), (3, None), (2, ["A1", "B1"])])
def test_as_many_as_it_says(recordings, tmp_path, count, names):
    """The record turned over comes first."""
    plan = ided(recordings["two sides"], f"{NO_RELEASE}Count: {count}", tmp_path)
    assert len(plan.items) == count and (names is None or called(plan) == names)


def test_more_than_there_are_says_so(recordings, tmp_path):
    with pytest.raises(LeadertapeError, match="There aren't 9 tracks to be found: .* Look for 4, or leave out how many"):
        ided(recordings["two sides"], f"{NO_RELEASE}Count: 9", tmp_path)


def test_nothing_is_asked_for_that_it_hasnt_got(plan, tmp_path):
    """No catalog (`Asked`), and no check asking for a link, a genre or a cover, before its files are made or after."""
    assert not [c for c in plan.to_check() if c.kind in ("release", "art", "tracklist", "split")]
    assert plan.not_recorded == []
    with events.listening(lambda e: None):
        pipeline.render(plan)
    assert not [c for c in plan.to_check() if c.kind in ("release", "art", "tracklist", "split")]
    page = summarise(plan, "TEST", tmp_path)
    assert (page["releases"][0]["source"], page["releases"][0]["tracks"], page["unrecorded"]) == ("none", [], [])
    assert [(t["position"], t["title"], t["vs_release"], t["extra"]) for t in page["tracks"]] == [
        (p, p, None, False) for p in ("A1", "A2", "B1", "B2")]


def test_a_needle_lifted_and_put_back_is_the_same_side(recordings, tmp_path):
    """Its tracks have no letter, there being one side; and the one that was started again is a thing to check. It's the
    same from what the recorder heard as from the file."""
    heard = Known([needle.Drop(3.0, [7.2], 42.1), needle.Drop(50.1, [55.1, 98.2], 138.0, True)])
    for known in (None, heard):
        plan = ided(recordings["lifted"], NO_RELEASE, tmp_path, known)
        assert called(plan) == ["1", "2", "3"] and music(plan) == [(7, 42), (55, 95), (98, 138)]
        [doubt] = [c.text for c in plan.to_check() if c.kind == "split"]
        assert doubt.startswith("Check the change from “1” to “2” at 0:4") and "the needle was lifted here" in doubt
        assert [s.name for s in plan.sides] == [""]


def test_the_recorder_s_word_is_taken_for_the_sides(recordings, tmp_path):
    """What it heard while recording, and showed, is what the files go by."""
    ended = Known([needle.Drop(3.0, [7.2], 42.1, True), needle.Drop(50.1, [55.1, 98.2], 138.0, True)])
    assert called(ided(recordings["lifted"], NO_RELEASE, tmp_path, ended)) == ["A1", "B1", "B2"]


# --- what they're called ------------------------------------------------------------------------------------------

def test_its_files_are_named_from_the_rip(plan, tmp_path):
    """Its folder too: with no artist or title, there's nothing else. Neither is made up for the tags."""
    with events.listening(lambda e: None):
        pipeline.render(plan)
    folder = tmp_path / "out" / "Rip of Dec 8, 18.40"
    assert sorted(f.name for f in folder.iterdir()) == ["Rip of Dec 8, 18.40 - A1.mp3", "Rip of Dec 8, 18.40 - A2.mp3",
                                                        "Rip of Dec 8, 18.40 - B1.mp3", "Rip of Dec 8, 18.40 - B2.mp3",
                                                        "Rip of Dec 8, 18.40 - Leadertape report.md"]
    tags = mutagen.File(folder / "Rip of Dec 8, 18.40 - B1.mp3").tags
    assert {k: str(v) for k, v in tags.items()} == {"TIT2": "B1", "TRCK": "3/4"}
    assert JobManager.summary_fields("TEST", plan) | {"files_word": 0, "to_check": 0} == {
        "title": None, "artist": None, "album": None, "art_url": None, "tracks": 4, "to_check": 0, "files_word": 0}


def test_its_files_are_named_from_what_it_has(plan):
    files = lambda: [str(f["mp3"].relative_to(plan.options.out_root)) for f in plan.plan_files()][:2]        # noqa: E731
    plan.set_tags(0, title="TEST Dub")
    assert files() == ["Rip of Dec 8, 18.40/Rip of Dec 8, 18.40 - TEST Dub.mp3",
                       "Rip of Dec 8, 18.40/Rip of Dec 8, 18.40 - A2.mp3"]
    plan.set_tags(0, album="TEST White")
    assert files() == ["TEST White/TEST White - TEST Dub.mp3", "TEST White/TEST White - A2.mp3"]
    plan.set_tags(0, album_artist="TEST Artist")
    assert files() == ["TEST Artist - TEST White/TEST Artist - TEST Dub.mp3", "TEST Artist - TEST White/TEST Artist - A2.mp3"]
    plan.options.output.name = "{position} {artist} - {title}"
    assert files() == ["TEST Artist - TEST White/A1 TEST Artist - TEST Dub.mp3",
                       "TEST Artist - TEST White/TEST Artist - A2.mp3"]           # (its place is its title: said once)
    assert plan.base_name == "TEST Artist - TEST White"


def test_a_split_or_a_join_moves_the_places_on(plan):
    """Only those after it on its side; and one with a title keeps that."""
    plan.set_tags(1, title="TEST Dub")
    plan.split(0, 27.0)
    assert called(plan) == ["A1", "A2", "TEST Dub", "B1", "B2"] and plan.items[2].position == "A3"
    assert not any(it.extra for it in plan.items)
    plan.join(0)
    assert called(plan) == ["A1", "TEST Dub", "B1", "B2"] and plan.items[1].position == "A2"
    plan.join(2)
    assert called(plan) == ["A1", "TEST Dub", "B1"] and [p.out_title for p in plan.items[2].parts] == ["B1b"]
    plan = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert called(plan) == ["A1", "TEST Dub", "B1"]
    plan.set_make(0, False)                                         # (one that's left out keeps its number, and the rest)
    assert called(plan) == ["A1", "TEST Dub", "B1"]


def test_once_its_file_is_made_a_track_keeps_its_name(plan):
    with events.listening(lambda e: None):
        pipeline.render(plan)
    plan = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    plan.split(0, 27.0)
    assert called(plan) == ["A1", "A1b", "A2", "B1", "B2"]
    plan.split(4, 187.0)
    assert called(plan) == ["A1", "A1b", "A2", "B1", "B2", "B3"]


def test_what_a_check_says_follows_the_places(recordings, tmp_path):
    plan = ided(recordings["lifted"], NO_RELEASE, tmp_path)
    plan.report.warn("“3” clips at 2:00.", "clipping", plan.items[2].id)
    plan.split(0, 24.0)
    said = [c.text for c in plan.to_check() if c.kind in ("split", "clipping")]
    assert said[0].startswith("Check the change from “2” to “3” at 0:4") and said[1] == "“4” clips at 2:00."
    plan.set_tags(3, title="TEST Dub")
    assert "“TEST Dub” clips at 2:00." in [c.text for c in plan.to_check()]
    page = summarise(plan, "TEST", tmp_path)
    assert page["tracks"][1]["split_after"]["reasons"] == [
        "the needle was lifted here and put back on the same side, so this may be a track started again"]


def test_an_edit_leaves_the_changes_where_they_were_found(plan):
    """With no lengths to find them by, looking again could take another gap."""
    was = [it.segment.split_after and it.segment.split_after.time for it in plan.items]
    plan.set_trim(0, start=10.0)
    assert [it.segment.split_after and it.segment.split_after.time for it in plan.items] == was
    plan.split(1, 70.0)
    plan.join(1)
    assert [it.segment.split_after and it.segment.split_after.time for it in plan.items] == was


# --- ID'd again ---------------------------------------------------------------------------------------------------

def test_another_count_keeps_what_was_set(plan, recordings, tmp_path):
    """The starts and ends set by hand, the titles, and what's left out; and a track split by hand is one of those asked
    for, not one more."""
    plan.set_trim(1, start=51.0)
    plan.set_tags(1, title="TEST Dub", artist="TEST Artist")
    plan.set_tags(1, album="TEST White")
    plan.set_make(3, False)
    plan.split(2, 146.0)
    assert called(plan) == ["A1", "TEST Dub", "B1", "B2", "B3"]
    new = ided(recordings["two sides"], f"{NO_RELEASE}Count: 5", tmp_path, Known(None, *known_of(plan)))
    said = again.keep(plan, new)
    assert called(new) == ["A1", "TEST Dub", "B1", "B2", "B3"] and [it.make for it in new.items] == [True] * 4 + [False]
    assert (new.items[1].trim_in, new.items[3].trim_in) == (pytest.approx(51.0), pytest.approx(146.0))
    assert new.releases["Not released"].album == "TEST White" and said == again.Kept(edges=True, left_out=True)


def test_tracks_joined_stay_joined(plan, recordings, tmp_path):
    plan.join(0)
    new = ided(recordings["two sides"], NO_RELEASE, tmp_path, Known(None, *known_of(plan)))
    again.keep(plan, new)
    assert called(new) == ["A1", "B1", "B2"] and music(new)[0] == (7, 90)


def test_a_release_added_later_names_them(plan, recordings, tmp_path):
    """Its titles take the place of those typed for want of one, and what was set of the tracks is kept."""
    plan.set_tags(1, title="TEST Dub")
    plan.set_trim(1, start=51.0)
    plan.set_make(2, False)
    listed = "TEST Artist – TEST EP\nLookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35\n"
    new = ided(recordings["two sides"], listed, tmp_path)
    again.keep(plan, new)
    assert called(new) == ["First", "Second", "Third", "Fourth"]
    assert new.items[1].trim_in == pytest.approx(51.0) and [it.make for it in new.items] == [True, True, False, True]


# --- a typed list, used as it is ----------------------------------------------------------------------------------

def test_a_typed_list_is_used_as_it_is(recordings, tmp_path):
    """Nothing of a release with a similar name is borrowed, and nothing's said to be missing: no link asked for, no genre,
    no cover."""
    listed = "Artist: TEST Artist\nAlbum: TEST Dubplate\nLookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35\n"
    plan = ided(recordings["two sides"], listed, tmp_path)
    [rel] = plan.releases.values()
    assert (rel.source, rel.year, rel.genre, rel.label, rel.art_url) == ("typed", "", "", None, None)
    assert [(it.position, it.out_title, it.unlisted) for it in plan.items] == [
        ("A1", "First", False), ("A2", "Second", False), ("B1", "Third", False), ("B2", "Fourth", False)]
    with events.listening(lambda e: None):
        pipeline.render(plan)
    assert not [c for c in plan.to_check() if c.kind in ("release", "art", "tracklist")]
    assert (tmp_path / "out" / "TEST Artist - TEST Dubplate" / "TEST Artist - Third.mp3").is_file()


def test_a_typed_list_needs_no_artist_to_be_used_as_it_is(recordings, tmp_path):
    plan = ided(recordings["two sides"], "Lookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35\n", tmp_path)
    assert str(plan.plan_files()[0]["mp3"].relative_to(tmp_path / "out")) == "Rip of Dec 8, 18.40/Rip of Dec 8, 18.40 - First.mp3"
