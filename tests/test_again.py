"""ID tracks run again for another release (rip/again.py), and which of a release's tracks a track is: on a synthetic
TEST record of A1, A2, B1 and one more after it, which the first release picked doesn't list and its repress does."""

import json
import shutil

import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.catalogs import metadata
from leadertape.rip import again, pipeline
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.server.views import summarise
from leadertape.sound.cleanup.clean import CleanSpec
from leadertape.sound.sound_types import EqSpec

from conftest import make_recording, offline

# Music at 1–36, 39–64, 67–97 and 101–125 s.
PIECES = ((1, 0.0005, 0), (35, 0.3, 220), (3, 0.0005, 0), (25, 0.3, 330), (3, 0.0005, 0), (30, 0.3, 440), (4, 0.0005, 0),
          (24, 0.3, 550), (2, 0.0005, 0))
FIRST = (("A1", "First", 35.0), ("A2", "Second", 25.0), ("B1", "Third", 30.0))
LISTS = {
    "first": ("TEST EP", FIRST),
    "repress": ("TEST EP", (*FIRST, ("B2", "Fourth", 24.0))),
    "remaster": ("TEST EP (Remastered)", (("A1", "First (2026 Version)", 35.0), ("A2", "Second", 25.0),
                                          ("B1", "Third and Last", 30.0), ("B2", "Fourth", 24.0))),
    "medley": ("TEST Medley", (("A", "First / Second", 63.0), ("B1", "Third", 30.0), ("B2", "Fourth", 24.0))),
}


class MusicBrainz:
    name, label, searchable = "musicbrainz", "TEST MusicBrainz", True

    def find(self, artist, album, titles, catno): return None
    def same_pressing(self, rel): return None

    def read(self, url):
        album, tracks = LISTS[url.rsplit("#", 1)[1]]
        return metadata.Release(
            artist="TEST Artist", album=album, year="2026", genre="House", total=len(tracks), art_url=None,
            source="musicbrainz", tracks=[metadata.Track(number=n, title=t, artist="TEST Artist", duration=d, position=p)
                                          for n, (p, t, d) in enumerate(tracks, 1)])


@pytest.fixture(scope="module")
def identified(tmp_path_factory):
    """The record, ID'd once for each release: the folder of its recording and its cache, and the plans as saved."""
    root = tmp_path_factory.mktemp("again")
    rec = make_recording(root / "TEST recording.aif", PIECES)
    with pytest.MonkeyPatch.context() as mp:
        for name in ("HOME", "CACHE"):
            mp.setenv(f"LEADERTAPE_{name}", str(root / name.lower()))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        url = "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001#"
        with events.listening(lambda e: None):
            plans = {name: json.dumps(pipeline.analyse(
                pipeline.Options(audio=rec, tracklist_text=url + name, notify=False, out_root=root / "out"),
                offline([MusicBrainz()])).to_dict()) for name in LISTS}
    return root, plans


@pytest.fixture
def plans(identified):
    """A plan of the record for the release called this, as ID tracks makes it."""
    root, saved = identified
    shutil.copytree(root / "cache", paths.cache(), dirs_exist_ok=True)
    return lambda name: Plan.from_dict(json.loads(saved[name]))


def kept(old: Plan, new: Plan) -> tuple[Plan, again.Kept]:
    """The new plan with what was kept of the old, as it's saved and opened again."""
    old = Plan.from_dict(json.loads(json.dumps(old.to_dict())))
    said = again.keep(old, new)
    return Plan.from_dict(json.loads(json.dumps(new.to_dict()))), said


def names(plan: Plan) -> list[str]:
    return [it.position for it in plan.items]


def spans(plan: Plan) -> list[tuple[float, float]]:
    return [(round(it.segment.cut_start, 1), round(it.segment.cut_end, 1)) for it in plan.items]


# --- what's kept --------------------------------------------------------------------------------------------------

def test_with_nothing_set_by_hand_its_as_id_tracks_has_it(plans):
    new = plans("repress")
    before = json.dumps(new.to_dict(), sort_keys=True)
    plan, said = kept(plans("first"), new)
    assert json.dumps(plan.to_dict(), sort_keys=True) == before
    assert said == again.Kept(edges=False, left_out=False)
    assert names(plan) == ["A1", "A2", "B1", "B2"]


def test_what_was_set_by_hand_is_kept(plans):
    """The issue's own story: two starts moved, a track left out, and then the repress, which lists a track more. All
    of it is there, on the same tracks, and the new track is as ID tracks has it."""
    old = plans("first")
    old.set_trim(0, start=1.4)
    old.set_trim(2, start=67.5, end=96.0)                    # (it ran on into what isn't listed)
    old.set_make(1, False)
    old.set_tags(0, title="First (Edit)", artist="TEST Other")
    old.set_tags(0, year="1999", genre="Techno")
    old.set_cleanup(CleanSpec(derumble=True, declick="gentle", tracks={1, 3}), None)
    old.set_eq(EqSpec(low_shelf_db=2.0))
    old.set_output(OutputSpec(formats=["flac"], name="{title}"))
    old.mark(20.0, (19.99, 20.01))
    old.report.settled |= {"clipping:" + old.items[2].id, "quiet"}

    new = plans("repress")
    fourth = spans(new)[3]
    plan, said = kept(old, new)
    assert said == again.Kept(edges=True, left_out=True)
    assert names(plan) == ["A1", "A2", "B1", "B2"]
    assert plan.items[0].trim_in == 1.4 and plan.items[0].trim_out is None
    assert (plan.items[2].trim_in, plan.items[2].trim_out) == (67.5, 96.0) and spans(plan)[2] == (67.5, 96.0)
    assert spans(plan)[3] == fourth and plan.items[3].trim_in is None
    assert [it.make for it in plan.items] == [True, False, True, True]
    assert plan.items[0].out_title == "First (Edit)" and plan.items[0].out_artist == "TEST Other"
    (rel,) = plan.releases.values()
    assert (rel.year, rel.genre) == ("1999", "Techno")
    assert plan.options.clean.declick == "gentle" and plan.options.clean.tracks == {1, 3, 4} and plan.stages
    assert plan.options.eq.low_shelf_db == 2.0 and plan.options.output == OutputSpec(formats=["flac"], name="{title}")
    assert [m.at for m in plan.marks] == [20.0]
    assert {"clipping:" + plan.items[2].id, "quiet"} <= plan.report.settled
    assert not [n for n in plan.notes() if "wasn't kept" in n]


def test_a_change_moved_by_hand_is_kept_and_isnt_to_check(plans):
    old = plans("first")
    old.move_split(0, 38.2)
    old.set_trim(1, start=38.2)
    plan, _ = kept(old, plans("repress"))
    assert plan.items[0].segment.split_after.time == plan.overrides[plan.items[0].id] == plan.items[1].trim_in == 38.2
    assert not plan.report.find("split", plan.items[0].id)


def test_a_release_with_another_name(plans):
    """Its tracks have other ids: what was set of one goes to the track with its title, or else its position. What was
    changed of the other release's info is that one's."""
    old = plans("first")
    old.set_tags(0, title="First (Edit)", year="1999")
    old.set_make(1, False)
    old.set_trim(2, end=96.0)
    old.report.settled.add("clipping:" + old.items[0].id)
    plan, said = kept(old, plans("remaster"))
    assert names(plan) == ["A1", "A2", "B1", "B2"] and said == again.Kept(edges=True, left_out=True)
    assert plan.items[0].out_title == "First (Edit)" and [it.make for it in plan.items] == [True, False, True, True]
    assert plan.items[2].trim_out == 96.0
    assert list(plan.releases)[0].endswith("(Remastered)") and plan.releases[plan.items[0].release_id].year == "2026"
    assert "clipping:" + plan.items[0].id in plan.report.settled


def test_a_release_that_has_two_of_them_as_one(plans):
    """An end in the middle of a track of the new release isn't one of its, so it isn't kept, and the notes say so."""
    old = plans("first")
    old.set_trim(0, start=1.4, end=35.5)
    plan, said = kept(old, plans("medley"))
    assert names(plan) == ["A", "B1", "B2"] and plan.items[0].trim_in == 1.4 and plan.items[0].trim_out is None
    assert spans(plan)[0][1] > 60 and said.edges
    assert [n for n in plan.notes() if "wasn't kept" in n] == [
        "The end you'd set at 0:36 wasn't kept: no track of this release ends near there."]


# --- splits and joins -------------------------------------------------------------------------------------------------

def test_a_split_is_the_new_releases_own_track_when_it_lists_one(plans):
    """What was split off for want of a track in the release is that track, with its title, once the release has it. The
    start set there is still the person's."""
    old = plans("first")
    old.split(2, 100.6)
    old.set_tags(3, title="Something")
    old.set_make(3, False)
    plan, _ = kept(old, plans("repress"))
    assert names(plan) == ["A1", "A2", "B1", "B2"] and all(it.cut is None for it in plan.items)
    assert plan.items[3].out_title == "Fourth" and plan.items[3].trim_in == pytest.approx(100.6)
    assert spans(plan)[2][1] < 98


def test_a_split_is_kept_where_the_new_release_has_none(plans):
    old = plans("first")
    old.split(0, 20.0)
    old.set_tags(1, title="A skit")
    old.set_trim(1, start=20.5)
    plan, said = kept(old, plans("repress"))
    assert names(plan) == ["A1", "A1b", "A2", "B1", "B2"] and said.edges
    skit = plan.items[1]
    assert skit.out_title == "A skit" and skit.cut == 20.0 and skit.trim_in == 20.5 and skit.id == old.items[1].id


def test_a_join_is_kept(plans):
    old = plans("first")
    old.join(0)
    plan, _ = kept(old, plans("repress"))
    assert names(plan) == ["A1", "B1", "B2"] and [p.position for p in plan.items[0].parts] == ["A2"]
    plan, _ = kept(old, plans("medley"))                     # (they're one there already)
    assert names(plan) == ["A", "B1", "B2"] and not any(it.parts for it in plan.items)


def test_a_split_and_a_join_with_starts_and_ends_of_their_own(plans):
    """What's hidden while two are joined is kept too: separated again after the run, each is as it was."""
    old = plans("first")
    old.set_trim(0, end=35.5)
    old.set_trim(1, start=39.5)
    old.join(0)
    plan, _ = kept(old, plans("remaster"))
    plan.separate(plan.items[0].parts[0].id)
    assert plan.items[0].trim_out == 35.5 and plan.items[1].trim_in == 39.5


# --- which of the release's a track is ------------------------------------------------------------------------------

def test_saying_which_track_it_is(plans):
    """Side B recorded first: its tracks have the first side's names. Its title, artist, number and the length it's
    compared with change, and where it starts and ends doesn't, nor does any other track."""
    plan = plans("repress")
    others, where = [it.out_title for it in plan.items[1:]], spans(plan)
    plan.set_tags(0, title="Typed")
    plan.set_which(0, 2)
    it = plan.items[0]
    assert (it.out_title, it.position, it.length_given) == ("Third", "B1", 30.0) and spans(plan) == where
    assert it.segment.reference == 30.0 and [x.out_title for x in plan.items[1:]] == others
    told = summarise(plan, "TEST", plan.options.out_root)
    assert (told["tracks"][0]["title"], told["tracks"][0]["number"], told["tracks"][0]["edited"]) == ("Third", 3, [])
    assert told["tracks"][0]["release_track"] == 2 and [t["title"] for t in told["releases"][0]["tracks"]] == [
        "First", "Second", "Third", "Fourth"]
    assert [m["title"] for m in told["releases"][0]["missing"]] == ["First"]

    again_ = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again_.items[0].out_title == "Third" and again_.to_dict() == plan.to_dict()
    assert again_.to_dict()["measured"]["tracks"][0]["title"] == "First"      # (what ID tracks had is still what's measured)
    again_.set_which(0, 0)
    assert again_.items[0].as_found is None and again_.items[0].out_title == "First"
    assert "which" in again_.to_dict()["decided"] and not again_.to_dict()["decided"]["which"]


def test_saying_its_not_on_the_release(plans):
    """It has a place and no number, as one that's split off. A title typed for it is kept."""
    plan = plans("repress")
    plan.set_which(3, None)
    assert plan.items[3].extra and plan.items[3].out_title == "B3"           # (B2 is still the release's)
    plan.set_tags(3, title="Something else")
    plan.set_which(3, None)
    assert plan.items[3].out_title == "Something else"
    plan.set_which(0, None)
    assert plan.items[0].called == "A0" and names(plan) == ["A0", "A2", "B1", "B3"]
    told = summarise(plan, "TEST", plan.options.out_root)
    assert [t["extra"] for t in told["tracks"]] == [True, False, False, True]
    assert told["unrecorded"] == ["TEST Artist – TEST EP: First, Fourth"]
    with pytest.raises(LeadertapeError, match="isn't one of the release's tracks"):
        plan.set_which(0, 9)


def test_which_track_it_is_is_kept_by_the_stretch_of_the_recording(plans):
    old = plans("first")
    old.set_which(0, 1)
    old.set_which(1, 0)
    old.set_tags(0, title="Second (Edit)")
    old.set_make(0, False)
    plan, _ = kept(old, plans("remaster"))
    assert [it.out_title for it in plan.items] == ["Second (Edit)", "First (2026 Version)", "Third and Last", "Fourth"]
    assert [it.make for it in plan.items] == [False, True, True, True]


def test_not_on_the_release_is_kept_only_for_one_with_the_same_tracks(plans):
    old = plans("repress")
    old.set_which(3, None)
    assert kept(old, plans("repress"))[0].items[3].extra
    assert kept(old, plans("remaster"))[0].items[3].out_title == "Fourth"
