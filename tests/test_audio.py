import numpy as np
import pytest

from vinylrip import VinylripError, audio
from vinylrip.audio import FPS, PAD


def synth_db(parts: list[tuple[float, float]]) -> np.ndarray:
    """A level curve from (seconds, dBFS) pieces, with a little ripple so music isn't flat."""
    rng = np.random.default_rng(0)
    out = []
    for secs, level in parts:
        n = int(secs * FPS)
        ripple = rng.normal(0, 3, n) if level > -40 else rng.normal(0, 1, n)
        out.append(level + ripple)
    return np.concatenate(out)


def test_splits_at_gaps_using_track_lengths():
    # 1 s lead-in, three tracks of 200/150/180 s with 3 s gaps of surface noise.
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (3, -80), (180, -10), (5, -80)])
    segs = audio.find_segments(db, [202, 152, 182])
    assert len(segs) == 3
    assert segs[0].music_start == pytest.approx(1, abs=0.05)
    assert segs[0].music_end == pytest.approx(201, abs=0.05)
    assert segs[1].music_start == pytest.approx(204, abs=0.05)
    assert segs[2].music_end == pytest.approx(537, abs=0.05)
    assert segs[1].cut_start == pytest.approx(204 - PAD, abs=0.05)
    assert all(not s.flags for s in segs)


def test_long_gap_such_as_a_side_change():
    db = synth_db([(2, -80), (200, -10), (45, -80), (150, -12), (5, -80)])
    segs = audio.find_segments(db, [203, 152])
    assert segs[1].music_start == pytest.approx(247, abs=0.05)


def test_tracks_that_run_together_are_flagged():
    db = synth_db([(1, -80), (200, -10), (1, -30), (150, -12), (5, -80)])
    segs = audio.find_segments(db, [201, 151])
    assert any("run together" in f for f in segs[0].flags)
    assert segs[1].music_start == pytest.approx(201.5, abs=1.0)


def test_unknown_lengths_use_the_clearest_gaps():
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (3, -80), (180, -10), (5, -80)])
    segs = audio.find_segments(db, [None, None, None])
    assert [round(s.music_start) for s in segs] == [1, 204, 357]
    assert all(s.reference is None and s.length_diff == 0 for s in segs)
    assert any("lengths unknown" in f for f in segs[0].flags)


def test_override_moves_a_split():
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (5, -80)])
    segs = audio.find_segments(db, [202, 152], overrides={0: 120.0})
    assert segs[0].cut_end <= 120.0 + 1e-6


def test_too_short_recording_is_an_error():
    db = synth_db([(1, -80), (100, -10), (5, -80)])
    with pytest.raises(VinylripError):
        audio.find_segments(db, [100, 200, 300])


def test_cut_off_warning():
    seg = audio.Segment(music_start=0, music_end=380, cut_start=0, cut_end=380.2, reference=390, abrupt_end=True)
    assert "cut off" in audio.cut_off_warning(seg)
    seg.abrupt_end = False
    assert audio.cut_off_warning(seg) is None
    seg.music_end = 400
    assert "longer" in audio.cut_off_warning(seg)


def test_last_track_stops_before_runout_noise():
    from vinylrip import audio
    fps = audio.FPS
    db = np.concatenate([np.full(60 * fps, -23.0), np.full(8 * fps, -57.0)])
    db[60 * fps + 3 * fps] = -30.0                      # a click in the run-out
    db[60 * fps + 6 * fps:60 * fps + 7 * fps] = -48.0    # the needle lift
    assert abs(audio.last_track_end(db, 0, len(db), -70.0) - 60 * fps) <= 2


def test_last_track_keeps_fade_out():
    from vinylrip import audio
    fps = audio.FPS
    fade = np.linspace(-23, -70, 10 * fps)
    db = np.concatenate([np.full(60 * fps, -23.0), fade, np.full(5 * fps, -75.0)])
    end = audio.last_track_end(db, 0, len(db), -80.0)
    assert end > 60 * fps + 8 * fps                     # most of the fade is kept
