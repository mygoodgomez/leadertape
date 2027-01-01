"""analyse → Plan → (save, load, edit) → render, on a synthetic TEST recording, offline (no lookups)."""

import json
import shutil
import subprocess
import threading
import time

import numpy as np
import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.rip import pipeline, recording_cache, waveform
from leadertape.rip.plan import Plan
from leadertape.sound import audio
from leadertape.sound.cleanup.clean import CleanSpec

from conftest import LONGER, longer, make_recording, offline


def quiet(fn, *a):
    got = []
    with events.listening(got.append):
        return fn(*a), got


@pytest.mark.cold_cache
def test_analyse_finds_tracks_and_reports_steps(job):
    plan, got = quiet(pipeline.analyse, job, offline())
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[0].segment.music_start == pytest.approx(1.0, abs=0.05)
    assert plan.items[1].segment.music_start == pytest.approx(39.0, abs=0.05)
    assert {e.step for e in got if e.kind == "step"} >= {"checksum", "analyse"}
    # Placed by their lengths and the gaps between them, as every release is: nothing is said about it, and there's
    # no step to check the tracks against previews.
    assert "match" not in {e.step for e in got if e.kind == "step"}
    assert not [c for c in plan.report.checks if c.kind in ("preview", "not_found")]
    assert not any("preview" in n for n in plan.report.notes)
    peaks = np.load(plan.peaks_file)
    assert peaks.shape == (pytest.approx(6100, abs=2), 2) and peaks[:, 0].min() < -0.2 < 0.2 < peaks[:, 1].max()


def test_where_the_tracks_are_is_said_as_soon_as_theyre_found(job):
    """One event has every track, in order, with the starts and ends the plan gets, before the recording is checked;
    and in the recording's own time, whatever part of it was skipped."""
    from leadertape.rip import pipeline as p
    for start in (0.0, 0.5):
        job.start = start
        plan, got = quiet(p.analyse, job, offline())
        kinds = [(e.kind, e.step) for e in got if e.kind in ("found", "step")]
        assert kinds[kinds.index(("found", None)) - 1:] == [("step", "analyse"), ("found", None), ("step", "level")]
        [said] = [e.tracks for e in got if e.kind == "found"]
        assert [t["title"] for t in said] == ["First", "Second"]
        assert [(t["start"], t["end"]) for t in said] == [
            (pytest.approx(start + it.segment.cut_start), pytest.approx(start + it.segment.cut_end)) for it in plan.items]


def test_where_the_tracks_are_isnt_printed(capsys):
    """(The command line has them in its report.)"""
    events.emit("found", "", tracks=[{"position": "A1", "title": "First", "start": 0.0, "end": 35.0}])
    assert capsys.readouterr().out == ""


def test_plan_survives_saving(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job, offline())
    path = tmp_path / "plan.json"
    plan.save(path)
    again = Plan.load(path)
    assert again.to_dict() == plan.to_dict()
    assert [it.make for it in again.items] == [True, True]
    rel = again.releases[again.items[0].release_id]
    assert again.items[0].track is None or again.items[0].track in rel.tracks


def test_giving_a_genre_takes_its_warning_off(job):
    """The release had no genre, so it was on the list to check; setting one under Edit release info takes it off,
    even with the album renamed in an earlier edit."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    key = plan.items[0].release_id
    rel = plan.releases[key]
    rel.genre = ""
    text = f"No genre for {rel.artist} – {rel.album} (it's tagged Electronic): set one under Edit release info."
    plan.report.warn(text, "release", about="genre", release=key)
    plan.set_tags(0, album="TEST EP (Remastered)")
    assert text in [c.text for c in plan.to_check()]
    plan.set_tags(0, genre="Techno")
    assert text not in plan.report.warnings and text not in [c.text for c in plan.to_check()]


def test_edit_then_render(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job, offline())
    first = plan.items[0].id
    doubt = plan.report.doubt(first, plan.items[0].segment.split_after.time, "a doubt")
    assert doubt in plan.to_check() and doubt.kind == "split" and doubt.track == first
    plan.move_split(0, 37.0)                      # 0.5 s before the gap's middle: still in the gap
    assert plan.overrides[first] == pytest.approx(37.0) and not plan.report.uncertain
    assert doubt not in plan.to_check()
    plan.set_tags(1, title="Second (Edit)", genre="Techno")
    path = tmp_path / "plan.json"
    plan.save(path)
    plan = Plan.load(path)
    out, got = quiet(pipeline.render, plan)
    files = sorted(p.name for p in out.glob("*.mp3"))
    assert files == ["TEST Artist - First.mp3", "TEST Artist - Second (Edit).mp3"]
    assert abs(audio.probe(out / files[0])["duration"] - 35.42) < 0.1
    # The report is named after the release, so another rip on the same day doesn't replace it.
    assert plan.report_file == out / "TEST Artist - TEST EP - Leadertape report.md"
    report = plan.report_file.read_text()
    assert "Second (Edit)" in report and "Techno" in report
    # A second render doesn't pile up warnings or reuse the first one's results.
    out2, _ = quiet(pipeline.render, plan)
    assert plan.report_file.read_text().count("Check these") == report.count("Check these")


@pytest.mark.parametrize("cache", ["emptied", "in another place"])
def test_a_saved_rip_can_be_changed_whatever_became_of_the_cache(job, tmp_path, monkeypatch, cache):
    """macOS may empty ~/Library/Caches, and a Mac set up from a backup has none (Time Machine leaves it out). A
    saved rip works out where its cached files are now, not where they were, and makes its analysis copy and
    waveform again when they're needed: its tracks' starts and ends and its cleanup still change, as they would
    have with the cache in place."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    path = tmp_path / "plan.json"
    plan.save(path)
    peaks = np.load(plan.peaks_file)

    def edited(p):
        p.set_trim(0, start=5.0, end=20.0)
        p.set_cleanup(CleanSpec(derumble=True, declick="normal", dehiss=6.0), None)
        return p

    expected = edited(Plan.load(path))
    if cache == "emptied":
        shutil.rmtree(paths.cache())
    else:
        monkeypatch.setenv("LEADERTAPE_CACHE", str(tmp_path / "another cache"))
    again = edited(Plan.load(path))
    assert again.cache == paths.cache() / plan.cache.name
    assert [it.segment for it in again.items] == [it.segment for it in expected.items]
    assert again.stages == expected.stages and again.gap == expected.gap
    assert again.sources[0].analysis_file.exists() and np.array_equal(again.peaks(), peaks)


def test_a_rip_whose_recording_and_cache_are_both_gone_says_so(job, tmp_path):
    """With neither its recording nor its analysis copy, a rip can't work out where its tracks start and end:
    it says the recording can't be found."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    path = tmp_path / "plan.json"
    plan.save(path)
    shutil.rmtree(paths.cache())
    plan.recording.unlink()
    again = Plan.load(path)
    for change in (lambda: again.set_trim(0, start=5.0), again.peaks):
        with pytest.raises(LeadertapeError, match="Can't find “TEST recording.aif”"):
            change()


def test_trim_sets_where_a_track_starts_and_ends(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job, offline())
    auto = plan.items[0].segment.cut_start
    plan.set_trim(0, start=5.0, end=20.0)
    seg = plan.items[0].segment
    assert (seg.cut_start, seg.cut_end) == (pytest.approx(5.0), pytest.approx(20.0))
    assert seg.length == pytest.approx(15.0, abs=0.05)              # the music is clamped to the file
    assert not plan.report.find("cut_off", plan.items[0].id)        # cut short on purpose, so not flagged
    path = tmp_path / "plan.json"
    plan.save(path)
    plan = Plan.load(path)
    assert (plan.items[0].trim_in, plan.items[0].trim_out) == (5.0, 20.0)
    out, _ = quiet(pipeline.render, plan)
    assert audio.probe(out / "TEST Artist - First.mp3")["duration"] == pytest.approx(15.0, abs=0.1)

    plan.set_trim(0, start=None)                                    # back to automatic; the end stays
    assert plan.items[0].segment.cut_start == pytest.approx(auto) and plan.items[0].trim_out == 20.0


def test_trim_is_refused_outside_the_track_or_too_short(job):
    plan, _ = quiet(pipeline.analyse, job, offline())
    with pytest.raises(LeadertapeError, match="outside"):
        plan.set_trim(1, start=10.0)                                # before the split, in the first track
    plan.set_trim(0, end=20.0)
    with pytest.raises(LeadertapeError, match="shorter than"):
        plan.set_trim(0, start=19.5)
    assert (plan.items[0].trim_in, plan.items[0].trim_out) == (None, 20.0)


def test_an_edge_pushed_with_its_split_lands_on_it(job):
    """Dragging a track's end past the split moves the split there, then the end; the split snaps to the
    10 ms frames, so the end, a few ms past it, goes to the split instead of being refused."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    to = plan.offset + plan.items[0].segment.split_after.time + 0.304
    plan.move_split(0, to)
    split = plan.items[0].segment.split_after.time
    assert split + plan.offset != pytest.approx(to, abs=0.001)      # snapped
    plan.set_trim(0, end=to)
    plan.set_trim(1, start=to)
    assert plan.items[0].segment.cut_end == pytest.approx(split)
    assert plan.items[1].segment.cut_start == pytest.approx(to - plan.offset)
    with pytest.raises(LeadertapeError, match="outside"):
        plan.set_trim(0, end=to + 0.05)                             # more than a frame past: still refused


def test_moving_a_split_drops_a_trim_that_no_longer_fits(job):
    plan, _ = quiet(pipeline.analyse, job, offline())
    split = plan.items[0].segment.split_after.time
    plan.set_trim(1, start=split + 0.2)
    assert plan.items[1].segment.cut_start == pytest.approx(split + 0.2)
    plan.move_split(0, split + 0.3)                                 # now the second track can't start there
    assert plan.items[1].trim_in is None and plan.items[1].segment.cut_start >= split + 0.3


def test_eq_is_applied_and_reported(job, tmp_path):
    from leadertape.sound.cleanup.clean import EqSpec
    plan, _ = quiet(pipeline.analyse, job, offline())
    plan.set_eq(EqSpec(high_shelf_hz=5000, high_shelf_db=-4))
    path = tmp_path / "plan.json"
    plan.save(path)
    plan = Plan.load(path)
    assert plan.options.eq == EqSpec(high_shelf_hz=5000, high_shelf_db=-4)
    out, _ = quiet(pipeline.render, plan)
    assert len(list(out.glob("*.mp3"))) == 2
    assert "EQ: high shelf -4.0 dB above 5.0 kHz" in plan.report_file.read_text()


def test_eq_saved_before_the_low_shelf_and_bell_loads_flat_for_them(job, tmp_path):
    """Plans saved when the EQ was only a high shelf."""
    from leadertape.sound.cleanup.clean import EqSpec
    plan, _ = quiet(pipeline.analyse, job, offline())
    path = tmp_path / "plan.json"
    plan.save(path)
    d = json.loads(path.read_text())
    d["decided"]["options"]["eq"] = {"high_shelf_hz": 5000, "high_shelf_db": -4}
    path.write_text(json.dumps(d))
    assert Plan.load(path).options.eq == EqSpec(high_shelf_hz=5000, high_shelf_db=-4)
    assert not list(plan.cache.glob("*-eq.wav"))                       # its scratch files are gone


def test_move_split_outside_the_gap_is_refused(job):
    plan, _ = quiet(pipeline.analyse, job, offline())
    with pytest.raises(LeadertapeError):
        plan.move_split(0, 0.5)            # before the first track's music


@pytest.mark.cold_cache
def test_cancel_stops_the_run(job):
    cancel = threading.Event()
    cancel.set()
    with events.listening(lambda e: None, cancel), pytest.raises(events.Cancelled):
        pipeline.analyse(job, offline())


def test_cancel_kills_a_child_process():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with events.listening(lambda e: None, cancel), pytest.raises(events.Cancelled):
        events.run(["sleep", "30"])


@pytest.mark.cold_cache
def test_the_hiss_is_learned_from_the_groove_under_a_loud_rumble(job):
    """A side whose lead-in and run-out rumble far louder than they hiss, swelling once a turn as a warped record's
    does: both are found whole, to learn the hiss from, as the tracks are ID'd and when dehiss is turned on after."""
    sr, rng = 48000, np.random.default_rng(3)
    t = np.arange(32 * sr) / sr
    x = rng.normal(0, 0.0005, len(t)) + 0.03 * np.sin(2 * np.pi * 8 * t) * np.sin(np.pi * t / 1.8) ** 4
    x[6 * sr:26 * sr] += 0.3 * np.sin(2 * np.pi * 220 * t[6 * sr:26 * sr])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0", "-ac", "2",
                    "-c:a", "pcm_s24be", str(job.audio)], input=x.astype(np.float32).tobytes(), check=True)
    job.tracklist_file.write_text("Only | TEST Artist | TEST EP | 0:20\n")
    job.clean = CleanSpec(dehiss=6.0)
    plan, _ = quiet(pipeline.analyse, job, offline())
    lead_in, run_out = sorted(plan.noise.stretches)
    assert lead_in == pytest.approx((0.3, 5.85), abs=0.4) and run_out == pytest.approx((26.3, 31.7), abs=0.4)
    plan.set_cleanup(None, None)
    assert plan.noise is None
    plan.set_cleanup(CleanSpec(dehiss=6.0), None)
    assert sorted(plan.noise.stretches) == [lead_in, run_out]


def test_previews(job, tmp_path):
    from leadertape.rip import preview
    from leadertape.sound.cleanup import clean
    job.clean = clean.CleanSpec(declick="normal", decrackle="normal", dehiss=6.0)
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [s.step for s in plan.stages] == ["declick", "decrackle", "dehiss"] and plan.gap
    outs = {}
    for v in preview.VARIANTS:
        outs[v] = preview.preview(plan, 10.0, 20.0, v, tmp_path / f"{v}.wav")
        assert abs(audio.probe(outs[v])["duration"] - 10.0) < 0.005
    gain = preview.planned_gain(plan, 0)[0]
    x = clean.read_segment(plan.recording, 10.0, 20.0, plan.info) * 10 ** (gain / 20)
    o = clean.read_segment(outs["original"], None, None, audio.probe(outs["original"]))
    assert np.abs(o - x).max() < 2e-4                      # the original, level-matched, 16-bit
    c = clean.read_segment(outs["cleaned"], None, None, audio.probe(outs["cleaned"]))
    r = clean.read_segment(outs["removed"], None, None, audio.probe(outs["removed"]))
    assert np.abs(o - c - r).max() < 5e-4                   # original = cleaned + removed
    assert 0 < np.sqrt(np.mean(r ** 2)) < 0.1 * np.sqrt(np.mean(o ** 2))
    # Longer than a preview may be: asked of a recording longer than that, as this one is shorter (a preview
    # is cut to the recording's end), with tracks of 1:00 and 0:45.
    long = make_recording(tmp_path / "TEST long recording.aif", LONGER)
    long_plan, _ = quiet(pipeline.analyse, pipeline.Options(
        audio=long, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First  1:00\nA2  Second  0:45\n",
        notify=False, out_root=tmp_path / "out"), offline())
    with pytest.raises(LeadertapeError):
        preview.preview(long_plan, 0, 90, "original", tmp_path / "long.wav")


def test_removed_is_replaced_only_once_the_track_is_ready(job, monkeypatch):
    """The command line's --keep-removed writes audio during cleanup, before the track is encoded."""
    from leadertape.rip import tagging
    from leadertape.rip.destinations import would_write

    job.clean, job.keep_removed = CleanSpec(mono_bass=100), True
    plan, _ = quiet(pipeline.analyse, job, offline())
    track, removed = would_write(plan)[0][0]
    removed.parent.mkdir(parents=True)
    removed.write_bytes(b"previous file")

    def fail(path, tags):
        raise OSError("tagging failed")

    monkeypatch.setattr(tagging, "write", fail)
    with pytest.raises(OSError, match="tagging failed"):
        quiet(pipeline.render, plan)
    assert removed.read_bytes() == b"previous file" and not track.exists()
    assert not list(plan.folder.rglob(".leadertape-*"))


def test_removed_with_mono_bass_is_only_the_sides_bass(job, tmp_path):
    """With mono bass alone, what's removed (heard as Removed, and saved in removed/) is the side's low end and
    nothing else: no mid at all, and next to nothing of the side well above the cutoff, which mono bass leaves in
    step. The Removed preview and the removed/ file are the same."""
    import subprocess
    from scipy.signal import welch
    from leadertape.rip import preview
    from leadertape.sound.cleanup import clean
    info = audio.probe(job.audio)
    m = clean.read_segment(job.audio, None, None, info)[0].astype(np.float64)
    side = 0.3 * np.roll(m, 37)                         # a wide copy: the side has music at every frequency
    x = np.stack([m + side, m - side]).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(info["sample_rate"]), "-ac", "2",
                    "-i", "pipe:0", "-c:a", "pcm_s24be", str(job.audio)],
                   input=np.ascontiguousarray(x.T).tobytes(), check=True)
    job.clean, job.keep_removed = clean.CleanSpec(mono_bass=100), True
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [s.step for s in plan.stages] == ["mono_bass"]
    heard = preview.preview(plan, 10.0, 20.0, "removed", tmp_path / "removed.wav", level_match=False)
    r = clean.read_segment(heard, None, None, audio.probe(heard)).astype(np.float64)
    quiet(pipeline.render, plan)
    it = plan.items[0]
    start = plan.offset + it.segment.cut_start
    kept = plan.folder_of(it) / "removed" / f"{it.file.stem} (removed).wav"
    saved = clean.read_segment(kept, 10.0 - start, 20.0 - start, audio.probe(kept)).astype(np.float64)
    assert saved.shape == r.shape and np.abs(saved - r).max() < 1e-4          # the same, to 16 bits
    o = clean.read_segment(plan.recording, 10.0, 20.0, plan.info).astype(np.float64)
    for z in (r, saved):
        assert np.abs(z.mean(axis=0)).max() < 1e-4                              # no mid
    sr = plan.info["sample_rate"]

    def side(z, lo, hi):
        """The side's level from lo to hi Hz (dB)."""
        f, p = welch((z[0] - z[1]) / 2, sr, nperseg=sr)
        return 10 * np.log10(p[(f >= lo) & (f < hi)].sum())

    assert side(r, 400, sr / 2) < side(o, 400, sr / 2) - 40                    # little above 4 × the cutoff
    assert side(r, 30, 50) == pytest.approx(side(o, 30, 50), abs=0.5)           # the side's bass: taken out


def test_slow_child_gets_its_input():
    got = events.run(["sh", "-c", "sleep 0.6; cat"], input="hello", text=True)
    assert got.returncode == 0 and got.stdout == "hello"


def test_slow_child_gets_all_of_a_big_input():
    """More than a pipe holds, to a child that starts reading late (as ffmpeg can, on a busy machine): all of it
    is written, and its stdin closed. It once stopped writing after the first 0.25 s, and the child waited for
    the rest for ever (the Removed preview never played)."""
    data = bytes(range(256)) * (4 * 1024 ** 2 // 256)
    got = events.run(["sh", "-c", "sleep 0.6; exec wc -c"], input=data, timeout=10)
    assert got.returncode == 0 and int(got.stdout) == len(data)


def test_cancel_kills_a_child_that_isnt_reading_its_input():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    t0 = time.monotonic()
    with events.listening(lambda e: None, cancel), pytest.raises(events.Cancelled):
        events.run(["sleep", "30"], input=bytes(4 * 1024 ** 2))
    assert time.monotonic() - t0 < 5


def test_checks_follow_their_tracks(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = (it.id for it in plan.items)
    plan.report.warn("before", "not_found", second)
    out, _ = quiet(pipeline.render, plan)
    plan.result.warn("while making", "cleanup", first).made = True          # as render would
    path = tmp_path / "plan.json"
    plan.save(path)
    plan = Plan.load(path)
    lines = {c.text: c for c in plan.to_check()}
    assert lines["before"].track == second and lines["while making"].kind == "cleanup"
    assert [c.text for c in plan.to_check()].count("before") == 1       # in the report and the result, listed once
    plan.dismiss(lines["while making"].id)
    assert "while making" not in [c.text for c in plan.to_check()] and "while making" not in plan.result.warnings


DISCOGS_PAGE = """TEST Artist* – TEST EP
Label:
TEST Label – TEST001
Released:
2026
Style:
Deep House
Tracklist
A1\t\tFirst\t0:35
Written-By – TEST Person
A2\t\tLonger One\t2:40
B1\t\tSecond\t0:20
Credits
Mastered By – TEST Person
"""


def test_a_pasted_page_is_narrowed_to_what_was_recorded(job, tmp_path):
    """A tracklist copied from a Discogs page is the whole release: the recording's lengths show which of its
    tracks are on it. The rest are listed as not recorded; the genre comes from the page's style."""
    pasted = tmp_path / "pasted.txt"
    pasted.write_text(DISCOGS_PAGE)
    job.tracklist_file = pasted
    plan, got = quiet(pipeline.analyse, job, offline())
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[1].segment.music_start == pytest.approx(39.0, abs=0.05)
    assert plan.items[0].catno == "TEST001" and plan.items[0].artist == "TEST Artist"
    rel = plan.releases[plan.items[0].release_id]
    assert (rel.genre, rel.year, rel.label) == ("House", "2026", "TEST Label")
    assert plan.unrecorded == ["TEST Artist – TEST EP: Longer One"]
    # The page lists it under its release, as a row that wasn't recorded; the heading has the catalogue number.
    from leadertape.server.views import summarise
    page_rel = summarise(plan, "TEST", plan.options.out_root)["releases"][0]
    assert page_rel["missing"] == [{"position": "", "number": 0, "title": "Longer One", "length": 160.0}]
    assert page_rel["catno"] == "TEST001"
    assert any("2 of its 3 tracks are on the recording" in n for n in plan.report.notes)
    assert "tracks" in {e.step for e in got if e.kind == "step"}


def test_a_release_with_no_lengths_has_nothing_to_check(job, tmp_path):
    """A compilation pasted from Discogs with no lengths, as many vinyl-only releases are: the track changes are
    placed at the clearest gaps, and how that was done (every track kept) is said in a note, not as a thing to
    check. People look at the in and out points anyway."""
    pasted = tmp_path / "pasted.txt"
    longer(job)                    # without lengths, a track change is looked for 45 s or more into the music
    pasted.write_text("Various – TEST Comp\nLabel:\nTEST Label – TEST002\nStyle:\nHouse\n"
                      "A1\tTEST One–\tFirst\nB1\tTEST Two–\tSecond\n")
    job.tracklist_file = pasted
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [(it.artist, it.title) for it in plan.items] == [("TEST One", "First"), ("TEST Two", "Second")]
    assert plan.items[1].segment.music_start == pytest.approx(64.0, abs=0.5)
    # Nothing about the track changes or the tracklist. (Offline, the release isn't looked up; and these TEST tones
    # stop dead, so they're checked for being cut off.)
    assert {c.kind for c in plan.to_check()} <= {"release", "cut_off"}
    assert not plan.report.uncertain
    assert any(n.startswith("All 2 tracks of ") and n.endswith(
        " – TEST Comp were kept. If only some of the tracks were recorded, add a Tracks: line to the release "
        "info (such as Tracks: A1, B2) and ID the tracks again.") for n in plan.notes())


def test_a_typed_list_is_what_was_recorded(job, tmp_path):
    """A list typed out isn't narrowed down: it says what was recorded."""
    typed = tmp_path / "typed.txt"
    typed.write_text("TEST Artist - TEST EP [TEST001]\nside a\n1. First (0:35)\n2. Second 0'20\"\n")
    job.tracklist_file = typed
    plan, got = quiet(pipeline.analyse, job, offline())
    assert [it.title for it in plan.items] == ["First", "Second"] and plan.items[0].catno == "TEST001"
    assert "tracks" not in {e.step for e in got if e.kind == "step"}
    assert any("No genre for" in w for w in plan.report.warnings)
    # Typed in another order than the recording's, it's kept in the order typed: nothing reorders it.
    typed.write_text("TEST Artist - TEST EP\nSecond 0:20\nFirst 0:35\n")
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [it.title for it in plan.items] == ["Second", "First"]
    assert not any("order" in n for n in plan.notes())


def test_a_compilation_is_found_in_the_order_listed(job, tmp_path):
    """An artist who comes up again further down has two of its tracks, with another's between: each is found where it is on
    the recording, at its own length, and is still of its artist's release."""
    make_recording(job.audio, ((1, 0.0005, 0), (35, 0.3, 220), (3, 0.0005, 0), (20, 0.3, 330), (3, 0.0005, 0), (28, 0.3, 440), (2, 0.0005, 0)))
    job.tracklist_file = tmp_path / "typed.txt"
    job.tracklist_file.write_text("Album: TEST Comp\nLookup: none\nA1 One – First 0:35\nA2 Two – Second 0:20\nB1 One – Third 0:28\n")
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [it.title for it in plan.items] == ["First", "Second", "Third"]
    assert [it.segment.music_start for it in plan.items] == pytest.approx([1, 39, 62], abs=0.5)
    assert [plan.artist_of(it) for it in plan.items] == ["One", "Two", "One"] and len(plan.releases) == 2
    assert [it.called for it in plan.items] == ["A1", "A2", "B1"] and not plan.report.uncertain


def test_a_link_is_narrowed_to_what_was_recorded_by_lengths(job):
    """A link is the whole release: the tracks recorded, and where, are worked out from the release's lengths alone,
    in its order. (A MusicBrainz link, read by a catalog standing in for MusicBrainz.)"""
    from leadertape.catalogs import metadata
    tracks = [metadata.Track(number=i + 1, title=t, artist="TEST Artist", duration=d, position=p)
              for i, (p, t, d) in enumerate((("A1", "First", 35.0), ("A2", "Longer One", 160.0), ("B1", "Second", 20.0)))]
    rel = metadata.Release(artist="TEST Artist", album="TEST EP", year="2026", genre="", total=3, tracks=tracks,
                           art_url=None, source="musicbrainz", style_hints=["deep house"])

    class MusicBrainz:
        name, label, searchable = "musicbrainz", "TEST MusicBrainz", True
        def find(self, artist, album, titles, catno): return None
        def read(self, url): return rel
        def same_pressing(self, rel): return None

    url = "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001"
    job.tracklist_file, job.tracklist_text = None, url
    plan, got = quiet(pipeline.analyse, job, offline([MusicBrainz()]))
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[1].segment.music_start == pytest.approx(39.0, abs=0.05)
    assert "TEST Artist – TEST EP: 2 of its 3 tracks are on the recording, going by their lengths: A1 First, B1 Second." \
        in plan.notes()
    assert f"  Found on TEST MusicBrainz: {url} (TEST Artist – TEST EP, 3 tracks)" in [e.text for e in got]
    assert plan.releases[plan.items[0].release_id].genre == "House"


@pytest.mark.cold_cache
def test_a_tracklist_that_cant_be_read_says_what_to_add(job, tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("Modem\n1. Modem 5:41\n")
    job.tracklist_file = bad
    with pytest.raises(LeadertapeError, match="the artist or the album"):
        quiet(pipeline.analyse, job, offline())


@pytest.mark.parametrize("ext, codec", [(".wav", ["-c:a", "pcm_s24le"]), (".flac", ["-c:a", "flac"]),
                                        (".mp3", ["-c:a", "libmp3lame", "-b:a", "320k"])])
def test_other_recording_formats(job, tmp_path, ext, codec):
    """A WAV, FLAC or MP3 recording splits where the AIFF does, cover art and all, and makes MP3s."""
    import subprocess
    cover = tmp_path / "cover.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-frames:v", "1", str(cover)], check=True)
    other = tmp_path / f"TEST recording{ext}"
    art = ["-i", str(cover), "-map", "0:a", "-map", "1:v", "-c:v", "png", "-disposition:v", "attached_pic"] if ext != ".wav" else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(job.audio), *art, *codec, str(other)], check=True)
    assert audio.probe(other)["channels"] == 2

    aiff, _ = quiet(pipeline.analyse, job, offline())
    job.audio = other
    plan, _ = quiet(pipeline.analyse, job, offline())
    for a, b in zip(aiff.items, plan.items, strict=True):
        for f in ("music_start", "music_end", "cut_start", "cut_end"):
            assert getattr(b.segment, f) == pytest.approx(getattr(a.segment, f), abs=0.02)
    out, _ = quiet(pipeline.render, plan)
    assert len(list(out.glob("*.mp3"))) == 2


@pytest.mark.parametrize("rate, mp3", [(96000, 48000), (88200, 44100), (22050, 44100)])
def test_recordings_at_rates_an_mp3_cant_have(job, tmp_path, rate, mp3):
    """An MP3 goes up to 48 kHz (and only takes 320 kbps from 32 kHz), so a 96 or 88.2 kHz recording, or a 22.05 kHz
    one, is made into MP3s at a rate it can have, at 320 kbps."""
    import subprocess
    other = tmp_path / f"TEST recording {rate}.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(job.audio), "-ar", str(rate), "-c:a", "pcm_s24le", str(other)],
                   check=True)
    job.audio = other
    plan, _ = quiet(pipeline.analyse, job, offline())
    out, _ = quiet(pipeline.render, plan)
    for f in sorted(out.glob("*.mp3")):
        got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,bit_rate", "-of", "csv=p=0",
                              str(f)], capture_output=True, text=True, check=True).stdout.strip()
        assert got == f"{mp3},320000"
    assert len(list(out.glob("*.mp3"))) == 2


def test_the_waveform_keeps_a_fade():
    """The page gets peak levels in dB, so a fade to −60 dB is still there to draw, and the noise level
    comes from the gaps between tracks."""
    t = np.arange(10 * recording_cache.PEAKS_PER_SECOND) / recording_cache.PEAKS_PER_SECOND
    level = 10 ** (-6 * t / 20)                                  # 0 dB falling 6 dB a second, to −60 dB
    peaks = np.stack([-level, level], axis=1)
    peaks[300:400] = [-0.001, 0.001]                             # a −60 dB "gap" from 3 s to 4 s
    data, noise = waveform.waveform_for_page(peaks, [(3.0, 4.0)])
    codes = np.frombuffer(data, dtype=np.int8).reshape(-1, 2)
    db = codes[:, 1] / 127 * waveform.PEAK_DB_RANGE - waveform.PEAK_DB_RANGE
    fade = np.r_[0:300, 400:1000]
    assert np.abs(db[fade] - 20 * np.log10(level[fade])).max() < 0.5
    assert (codes[:, 0] == -codes[:, 1]).all() and noise == pytest.approx(-60, abs=0.1)
    _, noise = waveform.waveform_for_page(peaks, [])              # no gaps: the quietest half-second
    assert noise == pytest.approx(-60, abs=1)


def test_the_length_note_follows_the_in_and_out_points(job):
    """Every track longer than the release says gets a note, worked out from the in and out points as
    they stand, so setting them changes it."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert plan.length_note() is None                            # each within half a second of 0:35 and 0:20
    for it, ref in zip(plan.items, (30.0, 15.0)):                # as if the release said 0:30 and 0:15
        it.listed = ref
        if it.track:                                             # the release made from the tracklist
            it.track.duration = ref
    plan.resegment()
    note = plan.length_note()
    assert note and note.startswith("Every track is 5 s longer") and note in plan.notes()
    assert note in pipeline.render_report(plan, dry_run=True)
    first = plan.items[0].segment
    plan.set_trim(0, end=plan.offset + first.cut_start + 31.0)    # the first track ends 1 s past 0:30
    assert plan.length_note() is None and not any("Every track" in n for n in plan.notes())


def test_what_asks_for_nothing_is_a_note(job):
    """The limiting cap and peaks (and, in a rip made before previews were removed, no preview) are worth knowing but
    ask for nothing: they're notes. (An older rip's "No match" asks for a listen.)"""
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = (it.id for it in plan.items)
    plan.report.warn("TEST capped", "limit_cap", first)
    plan.report.warn("TEST not found", "not_found", second)
    plan.report.warn("TEST no preview", "preview", first)
    texts = [c.text for c in plan.to_check()]
    assert "TEST not found" in texts and "TEST capped" not in texts
    assert not any(c.kind == "preview" for c in plan.to_check())
    assert "TEST capped" in plan.notes() and "TEST no preview" in plan.notes()
    report = pipeline.render_report(plan, dry_run=True)
    check_these = report.split("## Check these")[1].split("## ")[0]
    assert "TEST not found" in check_these and "TEST capped" not in check_these


def test_setting_an_edge_settles_where_the_track_sits(job):
    """An in or out point set by hand deals with the track change on that side and with whether the track
    is cut off or out of place; the other side's change stays to check."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = (it.id for it in plan.items)
    at = plan.items[0].segment.split_after.time
    texts = lambda: [c.text for c in plan.to_check()]              # noqa: E731
    plan.report.doubt(first, at, "TEST change")
    plan.report.checks = [c for c in plan.report.checks if c.kind != "cut_off"]
    plan.report.warn("TEST cut off", "cut_off", second)
    plan.report.warn("TEST no match", "not_found", second)
    plan.report.warn("TEST about the first", "not_found", first)
    plan.set_trim(1, end=plan.items[1].segment.cut_end - 1)        # the last track's end: no change after it
    assert "TEST change" in texts() and "TEST about the first" in texts()
    assert "TEST cut off" not in texts() and "TEST no match" not in texts()
    plan.set_trim(1, start=plan.items[1].segment.cut_start + 0.5)  # its in point: the change before it
    assert "TEST change" not in texts()
    plan.report.checks = [c for c in plan.report.checks if c.kind != "split"]
    plan.report.doubt(first, at, "TEST change, in other words")    # what's dealt with is the change at that time
    assert "TEST change, in other words" not in texts()
    plan.report.doubt(first, at + 0.5, "TEST another change")
    assert "TEST another change" in texts()
    plan.set_trim(0, end=plan.items[0].segment.cut_end - 0.5)      # the first track's out point: the same change
    assert "TEST another change" not in texts() and "TEST about the first" not in plan.report.warnings


def test_a_dismissed_warning_stays_dismissed_after_edits(job):
    """Whether a track is cut off is worked out again after every edit; once dismissed for a track, it isn't
    raised for it again."""
    longer(job)                    # a change looked for up to 20 s past where it should be isn't the end's noise
    plan, _ = quiet(pipeline.analyse, job, offline())
    plan.items[0].track.duration = 75.0                            # so the first track comes out 14 s short
    plan.resegment()
    first = plan.items[0].id
    check = plan.report.find("cut_off", first)
    assert check in plan.to_check()
    plan.dismiss(check.id)
    plan.set_trim(1, start=plan.items[1].segment.cut_start + 0.5)  # an edit elsewhere works it out again
    assert not plan.report.find("cut_off", first) and not any(c.kind == "cut_off" for c in plan.to_check())
    plan.save(plan.cache / "TEST plan.json")
    again = Plan.load(plan.cache / "TEST plan.json")
    again.resegment()
    assert not again.report.find("cut_off", first)


def test_a_track_left_out_gets_no_file_and_changes_no_other(job):
    """Left out, a track stays in the list with its start and end, and gets no file: the other's number, total and name are
    as they were. The cue sheet and the splits beside the recording, which are of the recording, still have it. Left
    in again, it's made."""
    longer(job)
    job.output.archive = True
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = plan.items
    for n, it in enumerate(plan.items, 1):                          # as on a release that numbers them
        it.track.number, it.track.position = n, f"A{n}"
    plan.releases[first.release_id].total = 2
    names = [f["mp3"].name for f in plan.plan_files()]
    plan.set_make(0, False)
    assert [f.name for files in plan.plan_files() for f in files.values()] == names[1:]
    _, got = quiet(pipeline.render, plan)
    assert not first.files and [f.name for f in second.files.values()] == names[1:]
    assert [f.name for f in plan.folder.glob("*.mp3")] == names[1:]
    tags = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json",
                                      str(second.file)], capture_output=True, text=True).stdout)["format"]["tags"]
    assert tags["track"] == "2/2"
    assert {e.track for e in got if e.kind == "made"} == {2}
    splits = json.loads(next(job.audio.parent.glob("* - splits.json")).read_text())
    assert [(t["title"], len(t["files"])) for t in splits["tracks"]] == [("First", 0), ("Second", 1)]
    assert "TITLE \"First\"" in next(job.audio.parent.glob("*.cue")).read_text()
    report = plan.report_file.read_text()
    assert "- Left out, so not made: A1 First." in report and "TEST Artist - First" not in report
    plan.set_make(0, True)
    quiet(pipeline.render, plan)
    assert [f.name for f in sorted(plan.folder.glob("*.mp3"))] == names
    plan.set_make(0, False), plan.set_make(1, False)
    with pytest.raises(LeadertapeError, match="^Every track is left out"):
        quiet(pipeline.render, plan)


def test_a_check_on_a_track_left_out_isnt_there_until_its_put_back(job):
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = (it.id for it in plan.items)
    plan.report.checks = []
    plan.report.warn("TEST first", "clipping", first)
    plan.report.warn("TEST second", "clipping", second)
    plan.report.warn("TEST the recording", "hum")
    plan.report.doubt(first, plan.items[0].segment.split_after.time, "TEST change")
    texts = lambda: {c.text for c in plan.to_check()}              # noqa: E731
    assert texts() == {"TEST first", "TEST second", "TEST the recording", "TEST change"}
    plan.set_make(0, False)                                        # (the change is where the second starts, too)
    assert texts() == {"TEST second", "TEST the recording", "TEST change"}
    plan.set_make(1, False)
    assert texts() == {"TEST the recording"}
    plan.set_make(0, True)
    assert texts() == {"TEST first", "TEST the recording", "TEST change"}


def test_a_length_difference_is_said_once(job):
    """A track far longer than the release says has a check of its own, so the change beside it doesn't say so too; one
    not far enough off for that has it said there."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    segments = [it.segment for it in plan.items]
    segments[0].flags, segments[0].abrupt_end = [], False
    segments[0].reference = segments[0].file_length - 30
    assert pipeline.collect_flags(plan.items, segments, None) == []
    segments[0].flags = ["TEST another reason"]
    assert pipeline.collect_flags(plan.items, segments, None)[0]["reasons"] == ["TEST another reason"]
    segments[0].flags, segments[0].reference = [], segments[0].file_length + 8
    (flagged,) = pipeline.collect_flags(plan.items, segments, None)
    assert flagged["reasons"] == [f"“First” is {8} s shorter than the release"]


def test_the_gap_a_track_that_s_too_long_could_end_at(job):
    """The quiet spot nearest to where the release has it end, within a few seconds, and quiet enough to be a gap."""
    from leadertape.sound.sound_types import Candidate
    plan, _ = quiet(pipeline.analyse, job, offline())
    seg = plan.items[1].segment
    seg.reference = seg.file_length - 15
    ends = seg.cut_start + seg.reference
    seg.candidates = [Candidate(ends + 5, -80), Candidate(ends - 1.5, -70), Candidate(ends + 0.5, -20)]
    assert plan.gap_after(1) == pytest.approx(plan.offset + ends - 1.5)
    seg.candidates = [Candidate(ends + 9, -80), Candidate(ends + 0.5, -20)]
    assert plan.gap_after(1) is None
    seg.reference, seg.candidates = seg.file_length + 15, [Candidate(ends, -80)]
    assert plan.gap_after(1) is None                              # it's shorter than the release says


# --- the four parts of a saved plan, and ids ----------------------------------------------------------------------

def saved(plan) -> dict:
    return json.loads(json.dumps(plan.to_dict()))


def test_an_edit_changes_what_was_decided_and_what_follows_from_it_alone(job):
    """A saved plan is in parts: what ID tracks measured and what the last make did are the same, to the letter, after
    every edit there is. One that moves no track changes only what was decided. No part has a path into the cache."""
    longer(job)
    plan, _ = quiet(pipeline.analyse, job, offline())
    quiet(pipeline.render, plan)
    was = saved(plan)
    assert list(was) == ["version", "measured", "decided", "derived", "made"]
    assert was["made"]["tracks"][plan.items[0].id]["files"] and was["made"]["report"]["checks"]
    key = plan.items[0].release_id
    alone = [lambda p: p.set_tags(0, title="First (Edit)", artist="TEST Other"),
             lambda p: p.set_tags(1, album="TEST EP (Edit)", album_artist="TEST VA", year="1999", genre="Techno"),
             lambda p: p.set_cover(key, job.out_root / "TEST cover.png"), lambda p: p.set_cover(key, None),
             lambda p: p.mark(20.0, (19.95, 20.05)), lambda p: p.unmark(20.0),
             lambda p: p.dismiss(p.to_check()[0].id), lambda p: p.set_eq(None),
             lambda p: p.set_output(type(p.options.output)(formats=["flac"])), lambda p: p.set_make(0, False),
             lambda p: p.set_make(0, True)]
    moves = [lambda p: p.move_split(0, p.items[0].segment.split_after.time - 0.4),
             lambda p: p.set_trim(0, start=1.5), lambda p: p.set_trim(1, end=p.items[1].segment.cut_end - 1.25),
             lambda p: p.set_cleanup(CleanSpec(declick="normal", tracks={2}), None)]
    for k, edit in enumerate(alone + moves):
        before = saved(plan)
        edit(plan)
        now = saved(plan)
        assert now["decided"] != before["decided"] or k in (3, 5, 7), k
        assert now["measured"] == was["measured"] and now["made"] == was["made"], k
        assert (now["derived"] == before["derived"]) == (k < len(alone)), k
        plan = Plan.from_dict(now)
        assert saved(plan) == now
    assert str(plan.cache) not in json.dumps(now) and str(paths.cache()) not in json.dumps(now)


def test_tracks_found_again_keep_what_was_decided(job):
    """ID tracks run again, as a new measured part with what was decided kept and the rest derived again: a start set by
    hand, a track left out and a dismissed check are still so, and so is one that's worded another way now. (No button does this yet.)"""
    plan, _ = quiet(pipeline.analyse, job, offline())
    first, second = (it.id for it in plan.items)
    plan.set_trim(1, start=plan.items[1].segment.cut_start + 0.3337)
    plan.set_tags(0, title="First (Edit)")
    genre = next(c for c in plan.to_check() if c.about == "genre")
    plan.dismiss(genre.id)
    plan.set_make(0, False)
    changed = plan.items[0].segment.split_after.time
    plan.move_split(0, changed - 0.3)
    old = saved(plan)

    new, _ = quiet(pipeline.analyse, job, offline())
    again = saved(new)["measured"]
    said = next(c for c in again["checks"] if c["id"] == genre.id)
    said["text"] = "TEST the same thing, said another way."
    doubt = {**said, "id": f"split:{changed:.3f}", "kind": "split", "track": first, "text": "TEST the change", "about": ""}
    again["checks"].append(doubt)                         # (found where it was before it was moved)
    found = Plan.from_dict({**old, "measured": again})
    found.resegment()
    found.set_cleanup(found.options.clean, found.options.loud)
    assert [it.id for it in found.items] == [first, second] and found.items[0].out_title == "First (Edit)"
    assert found.items[1].trim_in == plan.items[1].trim_in == found.items[1].segment.cut_start
    assert [it.make for it in found.items] == [False, True]
    assert said["text"] not in [c.text for c in found.to_check()]
    assert "TEST the same thing" not in pipeline.render_report(found, dry_run=True)
    assert [c.id for c in found.to_check()] == [c.id for c in plan.to_check()]
    assert found.overrides == plan.overrides and saved(found)["derived"] == old["derived"]


def test_a_start_stays_on_its_track_when_the_tracks_are_in_another_order(job):
    """A start set by hand, a title and which tracks are cleaned are the track's, wherever it comes in the list."""
    plan, _ = quiet(pipeline.analyse, job, offline())
    start = plan.items[1].segment.cut_start + 0.25
    plan.set_trim(1, start=start)
    plan.set_tags(1, title="Second (Edit)")
    plan.set_cleanup(CleanSpec(declick="normal", tracks={2}), None)
    d = saved(plan)
    d["measured"]["tracks"].reverse()
    d["derived"]["order"].reverse()
    turned = Plan.from_dict(d)
    assert [(it.title, it.out_title, it.trim_in) for it in turned.items] == [
        ("Second", "Second (Edit)", start), ("First", "First", None)]
    assert turned.items[0].segment == plan.items[1].segment and turned.options.clean.tracks == {1}
    assert turned.items[0].track.title == "Second"


def test_tracks_alike_have_ids_of_their_own():
    """Two tracks of a name on a release, a release that's in the tracklist twice, tracks with no position, and ones that
    aren't on it: each has an id of its own, and the same one however many of the others were recorded."""
    from leadertape.catalogs.metadata import Release, Track
    from leadertape.rip.plan import Item
    from leadertape.rip.release_info import name_tracks

    def release(*tracks):
        return Release(artist="TEST", album="EP", year="", genre="", total=0, art_url=None, source="tracklist",
                       tracks=[Track(number=n, title=title, artist="TEST", position=position, duration=None)
                               for n, (position, title) in enumerate(tracks, 1)])

    def item(key, track, title="?"):
        return Item(title=title, artist="TEST", album="EP", listed=None, release_id=key, track=track)

    one = release(("A1", "Untitled"), ("A2", "Untitled"), ("", "Untitled"), ("", "Untitled"), ("", "Other"))
    ids = {"r": one, "r ·": one}
    items = [item("r", t) for t in one.tracks] + [item("r ·", one.tracks[0])]
    items += [item("r", None, "Untitled"), item("r", None, "Untitled"), item("r", one.tracks[0])]
    name_tracks(items, ids)
    assert [it.id for it in items] == [
        "r | A1", "r | A2", "r | Untitled", "r | Untitled (2)", "r | Other", "r · | A1", "r | Untitled (not on it)",
        "r | Untitled (not on it) (2)", "r | A1 (2)"]
    last = [item("r", one.tracks[3])]                     # the second of the name, on its own
    name_tracks(last, ids)
    assert last[0].id == "r | Untitled (2)"


def test_two_checks_of_a_kind_on_a_track_are_two():
    from leadertape.rip.plan import Report
    r = Report()
    ids = [r.warn("TEST", "cleanup", "t", about=about).id for about in ("hits", "highs", "hits")]
    assert ids == ["cleanup:t:hits", "cleanup:t:highs", "cleanup:t:hits #2"]
    r.settled.add(ids[0])
    assert [c.id for c in r.open()] == ids[1:] and r.warnings == ["TEST", "TEST"]
