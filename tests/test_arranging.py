"""Splitting a track in two and joining it with the next (rip/arranging.py): on a synthetic TEST record of three tracks,
A1, A2 and B1, with something after B1 that its release doesn't list, so ID tracks has B1 too long."""

import json
import shutil

import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.catalogs import metadata
from leadertape.rip import arranging, pipeline
from leadertape.rip.plan import Plan
from leadertape.server import schemas
from leadertape.server.views import summarise
from leadertape.sound.cleanup.clean import CleanSpec

from conftest import make_recording, offline

URL = "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001"
PIECES = ((1, 0.0005, 0), (35, 0.3, 220), (3, 0.0005, 0), (25, 0.3, 330), (3, 0.0005, 0), (30, 0.3, 440), (4, 0.0005, 0),
          (12, 0.3, 550), (2, 0.0005, 0))
HIDDEN = 100.6            # (s) in the gap before what isn't listed, which starts at 101


def release(**given) -> metadata.Release:
    tracks = [metadata.Track(number=i + 1, title=t, artist="TEST Artist", duration=d, position=p)
              for i, (p, t, d) in enumerate((("A1", "First", 35.0), ("A2", "Second", 25.0), ("B1", "Third", 30.0)))]
    return metadata.Release(**{"artist": "TEST Artist", "album": "TEST EP", "year": "2026", "genre": "House", "total": 3,
                               "tracks": tracks, "art_url": None, "source": "musicbrainz", **given})


class MusicBrainz:
    name, label, searchable = "musicbrainz", "TEST MusicBrainz", True

    def find(self, artist, album, titles, catno): return None
    def read(self, url): return release()
    def same_pressing(self, rel): return None


@pytest.fixture(scope="module")
def identified(tmp_path_factory):
    """The record, ID'd once: the folder of its recording and its cache, and its plan as saved."""
    root = tmp_path_factory.mktemp("arranging")
    rec = make_recording(root / "TEST recording.aif", PIECES)
    with pytest.MonkeyPatch.context() as mp:
        for name in ("HOME", "CACHE"):
            mp.setenv(f"LEADERTAPE_{name}", str(root / name.lower()))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        with events.listening(lambda e: None):
            plan = pipeline.analyse(pipeline.Options(audio=rec, tracklist_text=URL, notify=False, out_root=root / "out"),
                                    offline([MusicBrainz()]))
    return root, json.dumps(plan.to_dict())


@pytest.fixture
def plan(identified, tmp_path):
    root, d = identified
    shutil.copytree(root / "cache", paths.cache(), dirs_exist_ok=True)
    plan = Plan.from_dict(json.loads(d))
    plan.options.out_root = tmp_path / "out"
    return plan


def saved(plan: Plan) -> dict:
    return json.loads(json.dumps(plan.to_dict()))


def names(plan: Plan) -> list[str]:
    return [it.position for it in plan.items]


def page(plan: Plan) -> dict:
    """What the page is told of it, as the server checks it."""
    return schemas.Plan.model_validate(json.loads(json.dumps(summarise(plan, "TEST", plan.options.out_root), default=sorted))
                                       ).model_dump()


def missing(plan: Plan, seconds: float) -> metadata.Track:
    """Give the release a fourth track, this long, that ID tracks didn't find."""
    t = metadata.Track(number=4, title="Fourth", artist="TEST Artist", duration=seconds, position="B2")
    (rel,) = plan.found.values()
    rel.tracks.append(t)
    return t


# --- splitting ----------------------------------------------------------------------------------------------------

def test_what_isnt_listed_gets_a_track_of_its_own(plan):
    """The first half ends where its music does, so it's as long as the release says and there's nothing to check of
    it; the second starts where it was split, and its end is found. The release doesn't have it: it has a place and no
    number, and no other track's number, or file's name, changes."""
    plan.options.output.name = "{number} {title}"
    before = [f["mp3"].name for f in plan.plan_files()]
    assert names(plan) == ["A1", "A2", "B1"] and plan.report.find("cut_off", plan.items[2].id)
    plan.split(2, HIDDEN)
    third, extra = plan.items[2:]
    assert names(plan) == ["A1", "A2", "B1", "B2"]
    assert third.segment.music_end == pytest.approx(97, abs=0.05) and third.segment.cut_end == pytest.approx(97.2, abs=0.05)
    assert not plan.report.find("cut_off", third.id)
    assert extra.segment.cut_start == extra.trim_in == HIDDEN
    assert extra.segment.music_end == pytest.approx(113, abs=0.1)
    assert extra.track is None and extra.out_title == "B2" and extra.out_artist == "TEST Artist"
    assert (extra.side, extra.recording) == (third.side, third.recording)
    assert [f["mp3"].name for f in plan.plan_files()] == [*before, "B2 B2.mp3"]
    assert "track" not in plan.values(extra) and plan.values(extra)["total"] == "3"
    plan.set_tags(3, title="Hidden")
    assert extra.out_title == "Hidden" and plan.plan_files()[3]["mp3"].name == "B2 Hidden.mp3"

    told = page(plan)["tracks"]
    assert [(t["position"], t["number"], t["extra"]) for t in told] == [
        ("A1", 1, False), ("A2", 2, False), ("B1", 3, False), ("B2", None, True)]
    assert told[3]["start_set"] and not told[3]["end_set"] and not told[2]["end_set"] and told[3]["vs_release"] is None


def test_what_was_split_off_can_be_one_of_the_releases(plan):
    """A track of the release's that wasn't on the recording, when what's split off is about as long as it is."""
    fourth = missing(plan, 13.0)
    plan.unrecorded = ["TEST Artist – TEST EP: Fourth"]
    assert page(plan)["releases"][0]["missing"][0]["title"] == "Fourth"
    plan.split(2, HIDDEN)
    assert plan.items[3].track is fourth and plan.items[3].out_title == "Fourth" and names(plan)[-1] == "B2"
    told = page(plan)
    assert not told["releases"][0]["missing"] and not told["unrecorded"]
    assert told["tracks"][3]["number"] == 4 and not told["tracks"][3]["extra"]
    assert Plan.from_dict(saved(plan)).items[3].track.title == "Fourth"
    plan.join(2)
    assert page(plan)["releases"][0]["missing"][0]["title"] == "Fourth" and page(plan)["unrecorded"]


def test_a_missing_track_of_another_length_isnt_what_was_split_off(plan):
    missing(plan, 45.0)
    plan.split(2, HIDDEN)
    assert plan.items[3].track is None and names(plan)[-1] == "B3"            # (B2 is the release's)


def test_an_extra_between_two_tracks_has_the_one_befores_place_and_a_letter(plan):
    plan.split(0, 20.0)
    assert names(plan) == ["A1", "A1b", "A2", "B1"]
    first, second = plan.items[:2]
    assert first.segment.cut_end == second.segment.cut_start == 20.0           # (the music plays on through it)
    plan.split(1, 28.0)
    assert names(plan) == ["A1", "A1b", "A1c", "A2", "B1"]
    plan.join(0)
    assert names(plan) == ["A1", "A1b", "A2", "B1"]
    plan.split(2, 50.0)
    assert names(plan) == ["A1", "A1b", "A2", "A3", "B1"]                     # (after the last of its side, a number)
    assert len({it.id for it in plan.items}) == 5


def test_an_end_set_by_hand_is_the_second_halfs(plan):
    """And so is the change to the next track, moved by hand: it's where the second half ends."""
    plan.set_trim(1, end=60.0)
    plan.move_split(1, 65.4)
    plan.split(1, 50.0)
    first, second = plan.items[1:3]
    assert first.trim_out is None and first.segment.cut_end == 50.0
    assert second.trim_out == second.segment.cut_end == 60.0
    assert second.segment.split_after.time == pytest.approx(65.4)
    plan.join(1)
    assert plan.items[1].trim_out == 60.0 and plan.items[1].segment.cut_end == 60.0


def test_a_start_set_by_hand_stays_on_its_track_after_a_split_before_it(plan):
    third = plan.items[2]
    plan.set_trim(2, start=67.5)
    plan.split(0, 20.0)
    assert plan.items[3] is third and third.trim_in == third.segment.cut_start == 67.5


def test_only_a_place_in_the_track_splits_it(plan):
    for index, t in ((0, 1.2), (0, 36.0), (0, 50.0), (2, 113.1)):
        with pytest.raises(LeadertapeError, match="too near its start or end"):
            plan.split(index, t)
    with pytest.raises(LeadertapeError, match="no track 3"):
        plan.split(3, 50.0)
    assert names(plan) == ["A1", "A2", "B1"]


def test_split_where_the_page_offered_starts_where_the_music_does(plan):
    """At a gap it found, not a place chosen to the instant: the second half's start is found, as the first's end is."""
    plan.split(2, 98.0, start_there=False)
    extra = plan.items[3]
    assert extra.trim_in is None and extra.segment.cut_start == pytest.approx(100.8, abs=0.05)


def test_where_a_track_was_split_can_be_moved_as_any_change_can(plan):
    plan.split(2, 98.0, start_there=False)
    plan.move_split(2, 99.0)
    assert plan.items[3].cut == 99.0 and names(plan) == ["A1", "A2", "B1", "B2"] and not plan.overrides


# --- joining ------------------------------------------------------------------------------------------------------

def test_two_joined_are_one_file_with_the_firsts_title(plan):
    before, second = saved(plan), plan.items[1]
    plan.join(0)
    assert names(plan) == ["A1", "B1"] and plan.items[0].parts == [second]
    first = plan.items[0]
    assert first.segment.cut_end == pytest.approx(64.2, abs=0.05) and first.reference == 60.0 and first.out_title == "First"
    assert len(plan.plan_files()) == 2 and "A1 First has A2 Second in it" in " ".join(plan.notes())
    told = page(plan)
    assert [t["title"] for t in told["tracks"][0]["joined"]] == ["Second"] and not told["releases"][0]["missing"]
    assert told["tracks"][0]["vs_release"] == pytest.approx(3.4, abs=0.1)
    plan.separate(second.id)
    assert saved(plan) == before


def test_a_join_that_leaves_a_length_unknown_has_none_to_be_checked_against(plan):
    plan.join(0)
    assert plan.items[0].reference == 60.0
    plan.items[0].parts[0].track.duration = None
    assert plan.items[0].reference is None


def test_tracks_are_joined_only_on_one_side(plan):
    assert [t["can_join"] for t in page(plan)["tracks"]] == [True, False, False]
    for i in (1, 2):
        with pytest.raises(LeadertapeError, match="no track after it on its side"):
            plan.join(i)
    plan.split(2, HIDDEN)
    assert [t["can_join"] for t in page(plan)["tracks"]] == [True, False, True, False]


def test_what_was_set_of_a_joined_track_is_there_when_its_separate_again(plan):
    plan.set_trim(0, end=35.5)
    plan.set_trim(1, start=38.9, end=63.0)
    plan.set_tags(1, title="Second (Edit)")
    before = saved(plan)
    second = plan.items[1].id
    plan.join(0)
    assert (plan.items[0].segment.cut_start, plan.items[0].segment.cut_end) == (pytest.approx(0.8, abs=0.05), 63.0)
    plan.set_trim(0, end=62.0)                   # (the end of the two is the second's)
    plan.set_trim(0, end=63.0)
    plan.separate(second)
    assert saved(plan)["decided"] == before["decided"] and saved(plan)["derived"] == before["derived"]


def test_splitting_two_that_are_joined_where_the_second_starts_separates_them(plan):
    second = plan.items[1]
    plan.join(0)
    plan.split(0, 38.0)
    assert names(plan) == ["A1", "A2", "B1"] and plan.items[1] is second and second.trim_in == 38.0


def test_a_check_on_a_joined_track_is_its_files(plan):
    """What was found in the second track is in the file it's part of now, and the change between them is none."""
    from leadertape.rip.plan import Check
    first, second = plan.items[:2]
    plan.report.checks += [Check(f"clipping:{second.id}", "TEST clips", "clipping", second.id, at=50.0),
                           Check("split:37.000", "TEST the change", "split", first.id)]
    assert {c["text"]: c["track"] for c in page(plan)["checks"]}["TEST the change"] == 0
    plan.join(0)
    at = {c["text"]: c["track"] for c in page(plan)["checks"]}
    assert at["TEST clips"] == 0 and "TEST the change" not in at
    assert "TEST clips" in page(plan)["tracks"][0]["checks"]
    plan.set_make(0, False)
    assert "TEST clips" not in [c.text for c in plan.to_check()]


# --- both ---------------------------------------------------------------------------------------------------------

def test_which_tracks_are_cleaned_follows_them(plan):
    plan.set_cleanup(CleanSpec(declick="normal", tracks={3}), None)
    plan.split(0, 20.0)
    assert plan.options.clean.tracks == {4}
    plan.split(3, HIDDEN)
    assert plan.options.clean.tracks == {4, 5}                                # (both halves of one that was)
    plan.join(0)
    assert plan.options.clean.tracks == {3, 4}


def test_undoing_puts_everything_back(plan):
    """A split, a join and a separate, each undone with what the page had been told before it (`arrangement`)."""
    plan.set_trim(1, end=63.0)
    plan.split(2, HIDDEN)
    plan.set_tags(3, title="Hidden")
    plan.set_make(3, False)
    for change in (lambda: plan.split(0, 20.0), lambda: plan.join(0), lambda: plan.split(1, 50.0), lambda: plan.join(2)):
        before, told = saved(plan), page(plan)["arrangement"]
        change()
        assert saved(plan) != before
        plan.rearrange(told)
        assert saved(plan)["decided"] == before["decided"] and saved(plan)["derived"] == before["derived"]
    plan.join(0)
    before, told = saved(plan), page(plan)["arrangement"]
    plan.separate(plan.items[0].parts[0].id)
    plan.rearrange(told)
    assert saved(plan)["derived"] == before["derived"]
    with pytest.raises(LeadertapeError, match="ID'd again since"):
        plan.rearrange({**told, "cuts": [{**told["cuts"][0], "release_id": "not there"}]})


def test_they_last_as_long_as_the_plan(plan):
    """Saved and opened, and with its tracks placed again."""
    plan.split(2, HIDDEN)
    plan.join(0)
    plan.split(0, 30.0)                          # (A2 is joined to what's split off A1 now)
    assert names(plan) == ["A1", "A1b", "B1", "B2"] and [p.position for p in plan.items[1].parts] == ["A2"]
    again = Plan.from_dict(saved(plan))
    assert saved(again) == saved(plan) and names(again) == names(plan)
    again.resegment()
    assert saved(again) == saved(plan)


def test_they_are_kept_when_the_tracks_are_ided_again(plan, identified):
    """ID tracks run again, as a new measured part with what was decided kept and the rest worked out again."""
    plan.split(2, HIDDEN)
    plan.join(0)
    again = Plan.from_dict({**saved(plan), "measured": json.loads(identified[1])["measured"]})
    again.resegment()
    assert names(again) == ["A1", "B1", "B2"] and saved(again) == saved(plan)


def test_the_files_are_made_of_what_was_split_and_joined(plan):
    plan.options.output.archive = True
    plan.split(2, HIDDEN)
    plan.join(0)
    with events.listening(lambda e: None):
        folder = pipeline.render(plan)
    from leadertape.sound import audio
    from mutagen.mp3 import MP3
    made = sorted(folder.glob("*.mp3"))
    assert len(made) == 3
    # Check the music after decoding. The MP3 container includes encoder delay and padding.
    rates = {p: audio.probe(p)["sample_rate"] for p in made}
    assert all(rate > 0 for rate in rates.values())
    first = next(p for p in made if "First" in p.name)
    rate = rates[first]
    assert len(audio.decode_mono(first, sr=rate)) / rate == pytest.approx(63.4, abs=0.1)
    tags = MP3(next(p for p in made if "B2" in p.name)).tags
    assert str(tags["TIT2"]) == "B2" and "TRCK" not in tags and str(MP3(first).tags["TRCK"]) == "1/3"
    report = plan.report_file.read_text()
    assert "Joined into one file: A1 First has A2 Second in it." in report and "| B2 |" in report
    assert arranging.not_recorded(plan) == plan.unrecorded
