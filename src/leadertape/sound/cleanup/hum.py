"""Mains hum taken out of the recording: only the harmonics found between the tracks (`rig.hum`), and never much more
than the hum is.

A record's kick and bass are at the same frequencies as the hum, so a notch wide enough to follow the mains takes more
out of the music than the hum put in. So how loud each harmonic is gets measured between the tracks (`measure`), and
under the music it's taken out only as far as what's there can be the hum:

- Each harmonic is brought down to 0 Hz (following the mains frequency as measured in each gap) and averaged over about
  a second either side, which leaves the hum, and whatever of the music is within half a hertz of it.
- The average leans on the quiet moments: a gap, or between two kicks. Where the music's loud near the harmonic, it
  counts for little. A 2-second gap beside a loud bass would otherwise be spoiled by it.
- How much music is still in it is worked out from how loud the music is there, and as much less is taken out: nothing
  under a loud bass, which covers the hum anyway. Nor is anything that's much louder than the hum taken out at all.

It has no phase shift: the average is the same either side. Over a set of made-up records with a made-up drifting hum
(kicks, a bassline, held notes at and beside the hum's frequency, a quiet pad; 2 and 4 s gaps), the result was never
further from the clean music than with the hum left in, and in the gaps it was at least 20 dB nearer."""

import numpy as np
from scipy.signal import oaconvolve, resample_poly

from ..sound_types import HumAt

VERSION = 1                 # audio with the hum taken out by an earlier one is made again
RATE = 2000                 # (Hz) about the rate it's worked out at: well over the highest harmonic (480 Hz)
AVERAGE = 4.0               # (s) the average's whole length...
HALF_WIDTH = 0.5            # (Hz) ...and how far either side of the harmonic it reaches (−6 dB)
WIDE = 0.25                 # (s) the window the music's level near a harmonic is read in, to tell where it's quiet...
NEAR = 0.4                  # (s) ...and how much of it is near enough to be taken for the hum
SMOOTH = 0.4                # (s) both are smoothed over this
AS_LOUD, TOO_LOUD = 1.5, 3.0     # what's up to this many times the hum's level is taken out; past the second, none is
STILL_HUM = 1.3             # up to this many times the hum's power near a harmonic is the hum's own
CONTEXT = AVERAGE / 2 + (WIDE + 2 * SMOOTH) / 2 + 0.1       # (s) what it needs to see either side

PIECE = 2.0                 # (s) a stretch between tracks is measured in pieces this long
STRETCH = 4.0               # (s) as much of a gap as is measured beside each track
EDGE = 0.3                  # (s) left off each end, where the music fades or starts
SHORTEST = 0.6              # (s) the shortest stretch measured


def stretches(gaps: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Where to measure the hum, from the gaps between the tracks' music (the lead-in and the run-out too): beside each
    track, as the needle may be up in the middle of a long one, or of the first and last."""
    out = []
    for n, (a, b) in enumerate(gaps):
        a, b = a + EDGE, b - EDGE
        first, last = n == 0, n == len(gaps) - 1
        if b - a < SHORTEST:
            continue
        if b - a <= 2 * STRETCH and not first and not last:
            out.append((a, b))
            continue
        if not first:
            out.append((a, min(b, a + STRETCH)))
        if not last:
            out.append((max(a, b - STRETCH), b))
    return out


def measure(x: np.ndarray, sr: int, mains: float, harmonics: list[float], at: float) -> HumAt:
    """How loud each harmonic is in each channel of `x` (channels, n), a stretch with no music in it, whose middle is
    `at` (s, recording); and the mains frequency there, as they give it."""
    size = min(x.shape[1], int(PIECE * sr))
    window = np.hanning(size)
    points = int(sr / 0.02)                                         # (a value every 0.02 Hz)
    f = np.fft.rfftfreq(points, 1 / sr)
    powers = []
    for i in range(0, x.shape[1] - size + 1, max(size // 2, 1)):
        powers.append(np.abs(np.fft.rfft(x[:, i:i + size] * window, points, axis=1)) ** 2)
    power = np.median(powers, axis=0)                               # (a click in one piece says nothing of the hum)
    levels, weights, found = [], [], []
    for fk in harmonics:
        k = round(fk / mains)
        near = np.flatnonzero(np.abs(f - fk) <= 0.25 + 0.15 * k)
        peak = near[np.argmax(power[:, near].sum(axis=0))]
        levels.append(2 * np.sqrt(power[:, peak]) / window.sum())
        weights.append(float(power[:, peak].sum()) * k * k)
        found.append(float(f[peak]) / k)
    total = sum(weights)
    hz = sum(w * h for w, h in zip(weights, found)) / total if total > 0 else mains
    return HumAt(round(at, 3), round(hz, 4), [[float(f"{level:.5g}") for level in channel]
                                              for channel in np.transpose(levels)])


def taken_out(x: np.ndarray, sr: int, harmonics: list[float], mains: float, heard: list[HumAt], at: float) -> np.ndarray:
    """`x` (channels, n), which starts at `at` (s, recording), without the hum. `heard`: how loud it is between the
    tracks (`measure`); between two of them it's taken to go evenly from one to the other."""
    step = max(sr // RATE, 1)
    rate = sr / step
    times = [h.at for h in heard]
    out = np.empty_like(x, dtype=np.float64)
    average, near, wide, smooth = _average(rate), _window(NEAR, rate), _window(WIDE, rate), _window(SMOOTH, rate)
    for c, whole in enumerate(x.astype(np.float64)):
        low = resample_poly(whole, 1, step)
        t = at + np.arange(len(low)) / rate
        turns = np.cumsum(np.interp(t, times, [h.hz for h in heard])) / rate
        hum = np.zeros(len(low))
        for j, fk in enumerate(harmonics):
            level = np.maximum(np.interp(t, times, [h.levels[c][j] for h in heard]), 1e-9)
            to_zero = np.exp(-2j * np.pi * round(fk / mains) * turns)
            down = low * to_zero

            def music(window: np.ndarray) -> np.ndarray:
                """The music's power near the harmonic (as a tone's level squared): all there is but the hum's."""
                heard_there = oaconvolve(4 * np.abs(oaconvolve(down, window, mode="same")) ** 2, smooth, mode="same")
                return np.maximum(heard_there - STILL_HUM * level ** 2, 0.0)

            count = level ** 2 / (level ** 2 + music(wide))                          # how much each moment counts
            counted = np.maximum(oaconvolve(count, average, mode="same"), 1e-9)
            tone = oaconvolve(down * count, average, mode="same") / counted
            still_in = (np.maximum(oaconvolve(count ** 2 * music(near), average ** 2, mode="same"), 0.0)
                        / counted ** 2 / np.sum(near ** 2))                          # what's left of the music in it
            much = np.clip((TOO_LOUD - 2 * np.abs(tone) / level) / (TOO_LOUD - AS_LOUD), 0.0, 1.0)
            much *= level ** 2 / (level ** 2 + still_in)
            hum += much * 2 * np.real(tone * np.conj(to_zero))
        out[c] = whole - _back(hum, step, len(whole))
    return out


def turned_down(before: list[HumAt], after: list[HumAt]) -> float:
    """How much quieter the hum is (dB), over the stretches it was measured in."""
    power = lambda heard: sum(level ** 2 for h in heard for channel in h.levels for level in channel)   # noqa: E731
    return float(10 * np.log10(max(power(before), 1e-30) / max(power(after), 1e-30)))


def _window(seconds: float, rate: float) -> np.ndarray:
    w = np.hanning(int(seconds * rate) | 1)
    return w / w.sum()


def _average(rate: float) -> np.ndarray:
    """A low-pass, −6 dB at HALF_WIDTH and nearly flat to 0.2 Hz (the mains drifts), AVERAGE long."""
    n = int(AVERAGE * rate) | 1
    t = (np.arange(n) - n // 2) / rate
    w = np.sinc(2 * HALF_WIDTH * t) * np.kaiser(n, 4.0)
    return w / w.sum()


def _back(low: np.ndarray, step: int, length: int) -> np.ndarray:
    """What was worked out at the lower rate, at the recording's own."""
    x = resample_poly(low, step, 1)[:length] if step > 1 else low[:length]
    return np.pad(x, (0, length - len(x)))
