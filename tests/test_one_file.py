"""The whole rip as one file, as well as its tracks (rip/one_file.py): what's in it and where, its cue sheet, what it's
called, and that it's kept, made again and replaced by itself. On a synthetic TEST recording of two sides."""

import json
import shutil
import threading
from pathlib import Path

import numpy as np
import pytest

from leadertape import events, paths
from leadertape.rip import one_file, pipeline, reporting
from leadertape.rip.finished import Kept
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.server.written import Written, keep_one_file, own_one_file, stamp, would_write
from leadertape.sound import audio
from leadertape.sound.sound_types import CleanSpec, LoudSpec

from conftest import TWO_SIDES, make_recording, offline
from test_runs_on import make, samples

SR = 48000
LIST = ("TEST Artist – TEST EP\nLookup: none\nA1 First 0:40\nA2 Second 0:40\nB1 Third 0:40\nB2 Fourth 0:35\n")


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """The record, with its tracks ID'd: the plan as saved, and the cache it's opened with."""
    root = tmp_path_factory.mktemp("one-file")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LEADERTAPE_HOME", str(root / "home"))
        mp.setenv("LEADERTAPE_CACHE", str(root / "cache"))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        rec = make_recording(root / "TEST record.aif", TWO_SIDES)
        with events.listening(lambda e: None):
            plan = pipeline.analyse(pipeline.Options(audio=rec, tracklist_text=LIST, notify=False), offline())
        return json.dumps(plan.to_dict()), root / "cache"


@pytest.fixture
def plan(saved, tmp_path):
    shutil.copytree(saved[1], paths.cache(), dirs_exist_ok=True)
    return opened(saved, tmp_path / "out")


def opened(saved, out: Path, **spec) -> Plan:
    plan = Plan.from_dict(json.loads(saved[0]))
    plan.options.out_root = out
    plan.options.output = OutputSpec(**{"formats": ["flac"], "one_file": True, **spec})
    return plan


def recorded(plan: Plan) -> np.ndarray:
    return samples(plan.recording)


def spans(plan: Plan) -> list[tuple[int, int]]:
    """Each side of it, in the recording's samples."""
    return [tuple(round(t * SR) for t in one_file.span(plan, side)) for side in one_file.sides(plan)]


# --- the file ------------------------------------------------------------------------------------------------------

def test_the_sides_are_in_it_end_to_end_as_they_were_recorded(plan):
    """Each from its first track's start to its last's end, gaps and all, with nothing of what's between the sides; at one
    level, and only its sides' ends fading. In the tracks' folder, named after the album, and tagged with no number."""
    assert [it.side for it in plan.items] == ["A", "A", "B", "B"]
    make(plan)
    whole = plan.one_file.files["flac"]
    assert whole == plan.folder / "TEST EP.flac" and whole.exists()
    x, was, sides = samples(whole), recorded(plan), spans(plan)
    assert len(x) == sum(b - a for a, b in sides) == round(one_file.starts(plan)[1] * SR)
    at, fade = 0, round(0.25 * SR)
    gain = 10 ** (plan.one_file.gain / 20)
    for a, b in sides:
        assert np.abs(x[at + fade:at + b - a - fade] - gain * was[a + fade:b - fade]).max() < 1e-5
        assert np.abs(x[at:at + 40]).max() < 1e-4 and np.abs(x[at + b - a - 40:at + b - a]).max() < 1e-4
        at += b - a
    assert audio.peak_db(whole) == pytest.approx(audio.PEAK_TARGET_DB, abs=0.02)
    from mutagen.flac import FLAC
    tags = FLAC(whole)
    assert (tags["TITLE"], tags["ARTIST"], tags["ALBUM"], tags["ALBUMARTIST"]) == (
        ["TEST EP"], ["TEST Artist"], ["TEST EP"], ["TEST Artist"]) and "TRACKNUMBER" not in tags


def test_the_tracks_are_the_same_with_it_or_without(saved, plan, tmp_path):
    make(plan)
    without = make(opened(saved, tmp_path / "without", one_file=False))
    assert without.one_file is None and not list(without.folder.glob("*.cue"))
    for a, b in zip(plan.items, without.items):
        assert a.file.read_bytes() == b.file.read_bytes()
    assert sorted(f.name for f in plan.folder.iterdir()) == sorted(
        [f.name for f in without.folder.iterdir()] + ["TEST EP.flac", "TEST EP.cue"])


def test_its_cue_sheet_says_where_each_track_starts_in_it(plan):
    """In 75ths of a second, by the file's own time; one beside each format's."""
    plan.options.output = OutputSpec(formats=["aiff", "mp3"], one_file=True, mp3="192")
    make(plan)
    aiff, mp3 = plan.one_file.files.values()
    assert (aiff, mp3) == (plan.folder / "AIFF" / "TEST EP.aiff", plan.folder / "MP3" / "TEST EP.mp3")
    offset, frames = 0, []
    for side, (a, b) in zip(one_file.sides(plan), spans(plan)):
        frames += [int((offset + round(plan.items[i].segment.cut_start * SR) - a) / SR * 75 + 1e-6) for i in side]
        offset += b - a
    assert frames[0] == 0
    for file, kind in ((aiff, "AIFF"), (mp3, "MP3")):
        cue = one_file.cue_of(file).read_text()
        assert f'FILE "{file.name}" {kind}' in cue and 'TITLE "TEST EP"' in cue
        assert [line.split()[-1] for line in cue.splitlines() if "INDEX 01" in line] == [
            f"{f // 4500:02d}:{f // 75 % 60:02d}:{f % 75:02d}" for f in frames]
        assert [line for line in cue.splitlines() if line.startswith("    TITLE")] == [
            f'    TITLE "{t}"' for t in ("First", "Second", "Third", "Fourth")]
    assert audio.loudness(mp3)[1] < 0 and plan.one_file.out_peak < 0


def test_a_track_left_out_is_in_it_only_between_two_that_arent(plan):
    whole = one_file.starts(plan)[1]
    plan.set_make(0, False)                       # (at a side's start: it isn't there)
    assert [list(side) for side in one_file.sides(plan)] == [[1], [2, 3]] and not one_file.left_in(plan)
    assert one_file.starts(plan)[1] < whole - 40
    plan.set_make(0, True)
    plan.split(1, plan.items[1].segment.music_start + 20)
    plan.set_make(1, False)                       # (between two)
    assert [it.out_title for it in one_file.left_in(plan)] == ["Second"]
    assert one_file.starts(plan)[1] == pytest.approx(whole, abs=0.001) and len(one_file.starts(plan)[0]) == 5
    [said, inside] = one_file.said(plan, dry_run=True)
    assert said.startswith("The whole rip as one file too: “TEST EP.flac”, 2:") and inside.startswith("“Second” is in that, ")
    for i in (2, 3, 4):
        plan.set_make(i, False)
    assert [list(side) for side in one_file.sides(plan)] == [[0]]


def test_its_sound_is_the_tracks_cleaned(plan):
    """What each track's file has, between its fades, is there in it, sample for sample; and what's between two is cleaned as
    they are, with no step where one goes into the other. With one track not to be cleaned, neither is what's beside it."""
    plan.set_output(OutputSpec(formats=["flac"], level="as-recorded", one_file=True))
    plan.set_cleanup(CleanSpec(derumble=True, declick="normal", dehiss=8.0), None)
    make(plan)
    assert plan.one_file.cleaned
    x, was = samples(plan.one_file.file), recorded(plan)
    starts, _ = one_file.starts(plan)
    for it, at in starts:
        track, i = samples(it.file), round(at * SR)
        fade = round(0.3 * SR)
        assert np.abs(x[i + fade:i + len(track) - fade] - track[fade:-fade]).max() < 2 / 2 ** 23
    gap = lambda y, i: y[i + SR // 2:i + 2 * SR]                                   # (what's between A1 and A2, 3 s long)
    [(_, zero), (second, at)] = starts[:2]
    i, j = round(at * SR) - 2 * SR - SR // 2, round(second.segment.cut_start * SR) - 2 * SR - SR // 2
    assert 4 < 20 * np.log10(np.std(gap(was, j)) / np.std(gap(x, i))) < 12
    for n in (round(plan.items[0].segment.cut_end * SR) - round(plan.items[0].segment.cut_start * SR), round(at * SR)):
        assert np.abs(np.diff(x[n - 5:n + 5], axis=0)).max() < 6 * np.std(np.diff(x[n - SR // 4:n - 50], axis=0))

    plan.set_cleanup(CleanSpec(derumble=True, declick="normal", dehiss=8.0, tracks={1, 3, 4}), None)
    side = one_file.sides(plan)[0]
    first, between, after = one_file.bits(plan, side, lambda i: i != 1)
    assert (first.cleaned, between.cleaned, after.cleaned) == (True, False, False)
    assert first.end == between.start and between.end == after.start
    assert between.of == (between.start - one_file.AROUND, between.end + one_file.AROUND)


def test_its_speed_is_corrected_and_its_loudness_is_one(plan):
    """Each side's as its tracks are, and the starts with it; and it's as loud as was asked for, through the limiter, under the
    ceiling."""
    plan.options.speed = 1.004
    plan.sides[1].wow = None
    plan.set_cleanup(None, LoudSpec(target_lufs=-7.0))
    make(plan)
    it, (starts, length) = plan.one_file, one_file.starts(plan)
    assert length == pytest.approx(1.004 * sum(b - a for a, b in spans(plan)) / SR, abs=0.001)
    assert len(samples(it.file)) == round(length * SR)
    assert starts[1][1] == pytest.approx(1.004 * (plan.items[1].segment.cut_start - plan.items[0].segment.cut_start), abs=0.001)
    assert it.limiter and it.out_lufs == pytest.approx(-7.0, abs=0.4) and it.out_peak <= -0.9


# --- its name, and its place ---------------------------------------------------------------------------------------

def test_its_name_when_the_album_has_none_and_when_a_track_has_it(plan):
    [rel] = plan.releases.values()
    plan.options.output.name = "{title}"
    plan.items[2].tags["title"] = "test ep"
    assert one_file.files(plan)["flac"].name == "TEST EP (one file).flac"
    plan.items[2].tags.clear()
    assert one_file.files(plan)["flac"].name == "TEST EP.flac"
    rel.album = ""
    assert one_file.files(plan)["flac"].name.startswith("Rip of ")


def test_a_format_that_cant_hold_it_is_left_out_and_said(plan):
    """An AIFF and a WAV hold 4 GB. (The recording's said to be longer than it is: 3 hours at 96 kHz.)"""
    plan.options.output = OutputSpec(formats=["aiff", "flac"], one_file=True)
    assert set(one_file.files(plan)) == {"aiff", "flac"} and one_file.why_not(plan) is None
    plan.recordings[0].sample_rate = 96000
    plan.items[1].segment.cut_end += 3 * 3600
    assert set(one_file.files(plan)) == {"flac"} and "too long for one AIFF" in one_file.why_not(plan)
    assert one_file.why_not(plan) in one_file.said(plan, dry_run=True)
    plan.options.output.rate = "44100"
    plan.options.output.bits = 16
    assert set(one_file.files(plan)) == {"aiff", "flac"}


def test_only_the_formats_that_fit_are_made_for_the_whole_rip(plan, monkeypatch):
    plan.options.output = OutputSpec(formats=["aiff", "flac"], one_file=True)
    monkeypatch.setattr(one_file, "MOST", 20_000_000)   # room for a track but not the album
    make(plan)
    assert all(it.files["aiff"].is_file() for it in plan.items)
    assert list(plan.one_file.files) == ["flac"]
    assert plan.one_file.file.is_file() and one_file.cue_of(plan.one_file.file).is_file()
    assert not list(plan.folder.rglob(".leadertape-*"))


# --- kept, made again, replaced ------------------------------------------------------------------------------------

def test_stopped_after_the_tracks_only_it_is_made(saved, plan, tmp_path):
    """The tracks are kept, though it was being made; and gone on with, it's as it would have been. It's kept by itself too:
    with a track's file gone, only that is made again."""
    folder, cancel, made = tmp_path / "rip", threading.Event(), []
    folder.mkdir()
    written = Written(folder)

    def sink(e):
        if e.kind == "made":
            made.append(e.track)
            written.track_made(e.track)
        if e.kind == "step" and e.track == 5:
            cancel.set()

    with pytest.raises(events.Cancelled):
        make(plan, written.start(plan), cancel, sink)
    assert made == [1, 2, 3, 4]
    assert not one_file.files(plan)["flac"].exists() and not list(plan.cache.glob("render-whole*"))
    again = opened(saved, tmp_path / "out")
    assert list(Written(folder).finished(again)) == [it.id for it in again.items]
    again.options.output.one_file = False                          # (the tracks are the same without it)
    assert len(Written(folder).finished(again)) == 4
    again.options.output.one_file = True

    def go_on(plan):
        cancel.clear()
        made.clear()
        make(plan, written.start(plan), None, lambda e: (made.append(e.text), written.track_made(e.track)) if e.kind == "made" else None)
        return [t for t in made if "kept" not in t]

    [only] = go_on(again)
    assert only.startswith("  TEST EP")
    fresh = make(opened(saved, tmp_path / "fresh"))
    assert again.one_file.file.read_bytes() == fresh.one_file.file.read_bytes()
    assert again.one_file.gain == fresh.one_file.gain
    again.items[2].file.unlink()
    third = opened(saved, tmp_path / "out")
    [only] = go_on(third)
    assert only.startswith("  TEST Artist - Third") and third.one_file.out_lufs == fresh.one_file.out_lufs


def test_its_own_file_from_the_last_make_is_known(plan, tmp_path):
    """What a make replaces without asking: it and its cue sheet as that make left them. Saved with the plan, it's there again."""
    assert own_one_file(tmp_path) == {}
    make(plan)
    was = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert was.one_file.files == plan.one_file.files and was.one_file.out_lufs == plan.one_file.out_lufs
    files = would_write(plan)[0]
    assert len(files) == 5 and [f.name for f in files[4]] == ["TEST EP.flac", "TEST EP.cue"]
    keep_one_file(tmp_path, plan)
    assert own_one_file(tmp_path) == {str(f): stamp(f) for f in files[4]}
    make(plan)
    assert own_one_file(tmp_path)[str(files[4][0])] != stamp(files[4][0])
    plan.options.output.one_file = False
    make(plan)
    keep_one_file(tmp_path, plan)
    assert own_one_file(tmp_path) == {}


def test_the_report_says_so(plan):
    make(plan)
    [line] = [n for n in reporting.gather(plan, dry_run=False, report=plan.result).notes if "one file" in n]
    assert line.startswith("The whole rip is one file too: “TEST EP.flac”, 2:") and "LUFS" in line
    assert line in plan.report_file.read_text()
    plan.options.output.one_file = False
    assert not one_file.said(plan, dry_run=True)
