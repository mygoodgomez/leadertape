"""Dehiss (hiss.py), which --dehiss uses: on synthetic audio only, shaped noise for the groove and tones and band noise
for music."""

import numpy as np
import pytest
from scipy.signal import butter, sosfiltfilt, stft
from scipy.stats import kurtosis

from leadertape import hiss

SR = 48000


def groove(seconds, sr=SR, channels=2, seed=0, db=-60.0):
    """Groove noise: independent in each channel, falling a little towards the top, as a record's does."""
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, (channels, int(seconds * sr)))
    x = sosfiltfilt(butter(1, 6000, "lowpass", fs=sr, output="sos"), x) * 0.6 + x * 0.4
    return x / np.sqrt(np.mean(x ** 2)) * 10 ** (db / 20)


def band(x, lo, hi, sr=SR):
    return sosfiltfilt(butter(4, [lo, hi], "bandpass", fs=sr, output="sos"), x)


def power_db(x):
    return 10 * np.log10(np.mean(x ** 2))


def reduced(x, noise, sr=SR, nr=8.0):
    return hiss.reduce(x, hiss.profile(noise, sr), sr, nr).astype(np.float64)


def test_plain_hiss_comes_out_the_db_asked_for_and_the_low_end_as_it_was():
    """From 1 to 16 kHz, plain groove noise comes out 8 dB quieter (within 0.5 dB); below 300 Hz, as it was (within
    0.2 dB)."""
    x = groove(12, seed=1)
    y = reduced(x, groove(4, seed=2))
    keep = slice(SR, 11 * SR)
    for lo, hi in ((1000, 2000), (2000, 4000), (4000, 8000), (8000, 16000)):
        drop = power_db(band(x, lo, hi)[:, keep]) - power_db(band(y, lo, hi)[:, keep])
        assert drop == pytest.approx(8.0, abs=0.5), (lo, hi)
    low = power_db(band(x, 40, 300)[:, keep]) - power_db(band(y, 40, 300)[:, keep])
    assert abs(low) < 0.2


def texture(x):
    """How peaky the spectrum is over time and frequency (the kurtosis of each bin's power, over its mean), above
    1 kHz: the same for any steady noise, higher when it's left as isolated blips (the watery sound)."""
    f, _, Z = stft(x, SR, nperseg=1024)
    P = np.abs(Z[..., f > 1000, :]) ** 2
    return float(kurtosis((P / P.mean(axis=-1, keepdims=True)).ravel(), fisher=False))


def test_what_is_left_of_the_hiss_is_the_same_hiss_quieter():
    """The texture of what's left is within 20% of the input's: no isolated blips."""
    x = groove(12, seed=3)
    y = reduced(x, groove(4, seed=4))
    keep = slice(SR, 11 * SR)
    assert texture(y[0, keep]) / texture(x[0, keep]) < 1.2


@pytest.mark.parametrize("over_db, within", [(10, 0.4), (15, 0.2), (20, 0.1)])
def test_music_well_over_the_hiss_keeps_its_level(over_db, within):
    """A sound (band noise at 2.6–3.4 kHz, centred) 15 dB or more over the hiss in its band keeps its level within
    0.2 dB, and 10 dB over loses under 0.4 dB (0.33); and it stays in the middle: its side doesn't grow."""
    rng = np.random.default_rng(5)
    n = 10 * SR
    noise = groove(10, seed=6)
    sound = band(rng.normal(0, 1, n), 2600, 3400)
    sound *= np.sqrt(np.mean(band(noise[0], 2600, 3400) ** 2) * 10 ** (over_db / 10) / np.mean(sound ** 2))
    y = reduced(noise + sound, groove(4, seed=7))
    keep = slice(SR, 9 * SR)
    mid = y.mean(axis=0)[keep]
    s = sound[keep]
    assert 20 * np.log10(np.dot(mid, s) / np.dot(s, s)) == pytest.approx(0.0, abs=within)
    side_in = band((noise[0] - noise[1]) / 2, 2600, 3400)[keep]
    side_out = band((y[0] - y[1]) / 2, 2600, 3400)[keep]
    assert power_db(side_out) < power_db(side_in)


def test_a_stretch_cleaned_alone_comes_out_as_from_the_whole_recording():
    """Cleaned a piece at a time, with CONTEXT either side, sample for sample as in one go, wherever the pieces
    start; and in step with the input."""
    rng = np.random.default_rng(8)
    t = np.arange(6 * SR) / SR
    x = groove(6, seed=9) + 0.05 * np.sin(2 * np.pi * 3000 * t) * (rng.random(len(t)) > 0.5)
    N = hiss.profile(groove(3, seed=10), SR)
    at = 123_457                                 # (the stretch starts part-way through a hop of the recording)
    whole = hiss.reduce(x, N, SR, 8.0, at=at)
    margin, step, pieces = int(hiss.CONTEXT * SR), 37_000, []
    for first in range(0, x.shape[1], step):
        lo, hi = max(0, first - margin), min(x.shape[1], first + step + margin)
        pieces.append(hiss.reduce(x[:, lo:hi], N, SR, 8.0, at=at + lo)[:, first - lo:first - lo + step])
    assert np.array_equal(np.concatenate(pieces, axis=1), whole)
    assert np.abs(hiss.reduce(x, N, SR, 0.0, at=at) - x).max() < 1e-6       # at 0 dB, exactly what went in


def test_mono_and_96_khz_recordings_work():
    x = groove(6, channels=1, seed=11)
    y = reduced(x, groove(3, channels=1, seed=12))
    assert y.shape == x.shape
    assert power_db(band(x, 2000, 8000)[:, SR:5 * SR]) - power_db(band(y, 2000, 8000)[:, SR:5 * SR]) == \
        pytest.approx(8.0, abs=0.5)
    sr = 96000
    assert hiss.sizes(sr) == (2048, 512) and hiss.sizes(44100) == hiss.sizes(48000) == (1024, 256)
    x = groove(6, sr=sr, seed=13)
    y = reduced(x, groove(3, sr=sr, seed=14), sr=sr)
    keep = slice(sr, 5 * sr)
    assert power_db(band(x, 2000, 8000, sr)[:, keep]) - power_db(band(y, 2000, 8000, sr)[:, keep]) == \
        pytest.approx(8.0, abs=0.5)


def test_a_click_in_the_noise_stretch_is_left_out_of_what_is_learned():
    """A loud click in the stretch the hiss is learned from doesn't raise what's taken for hiss."""
    noise = groove(4, seed=15)
    clicked = noise.copy()
    clicked[:, 2 * SR:2 * SR + 20] += 0.3
    a, b = hiss.profile(noise, SR), hiss.profile(clicked, SR)
    f = np.fft.rfftfreq(hiss.sizes(SR)[0], 1 / SR)
    assert np.abs(10 * np.log10(b[f > 1000] / a[f > 1000])).max() < 0.5


def test_too_short_a_stretch_gives_no_profile():
    assert hiss.profile(groove(0.03), SR) is None
