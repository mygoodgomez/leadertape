"""analyse → Plan → (save, load, edit) → render, on a synthetic TEST recording, offline (no Claude, no lookups)."""

import subprocess
import threading

import numpy as np
import pytest

from vinylrip import VinylripError, audio, discogs, events, metadata, pipeline
from vinylrip.plan import Plan

SR = 48000


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "CACHE_ROOT", tmp_path / "cache")
    monkeypatch.setattr(metadata, "itunes_release", lambda *a, **k: None)
    monkeypatch.setattr(discogs, "token", lambda: None)
    rng = np.random.default_rng(0)
    parts = []
    for secs, level, freq in ((1, 0.0005, 0), (60, 0.3, 220), (3, 0.0005, 0), (45, 0.3, 330), (2, 0.0005, 0)):
        t = np.arange(int(secs * SR)) / SR
        tone = level * np.sin(2 * np.pi * freq * t) if freq else 0
        parts.append(tone + rng.normal(0, level / 4 if freq else level, len(t)))
    x = np.concatenate(parts).astype(np.float32)
    rec = tmp_path / "TEST recording.aif"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", "pcm_s24be", str(rec)], input=x.tobytes(), check=True)
    tl = tmp_path / "tracklist.txt"
    tl.write_text("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n")
    opts = pipeline.Options(audio=rec, image=None, tracklist_file=tl, use_claude=False, notify=False,
                            out_root=tmp_path / "out")
    return opts


def quiet(fn, *a):
    got = []
    with events.listening(got.append):
        return fn(*a), got


def test_analyse_finds_tracks_and_reports_steps(job):
    plan, got = quiet(pipeline.analyse, job)
    assert [it.title for it in plan.items] == ["First", "Second"]
    assert plan.items[0].segment.music_start == pytest.approx(1.0, abs=0.05)
    assert plan.items[1].segment.music_start == pytest.approx(64.0, abs=0.05)
    assert {e.step for e in got if e.kind == "step"} >= {"checksum", "analyse"}
    peaks = np.load(plan.peaks_file)
    assert peaks.shape == (pytest.approx(11100, abs=2), 2) and peaks[:, 0].min() < -0.2 < 0.2 < peaks[:, 1].max()


def test_plan_survives_saving(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job)
    path = tmp_path / "plan.json"
    plan.save(path)
    again = Plan.load(path)
    assert again.to_dict() == plan.to_dict()
    rel = again.releases[again.items[0].release_id]
    assert again.items[0].track is None or again.items[0].track in rel.tracks


def test_edit_then_render(job, tmp_path):
    plan, _ = quiet(pipeline.analyse, job)
    plan.report.uncertain.append("a doubt")
    plan.report.split_doubts[0] = "a doubt"
    plan.move_split(0, 62.0)                      # 0.5 s before the gap's middle: still in the gap
    assert plan.overrides[0] == pytest.approx(62.0) and not plan.report.uncertain
    plan.set_tags(1, title="Second (Edit)", genre="Techno")
    path = tmp_path / "plan.json"
    plan.save(path)
    plan = Plan.load(path)
    out, got = quiet(pipeline.render, plan)
    files = sorted(p.name for p in out.glob("*.mp3"))
    assert files == ["TEST Artist - First.mp3", "TEST Artist - Second (Edit).mp3"]
    assert abs(audio.probe(out / files[0])["duration"] - 60.42) < 0.1
    report = (out / "vinylrip report.md").read_text()
    assert "Second (Edit)" in report and "Techno" in report
    # A second render doesn't pile up warnings or reuse the first one's results.
    out2, _ = quiet(pipeline.render, plan)
    assert (out2 / "vinylrip report.md").read_text().count("Check these") == report.count("Check these")


def test_move_split_outside_the_gap_is_refused(job):
    plan, _ = quiet(pipeline.analyse, job)
    with pytest.raises(VinylripError):
        plan.move_split(0, 0.5)            # before the first track's music


def test_cancel_stops_the_run(job):
    cancel = threading.Event()
    cancel.set()
    with events.listening(lambda e: None, cancel), pytest.raises(events.Cancelled):
        pipeline.analyse(job)


def test_cancel_kills_a_child_process():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with events.listening(lambda e: None, cancel), pytest.raises(events.Cancelled):
        events.run(["sleep", "30"])


def test_previews(job, tmp_path):
    from vinylrip import clean, preview
    job.clean = clean.CleanSpec(declick="normal", dehiss=6.0, backend="ffmpeg")
    plan, _ = quiet(pipeline.analyse, job)
    assert [s.step for s in plan.stages] == ["declick", "dehiss"] and plan.gap
    outs = {}
    for v in preview.VARIANTS:
        outs[v] = preview.preview(plan, 30.0, 40.0, v, tmp_path / f"{v}.wav")
        assert abs(audio.probe(outs[v])["duration"] - 10.0) < 0.005
    gain = preview.planned_gain(plan, 0)[0]
    x = clean.read_segment(plan.recording, 30.0, 40.0, plan.info) * 10 ** (gain / 20)
    o = clean.read_segment(outs["original"], None, None, audio.probe(outs["original"]))
    assert np.abs(o - x).max() < 2e-4                      # the original, level-matched, 16-bit
    c = clean.read_segment(outs["cleaned"], None, None, audio.probe(outs["cleaned"]))
    r = clean.read_segment(outs["removed"], None, None, audio.probe(outs["removed"]))
    assert np.abs(o - c - r).max() < 5e-4                   # original = cleaned + removed
    assert 0 < np.sqrt(np.mean(r ** 2)) < 0.1 * np.sqrt(np.mean(o ** 2))
    with pytest.raises(VinylripError):
        preview.preview(plan, 0, 90, "original", tmp_path / "long.wav")


def test_slow_child_gets_its_input():
    got = events.run(["sh", "-c", "sleep 0.6; cat"], input="hello", text=True)
    assert got.returncode == 0 and got.stdout == "hello"
