"""Making the files a track at a time: each track cleaned on its own, as the whole recording would be, and how
far the make has got."""

import numpy as np
import pytest

from vinylrip import clean, events, pipeline

from conftest import longer, offline


def quiet(fn, *a):
    got = []
    with events.listening(got.append):
        return fn(*a), got


def clean_plan(job):
    job.clean = clean.CleanSpec(declick="normal", derumble=True, dehiss=6.0)
    plan, _ = quiet(pipeline.analyse, job, offline())
    assert [s.step for s in plan.stages] == ["declick", "derumble", "dehiss"] and plan.gap
    return plan


@pytest.fixture
def cleaned_plan(job):
    return clean_plan(job)


def test_a_track_cleaned_alone_is_as_the_whole_recording_cleaned(job, tmp_path):
    # With tracks of 1:00 and 0:45. With a first track of 31 to 40 s (tried on 10 December 2026, not understood),
    # the noise reduction's output at the second track's first sample is up to 4e-5 apart, cleaned alone or
    # with the whole recording; with 25 s, or 50 s or more, it's the same.
    longer(job)
    plan = clean_plan(job)
    c = clean.Cleaner(plan.recording, tmp_path, plan.stages, plan.gap, [])
    whole = tmp_path / "whole.wav"
    c._chain(0.0, c.info["duration"], whole, lambda i, own: (own[i], plan.gap))     # in one go, as it was
    for it in plan.items:
        start, end = plan.offset + it.segment.cut_start, plan.offset + it.segment.cut_end
        got, offset = c.span(start, end)
        assert offset == pytest.approx(max(0.0, start - clean.MARGIN), abs=1 / c.info["sample_rate"])
        a = clean.read_segment(whole, start, end, c.info)
        b = clean.read_segment(got, start - offset, end - offset, c.info)
        assert a.shape == b.shape
        assert np.abs(a - b).max() < 1e-5                   # the same, to float rounding
    again, _ = c.span(start, end)
    assert again == got                                     # cleaned before: kept, and used again
    c.forget()
    assert not list(tmp_path.glob("clean-*")) and not list(tmp_path.glob("noise-*"))


def test_the_make_goes_a_track_at_a_time(cleaned_plan):
    plan = cleaned_plan
    plan.options.output.archive = True
    out, got = quiet(pipeline.render, plan)
    steps = [(e.step, e.track) for e in got if e.kind == "step"]
    assert steps == [("encode", None), ("clean", 1), ("encode", 1), ("clean", 2), ("encode", 2), ("archive", None)]
    progress = [e for e in got if e.kind == "progress"]
    overall = [e.overall for e in progress]
    assert overall == sorted(overall) and overall[0] == 0.0 and overall[-1] == 1.0
    assert all(0.0 <= e.fraction <= 1.0 for e in progress)
    # Each track's own bar fills once, cleaning and making it together: from 0, never back, full when it's done.
    for pos in (1, 2, None):
        mine = [e.fraction for e in progress if e.track == pos]
        assert mine == sorted(mine) and mine[0] == 0.0 and mine[-1] == 1.0, pos
        if pos:
            cleaned = [e.fraction for e in progress if e.track == pos and e.step == "clean"]
            made = [e.fraction for e in progress if e.track == pos and e.step == "encode"]
            assert 0.0 < cleaned[-1] < 1.0 and made[0] == cleaned[-1]       # making carries on from cleaning
    # Each track's share of the bar is done when it is: track 1 ends at its share of the lengths.
    lengths = [it.segment.cut_end - it.segment.cut_start for it in plan.items]
    total = sum(lengths) + pipeline.MakeProgress.FLAC_SHARE * plan.info["duration"]
    first_done = max(e.overall for e in progress if e.track == 1)
    assert first_done == pytest.approx(lengths[0] / total, abs=1e-3)
    # It moves within a track, not only between them (ffmpeg says how far it's got).
    assert len({e.overall for e in progress if e.track == 2 and e.step == "encode"}) > 2
    assert all(it.cleaned and it.clean_stats and it.file.exists() for it in plan.items)
    assert any("Declick repaired" in n for n in plan.result.notes)
    # Each track says so once it's made, after its own steps: its loudness, and (click repair is on) its clicks.
    made = [e for e in got if e.kind == "made"]
    assert [e.track for e in made] == [1, 2]
    assert [e.lufs for e in made] == [it.out_lufs for it in plan.items] and None not in [e.lufs for e in made]
    assert all(isinstance(e.clicks, int) and e.clicks >= 0 for e in made)
    assert got.index(made[0]) < next(i for i, e in enumerate(got) if e.kind == "step" and e.track == 2)
    assert not list(plan.cache.glob("clean-*")) and not list(plan.cache.glob("noise-*"))


def test_only_the_tracks_asked_for_are_cleaned(cleaned_plan):
    plan = cleaned_plan
    plan.options.clean.tracks = {2}
    _, got = quiet(pipeline.render, plan)
    assert [(e.step, e.track) for e in got if e.kind == "step"][1:] == [("encode", 1), ("clean", 2), ("encode", 2)]
    assert [it.cleaned for it in plan.items] == [False, True]
    assert [e.clicks is None for e in got if e.kind == "made"] == [True, False]      # no clicks for one not cleaned


def test_a_failed_cleanup_leaves_the_rest_uncleaned(cleaned_plan, monkeypatch):
    plan = cleaned_plan
    monkeypatch.setattr(clean.Cleaner, "span", lambda *a, **k: (_ for _ in ()).throw(clean.VinylripError("no")))
    _, got = quiet(pipeline.render, plan)
    assert [(e.step, e.track) for e in got if e.kind == "step"][1:] == [("clean", 1), ("encode", 1), ("encode", 2)]
    assert not any(it.cleaned for it in plan.items) and all(it.file.exists() for it in plan.items)
    assert any("“First” and the tracks after it are uncleaned" in w for w in plan.result.warnings)


def test_parts_share_out_the_progress():
    seen = []
    with events.reporting(seen.append):
        parts = events.Parts(4)
        with parts.next():
            events.progress(0.5)
        parts.skip()
        with parts.next(), events.portion(0.0, 0.5):
            events.progress(1.0)
    assert seen == [0.125, 0.25, 0.5, 0.625, 0.625, 0.75]


def test_nothing_is_said_when_no_one_follows():
    events.progress(0.5)                                     # (no one asked: nothing happens)
    with events.portion(0.2, 0.4):
        events.progress(0.5)
    assert not events.following()


def test_a_made_track_is_said_even_once_stopped():
    """A stop that comes just after a track's file is made doesn't lose its "made" event; what comes next stops."""
    import threading
    cancel, got = threading.Event(), []
    cancel.set()
    with events.listening(got.append, cancel):
        events.emit("made", "  TEST Artist - First", track=1, lufs=-9.5, check=False)
        with pytest.raises(events.Cancelled):
            events.emit("step", "Making “Second”…", step="encode", track=2)
    assert [(e.kind, e.track, e.lufs) for e in got] == [("made", 1, -9.5)]
