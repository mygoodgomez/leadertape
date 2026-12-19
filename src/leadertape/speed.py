"""The turntable's speed, measured from the locked groove at the end of a side, and corrected as each track is made.

In the locked groove the needle goes round the same closed circle once a turn, so whatever it hears there repeats
once a turn, and the time between repeats is the platter's real lap time: 1.8 s at 33⅓, 1.3333 s at 45. A real
groove's noise doesn't repeat from turn to turn (it wears as the needle rides it), but its clicks do: each strong
click is matched with the same click a turn later, and two, three and more turns later, to a fraction of a
sample (`measure`). One click matching another proves nothing (every click is mostly the cartridge's own ringing,
so any two look alike): what proves a locked groove is many pairs agreeing on one lap, and the answer not moving
when the search starts from a slightly different lap. Where no click pairs agree, 50 ms stretches of the noise are
matched instead, for a groove whose noise does repeat.

The lap is the platter's, not the record's: a 45 played at 33⅓ has a perfect 1.8 s lap, which `rig.speed_mismatch`
catches from the tracks' lengths. Corrected, each track is resampled by the reading as it's made, through the
side's time map (wow.TimeMap's constant speed), which changes pitch and length together, as the turntable did.
"""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import maximum_filter1d
from scipy.signal import butter, sosfiltfilt

TURNS = {"33⅓": 60 / (100 / 3), "45": 60 / 45}     # (s) a turn at each speed
MIN_STRETCH = 8.0            # (s) a stretch with no music after a side's last track this long, at least, is looked in
HIGHPASS_HZ = 1000.0         # the groove's noise and clicks above this; hum (whose 50 and 60 Hz fit a turn) below
ROUGH = 0.10                 # the lap is looked for this share either side of each speed's turn...
ROUGH_SLACK = 0.002          # (s) ...in an envelope of the clicks, widened this much either way
KEEP = 4.0                   # the envelope keeps only what's this many times its median: the clicks...
CAP = 50.0                   # ...taken no higher than this many times it, so one loud pop can't carry it
BEAT = 0.5                   # a half, third or quarter of the lap correlating this much as well: a beat, not a turn
CLICK = 6.0                  # a click this many times the median is timed against the same click turns later
MOST_CLICKS = 300            # the strongest this many, at most
IMPULSE = 0.5                # a click dies away: 1.5–4 ms either side of its peak, under this share of it (a drum
#                              hit, sounding once a bar as long as a turn, rings on)
HALF = 0.004                 # (s) each click's window either side of it
SEARCH = 0.010               # (s) its match is looked for this far either side of a turn later
TIGHT = 0.003                # (s) and two or more turns later, this far either side of where the lap puts it...
MOST_TURNS = 12              # ...up to this many turns later (as precise as anything here needs)
MATCH = 0.5                  # a match this good (correlation), at least
NOISE_HALF = 0.025           # (s) without clicks: 50 ms stretches of the noise...
NOISE_STEP = 0.1             # ...every 100 ms (MOST_WINDOWS of them at most, spread out)...
MOST_WINDOWS = 60
NOISE_TURNS = 4              # ...each up to this many turns later...
NOISE_MATCH = 0.3            # ...matching this well...
NOISE_SHARE = 0.5            # ...over this share of the turn, at least: a groove's noise is everywhere in it, and a
#                              sound that repeats once a bar (a sampled drum hit) only where it sounds
AGREE = 0.0005               # pairs within this share of their median lap agree...
PAIRS = 4                    # ...and it takes this many agreeing
NUDGE = 0.007                # (s) found again from a rough lap this far off either way...
SAME = 0.0002                # ...it comes out within this share of the lap, or it's no reading
THRESHOLD = 0.001            # ±0.1% off (1.7 cents, 0.13 BPM at 128): worth correcting
RIGHT = 0.0001               # within ±0.01%: the speed was right


@dataclass
class SpeedReading:
    """The turntable's speed from one stretch of locked groove."""
    side: str                   # "A", "B", … or "" for a recording of one side: the side it's after
    rpm: str                    # "33⅓" or "45": the speed the platter was set to, nearest the lap
    lap: float                  # (s) the measured lap
    speed: float                # a turn's nominal time over the measured lap: 1.004 is 0.4% fast
    pairs: int                  # the click pairs (or stretches of noise) that agreed on it
    spread: float               # how far they're spread (median absolute deviation over the lap)
    at: tuple[float, float]     # (s, recording time) the stretch of locked groove it's from
    after: str = ""             # the title of the track it's after
    span: tuple[float, float] = (0.0, 0.0)    # (s, recording time) the side it's of: its first track's in point to
    #                                            its last's out point

    @property
    def error(self) -> float:
        return self.speed - 1.0

    @property
    def fixable(self) -> bool:
        """Off by enough to correct."""
        return abs(self.error) >= THRESHOLD


# --- measuring ---------------------------------------------------------------------------------------------------

def highpass(x: np.ndarray, sr: int) -> np.ndarray:
    return sosfiltfilt(butter(4, HIGHPASS_HZ, "highpass", fs=sr, output="sos"), np.asarray(x, np.float64))


def envelope(hp: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """The largest |sample| of each millisecond, and the median of those."""
    ms = max(1, sr // 1000)
    n = len(hp) // ms
    peaks = np.abs(hp[:n * ms]).reshape(n, ms).max(axis=1)
    return peaks, float(np.median(peaks)) if n else 0.0


def _correlation(e: np.ndarray, lag: int) -> float:
    if lag <= 0 or lag >= len(e):
        return 0.0
    a, b = e[:-lag], e[lag:]
    den = float(np.sqrt(np.dot(a, a) * np.dot(b, b)))
    return float(np.dot(a, b) / den) if den > 0 else 0.0


def rough_lap(hp: np.ndarray, sr: int) -> tuple[str, float] | None:
    """The speed set and the lap to a millisecond, from an envelope of the clicks correlated with itself a turn
    later, at either speed; None when nothing repeats once a turn, or it repeats within the turn too (a beat)."""
    peaks, med = envelope(hp, sr)
    if med <= 0:
        return None
    frame = max(1, sr // 1000) / sr                       # (s) the envelope's step: a millisecond, near enough
    e = np.where(peaks > KEEP * med, np.minimum(peaks, CAP * med), 0.0)
    e = maximum_filter1d(e, 2 * int(round(ROUGH_SLACK / frame)) + 1)
    best = None
    for rpm, turn in TURNS.items():
        for lag in range(int(turn * (1 - ROUGH) / frame), int(turn * (1 + ROUGH) / frame) + 1):
            if 2 * lag > len(e):
                break
            c = _correlation(e, lag)
            if best is None or c > best[0]:
                best = (c, rpm, lag)
    if best is None or best[0] <= 0:
        return None
    c, rpm, lag = best
    beat = max(_correlation(e, round(lag / m) + k) for m in (2, 3, 4) for k in (-1, 0, 1))
    if beat >= BEAT * c:
        return None
    return rpm, lag * frame


def rough_lap_noise(hp: np.ndarray, sr: int) -> tuple[str, float] | None:
    """Without clicks: the speed set and the lap, from the groove's noise correlated with itself a turn later (by
    FFT); None when it doesn't repeat (a real groove's mostly doesn't), or it repeats within the turn too."""
    n = len(hp)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(hp, size)
    ac = np.fft.irfft(spec * np.conj(spec), size)[:n]
    if ac[0] <= 0:
        return None
    ac = ac / ac[0] / (1 - np.arange(n) / n)            # each lag over the overlap it has
    best = None
    for rpm, turn in TURNS.items():
        lo, hi = int(turn * (1 - ROUGH) * sr), min(int(turn * (1 + ROUGH) * sr), n // 2)
        if hi <= lo:
            continue
        i = lo + int(np.argmax(ac[lo:hi]))
        if best is None or ac[i] > best[0]:
            best = (float(ac[i]), rpm, i)
    if best is None or best[0] < NOISE_MATCH:
        return None
    c, rpm, lag = best
    beat = max(float(ac[round(lag / m) - 2:round(lag / m) + 3].max()) for m in (2, 3, 4))
    if beat >= BEAT * c:
        return None
    return rpm, lag / sr


def _match(hp: np.ndarray, centre: int, half: int, target: float, reach: int) -> tuple[float, float] | None:
    """The window hp[centre ± half] found again around `target` (samples, ± reach): (where, to a fraction of a
    sample, its correlation), or None if it runs off the end."""
    a, b = centre - half, centre + half + 1
    lo, hi = int(np.floor(target)) - reach - half, int(np.ceil(target)) + reach + half + 1
    if a < 0 or lo < 0 or hi > len(hp):
        return None
    t = hp[a:b] - hp[a:b].mean()
    tn = float(np.sqrt(np.dot(t, t)))
    if tn <= 0:
        return None
    seg = hp[lo:hi]
    w = len(t)
    view = np.lib.stride_tricks.sliding_window_view(seg, w)
    num = view @ t
    sums = view.sum(axis=1)
    sq = np.einsum("ij,ij->i", view, view) - sums * sums / w
    r = num / (tn * np.sqrt(np.maximum(sq, 1e-30)))
    i = int(np.argmax(r))
    if 0 < i < len(r) - 1:                               # the peak to a fraction of a sample (parabolic)
        y0, y1, y2 = r[i - 1], r[i], r[i + 1]
        den = y0 - 2 * y1 + y2
        frac = 0.5 * (y0 - y2) / den if den < 0 else 0.0
    else:
        frac = 0.0
    return lo + half + i + frac, float(r[i])


def _clicks(hp: np.ndarray, sr: int) -> list[int]:
    """Where the strongest clicks peak (samples): each millisecond over CLICK times the median, its largest sample,
    no two within a window of each other, each an impulse (IMPULSE)."""
    peaks, med = envelope(hp, sr)
    ms = max(1, sr // 1000)
    over = np.flatnonzero(peaks > CLICK * med)
    over = over[np.argsort(-peaks[over])]
    taken: list[int] = []
    gap = int(2 * HALF * sr)
    near, far = int(0.0015 * sr), int(0.004 * sr)
    for f in over:
        s = int(f * ms + np.argmax(np.abs(hp[f * ms:(f + 1) * ms])))
        if s < far or s + far > len(hp):
            continue
        ring = max(np.abs(hp[s - far:s - near]).max(), np.abs(hp[s + near:s + far]).max())
        if ring < IMPULSE * abs(hp[s]) and all(abs(s - t) > gap for t in taken):
            taken.append(s)
        if len(taken) >= MOST_CLICKS:
            break
    return sorted(taken)


def _pairs(hp: np.ndarray, sr: int, places: list[int], half: int, lap: float, good: float,
           turns: int = MOST_TURNS) -> list[tuple[float, int]]:
    """Each place matched a turn later (around `lap`, ± SEARCH), then, from the lap those agree on, two and more
    turns later (± TIGHT): the lap each pair gives (s), and over how many turns."""
    first = []
    for s in places:
        m = _match(hp, s, half, s + lap * sr, int(SEARCH * sr))
        if m and m[1] >= good:
            first.append(((m[0] - s) / sr, 1))
    if len(first) < 2:
        return first
    near = float(np.median([f for f, _ in first]))
    out = list(first)
    for s in places:
        k = 2
        while k <= turns and s + k * near * sr + half + int(TIGHT * sr) < len(hp):
            m = _match(hp, s, half, s + k * near * sr, int(TIGHT * sr))
            if m and m[1] >= good:
                out.append(((m[0] - s) / (k * sr), k))
            k += 1
    return out


def weighted_median(v: np.ndarray, w: np.ndarray) -> float:
    order = np.argsort(v)
    v, c = v[order], np.cumsum(w[order])
    return float(v[np.searchsorted(c, c[-1] / 2)])


def _agreed(pairs: list[tuple[float, int]]) -> tuple[float, int, float] | None:
    """The lap most pairs agree on, how many agree, and their spread; None for too few. A pair over k turns is k
    times as precise as one over a turn, so it counts k times in the median."""
    if len(pairs) < PAIRS:
        return None
    a = np.array([p for p, _ in pairs])
    w = np.array([k for _, k in pairs], dtype=np.float64)
    med = weighted_median(a, w)
    ok = np.abs(a - med) <= AGREE * med
    if ok.sum() < PAIRS:
        return None
    lap = weighted_median(a[ok], w[ok])
    return lap, int(ok.sum()), weighted_median(np.abs(a[ok] - lap), w[ok]) / lap


def _found(hp: np.ndarray, sr: int, lap: float) -> tuple[float, int, float] | None:
    """The lap from the clicks, starting from a rough `lap`, or failing that from the noise."""
    clicks = _clicks(hp, sr)
    got = _agreed(_pairs(hp, sr, clicks, int(HALF * sr), lap, MATCH)) if clicks else None
    if got is None:
        step, half = int(NOISE_STEP * sr), int(NOISE_HALF * sr)
        reach = int((lap + SEARCH) * sr) + half
        places = list(range(half, len(hp) - reach, step))
        places = places[::-(-len(places) // MOST_WINDOWS)] if places else places
        pairs = _pairs(hp, sr, places, half, lap, NOISE_MATCH, NOISE_TURNS)
        if places and sum(k == 1 for _, k in pairs) >= NOISE_SHARE * len(places):
            got = _agreed(pairs)
    return got


def measure(x: np.ndarray, sr: int, at: float, side: str = "", after: str = "",
            span: tuple[float, float] = (0.0, 0.0)) -> SpeedReading | None:
    """The speed from `x`, mono audio at the recording's rate `sr` starting `at` s into the recording: a stretch
    after a side's music that may hold a locked groove. None when it doesn't, or it can't be told for sure."""
    if len(x) < MIN_STRETCH * sr:
        return None
    hp = highpass(x, sr)
    rough = rough_lap(hp, sr) or rough_lap_noise(hp, sr)
    if rough is None:
        return None
    rpm, lap0 = rough
    got = _found(hp, sr, lap0)
    if got is None:
        return None
    lap, pairs, spread = got
    for nudge in (-NUDGE, NUDGE):                         # it mustn't follow where the search started
        again = _found(hp, sr, lap0 + nudge)
        if again is None or abs(again[0] - lap) > SAME * lap:
            return None
    return SpeedReading(side, rpm, lap, TURNS[rpm] / lap, pairs, spread, (at, at + len(x) / sr), after, span)


# --- where to look ------------------------------------------------------------------------------------------------

LIFT_DB = 25.0               # the needle's off the record where the level falls this far under the groove's...
LIFT_S = 0.25                # (s) ...for this long
MUSIC_DB = 20.0              # the music has ended after its last LOUD_HOLD no more than this under the track's own
#                              level (dips shorter than DIP aside): the groove's clicks and swells don't last that long
LOUD_HOLD = 4.0              # (s)
DIP = 0.5                    # (s)


def _levels(x: np.ndarray, sr: int) -> np.ndarray:
    """Each 50 ms's level (dB): the median of its 5 ms powers, so clicks don't count."""
    frame, sub = int(0.05 * sr), int(0.005 * sr)
    n = len(x) // frame
    p = (np.asarray(x[:n * frame], np.float64).reshape(n * 10, sub) ** 2).mean(axis=1).reshape(n, 10)
    return 10 * np.log10(np.median(p, axis=1) + 1e-20)


def _lift(level: np.ndarray, groove: float) -> int | None:
    """The first 50 ms frame of a run of LIFT_S that stays LIFT_DB under the groove's level, or None."""
    low = level < groove - LIFT_DB
    run = int(round(LIFT_S / 0.05))
    for i in range(len(low) - run + 1):
        if low[i:i + run].all():
            return i
    return None


def run_out(x: np.ndarray, sr: int, music: tuple[float, float]) -> tuple[float, float] | None:
    """Where the groove after a side's last track is in `x` (mono, any rate, its first sample at 0 s): from the
    end of the music (MUSIC_DB: its level from `music`, the track's stretch, s) to the needle lift or the end of
    `x`. None when that's under MIN_STRETCH. Found from the
    levels, not from where the track was found to end, which may take in the run-out."""
    level = _levels(x, sr)
    if not len(level):
        return None
    smooth = np.convolve(level, np.ones(10) / 10, mode="same")         # half a second
    a, b = (int(t / 0.05) for t in music)
    if b - a < 20:
        return None
    own = float(np.median(smooth[a:b]))
    loud = np.concatenate([[False], smooth[a:] > own - MUSIC_DB, [False]])
    edges = np.flatnonzero(np.diff(loud.astype(int)))
    runs: list[list[int]] = []
    for r0, r1 in zip(edges[::2], edges[1::2]):
        if runs and r0 - runs[-1][1] < DIP / 0.05:
            runs[-1][1] = r1
        else:
            runs.append([r0, r1])
    held = [r for r in runs if r[1] - r[0] >= LOUD_HOLD / 0.05]
    if not held:
        return None
    end = a + held[-1][1]
    groove = float(np.median(level[end:end + 40])) if len(level) - end >= 10 else None
    if groove is None:
        return None
    lift = _lift(level[end:], groove)
    stop = end + lift if lift is not None else len(level)
    start_s, stop_s = end * 0.05 + 0.5, stop * 0.05
    return (start_s, stop_s) if stop_s - start_s >= MIN_STRETCH else None


def groove_end(x: np.ndarray, sr: int) -> int:
    """Where the needle comes off the record in `x` (samples), or its end: the start of the first LIFT_S whose level
    stays LIFT_DB under the groove's, the median of its first two seconds."""
    level = _levels(x, sr)
    if len(level) < 40:
        return len(x)
    lift = _lift(level, float(np.median(level[:40])))
    return int(lift * 0.05 * sr) if lift is not None else len(x)


# --- what's said ---------------------------------------------------------------------------------------------------

def percent(r: SpeedReading) -> str:
    return f"{abs(r.error) * 100:.2f}%"


def where(r: SpeedReading) -> str:
    return f"the locked groove after “{r.after}”" if r.after else f"the locked groove after side {r.side}" if r.side \
        else "the locked groove"


def note(r: SpeedReading) -> str:
    """What Notes says of a reading."""
    if abs(r.error) < RIGHT:
        return f"The turntable's speed was right (within 0.01%), measured from {where(r)}."
    how = "fast" if r.error > 0 else "slow"
    return f"The turntable ran {percent(r)} {how} at {r.rpm} rpm, measured from {where(r)}."


def warning(r: SpeedReading) -> str | None:
    """Things to check, for a reading off by enough to correct."""
    if not r.fixable:
        return None
    fast = r.error > 0
    return (f"The turntable ran {percent(r)} {'fast' if fast else 'slow'} at {r.rpm} rpm (measured from the locked "
            f"groove), so the tracks play {percent(r)} {'sharp and short' if fast else 'flat and long'}. Set the "
            "pitch control to zero, or the speed, before the next record; or turn on Correct the turntable's speed "
            "in Cleanup.")


def signed(s: float) -> str:
    """A speed as the switch says it: "+0.42%" (fast) or "−0.30%" (slow)."""
    e = (s - 1) * 100
    return f"{'+' if e >= 0 else '−'}{abs(e):.2f}%"


def corrected(s: float, given: bool = False) -> str:
    """The report's line for a speed corrected."""
    fast = s > 1
    how = "given by hand" if given else "measured from the locked groove"
    return (f"Speed: {'slowed' if fast else 'sped up'} by {abs(s - 1) * 100:.2f}% (the turntable ran "
            f"{'fast' if fast else 'slow'}, {how})")


def describe(r: SpeedReading) -> str:
    """A reading in full, for the log and --dry-run."""
    return (f"Turntable speed from {where(r)} ({r.at[0]:.1f}–{r.at[1]:.1f} s): {r.rpm} rpm, lap {r.lap * 1000:.3f} ms, "
            f"{(r.speed - 1) * 100:+.3f}%, from {r.pairs} pairs, spread {r.spread * 100:.3f}%")


def agree(readings: list[SpeedReading]) -> float | None:
    """The speed every reading agrees on (their median, all within AGREE of it), or None."""
    if not readings:
        return None
    s = np.array([r.speed for r in readings])
    med = float(np.median(s))
    return med if np.all(np.abs(s - med) <= AGREE * med) else None
