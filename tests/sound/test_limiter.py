"""The true-peak limiter (limiter.py), which --loud uses."""

import subprocess

import numpy as np
import pytest

from leadertape.sound import audio
from leadertape.sound.cleanup import limiter

SR = 48000


def test_catches_peaks_between_samples():
    """A tone at a quarter of the sample rate, sampled 45° off its peaks: every sample reads 0.707 of the
    true peak, so a sample-peak limiter would let it through 3 dB over."""
    t = np.arange(SR) / SR
    x = np.stack([np.sin(2 * np.pi * SR / 4 * t + np.pi / 4)] * 2) * 0.99
    assert 20 * np.log10(np.abs(x).max()) < -3
    y, info = limiter.limit(x, SR, ceiling_db=-1.0)
    assert 20 * np.log10(limiter.true_peaks(y).max()) <= -1.0
    assert info["max_gr_db"] > 0.9


def test_holds_the_ceiling_by_ffmpegs_meter(tmp_path):
    """Loud noise up to 20 kHz (as far as an MP3 keeps): many peaks between samples. (Noise right up to
    Nyquist can read 0.1 dB over on ffmpeg's meter, whose interpolator differs from ours there.)"""
    from scipy.signal import butter, sosfiltfilt
    rng = np.random.default_rng(0)
    x = sosfiltfilt(butter(8, 20000, fs=SR, output="sos"), rng.normal(0, 0.3, (2, 3 * SR)), axis=1)
    y, _ = limiter.limit(x, SR, ceiling_db=-1.0, gain_db=6.0)
    path = tmp_path / "limited.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(path)], input=np.ascontiguousarray(y.T).tobytes(), check=True)
    _, tp = audio.loudness(path)
    assert tp <= -1.0


def test_a_long_sound_is_limited_a_stretch_at_a_time_as_it_would_be_whole(monkeypatch, tmp_path):
    """The same sound to within a hundredth of its level, nothing lost or moved where one stretch goes into the next, and
    under the ceiling; and one that's no longer than a stretch and its laps, or that ends just where one does."""
    monkeypatch.setattr(limiter, "STRETCH_S", 3.0)
    monkeypatch.setattr(limiter, "LAP_S", 1.0)
    rng = np.random.default_rng(1)
    loud = np.repeat(rng.uniform(0.02, 0.5, 40), SR // 2)          # (louder and quieter, every half a second)
    x = (rng.normal(0, 1, (2, len(loud))) * loud).astype(np.float32)
    for n in (2 * SR, 5 * SR, 8 * SR, 11 * SR, len(loud)):
        at = 0

        def read(k):
            nonlocal at
            at += k
            return x[:, at - k:min(at, n)]

        y = np.concatenate(list(limiter.limited(read, SR, -1.0, 6.0)), axis=1)
        whole, _ = limiter.limit(x[:, :n], SR, -1.0, 6.0)
        assert y.shape == whole.shape and np.abs(y - whole).max() < 0.01
        assert 20 * np.log10(limiter.true_peaks(y).max()) <= -1.0

    from leadertape.sound.cleanup import clean
    source, long, short = (tmp_path / f"{name}.wav" for name in ("source", "long", "short"))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(source)], input=np.ascontiguousarray(x.T).tobytes(), check=True)
    clean.render_loud(source, 1.0, 19.0, short, 6.0, -1.0, "leadertape")
    monkeypatch.setattr(limiter, "LONG_S", 10.0)
    clean.render_loud(source, 1.0, 19.0, long, 6.0, -1.0, "leadertape")
    info = audio.probe(long)
    a, b = (clean.read_segment(f, None, None, info) for f in (long, short))
    assert a.shape == b.shape == (2, 18 * SR) and np.abs(a - b).max() < 0.01


def test_leaves_quiet_audio_alone_and_in_step():
    t = np.arange(2 * SR) / SR
    x = np.stack([0.3 * np.sin(2 * np.pi * 220 * t)] * 2).astype(np.float32)
    y, info = limiter.limit(x, SR, ceiling_db=-1.0)
    assert y.shape == x.shape
    assert np.array_equal(y, x)
    assert info["max_gr_db"] == 0.0


@pytest.mark.parametrize("hz", [40, 50, 60])
def test_doesnt_distort_steady_bass(hz):
    """The hold keeps the gain still through each cycle, so a bass note pushed into the limiter is turned
    down, not reshaped."""
    t = np.arange(3 * SR) / SR
    x = np.stack([np.sin(2 * np.pi * hz * t)] * 2)
    y, info = limiter.limit(x, SR, ceiling_db=-1.0, gain_db=3.0)
    assert info["max_gr_db"] > 3.5
    m = y.mean(axis=0)[SR:2 * SR]                            # past the first peak
    spec = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    tone = np.abs(f - hz) < 4
    assert 10 * np.log10(spec[~tone].sum() / spec[tone].sum()) < -80
