"""A rip of several recordings: a record's sides, recorded one at a time (rip/sources.py). They're one rip with one
timeline: its tracks are found on each recording, none runs from one into the next, and each is made from its own. On
synthetic TEST recordings of the two sides of a record, the second at another rate."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.catalogs import metadata
from leadertape.rip import again, archive, one_file, pipeline, preview
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.rip.sources import at_time, laid_out
from leadertape.rip.unreleased import Known, known_of
from leadertape.server.views import summarise
from leadertape.sound import audio
from leadertape.sound.sound_types import CleanSpec

from conftest import GROOVE, UP, make_recording, offline

LIST = "TEST Artist – TEST EP\nLookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35\n"
# Music at 7–47 and 50–90 s; and at 5–45 and 48–83 s.
SIDE_A = ((3, *UP), (4, *GROOVE), (40, 0.3, 220), (3, *GROOVE), (40, 0.3, 330), (23.4, *GROOVE))
SIDE_B = ((5, *GROOVE), (40, 0.3, 440), (3, *GROOVE), (35, 0.3, 550), (22, *GROOVE), (2, *UP))
A_S, B_AT = 113.4, 114.0         # side A's length, and where side B starts on the timeline: a whole second


class Catalog:
    """A record of three sides, whose third wasn't recorded, and has a track on side A that wasn't either."""
    name, label, searchable = "musicbrainz", "TEST MusicBrainz", True
    LINK = "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001"
    TRACKS = (("A1", "First", 40.0), ("A2", "Second", 40.0), ("A3", "Left out", 95.0), ("B1", "Third", 40.0),
              ("B2", "Fourth", 35.0), ("C1", "Fifth", 200.0))

    def find(self, artist, album, titles, catno): return None
    def same_pressing(self, rel): return None

    def read(self, url):
        return metadata.Release(
            artist="TEST Artist", album="TEST EP", year="2026", genre="House", total=len(self.TRACKS), art_url=None,
            source="musicbrainz", tracks=[metadata.Track(number=n, title=t, artist="TEST Artist", duration=d, position=p)
                                          for n, (p, t, d) in enumerate(self.TRACKS, 1)])


@pytest.fixture(scope="module")
def sides(tmp_path_factory):
    root = tmp_path_factory.mktemp("sides")
    a, b48, b = root / "TEST side A.aif", root / "side-b-48.aif", root / "TEST side B.aif"
    make_recording(a, SIDE_A)
    make_recording(b48, SIDE_B)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(b48), "-ar", "44100", "-c:a", "pcm_s24be", str(b)], check=True)
    return a, b, b48


def ided(files, tmp_path: Path, text: str = LIST, known=None, **options) -> Plan:
    """The plan ID tracks makes, as it's saved and opened again."""
    first, *more = files
    opts = pipeline.Options(audio=first, more=more, tracklist_text=text, notify=False, out_root=tmp_path / "out", **options)
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline([Catalog()]), known)
    return again_opened(plan)


def again_opened(plan: Plan) -> Plan:
    out = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    out.options.out_root = plan.options.out_root
    return out


@pytest.fixture(scope="module")
def saved(sides, tmp_path_factory):
    """The two sides, ID'd: the plan as saved, and the cache it's opened with."""
    root = tmp_path_factory.mktemp("ided")
    with pytest.MonkeyPatch.context() as mp:
        for name in ("HOME", "CACHE"):
            mp.setenv(f"LEADERTAPE_{name}", str(root / name.lower()))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        return json.dumps(ided(sides[:2], root).to_dict()), root / "cache"


@pytest.fixture
def plan(saved, tmp_path):
    shutil.copytree(saved[1], paths.cache(), dirs_exist_ok=True)
    plan = Plan.from_dict(json.loads(saved[0]))
    plan.options.out_root = tmp_path / "out"
    plan.options.output = OutputSpec(formats=["flac"])
    return plan


def music(plan: Plan) -> list[tuple[float, float]]:
    return [(plan.offset + it.segment.music_start, plan.offset + it.segment.music_end) for it in plan.items]


def near(pairs, wanted, within=0.4):
    assert len(pairs) == len(wanted)
    for got, want in zip(pairs, wanted):
        assert got == pytest.approx(want, abs=within)


def make(plan: Plan) -> list[events.Event]:
    said = []
    with events.listening(said.append):
        pipeline.render(plan)
    return said


def test_each_starts_a_whole_second_after_the_one_before():
    assert laid_out([113.4, 60.0, 10.0]) == [0.0, 114.0, 174.0]
    assert laid_out([113.4, 60.0], 0.5) == [0.0, 113.5]              # (whole seconds from the start point)
    assert laid_out([]) == [] and laid_out([5.0]) == [0.0]


def test_the_release_is_found_across_the_recordings(plan, sides):
    """Every track, in order, each on its own recording, on one timeline."""
    a, b, _ = sides
    assert [r.path for r in plan.recordings] == [a, b] and [r.at for r in plan.recordings] == [0.0, B_AT]
    assert [it.title for it in plan.items] == ["First", "Second", "Third", "Fourth"]
    assert [plan.source_of(it).n for it in plan.items] == [0, 0, 1, 1]
    near(music(plan), [(7, 47), (50, 90), (B_AT + 5, B_AT + 45), (B_AT + 48, B_AT + 83)])
    assert plan.duration == pytest.approx(B_AT + 107, abs=0.01)
    assert [s.name for s in plan.sides] == ["A", "B"]


def test_which_of_a_release_s_tracks_are_on_them_is_worked_out_across_both(sides, tmp_path):
    """The lengths say which: side B's first track is the release's fourth, not its first."""
    plan = ided(sides[:2], tmp_path, Catalog.LINK)
    assert [(it.position, it.track.number, plan.source_of(it).n) for it in plan.items] == [
        ("A1", 1, 0), ("A2", 2, 0), ("B1", 4, 1), ("B2", 5, 1)]
    assert plan.not_recorded == ["TEST Artist – TEST EP: Left out, Fifth"]
    assert any("are on the recordings" in n for n in plan.report.notes)


def test_no_track_runs_across_the_join(plan):
    second, third = plan.items[1].segment, plan.items[2].segment
    assert second.cut_end <= A_S and third.cut_start >= B_AT
    assert plan.track_bounds(1)[1] == pytest.approx(A_S, abs=0.01) and plan.track_bounds(2)[0] == B_AT
    with pytest.raises(LeadertapeError):
        plan.move_split(1, 100.0)
    assert not plan.can_run_on(1) and not any(c.kind == "split" and c.track == plan.items[1].id for c in plan.report.checks)


def test_a_track_is_saved_in_its_own_recording_s_time(plan):
    """So the other recordings can come and go, and its times stay right."""
    d = json.loads(json.dumps(plan.to_dict()))
    third = d["measured"]["tracks"][2]
    assert third["recording"] == plan.recordings[1].checksum
    assert d["derived"]["segments"][third["id"]]["music_start"] == pytest.approx(5, abs=0.4)
    plan.set_trim(2, start=B_AT + 5.5)
    d = plan.to_dict()
    assert d["decided"]["trims"][third["id"]]["start"] == 5.5
    assert again_opened(plan).items[2].segment.cut_start == B_AT + 5.5


def test_each_track_is_made_from_its_own_recording(plan):
    """At its own recording's rate, whatever the other's is; sample for sample, but for the gain."""
    make(plan)
    for it in plan.items:
        on = plan.source_of(it)
        info = audio.probe(it.files["flac"])
        assert info["sample_rate"] == on.info["sample_rate"] == (48000, 44100)[on.n]
        assert info["duration"] == pytest.approx(it.segment.cut_end - it.segment.cut_start, abs=0.001)
        tone = {"First": 220, "Second": 330, "Third": 440, "Fourth": 550}[it.title]
        x = heard(it.files["flac"], info["sample_rate"])[: info["sample_rate"] * 20]
        assert np.argmax(np.abs(np.fft.rfft(x))) / 20 == pytest.approx(tone, abs=1)
    assert plan.result.warnings == []


def heard(path: Path, sr: int) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def test_the_report_and_the_cue_sheets_are_of_both(plan, sides, tmp_path):
    """The cue sheet and the splits file beside each recording list its own tracks, at its own times."""
    mine = [tmp_path / f.name for f in sides[:2]]
    for f, copy in zip(sides[:2], mine):
        shutil.copy(f, copy)
    for r, copy in zip(plan.recordings, mine):
        r.path = copy
    plan.options.output.archive = True
    make(plan)
    text = plan.report_file.read_text()
    assert "TEST side A.aif, TEST side B.aif" in text and "The original recordings were not modified" in text
    for copy, names, first in zip(mine, (["First", "Second"], ["Third", "Fourth"]), (7, 5)):
        cue, splits = archive.names(copy)
        titles = [line.split('"')[1] for line in cue.read_text().splitlines() if line.strip().startswith("TITLE")]
        assert titles == ["TEST EP", *names] and f'FILE "{copy.name}"' in cue.read_text()
        doc = json.loads(splits.read_text())
        assert [t["title"] for t in doc["tracks"]] == names and doc["recording"] == copy.name
        assert doc["tracks"][0]["music_start"] == pytest.approx(first, abs=0.4)


def test_the_whole_rip_as_one_file_is_the_sides_end_to_end(plan):
    """At the higher of their rates."""
    plan.options.output.one_file = True
    make(plan)
    starts, length = one_file.starts(plan)
    whole = plan.one_file.files["flac"]
    assert audio.probe(whole)["sample_rate"] == 48000 and audio.probe(whole)["duration"] == pytest.approx(length, abs=0.01)
    a = sum(e - s for s, e in [one_file.span(plan, one_file.sides(plan)[0])])
    assert [it.title for it, _ in starts] == ["First", "Second", "Third", "Fourth"]
    assert starts[2][1] == pytest.approx(a, abs=0.001)
    x = heard(whole, 48000)
    third = x[round((starts[2][1] + 2) * 48000):][:48000 * 20]
    assert np.argmax(np.abs(np.fft.rfft(third))) / 20 == pytest.approx(440, abs=1)


@pytest.mark.parametrize("variant", ["original", "cleaned"])
def test_a_stretch_plays_on_across_the_join(plan, variant, tmp_path):
    """The end of side A, the moment between them, and the start of side B, as the timeline has them."""
    plan.set_cleanup(CleanSpec(derumble=True), None)
    out = preview.preview(plan, 85.0, B_AT + 9, variant, tmp_path / "out.wav")
    x = heard(out, 48000)
    assert len(x) / 48000 == pytest.approx(B_AT + 9 - 85, abs=0.01)

    def tone(at: float) -> float:
        part = x[round((at - 85) * 48000):][:48000 * 2]
        return np.argmax(np.abs(np.fft.rfft(part))) / 2
    assert tone(86) == pytest.approx(330, abs=1) and tone(B_AT + 6) == pytest.approx(440, abs=1)
    between = x[round((A_S + 0.05 - 85) * 48000):round((B_AT - 0.05 - 85) * 48000)]
    assert np.abs(between).max() < 1e-4


def test_with_no_release_each_recording_is_a_side(sides, tmp_path):
    plan = ided(sides[:2], tmp_path, "Lookup: none\n")
    assert [it.position for it in plan.items] == ["A1", "A2", "B1", "B2"]
    near(music(plan), [(7, 47), (50, 90), (B_AT + 5, B_AT + 45), (B_AT + 48, B_AT + 83)], 1.0)
    # Fewer tracks than there are gaps for: the join is a change whatever else is.
    plan = ided(sides[:2], tmp_path, "Lookup: none\nCount: 2\n")
    assert [(it.position, plan.source_of(it).n) for it in plan.items] == [("A1", 0), ("B1", 1)]
    with pytest.raises(LeadertapeError, match="2 recordings"):
        ided(sides[:2], tmp_path, "Lookup: none\nCount: 1\n")


def test_a_hum_in_one_recording_is_said_and_fixed_there(sides, tmp_path):
    """Side B recorded on another day hums, and side A doesn't: the check says which, and Fix is for that recording alone."""
    hums = tmp_path / "TEST side B hums.aif"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(sides[2]), "-f", "lavfi", "-i",
                    "aevalsrc='0.006*sin(2*PI*50*t)+0.004*sin(2*PI*150*t)+0.003*sin(2*PI*250*t)':s=48000:d=107", "-filter_complex",
                    "[1:a]pan=stereo|c0=c0|c1=c0[h];[0:a][h]amix=inputs=2:normalize=0", "-c:a", "pcm_s24be", str(hums)], check=True)
    plan = ided((sides[0], hums), tmp_path)
    (fault,) = [f for f in plan.faults if f.kind == "hum"]
    assert plan.source_of(fault).n == 1 and plan.fault_key(fault) == "hum 2"
    (check,) = [c for c in plan.report.checks if c.kind == "hum"]
    assert check.text.startswith("Recording 2: There's mains hum") and plan.fix_for(check) == "hum 2"
    page = summarise(plan, "TEST", tmp_path)
    assert [(f["kind"], f["on"]) for f in page["settings"]["fixes"] if "hum" in f["kind"]] == [("hum 2", False)]
    plan.set_fix("hum 2", True)
    with pytest.raises(LeadertapeError):
        plan.set_fix("hum", True)
    a, b = plan.sources
    assert not plan.fix_stages(a) and [s.step for s in plan.fix_stages(b)] == ["hum"]
    plan.options.output = OutputSpec(formats=["flac"])
    make(plan)
    assert any(line.startswith("Recording 2: ") and "hum" in line.lower() for line in plan.result.chain)


def test_side_b_added_once_side_a_was_id_d(sides, plan, tmp_path):
    """What was set of side A's tracks stays as it was, to the last digit, and side B's tracks are found."""
    text = LIST[:LIST.index("B1")]
    first = ided(sides[:1], tmp_path, text)
    first.set_trim(0, start=6.5)
    first.items[1].tags["title"] = "Second (Edit)"
    new = ided(sides[:2], tmp_path, known=[Known(None, *known_of(first)), Known()])
    kept = again.keep(first, new)
    assert kept.edges and new.items[0].trim_in == 6.5 and new.items[0].segment.cut_start == 6.5
    assert new.items[1].out_title == "Second (Edit)" and [plan.source_of(it).n for it in new.items] == [0, 0, 1, 1]
    near(music(new)[2:], music(plan)[2:])


def test_the_order_turned_round_keeps_what_was_set(sides, tmp_path):
    """Side B was added first: what was set of each track goes with its recording."""
    old = ided((sides[1], sides[0]), tmp_path,
               "TEST Artist – TEST EP\nLookup: none\nThird 0:40\nFourth 0:35\nFirst 0:40\nSecond 0:40\n")
    at = old.recordings[1].at
    old.set_trim(2, start=at + 6.5)
    old.set_cleanup(CleanSpec(declick="light"), None)
    old.mark(at + 20.0, (at + 19.9, at + 20.1))
    new = ided(sides[:2], tmp_path, "TEST Artist – TEST EP\nLookup: none\nFirst 0:40\nSecond 0:40\nThird 0:40\nFourth 0:35\n")
    again.keep(old, new)
    first = next(it for it in new.items if it.title == "First")
    assert first.trim_in == 6.5 and first.segment.cut_start == 6.5
    assert [m.at for m in new.marks] == [pytest.approx(20.0)]


def test_a_clean_up_learns_from_each_recording_by_itself(plan):
    plan.set_cleanup(CleanSpec(derumble=True, dehiss=6.0), None)
    a, b = (plan.cleaning_of(s) for s in plan.sources)
    assert [s.step for s in a.stages] == [s.step for s in b.stages]
    assert a.noise and b.noise
    for on, by in zip(plan.sources, (a, b)):
        assert all(0 <= s < e <= on.length for s, e in by.noise.stretches)
    make(plan)
    assert all(it.cleaned for it in plan.items)


def test_a_time_is_in_the_recording_that_s_playing(plan):
    a, b = plan.sources
    assert [at_time(plan.sources, t).n for t in (0, 100, B_AT - 0.01, B_AT, B_AT + 50)] == [0, 0, 0, 1, 1]
    assert b.own(B_AT + 5) == 5 and b.moved(5) == B_AT + 5 and a.own(5) == 5
