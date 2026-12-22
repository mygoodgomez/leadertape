"""What the page draws of a recording and of the files made from it: the waveform, and a made file's levels for its play
button's meter.
"""

import contextlib
import json
from pathlib import Path

import numpy as np

from .. import inputs
from ..sound import audio
from .recording_cache import PEAKS_PER_SECOND, one_at_a_time, save_whole, waveform_peaks


def made_peaks(src: Path, track: list[Path], kept: Path) -> np.ndarray:
    """The waveform's peaks of `src`, a made file, kept in `kept` (see `made_kept`)."""
    return made_kept(track, kept, lambda: waveform_peaks(audio.decode_mono(src)))


def made_levels(src: Path, track: list[Path], kept: Path) -> np.ndarray:
    """The meter's levels of `src`, a made file, kept in `kept` (see `made_kept` and `meter_levels`)."""
    return made_kept(track, kept, lambda: meter_levels(audio.decode_mono(src, sr=METER_SR), METER_SR))


def made_kept(track: list[Path], kept: Path, work_out) -> np.ndarray:
    """What `work_out()` works out from a made file, kept in `kept` with a stamp of every file of its track
    (`track`) as they are now: a track's formats share it, and a file made again (a new time) has it worked out
    again. The stamp is taken before the file is read, so a file read while it was still being written is read
    again."""
    stamp = inputs.sha256_text(json.dumps(sorted((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in track)))
    with one_at_a_time(kept):
        if kept.exists():
            with contextlib.suppress(OSError, ValueError, KeyError), np.load(kept) as saved:
                if str(saved["stamp"]) == stamp:
                    return saved["data"]
        data = work_out()
        kept.parent.mkdir(parents=True, exist_ok=True)
        save_whole(kept, lambda f: np.savez(f, data=data, stamp=np.array(stamp)))
        return data


PEAK_DB_RANGE = 96.0     # the page gets each peak as a level in dB, down to this far below full scale


def waveform_for_page(peaks: np.ndarray, gaps: list[tuple[float, float]]) -> tuple[bytes, float]:
    """The peaks as the page draws them: int8 (min, max) pairs, each a level in dB (0 is −96 dB or
    less, ±127 full scale, with the sample's sign), so a fade keeps its shape down to the noise. And the
    surface noise's peak level (dB): the median in `gaps` (s, analysed audio; the stretches between
    tracks' music), else the quietest half-second that isn't digital silence."""
    p = peaks.astype(np.float32)
    db = 20 * np.log10(np.maximum(np.abs(p), 1e-9))
    code = np.sign(p) * np.round(127 * np.clip((db + PEAK_DB_RANGE) / PEAK_DB_RANGE, 0, 1))
    level = db.max(axis=1)
    quiet = np.concatenate([level[int(a * PEAKS_PER_SECOND):int(b * PEAKS_PER_SECOND)] for a, b in gaps] or [np.empty(0)])
    quiet = quiet[quiet > -PEAK_DB_RANGE]
    if len(quiet) >= PEAKS_PER_SECOND // 2:
        noise = float(np.median(quiet))
    else:
        half = PEAKS_PER_SECOND // 2
        smooth = np.convolve(level, np.ones(half) / half, mode="valid") if len(level) >= half else level
        audible = smooth[smooth > -PEAK_DB_RANGE]
        noise = float(audible.min()) if len(audible) else -PEAK_DB_RANGE
    return code.astype(np.int8).tobytes(), round(noise, 1)


# A made file's play button is a meter of it (the page's Meter.tsx): three bars, low, mid and high, each the energy of
# its band of an AnalyserNode's spectrum. A made file plays on an <audio> element of its own, outside the page's
# audio graph (in WebKit an element sent into the graph stands still for a moment a third of a second after it
# starts), so the page has no analyser of it: the spectrum is worked out here instead, as an analyser has it, a
# frame every 1/METER_PER_SECOND s, and the page shows the frame where the file has got to.
METER_BANDS = ((40, 250), (250, 2000), (2000, 12000))      # Hz: Meter.tsx's
METER_SR = 44100                                           # the rate the file's read at: room above the top band
METER_FFT = 2048                                           # the page's analysers' size
METER_PER_SECOND = 20


def meter_levels(x: np.ndarray, sr: int) -> np.ndarray:
    """(n, 3) int8: each band's energy in dB, rounded, from 0 down to −127 (−127 is that or quieter), at every
    1/METER_PER_SECOND s of `x` (mono) from its start: frame i is at i/METER_PER_SECOND s. As Meter.tsx sums an
    AnalyserNode's bins (Web Audio's definition: the METER_FFT samples up to then, under a Blackman window,
    transformed and divided by their number), without the analyser's smoothing from one look to the next. A frame
    near the start counts the silence before it."""
    n, hop = METER_FFT, sr // METER_PER_SECOND
    k = np.arange(n)
    window = 0.42 - 0.5 * np.cos(2 * np.pi * k / n) + 0.08 * np.cos(4 * np.pi * k / n)
    per_bin = sr / n
    bins = [(int(np.ceil(lo / per_bin)), int(min(hi / per_bin, n // 2 - 1))) for lo, hi in METER_BANDS]
    frames = len(x) // hop + 1
    padded = np.concatenate([np.zeros(n, np.float32), x.astype(np.float32)])
    out = np.empty((frames, len(METER_BANDS)), np.int8)
    for first in range(0, frames, 1000):                        # a thousand frames at a time: a long file's fine
        ends = np.arange(first, min(first + 1000, frames)) * hop + n
        chunk = padded[ends[:, None] - n + k[None, :]] * window
        power = np.abs(np.fft.rfft(chunk, axis=1) / n) ** 2
        db = 10 * np.log10(np.maximum(np.stack([power[:, a:b + 1].sum(axis=1) for a, b in bins], axis=1), 1e-30))
        out[first:first + len(ends)] = np.clip(np.round(db), -127, 0).astype(np.int8)
    return out
