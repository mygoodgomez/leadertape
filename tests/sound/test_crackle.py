"""Crackle repair (crackle.py), which --decrackle uses."""

import functools

import numpy as np
import pytest
from scipy.signal import butter, sosfilt

from leadertape.sound.cleanup import crackle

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


# Music with drums under dense crackle: the test bed decrackle's changes were measured on. Synthetic, so the
# numbers rank one version of decrackle against another; they can't say how a record will sound.

def groove_music(sr, seed, seconds=8.0, drums=True):
    """(2, n) of tones and groove noise, with a kick and a hat every half second if `drums`, and where each
    starts."""
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    chans = []
    for _ in range(2):
        m = np.zeros(n)
        for f, a in ((110, .15), (164.8, .1), (220, .08), (329.6, .06), (440, .05), (659, .03), (880, .02), (1320, .01)):
            m += a * np.sin(2 * np.pi * f * t * (1 + 0.002 * np.sin(2 * np.pi * 5 * t)) + rng.uniform(0, 6.28))
        w = rng.normal(0, 1, n)                   # groove noise: pink-ish below 500 Hz, hiss above
        noise = sosfilt(butter(1, 500, "lowpass", fs=sr, output="sos"), w) * 0.02 + w * 0.0015
        m += sosfilt(butter(8, 20000, "lowpass", fs=sr, output="sos"), noise)
        chans.append(m)
    x = np.stack(chans)
    if not drums:
        return x, [], []
    drums = np.zeros(n)
    r = np.random.default_rng(seed + 5)
    kicks, hats = [], []
    for o in np.arange(0.5, seconds - 0.6, 0.5):
        # A kick: a sine that drops from 460 to 60 Hz in about 20 ms (its punch), with a beater click. A hat:
        # 40 ms of noise.
        i = int(o * sr)
        k = int(0.3 * sr)
        tt = np.arange(k) / sr
        drums[i:i + k] += 0.5 * np.sin(2 * np.pi * np.cumsum(60 + 400 * np.exp(-tt / 0.008)) / sr) * np.exp(-tt / 0.08)
        b = 24 * sr // 48000
        drums[i:i + b] += 0.4 * np.hanning(b) * np.where((np.arange(b) * 48000 // sr) % 2, 1, -1)
        j = i + int(0.25 * sr)
        h = int(0.04 * sr)
        drums[j:j + h] += r.normal(0, 0.1, h) * np.exp(-np.arange(h) / (0.008 * sr))
        kicks.append(i)
        hats.append(j)
    return x + drums, kicks, hats


def ticks(sr, n, per_second, seed):
    """Crackle at random times, each tick in one channel or both, between about -35 and -10 dBFS: an impulse
    through a 1-16 kHz band-pass, so it rings for a few samples. And where each is, (sample, channels)."""
    rng = np.random.default_rng(seed)
    times = np.sort(rng.uniform(0.2, n / sr - 0.2, int(per_second * n / sr)))
    c = np.zeros((2, n))
    where = []
    for tt in times:
        i = int(tt * sr)
        a = rng.choice([-1, 1]) * 10 ** (rng.uniform(-40, -18) / 20)
        u = rng.uniform()
        chs = (0, 1) if u > 0.8 else ((0,) if u < 0.4 else (1,))
        for ch in chs:
            c[ch, i] += a
        where.append((i, chs))
    return sosfilt(butter(2, [1000, 16000], "bandpass", fs=sr, output="sos"), c, axis=1) * 6, where


@functools.cache
def dense_crackle(sr, per_second):
    """Crackle repaired over four stretches of groove_music at normal: the share of ticks fixed (their energy
    down 10 dB or more), and how many hats were changed more than the crackle on them had changed them."""
    fixed = total = hats = 0
    for seed in (0, 10, 20, 30):
        clean, _, hat_at = groove_music(sr, seed)
        crack, where = ticks(sr, clean.shape[1], per_second, seed + 1)
        x = (clean + crack).astype(np.float32)
        y, _ = crackle.repair(x, sr, crackle.LEVELS["normal"])
        before, after = (x - clean) ** 2, (y - clean) ** 2
        w = int(0.0015 * sr)
        for i, chs in where:
            for ch in chs:
                total += 1
                fixed += after[ch, i - 8:i + w].sum() < 0.1 * before[ch, i - 8:i + w].sum()
        for j in hat_at:
            h = slice(j, j + int(0.04 * sr))
            hats += after[:, h].sum() > before[:, h].sum()
    return 100 * fixed / total, hats


@pytest.mark.parametrize("sr", [48000, 96000])
def test_kick_attacks_are_left_alone(sr):
    """Over tones and groove noise, as well as over hiss: the start of a sound is left alone wherever in its
    rise the level happens to jump most."""
    for seed in (0, 10, 20, 30):
        x, kicks, _ = groove_music(sr, seed)
        x = x.astype(np.float32)
        y, _ = crackle.repair(x, sr, crackle.LEVELS["normal"])
        attack = int(0.001 * sr)
        changed = [i / sr for i in kicks if not np.array_equal(y[:, i:i + attack], x[:, i:i + attack])]
        assert not changed, f"kicks at {changed} s (stretch {seed}) had their first millisecond changed"


@pytest.mark.parametrize("per_second, at_least", [(150, 76.0), (400, 74.0)])
def test_dense_crackle_is_repaired_and_the_hats_left_alone(per_second, at_least):
    """Ticks close together aren't taken for the start of a sound (the test bed: 77.2% and 74.3% of them
    fixed, where 70.7% and 54.5% were before). Dense crackle sometimes lines up like a synth's edges by
    chance, and those ticks are left in: without that guard, 77.1% and 75.1%."""
    fixed, hats = dense_crackle(48000, per_second)
    assert fixed >= at_least
    assert hats == 0, f"{hats} hats were changed by more than the crackle on them"


def test_dense_crackle_at_96_khz_as_at_48():
    """Its sizes are times, so at 96 kHz they're as long as at 48 (the test bed: 70.9% of ticks fixed
    against 77.2%, where 55.4% were before)."""
    at_48, _ = dense_crackle(48000, 150)
    at_96, hats = dense_crackle(96000, 150)
    assert at_96 >= at_48 - 7
    assert hats == 0, f"{hats} hats were changed by more than the crackle on them"


def synth(kind, f0, seconds, sr, level=0.12):
    """A band-limited saw or square wave, with harmonics up to 12 kHz."""
    t = np.arange(int(seconds * sr)) / sr
    return sum(level / h * np.sin(2 * np.pi * h * f0 * t) for h in range(1, int(12000 / f0), 2 if kind == "square" else 1))


def saw_melody(n, sr, seed=9):
    """Saw notes of 120 ms at changing pitches, 150 ms apart, each with a 2 ms attack and dying away."""
    rng = np.random.default_rng(seed)
    x = np.zeros(n)
    k = int(0.12 * sr)
    envelope = np.minimum(1, np.arange(k) / (0.002 * sr)) * np.exp(-np.arange(k) / (0.08 * sr))
    for i in range(0, n - int(0.2 * sr), int(0.15 * sr)):
        x[i:i + k] += synth("saw", rng.choice([55, 65.4, 82.4, 110, 130.8]), 0.12, sr)[:k] * envelope
    return x


def highs_changed(x, sr, level):
    """How much decrackle changes the level above 4 kHz, in dB."""
    y, _ = crackle.repair(x.astype(np.float32), sr, crackle.LEVELS[level])
    hp = butter(4, 4000, "highpass", fs=sr, output="sos")
    return 10 * np.log10(np.sum(sosfilt(hp, y.astype(np.float64)) ** 2) / np.sum(sosfilt(hp, x) ** 2))


@pytest.mark.parametrize("sr", [48000, 96000])
@pytest.mark.parametrize("level", ["gentle", "normal", "strong"])
def test_buzzy_synths_keep_their_highs(level, sr):
    """Every edge of a saw or square wave is as much a surprise to the model as a tick is, but they come at
    even spacing, and crackle comes at random."""
    tones, _, _ = groove_music(sr, 0, seconds=6.0, drums=False)
    for name, wave in (("a saw bass at 55 Hz", synth("saw", 55, 6.0, sr)), ("a saw lead at 220 Hz", synth("saw", 220, 6.0, sr)),
                       ("a square wave at 110 Hz", synth("square", 110, 6.0, sr))):
        changed = highs_changed(tones + wave, sr, level)
        assert abs(changed) < 0.5, f"{name} at {level}: above 4 kHz {changed:+.1f} dB"


@pytest.mark.parametrize("sr", [48000, 96000])
@pytest.mark.parametrize("level", ["gentle", "normal", "strong"])
def test_a_melody_of_short_synth_notes_keeps_its_highs(level, sr):
    """Its notes' first and last few cycles can't be seen as evenly spaced: a little more is allowed."""
    tones, _, _ = groove_music(sr, 0, seconds=6.0, drums=False)
    changed = highs_changed(tones + saw_melody(tones.shape[1], sr), sr, level)
    assert abs(changed) < 1.0, f"above 4 kHz {changed:+.1f} dB"


def rough_synths(n, sr):
    """Two saws at 110 Hz that the row test misses, as a rough synth's edges are: one whose cycles each come out
    up to 7 dB louder or quieter, so few four in a row are within EVEN_DB of each other, and one with its rate
    cut to 8 kHz (held 6 samples at 48 kHz), whose steps come far closer together than EVEN reaches."""
    t = np.arange(n) / sr
    saw = synth("saw", 110, n / sr, sr)[:n]
    cycle = np.floor(t * 110).astype(int)
    size = 10 ** (np.random.default_rng(3).uniform(-7, 7, cycle.max() + 1) / 20)
    hold = round(6 / 48000 * sr)
    return {"uneven cycles": saw * size[cycle], "a cut rate": np.repeat(saw[::hold], hold)[:n]}


@pytest.mark.parametrize("sr", [48000, 96000])
@pytest.mark.parametrize("level", ["gentle", "normal", "strong"])
def test_a_rough_synth_is_left_alone(level, sr):
    """Most of a rough synth's edges aren't in a row the row test sees, but where it plays, enough of them are
    that every spike there is left alone (before: 294 to 1383 repairs on the uneven saw, its highs down 0.7 to
    3.0 dB; 1150 to 3005 on the cut-rate one)."""
    tones, _, _ = groove_music(sr, 0, seconds=6.0, drums=False)
    for name, wave in rough_synths(tones.shape[1], sr).items():
        y, result = crackle.repair((tones + wave).astype(np.float32), sr, crackle.LEVELS[level])
        assert result.repairs == 0, f"the saw with {name} at {level}: {result.repairs} repairs"


@pytest.mark.parametrize("level", ["gentle", "normal", "strong"])
def test_crackle_a_little_after_a_rough_synth_is_repaired(level):
    """Where a synth plays is judged a quarter of a second either side of each spike: crackle a second after it
    stops is repaired as any other."""
    x = music(seconds=4.0)
    n = x.shape[1]
    synth_part = rough_synths(n, SR)["uneven cycles"] * (np.arange(n) < 2 * SR)
    clean = x + synth_part
    dirty, at = add_crackle(clean)
    late = at[at > 3 * SR]
    y, _ = crackle.repair(dirty.astype(np.float32), SR, crackle.LEVELS[level])
    left = [np.abs(y[:, a:a + 3] - clean[:, a:a + 3]).max() / np.abs(dirty[:, a:a + 3] - clean[:, a:a + 3]).max()
            for a in late]
    assert len(late) > 50 and np.median(left) < 0.2
