"""Crackle repair (crackle.py): a candidate to replace a decrackle plugin, not yet used by the pipeline."""

import numpy as np

from leadertape import crackle

SR = 48000


def music(seconds=3.0, seed=0):
    """Chords and a little hiss: tonal, so predictable, as most music is over 20 ms."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    x = sum(0.08 * np.sin(2 * np.pi * f * t + i) for i, f in enumerate((110, 220, 277.2, 329.6, 440, 659.3)))
    return np.stack([x, np.roll(x, 29)]) + rng.normal(0, 3e-4, (2, len(t)))


def add_crackle(x, per_second=200, seed=1):
    rng = np.random.default_rng(seed)
    y = x.copy()
    at = np.sort(rng.integers(200, x.shape[1] - 200, int(per_second * x.shape[1] / SR)))
    for a in at:
        y[rng.integers(0, 2), a:a + 3] += rng.choice([-1, 1]) * 10 ** (rng.uniform(-40, -26) / 20) * np.array([1, -0.6, 0.3])
    return y, at


def test_interpolation_rebuilds_a_gap():
    t = np.arange(4096) / SR
    x = np.sin(2 * np.pi * 440 * t) + 0.5 * np.sin(2 * np.pi * 1234 * t)
    seg = x.copy()
    seg[2000:2010] = 0.8
    coef = crackle._ar(np.r_[x[:2000], x[2010:]], 32)
    assert np.abs(crackle._interpolate(seg, 2000, 2010, coef) - x[2000:2010]).max() < 1e-3


def test_removes_crackle_and_leaves_the_rest():
    x = music()
    dirty, at = add_crackle(x)
    y, result = crackle.repair(dirty.astype(np.float32), SR, crackle.LEVELS["normal"])
    left = [np.abs(y[:, a:a + 3] - x[:, a:a + 3]).max() / np.abs(dirty[:, a:a + 3] - x[:, a:a + 3]).max() for a in at]
    assert np.median(left) < 0.2                            # most peaks down by more than 14 dB
    # Away from the crackle, a few samples of hiss can stand out by chance and be replaced by a
    # prediction; that's all that may change there.
    away = np.ones(x.shape[1], bool)
    for a in at:
        away[a - 40:a + 40] = False
    changed = y[:, away] != dirty.astype(np.float32)[:, away]
    assert changed.mean() < 1e-3
    harm = np.sum((y[:, away] - dirty[:, away]) ** 2) / np.sum(x[:, away] ** 2)
    assert 10 * np.log10(harm + 1e-30) < -70


def test_clean_music_is_left_alone():
    x = music().astype(np.float32)
    y, result = crackle.repair(x, SR, crackle.LEVELS["gentle"])
    assert result.repairs == 0 and np.array_equal(y, x)


def test_drum_hits_are_left_alone():
    """Hats (bursts of noise) and kicks (a beater click, then a body) aren't crackle."""
    rng = np.random.default_rng(3)
    n = 2 * SR
    x = rng.normal(0, 3e-4, (2, n))
    for s in range(SR // 8, n - SR // 4, SR // 4):
        k = int(0.04 * SR)
        x[:, s:s + k] += rng.normal(0, 0.1, k) * np.exp(-np.arange(k) / (0.008 * SR))
    for s in range(SR // 4, n - SR // 4, SR // 2):
        k = np.arange(int(0.3 * SR))
        x[:, s:s + len(k)] += 0.5 * np.sin(2 * np.pi * 60 * k / SR) * np.exp(-k / (0.08 * SR))
        x[:, s:s + 24] += 0.4 * np.hanning(24) * np.where(np.arange(24) % 2, 1, -1)
    y, result = crackle.repair(x.astype(np.float32), SR, crackle.LEVELS["normal"])
    changed = 10 * np.log10(np.sum((y - x) ** 2) / np.sum(x ** 2) + 1e-30)
    assert changed < -50, f"{result.repairs} repairs changed the drums by {changed:.1f} dB"
