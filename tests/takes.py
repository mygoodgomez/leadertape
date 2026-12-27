"""Synthetic takes for the recorder: the needle up (the interface's own noise), a needle drop, groove noise,
music, the run-out and so on, as (n, 2) float32 at SR, put together from `part`s."""

import numpy as np

SR = 48000
FLOOR = 1e-5          # the interface's own noise: about −100 dBFS
GROOVE = 1e-3         # the groove's: about −60 dBFS


def rng(seed):
    return np.random.default_rng(seed)


def up(secs, seed=1, hum=0.0, mains=50.0):
    """The needle up: the interface's noise, with mains hum (its peak level) if given."""
    n = int(secs * SR)
    x = rng(seed).normal(0, FLOOR, (n, 2))
    if hum:
        t = np.arange(n) / SR
        h = sum(hum / k * np.sin(2 * np.pi * k * mains * t) for k in (1, 2, 3))
        x += h[:, None]
    return x


def groove(secs, seed=2, crackle=0.0, hum=0.0, level=GROOVE):
    """Groove noise (hiss above the rumble), with random clicks (`crackle` a second) and hum if given."""
    n = int(secs * SR)
    r = rng(seed)
    x = r.normal(0, level, (n, 2))
    if crackle:
        for at in r.integers(0, n - 20, int(crackle * secs)):
            x[at:at + 8] += r.choice([-1, 1]) * 0.05 * np.hanning(8)[:, None]
    if hum:
        t = np.arange(n) / SR
        x += (sum(hum / k * np.sin(2 * np.pi * k * 50 * t) for k in (1, 2, 3)))[:, None]
    return x


def locked(secs, turn=1.8, seed=3):
    """A locked groove: groove noise with a click once a revolution."""
    x = groove(secs, seed=seed)
    for k in range(int(secs / turn)):
        at = int((0.3 + k * turn) * SR)
        x[at:at + 10] += 0.1 * np.hanning(10)[:, None]
    return x


def thump(secs=0.4, level=0.5, seed=4):
    """A needle drop: a low thump, decaying."""
    n = int(secs * SR)
    t = np.arange(n) / SR
    x = level * np.sin(2 * np.pi * 12 * t) * np.exp(-t * 12)
    return np.stack([x, x], axis=1) + groove(secs, seed=seed)


def music(secs, peak=0.35, seed=5, invert=False, right=1.0, bass_only_low=False):
    """Something like a record: a bass, a tone and a swell, with groove noise, peaking at about `peak`.
    `invert`: the right channel upside down; `right`: the right channel's gain."""
    n = int(secs * SR)
    r = rng(seed)
    t = np.arange(n) / SR
    swell = 0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 0.5 * t))
    bass = 0.6 * np.sin(2 * np.pi * 55 * t)
    mid = 0.3 * np.sin(2 * np.pi * 440 * t + 1.0) + 0.1 * np.sin(2 * np.pi * 2500 * t)
    if bass_only_low:          # as from a turntable with no phono preamp: hardly any bass, the treble left
        bass = 0.02 * bass
        mid = 0.1 * mid + 0.25 * np.sin(2 * np.pi * 3000 * t)
    x = swell * (bass + mid)
    x = peak * x / np.abs(x).max()
    left = x + r.normal(0, GROOVE, n)
    rt = (-1 if invert else 1) * right * x + r.normal(0, GROOVE, n)
    return np.stack([left, rt], axis=1)


def steady(secs, peak=0.35, seed=6):
    """Music whose level hardly moves, as a held chord or compressed dance music: no swell, so a second of it
    is as steady as groove noise."""
    n = int(secs * SR)
    t = np.arange(n) / SR
    x = 0.6 * np.sin(2 * np.pi * 55 * t) + 0.3 * np.sin(2 * np.pi * 440 * t) + 0.1 * np.sin(2 * np.pi * 2500 * t)
    x = peak * x / np.abs(x).max()
    r = rng(seed)
    return np.stack([x + r.normal(0, GROOVE, n), x + r.normal(0, GROOVE, n)], axis=1)


def fade(x, out=True, db=50.0, noise=None):
    """Music faded out (or in) over its length, by `db`, into groove noise (`noise`, if given)."""
    g = 10 ** (-np.linspace(0, db, len(x)) / 20)
    g = (g if out else g[::-1])[:, None]
    return x * g + (rng(7).normal(0, GROOVE, x.shape) if noise is None else noise) * (1 - g)


def clipped_music(secs, over=2.0, **kw):
    """Music driven past full scale, cut flat at it as a converter would."""
    return np.clip(music(secs, peak=over, **kw), -1, 1)


def take(*parts):
    return np.concatenate(parts).astype(np.float32)


def side(music_secs=60.0, lead=4.0, gap=4.0, tracks=2, peak=0.35, **kw):
    """A side's worth: a needle drop, the lead-in, `tracks` tracks with gaps between them."""
    out = [thump(), groove(lead)]
    for k in range(tracks):
        if k:
            out.append(groove(gap, seed=20 + k))
        out.append(music(music_secs, peak=peak, seed=30 + k, **kw))
    return out


def wavering(secs, seed=8, level=GROOVE, spread_db=2.5, crackle=0.0):
    """Groove noise whose level wavers, as a real record's surface noise often does: each 100 ms louder or quieter
    at random (by `spread_db`, its standard deviation), with random clicks (`crackle` a second) if given. No second
    of it stays within 3 dB, though the middle half of most seconds does."""
    n = int(secs * SR)
    r = rng(seed)
    gain = 10 ** (r.normal(0, spread_db, n // (SR // 10) + 1) / 20)
    x = r.normal(0, level, (n, 2)) * np.repeat(gain, SR // 10)[:n, None]
    for at in r.integers(0, n - 20, int(crackle * secs)):
        x[at:at + 8] += r.choice([-1, 1]) * 0.05 * np.hanning(8)[:, None]
    return x


def hits(x, every, first=0.5, times=None, level=0.1):
    """`x` with a sharp hit (a locked groove's click, a clap, a hi-hat) every `every` seconds from `first`, or only
    `times` of them."""
    x = x.copy()
    k = 0
    while (at := int((first + k * every) * SR)) + 10 <= len(x) and (times is None or k < times):
        x[at:at + 10] += level * np.hanning(10)[:, None]
        k += 1
    return x


def quiet(secs, seed=9, peak=0.001, level=GROOVE, spread_db=2.5):
    """A quiet passage: soft music under the groove's wavering noise, not loud enough to count as music."""
    n = int(secs * SR)
    t = np.arange(n) / SR
    x = peak * (0.7 * np.sin(2 * np.pi * 220 * t) + 0.3 * np.sin(2 * np.pi * 330 * t))
    return wavering(secs, seed=seed, level=level, spread_db=spread_db) + x[:, None]


def click_at(n, at, sr, ring_hz=12000.0, decay_s=0.00025, taps=32):
    """A groove click as a cartridge gives it, peaking at `at` (s), placed to a fraction of a sample: an impulse
    there (a windowed sinc), ringing at the cartridge's resonance (`ring_hz`) and dying away within a millisecond.
    n samples, mono."""
    x = np.zeros(n)
    centre = at * sr
    base = int(np.floor(centre))
    k = np.arange(base - taps, base + taps + 1)
    k = k[(k >= 0) & (k < n)]
    d = k - centre
    imp = np.sinc(d) * np.kaiser(2 * taps + 1, 8.0)[(k - base + taps)]
    x[k] = imp
    m = int(8 * decay_s * sr)
    t = np.arange(m) / sr
    ring = np.exp(-t / decay_s) * np.cos(2 * np.pi * ring_hz * t)
    return np.convolve(x, ring)[:n]


def locked_groove(secs, lap, sr=SR, seed=7, places=(0.13, 0.41, 0.77), level=0.05, wow=0.0, flutter=0.0,
                  hum=0.0, dust=0.0):
    """A locked groove as a real one sounds, mono at `sr`: groove noise that doesn't repeat from turn to turn (it
    wears as the needle rides it), and a click once a turn at each of `places` (a share of the turn), each a little
    different every time round, placed to a fraction of a sample at the platter's real `lap` (s). An off-centre
    record's once-a-turn wow (`wow`: ± the speed) moves each click by the same amount every turn; flutter (`flutter`:
    the speed's rms, at 6 to 12 Hz) moves them all a little, differently each turn. `hum`: 60 Hz mains hum and its
    harmonics, at this many times the groove noise's level; `dust`: random clicks of the same shape, a second."""
    r = rng(seed)
    n = int(secs * sr)
    x = r.normal(0, GROOVE, n)
    t = np.arange(n) / sr
    jitter = lambda at: 0.0
    if flutter:
        freqs = r.uniform(6, 12, 4)
        phases = r.uniform(0, 2 * np.pi, 4)
        amp = flutter * np.sqrt(2 / len(freqs))
        # The time the flutter's speed moves a click by: the integral of the speed's change.
        jitter = lambda at: sum(amp / (2 * np.pi * f) * (np.sin(2 * np.pi * f * at + p) - np.sin(p))
                                for f, p in zip(freqs, phases))
    for k in range(int(secs / lap) + 1):
        for j, p in enumerate(places):
            at = (k + p) * lap + wow * lap / (2 * np.pi) * np.sin(2 * np.pi * p + 0.6)
            at += jitter(at)
            if 0.01 < at < secs - 0.01:
                x += level * (0.8 + 0.4 * r.random()) * (-1 if j % 2 else 1) * click_at(n, at, sr)
    for at in r.uniform(0.01, secs - 0.01, int(dust * secs)):
        x += level * (0.5 + r.random()) * r.choice([-1, 1]) * click_at(n, at, sr)
    if hum:
        x += hum * GROOVE * np.sqrt(2) * sum(np.sin(2 * np.pi * 60 * h * t + h) / h for h in (1, 2, 3, 5, 7))
    return x


def big_pop(sr, seed):
    """A pop from a scratch, 1.6 ms long: big swings either way, then a noisy tail that dies away."""
    rng = np.random.default_rng(seed)
    n = int(1.6e-3 * sr)
    w = 0.03 * np.exp(-np.arange(n) / sr / 0.53e-3) * rng.normal(0, 1, n)
    head = np.repeat([-0.06, -0.24, -0.1, 0.2, 0.05, 0.07], max(1, round(sr / 48000)))
    w[:len(head)] += head
    return w
