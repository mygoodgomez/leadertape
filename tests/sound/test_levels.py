"""The recording level: clipped tracks and a recording that's too quiet, measured on the recording itself."""

import subprocess

import numpy as np
import pytest

from leadertape import events
from leadertape.rip import pipeline
from leadertape.sound import audio, levels
from leadertape.sound.levels import Levels

from conftest import offline

SR = 44100


def write(path, x: np.ndarray, codec: str = "pcm_s24be", sr: int = SR):
    """Stereo float samples (n, 2) to a file; values past ±1 are clipped by the conversion, as a converter would."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", codec, str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return path


def music(secs: float, level: float, seed: int = 0, sr: int = SR) -> np.ndarray:
    """Something like a record: a 55 Hz bass, a 220 Hz tone and a beat's worth of swell, with groove noise, so no two
    peaks are quite the same."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(secs * sr)) / sr
    swell = 0.75 + 0.25 * np.abs(np.sin(2 * np.pi * 1.0 * t))
    x = swell * (0.7 * np.sin(2 * np.pi * 55 * t) + 0.3 * np.sin(2 * np.pi * 220 * t + 1.0))
    x = level * x / np.abs(x).max() + rng.normal(0, 3e-4, len(t))
    return np.stack([x, 0.97 * x + rng.normal(0, 3e-4, len(t))], axis=1)


def noise(secs: float, sr: int = SR) -> np.ndarray:
    return np.random.default_rng(9).normal(0, 3e-4, (int(secs * sr), 2))


def scan(path) -> Levels:
    info = audio.probe(path)
    return levels.scan(path, info["sample_rate"], info["channels"])


def test_loud_music_that_isnt_clipped_has_no_overs(tmp_path):
    # Peaks within 0.05 dB of full scale, on a 55 Hz bass whose tops are nearly flat at 44.1 kHz: not clipped.
    lv = scan(write(tmp_path / "loud.aif", music(20, 0.994)))
    assert len(lv.overs) == 0 and lv.ceiling_db is None
    assert lv.music_peak_db(0, 20) == pytest.approx(-0.1, abs=0.5)


@pytest.mark.parametrize("sr, codec", [(44100, "pcm_s16le"), (96000, "pcm_s16le"), (192000, "pcm_s24le")])
def test_bass_peaks_that_nearly_reach_the_top_arent_clipping(tmp_path, sr, codec):
    # At high sample rates, and in 16 bits, a bass's tops sit on their highest value for several samples
    # without being clipped: they thin out towards it, where clipping piles up.
    x = np.concatenate([music(20, 0.998, seed=s, sr=sr) for s in range(3)])
    lv = scan(write(tmp_path / "bass.wav", x, codec=codec, sr=sr))
    assert len(lv.overs) == 0 and lv.ceiling_db is None


def test_a_recording_normalised_to_full_scale_isnt_clipping(tmp_path):
    x = music(30, 0.5)
    lv = scan(write(tmp_path / "normalised.aif", x / np.abs(x).max()))
    assert len(lv.overs) == 0


def test_a_single_loud_click_isnt_clipping(tmp_path):
    x = music(10, 0.5)
    x[SR * 3, 0] = 1.0                           # one sample, at the very top
    lv = scan(write(tmp_path / "click.aif", x))
    assert len(lv.overs) == 0


def test_clipping_at_full_scale_is_found(tmp_path):
    x = np.concatenate([music(10, 0.8), music(10, 1.6, seed=1)])      # the second half driven 4 dB past the top
    lv = scan(write(tmp_path / "clipped.aif", x))
    assert lv.ceiling_db == pytest.approx(0, abs=0.01)
    assert len(lv.overs) > 50
    assert lv.overs.min() >= 10.0 and lv.overs.max() < 20.0
    assert len(lv.overs_in(0, 10)) == 0


def test_a_clipped_recording_turned_down_is_still_found(tmp_path):
    # Clipped, then turned down 6 dB: the flat tops are at −6 dBFS, not full scale.
    x = 0.5 * np.clip(music(10, 1.6), -1, 1)
    lv = scan(write(tmp_path / "turned down.aif", x))
    assert lv.ceiling_db == pytest.approx(-6.0, abs=0.1)
    assert len(lv.overs) > 50


def test_one_polarity_clipped_and_sixteen_bit(tmp_path):
    x = music(10, 0.9)
    x[:, :] = np.minimum(x, 0.6)                 # only the positive peaks are cut flat
    lv = scan(write(tmp_path / "half.wav", x, codec="pcm_s16le"))
    assert lv.ceiling_db == pytest.approx(20 * np.log10(0.6), abs=0.1)
    assert len(lv.overs) > 50


def test_stereo_overs_on_both_channels_count_once(tmp_path):
    x = np.random.default_rng(0).normal(0, 1e-3, (SR, 2))
    for k in range(5):                           # five places driven past the top, on both channels at once...
        x[k * 8000 + 1000: k * 8000 + 1004] = 1.5
    x[k * 8000 + 1010: k * 8000 + 1012] = 1.5    # ...the last twice within a millisecond, which is still one place
    lv = scan(write(tmp_path / "five.aif", x))
    assert len(lv.overs) == 5


def test_sample_rates_that_100_doesnt_divide(tmp_path):
    lv = scan(write(tmp_path / "odd.aif", np.concatenate([noise(5, 22050), music(5, 0.5, sr=22050)]), sr=22050))
    assert lv.fps == pytest.approx(22050 / 220)
    assert lv.music_peak_db(5.5, 9.5) == pytest.approx(-6, abs=0.5)
    assert lv.music_peak_db(0.5, 4.5) < -50


def test_quiet_depends_on_the_bit_depth():
    lv = Levels(frame_peak=np.full(1000, 10 ** (-24 / 20), dtype=np.float32))
    assert levels.quiet_warning(lv, [(0, 10)], 24) is None
    text = levels.quiet_warning(lv, [(0, 10)], 16)
    assert "about -24 dBFS" in text.replace("−", "-") and "phono preamp" not in text
    assert levels.quiet_warning(lv, [(0, 10)], None) == text       # a lossy file is taken as 16-bit


def test_very_quiet_suggests_a_phono_preamp():
    lv = Levels(frame_peak=np.full(1000, 10 ** (-46 / 20), dtype=np.float32))
    text = levels.quiet_warning(lv, [(0, 10)], 24)
    assert "phono preamp" in text


def test_the_loudest_track_decides_and_clicks_dont_count():
    peaks = np.full(2000, 10 ** (-36 / 20), dtype=np.float32)
    peaks[::25] = 0.9                                       # four clicks a second, nearly at full scale...
    peaks[1::50] = 0.9                                      # ...every other one across two 10 ms frames
    lv = Levels(frame_peak=peaks)
    assert lv.music_peak_db(0, 10) == pytest.approx(-36, abs=0.1)
    assert levels.quiet_warning(lv, [(0, 10), (10, 20)], 24) is not None
    peaks[1000:] = 10 ** (-8 / 20)                          # the second track is loud enough
    assert levels.quiet_warning(lv, [(0, 10), (10, 20)], 24) is None


def test_clip_warning_says_how_often_and_where():
    lv = Levels(frame_peak=np.zeros(0), overs=np.array([2.0, 75.5, 76.0, 140.0]), ceiling_db=-0.0)
    text, at = levels.clip_warning(lv, "Gaze", 60.0, 130.0)
    assert at == 75.5
    assert text.startswith("“Gaze” is clipped 2 times, first at 1:15.500.")
    assert levels.clip_warning(lv, "Gaze", 3.0, 70.0) is None
    once, _ = levels.clip_warning(lv, "Gaze", 130.0, 200.0)
    assert "once, at 2:20.000" in once


def test_the_scan_can_be_cancelled(tmp_path):
    import threading
    path = write(tmp_path / "long.aif", music(30, 0.5))
    stop = threading.Event()
    stop.set()
    with pytest.raises(events.Cancelled), events.listening(lambda e: None, stop):
        levels.scan(path, SR, 2)


def test_the_scan_read_meanwhile_is_stopped_with_the_rip(tmp_path):
    # The rip reads the scan alongside the analysis copy (events.meanwhile): cancelling the rip stops it as well, and
    # whatever stopped it is raised when the rip asks for the scan.
    import threading
    path = write(tmp_path / "long.aif", music(30, 0.5))
    stop = threading.Event()
    stop.set()
    with events.listening(lambda e: None, stop):
        scanning = events.meanwhile(levels.scan, path, SR, 2)
    with pytest.raises(events.Cancelled):
        scanning.result(timeout=60)
    assert len(events.meanwhile(levels.scan, path, SR, 2).result(timeout=60).frame_peak) == 3000


# --- in the pipeline ----------------------------------------------------------------------------------------

def rip(tmp_path, x: np.ndarray, tracklist: str = "First | TEST Artist | TEST EP | 0:20\nSecond | TEST Artist | TEST EP | 0:20\n"):
    rec = write(tmp_path / "TEST recording.aif", x)
    tl = tmp_path / "tracklist.txt"
    tl.write_text(tracklist)
    opts = pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out")
    got = []
    with events.listening(got.append):
        plan = pipeline.analyse(opts, offline())
    return plan, got


def checks(plan, kind):
    return [(c.text, c) for c in plan.to_check() if c.kind == kind]


def test_a_clipped_track_is_a_thing_to_check(tmp_path):
    # A needle drop that clips, then a clean track, a gap, and a track driven past the top.
    drop = noise(1.0)
    drop[SR // 2: SR // 2 + 40] = 1.0
    x = np.concatenate([drop, music(20, 0.7), noise(3), music(20, 1.5, seed=1), noise(2)])
    plan, got = rip(tmp_path, x)
    found = checks(plan, "clipping")
    assert len(found) == 1
    text, c = found[0]
    assert c.track == plan.items[1].id and text.startswith("“Second” is clipped")
    seg = plan.items[1].segment
    assert seg.cut_start <= c.at <= seg.cut_end
    assert not checks(plan, "quiet")
    assert "level" in [e.step for e in got if e.kind == "step"]
    # It's in the report, and it's kept with the plan.
    assert text in pipeline.render_report(plan, dry_run=True)
    plan.save(tmp_path / "plan.json")
    from leadertape.rip.plan import Plan
    again = Plan.load(tmp_path / "plan.json")
    assert next(x for x in again.report.checks if x.text == text).at == pytest.approx(c.at)


def test_a_quiet_recording_is_a_thing_to_check(tmp_path):
    x = np.concatenate([noise(1.0) * 0.05, music(20, 0.02), noise(3) * 0.05, music(20, 0.025, seed=1),
                        noise(2) * 0.05])
    plan, _ = rip(tmp_path, x)
    found = checks(plan, "quiet")
    assert len(found) == 1 and found[0][1].track is None
    assert "about -32 dBFS" in found[0][0].replace("−", "-")
    assert not checks(plan, "clipping")


@pytest.mark.cold_cache
def test_a_well_set_recording_has_neither(offline_rip, tmp_path):
    rec, tl = offline_rip
    opts = pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out")
    with events.listening(lambda e: None):
        plan = pipeline.analyse(opts, offline())
    assert not checks(plan, "clipping") and not checks(plan, "quiet")
    assert (plan.cache / "levels.npz").exists()

