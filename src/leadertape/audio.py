"""Reading the recording, finding where each track starts and ends, and encoding the files."""

import functools
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from . import LeadertapeError, events
from .inputs import format_length

if TYPE_CHECKING:
    from .output import Format

ANALYSIS_SR = 8000          # analysis copy: mono, 8 kHz
FPS = 100                   # level frames per second (10 ms)
PAD = 0.2                   # silence kept before and after each track (s)
PEAK_TARGET_DB = -1.0       # loudest sample in each file, at the level "peak"
AS_RECORDED_MAX_DB = -0.1   # at the level "as recorded", a track the EQ or cleanup takes louder than this is turned down to it
SILENCE_DB = -180.0

# Telling the music from the record's own noises (see `sound_db` and `sound_after`)
RUMBLE_HZ = 25.0            # below this it's the turntable, not the music: warps and the tonearm's resonance
RUMBLE_ORDER = 4            # 24 dB an octave: an 11 Hz resonance is 29 dB down, a 40 Hz kick loses 0.1 dB
FADE_HZ = 250.0             # above this, the groove's noise is a quiet hiss: a fade's last vocal or cymbal is still heard
FADE_MARGIN = 2.0           # dB: a fade is over once it's within this of the lowest it gets...
FADE_AHEAD = 1.0            # ...in this long (s) after: it's stopped falling, and it's the noise
FADE_LOOK = 5.0             # (s) how far past where the sound fell under the rumble a fade can go on
SUBFRAMES = 10              # each 10 ms level frame is the median of this many 1 ms sub-frames
CLICK_DB = 12.0             # a 1 ms sub-frame this much louder than the 10 ms around it is a click
DIP = 3                     # frames: a sound dipping under the threshold for less than this carries on
POP_MAX = 0.15              # a sound this short (s) is a pop or a click, unless it's one of a run of them...
POP_CLEAR = 0.75            # ...each within this (s) of the last: quarter notes down to 80 bpm are
POP_CHAIN = 4.0             # short sounds that keep coming, each within POP_CLEAR, for this long (s) are music
HIT_MIN = 0.1               # (s) a short sound just before the music lasting this long...
HIT_DB = 6.0                # ...and within this of the music's loudest in its first HIT_LOOK (s) is its first hit
HIT_LOOK = 0.5
NEEDLE_DROP = 0.5           # (s) the longest a needle drop's thump lasts
CEILING_PCT = 90.0          # what the noise reaches: this percentile of its levels
CEILING_MARGIN = 8.0        # dB: sound is this far above what the noise next to it reaches...
CEILING_CAP = 21.0          # ...though never needs to be more than this above the noise's mean level
GROOVE_GAP = 1.0            # (s) a sound followed by this much of only the groove's noise before the music...
TURNTABLE_MIN = 0.5         # ...and lasting from this...
TURNTABLE_MAX = 4.0         # ...to this (s) is the turntable (the arm settling, the needle lift), not the music
LOUD_HOLD = TURNTABLE_MAX   # (s) the music stays loud longer than any of the turntable's sounds
DIP_LOUD = 0.5              # (s) dips in the music's level shorter than this don't end it
NEEDLE_UP_DB = 25.0         # a gap this much quieter than the groove's noise beside it is the needle off the record
LIFT_LOOK = 5               # (s) the groove's level before a needle lift is taken over this much audio...
LIFT_PERCENTILE = 25       # ...at this percentile, under the lift's own sound
EDGE_SPAN = 60              # (s) how far from a side change to look for the music's level


@functools.cache
def resampler() -> str:
    """aresample's engine and its settings: soxr where ffmpeg has it, else ffmpeg's own (Homebrew's ffmpeg has
    no soxr), with a filter four times its default length, for a steeper cut at the new rate's top."""
    try:
        conf = subprocess.run(["ffmpeg", "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        conf = ""
    return "resampler=soxr:precision=28" if "--enable-libsoxr" in conf else "resampler=swr:filter_size=128"


def run_ffmpeg(args: list[str], cwd: Path | None = None, input: bytes | None = None,
               length: float | None = None) -> subprocess.CompletedProcess:
    """Run ffmpeg (text output). `input` is raw bytes for `-i pipe:0`. Given the `length` (s) of what it writes,
    it says how far through that it is as it goes (events.progress), if anyone is following."""
    cmd = ["ffmpeg", "-hide_banner", *([] if input is not None else ["-nostdin"]), *args]
    tick = said = None
    if length and events.following():
        fd, name = tempfile.mkstemp(prefix="Leadertape-", suffix=".progress")
        os.close(fd)
        said = Path(name)
        cmd[2:2] = ["-progress", str(said)]       # key=value lines, every half second: out_time_us is how far

        def tick() -> None:
            times = OUT_TIME.findall(said.read_text(errors="replace"))
            if times:
                events.progress(int(times[-1]) / 1e6 / length)
    try:
        proc = events.run(cmd, cwd=cwd, input=input, text=input is None, tick=tick)
    except FileNotFoundError as e:
        raise LeadertapeError("ffmpeg isn't installed (brew install ffmpeg).") from e
    finally:
        if said:
            said.unlink(missing_ok=True)
    if input is not None:
        proc.stdout, proc.stderr = (b.decode(errors="replace") if b else "" for b in (proc.stdout, proc.stderr))
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
    return proc


OUT_TIME = re.compile(r"^out_time_us=(\d+)", re.M)


def probe(path: Path) -> dict:
    proc = subprocess.run(
        # The first audio stream: an MP3 or FLAC can also carry its cover art as a picture stream.
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample:format=duration", "-of", "default=nw=1", str(path)],
        capture_output=True, text=True,
    )
    info = dict(line.split("=", 1) for line in proc.stdout.split() if "=" in line)
    # Bit depth: FLAC gives it only as the raw one, WAV only as bits per sample; a lossy file has none.
    depths = [int(v) for v in (info.get("bits_per_raw_sample"), info.get("bits_per_sample")) if v and v.isdigit()]
    return {"sample_rate": int(info["sample_rate"]), "channels": int(info["channels"]),
            "duration": float(info["duration"]), "bits": next((d for d in depths if d > 0), None),
            "codec": info.get("codec_name", "")}


def decode_mono(path: Path, start: float = 0.0, duration: float | None = None, sr: int = ANALYSIS_SR) -> np.ndarray:
    """Mono float32 at `sr` (ANALYSIS_SR unless asked), from `start` seconds on."""
    args = ["-v", "error", "-ss", f"{start:.3f}"]
    if duration is not None:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    try:
        proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True)
    except FileNotFoundError as e:
        raise LeadertapeError("ffmpeg isn't installed (brew install ffmpeg).") from e
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't decode {path.name}: {proc.stderr.decode(errors='replace')[-800:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def level_db(x: np.ndarray, sr: int = ANALYSIS_SR, fps: int = FPS) -> np.ndarray:
    """RMS level in dBFS per 1/fps-second frame."""
    hop = sr // fps
    n = len(x) // hop
    power = (x[: n * hop].astype(np.float64).reshape(n, hop) ** 2).mean(axis=1)
    return to_db(power)


def sound_db(x: np.ndarray, sr: int = ANALYSIS_SR, fps: int = FPS, cutoff: float = RUMBLE_HZ) -> np.ndarray:
    """The level of what's heard, in dBFS per 1/fps-second frame, for finding where tracks start and end.
    A plain level (`level_db`) counts the record's own noises as sound, so the lead-in groove, the
    crackle in a gap and the run-out groove can all read as music. This leaves them out:
    - clicks: any 1 ms that's CLICK_DB louder than the 10 ms around it is bridged over (before the rumble
      filter, which would otherwise smear a click into a low thud lasting tens of milliseconds), each
      frame's level is the median of its 1 ms sub-frames, so what's left of a click doesn't count, and
      then the median of three frames, so neither does a burst of crackle inside one frame;
    - rumble: below RUMBLE_HZ, where a lead-in groove often has its loudest sound (the tonearm's
      resonance, 8–15 Hz, set off by the needle drop and the record's warps), is filtered out.
    Pops too long for that are left to `sound_after` and `sound_before`.
    With `cutoff` FADE_HZ, it's the level above the groove's rumble, for where a fade ends (`fade_end`)."""
    from scipy.ndimage import median_filter
    from scipy.signal import butter, sosfilt

    hop = sr // fps
    sub = hop // SUBFRAMES
    n = len(x) // hop
    xs = np.array(x[:n * hop], dtype=np.float32).reshape(n * SUBFRAMES, sub)
    rms = np.sqrt((xs.astype(np.float64) ** 2).mean(axis=1))
    around = median_filter(rms, size=SUBFRAMES + 1, mode="nearest")
    click = rms > around * 10 ** (CLICK_DB / 20)
    click[1:] |= click[:-1]                    # and the millisecond either side, for a click's edges
    click[:-1] |= click[1:].copy()
    _bridge(xs, click)
    sos = butter(RUMBLE_ORDER, cutoff, "highpass", fs=sr, output="sos").astype(np.float32)
    y = sosfilt(sos, xs.reshape(-1))
    out = np.empty(n)
    block = 60 * fps                       # a minute at a time, to keep memory low on a whole side
    for a in range(0, n, block):
        b = min(n, a + block)
        p = (y[a * hop:b * hop].reshape(b - a, SUBFRAMES, sub).astype(np.float64) ** 2).mean(axis=2)
        out[a:b] = np.median(p, axis=1)
    return to_db(median_filter(out, size=3, mode="nearest"))


def _bridge(rows: np.ndarray, bad: np.ndarray) -> None:
    """Replace the `bad` rows of `rows` (consecutive stretches of samples, one per row) in place with a
    straight line between the good samples either side, so a click's removal leaves no step in the low
    rumble under it."""
    m, w = rows.shape
    idx = np.flatnonzero(bad)
    if not len(idx):
        return
    r = np.arange(m)
    left = np.maximum.accumulate(np.where(bad, -1, r))[idx]
    right = np.minimum.accumulate(np.where(bad, m, r)[::-1])[::-1][idx]
    a = np.where(left >= 0, rows[np.maximum(left, 0), -1], 0.0)
    b = np.where(right < m, rows[np.minimum(right, m - 1), 0], 0.0)
    x0 = left * w + w - 1                      # sample positions of the good samples either side
    x1 = right * w
    pos = idx[:, None] * w + np.arange(w)[None, :]
    frac = (pos - x0[:, None]) / (x1 - x0)[:, None]
    rows[idx] = (a[:, None] + (b - a)[:, None] * frac).astype(rows.dtype)


def to_db(power: np.ndarray) -> np.ndarray:
    return np.maximum(10 * np.log10(np.maximum(power, 1e-30)), SILENCE_DB)


def smooth_db(db: np.ndarray, frames: int) -> np.ndarray:
    """Average power over a centred window of `frames`, in dB."""
    if frames <= 1:
        return db
    power = 10 ** (db / 10)
    kernel = np.ones(frames) / frames
    return to_db(np.convolve(power, kernel, mode="same"))


@dataclass
class Candidate:
    time: float            # split point, seconds from the start of the analysed audio
    level: float           # quietest 0.5 s around it, dBFS


@dataclass
class Segment:
    music_start: float     # first sound of the track (s, relative to the analysed audio)
    music_end: float       # last sound of the track
    cut_start: float       # where the file starts (music_start minus padding)
    cut_end: float         # where the file ends
    reference: float | None  # the release's track length (s), if known
    split_after: Candidate | None = None          # split point to the next track
    candidates: list[Candidate] = field(default_factory=list)  # other places the split could be
    flags: list[str] = field(default_factory=list)
    abrupt_end: bool = False

    @property
    def length(self) -> float:
        return self.music_end - self.music_start

    @property
    def length_diff(self) -> float:
        return self.length - self.reference if self.reference else 0.0

    # What's shown: the file, from the in point to the out point (the music's length above is for checking
    # the splits; the two differ when an edge set by hand keeps a quiet tail, or leaves out some music).
    @property
    def file_length(self) -> float:
        return self.cut_end - self.cut_start

    @property
    def file_diff(self) -> float:
        return self.file_length - self.reference if self.reference else 0.0


def noise_floor(db: np.ndarray) -> float:
    """The quietest half-second that isn't digital silence: the gaps' surface noise or hum."""
    s = smooth_db(db, FPS // 2)
    audible = s[s > SILENCE_DB + 1]
    if not len(audible):
        return -90.0
    return float(np.clip(audible.min(), -95, -40))


def onset_after(db: np.ndarray, frame: int, threshold: float, limit: int | None = None) -> int | None:
    """First frame at or after `frame` (before `limit`) whose level exceeds `threshold`."""
    seg = db[frame:limit]
    hits = np.flatnonzero(seg > threshold)
    return frame + int(hits[0]) if len(hits) else None


def last_above(db: np.ndarray, start: int, stop: int, threshold: float) -> int | None:
    hits = np.flatnonzero(db[start:stop] > threshold)
    return start + int(hits[-1]) if len(hits) else None


def local_minima(curve: np.ndarray, min_separation: int, count: int = 4) -> list[int]:
    """Indices of the quietest points, quietest first, at least `min_separation` apart."""
    order = np.argsort(curve, kind="stable")
    chosen: list[int] = []
    for i in order:
        if all(abs(int(i) - j) >= min_separation for j in chosen):
            chosen.append(int(i))
            if len(chosen) >= count:
                break
    return chosen


def split_threshold(floor_level: float, ceiling: float | None = None) -> float:
    """Level that counts as 'sound' next to a split point whose quietest stretch is `floor_level` (its
    mean): see `sound_threshold`, kept between −70 and −35 dBFS."""
    return float(np.clip(sound_threshold(floor_level, ceiling), -70, -35))


def sound_threshold(noise: float, ceiling: float | None = None) -> float:
    """Level that counts as sound over a noise whose level is `noise`: 12 dB above it. Crackle comes and
    goes, so also CEILING_MARGIN above what it reaches (`ceiling`: see `noise_ceiling`), though never
    more than CEILING_CAP above its level, so a quiet intro or a fade isn't lost under heavy crackle.
    (What's louder still and short, a pop, is told apart by `sound_after`.)"""
    thr = noise + 12
    if ceiling is not None:
        thr = max(thr, min(ceiling + CEILING_MARGIN, noise + CEILING_CAP))
    return float(thr)


def noise_ceiling(db: np.ndarray, frame: int, span: int = 2 * FPS) -> float:
    """What the noise around `frame` (a split point: the middle of the quietest half-second) reaches:
    the CEILING_PCT percentile of the levels within `span` of it, where the level over half a second is
    no more than 6 dB above the split's. Crackle comes and goes through a gap, so the quietest
    half-second alone can be quieter than the rest of it; the music either side is louder over half a
    second, so it isn't counted. Pops are rare enough to stay above the percentile."""
    from scipy.ndimage import median_filter

    lo, hi = max(0, frame - span), min(len(db), frame + span)
    seg = db[lo:hi]
    if not len(seg):
        return SILENCE_DB
    med = median_filter(seg, size=FPS // 2, mode="nearest")
    gap = seg[med <= med[min(frame - lo, len(med) - 1)] + 6]
    return float(np.percentile(gap, CEILING_PCT)) if len(gap) else SILENCE_DB


def _event_end(db: np.ndarray, frame: int, threshold: float, longest: float = POP_MAX) -> int | None:
    """Where the sound starting at `frame` stops (the first frame of DIP frames at or under `threshold`),
    if that's within `longest` seconds; None if it lasts longer."""
    longest = int(longest * FPS)
    below = db[frame:frame + longest + DIP] <= threshold
    if len(below) < DIP:
        return frame + len(below)
    run = np.convolve(below.astype(int), np.ones(DIP, dtype=int), mode="valid")
    hits = np.flatnonzero(run == DIP)
    if len(hits) and hits[0] <= longest:
        return frame + int(hits[0])
    if frame + longest + DIP >= len(db):          # the recording ends during it
        return len(db)
    return None


def sound_after(db: np.ndarray, frame: int, threshold: float, limit: int | None = None, *,
                lead_pop: bool = True) -> int | None:
    """First frame at or after `frame` (before `limit`) where sound above `threshold` starts that isn't a
    pop or a click. Those are short (POP_MAX or less) and come on their own. Short sounds count when
    they keep coming, each within POP_CLEAR of the last, until one lasts longer or the run of them goes
    on for POP_CHAIN: a hi-hat intro counts from its first hit. A single short sound with nothing after
    it doesn't (a pop in a gap), and with `lead_pop`, nor does one just before a longer sound (a pop
    just before the downbeat), unless it's the music's first hit (see `_first_hit`)."""
    n = len(db)
    stop = n if limit is None else min(limit, n)
    f = frame
    clear = int(POP_CLEAR * FPS)
    while f < stop:
        o = onset_after(db, f, threshold, stop)
        if o is None:
            return None
        e, shorts, first_end = o, 0, o
        while True:
            end = _event_end(db, e, threshold)
            if end is None:                          # a longer sound: the music
                return e if lead_pop and shorts == 1 and not _first_hit(db, o, first_end, e) else o
            shorts += 1
            if shorts == 1:
                first_end = end
            if end - o > POP_CHAIN * FPS:
                return o
            nxt = onset_after(db, end, threshold, min(n, end + clear))
            if nxt is None:
                break
            e = nxt
        f = max(end, o + 1)
    return None


def _first_hit(db: np.ndarray, o: int, end: int, music: int) -> bool:
    """Whether the short sound from frame `o` to `end`, just before the music at `music`, is the music's
    first hit (a kick a beat before the rest comes in) rather than a pop: it lasts HIT_MIN or more, as a
    pop's thump doesn't, and it's within HIT_DB of the music's loudest in its first HIT_LOOK, where a pop
    is quieter or, as the needle drop is, louder."""
    if end - o < HIT_MIN * FPS:
        return False
    return abs(float(db[o:end].max()) - float(db[music:music + int(HIT_LOOK * FPS)].max())) <= HIT_DB


def sound_before(db: np.ndarray, start: int, stop: int, threshold: float) -> int | None:
    """The last frame of sound above `threshold` in db[start:stop] that isn't a pop or a click: as
    `sound_after`, from the other end. A single short sound just after a longer one counts, as it's more
    often the music's last hit than a pop."""
    if stop <= start:
        return None
    back = sound_after(db[start:stop][::-1], 0, threshold, lead_pop=False)
    return stop - 1 - back if back is not None else None


def find_segments(db: np.ndarray, references: list[float | None], *, overrides: dict[int, float] | None = None,
                  upper: np.ndarray | None = None, offset: float = 0.0) -> list[Segment]:
    """Split the recording into len(references) tracks played back to back.

    With every track length known, each split is the quietest stretch near where the previous track's
    start plus its length lands, so any gap (a side change, a pause) is handled; at a side change,
    where the needle was up (see `_needle_up_in_gap`). With any length
    unknown (vinyl-only releases often have none), the splits are the clearest gaps in the recording, with
    music between each two: a side change's run-out groove, needle lift and lead-in groove are one gap,
    however long, not several (see `_music_between`).
    `overrides` maps a split index to a split time in seconds, chosen by the review step. `upper` is the
    level above FADE_HZ (`sound_db` with that cutoff), for where fade-outs end (see `fade_end`).
    """
    from scipy.ndimage import median_filter

    overrides = overrides or {}
    n = len(db)
    floor = noise_floor(db)
    music_thr = max(floor + 20, -55.0)
    half = smooth_db(db, FPS // 2)
    first = onset_after(smooth_db(db, 5), 0, music_thr)
    if first is None:
        raise LeadertapeError("The recording is silent after the start point.")
    first = skip_lead_in(db, first, n)
    count = len(references)
    med = median_filter(db, size=FPS // 2, mode="nearest")

    splits: list[tuple[Candidate, list[Candidate], list[str]]] = []
    if all(r for r in references):
        start = first
        for i, ref in enumerate(references[:-1]):
            if start is None or start >= n - FPS:
                raise LeadertapeError(f"The recording ran out after {i} of {count} tracks; "
                                    "is a track in the tracklist missing from the recording?")
            expected = start + int(ref * FPS)
            lo = max(start + int(0.5 * ref * FPS), expected - 25 * FPS)
            hi = min(n - 1, expected + 20 * FPS)
            if hi <= lo:
                raise LeadertapeError("The recording is shorter than the tracklist.")
            cands = [Candidate(time=(lo + j) / FPS, level=float(half[lo + j]))
                     for j in local_minima(half[lo:hi], 2 * FPS)]
            chosen = _override(overrides, i, half) or _needle_up_in_gap(half, med, cands[0], start, n)
            flags = []
            rivals = [x for x in cands if abs(x.time - chosen.time) > 3 and x.level - chosen.level < 6]
            if rivals and chosen.level > -60:
                flags.append(rival_flag(rivals, offset))
            splits.append((chosen, cands, flags))
            c = int(round(chosen.time * FPS))
            start = track_start(db, c, split_threshold(chosen.level, noise_ceiling(db, c)), quiet=chosen.level)
    elif count > 1:
        last = last_track_end(db, first, n, floor)
        lo, hi = first + 45 * FPS, last - 45 * FPS
        if hi <= lo:
            raise LeadertapeError("The recording is too short for the tracklist.")
        pool: list[int] = []
        for f in (lo + j for j in local_minima(half[lo:hi], 30 * FPS, count=6 * count)):
            if all(_music_between(med, f, g, max(half[f], half[g])) for g in pool):
                pool.append(f)
        pool = pool[: 3 * count]
        if len(pool) < count - 1:
            raise LeadertapeError(f"Couldn't find {count - 1} gaps between tracks in the recording.")
        chosen_frames = sorted(pool[: count - 1])
        spare = [Candidate(time=f / FPS, level=float(half[f])) for f in pool[count - 1:]]
        weakest = max(float(half[f]) for f in chosen_frames)
        for i, f in enumerate(chosen_frames):
            c = Candidate(time=f / FPS, level=float(half[f]))
            # Without track lengths, any quiet point could be a split: offer them all, in time order.
            cands = [c] + sorted(spare, key=lambda s: s.time)
            chosen = _override(overrides, i, half) or c
            flags = []
            rivals = [s for s in spare if s.level - weakest < 6]
            if rivals and c.level == weakest:
                flags.append(rival_flag(sorted(rivals, key=lambda s: s.level), offset))
            splits.append((chosen, cands, flags))

    segments: list[Segment] = []
    start = first
    cut_floor = 0
    for i in range(count):
        ref = references[i]
        if start is None or start >= n:
            raise LeadertapeError(f"The recording ran out after {i} of {count} tracks.")
        if i < count - 1:
            chosen, cands, flags = splits[i]
            c = int(round(chosen.time * FPS))
            thr = split_threshold(chosen.level, noise_ceiling(db, c))
            end = track_end(db, start, c, thr, quiet=chosen.level)
            end = fade_end(upper, end, _needle_up_after(half, end, c))
            seg = Segment(music_start=start / FPS, music_end=end / FPS,
                          cut_start=max(cut_floor, start - PAD * FPS) / FPS, cut_end=min(c, end + PAD * FPS) / FPS,
                          reference=ref, split_after=chosen, candidates=cands, flags=list(flags))
            if chosen.level > -45:
                seg.flags.append("there's no clear gap, so the tracks may run into each other")
            cut_floor = c
            start = track_start(db, c, thr, quiet=chosen.level)
        else:
            end = last_track_end(db, start, n, floor)
            end = fade_end(upper, end, _needle_up_after(half, end, n))
            seg = Segment(music_start=start / FPS, music_end=end / FPS,
                          cut_start=max(cut_floor, start - PAD * FPS) / FPS, cut_end=min(n, end + PAD * FPS) / FPS,
                          reference=ref)
            if n - end > 60 * FPS:           # (not the needle lift's own sound)
                tail = sound_after(db, end + FPS, music_thr, lifted_at(db, start, n))
                if tail is not None:
                    seg.flags.append(f"more sound after the last track, at {tail / FPS:.0f}s")
        seg.abrupt_end = is_abrupt_end(db, int(round(seg.music_end * FPS)))
        segments.append(seg)
    return segments


def track_start(db: np.ndarray, c: int, threshold: float, limit: int | None = None, *,
                quiet: float | None = None) -> int | None:
    """Where the track after the split at frame `c` starts: the first sound above `threshold` (see
    `sound_after`). If the needle was off the record at the split (a side change: `quiet`, the split's
    level, is NEEDLE_UP_DB under the groove's noise after it), that sound is the needle drop, and the
    track starts after the lead-in groove, as the first track does (see `skip_lead_in`)."""
    start = sound_after(db, c, threshold, limit)
    if start is None or quiet is None:
        return start
    stop = len(db) if limit is None else min(limit, len(db))
    return skip_lead_in(db, start, min(stop, start + EDGE_SPAN * FPS), quiet=quiet)


def track_end(db: np.ndarray, start: int, c: int, threshold: float, *, quiet: float | None = None) -> int:
    """Where the track before the split at frame `c` ends (the frame after its last sound): as
    `track_start`, from the other end. After a side change's needle lift, the run-out groove and the
    lift are left out, as the lead-in groove and the needle drop are."""
    end = sound_before(db, start, c, threshold)
    if end is None:
        return c
    if quiet is not None:
        lo = max(start, end + 1 - _run_out_span(db, start, end + 1))
        end -= skip_lead_in(db[lo:end + 1][::-1], 0, end + 1 - lo, quiet=quiet)
    return end + 1


def _run_out_span(db: np.ndarray, start: int, lift: int) -> int:
    """How far back from a needle lift at frame `lift` to look for where the track starting at `start`
    ends (frames): EDGE_SPAN, or longer when the needle was left in the run-out groove for a while, so
    there's more of the music than of the groove to look at (`skip_lead_in` takes the level most of it
    is at to be the music's). The music ends after its last LOUD_HOLD 20 dB or less under the track's
    own level. A run-out longer than the track's music can't be told from it this way, and stays in."""
    from scipy.ndimage import median_filter

    med = median_filter(db[start:lift], size=FPS // 2, mode="nearest")
    held = [e for s, e in _loud_runs(med, float(np.median(med)) - 20) if e - s >= LOUD_HOLD * FPS]
    groove = len(med) - held[-1] if held else 0
    return max(EDGE_SPAN * FPS, 2 * groove + EDGE_SPAN * FPS // 2)


def fade_end(upper: np.ndarray | None, end: int, stop: int) -> int:
    """Where a fade-out ends, from `end`, where its sound fell under the noise (frames, before `stop`).
    The groove's noise is mostly rumble, under FADE_HZ, so a fade's last vocal or cymbal is still above
    the noise there after it's under the rumble: the fade ends where its level above FADE_HZ (`upper`,
    as medians over 0.25 s) stops falling, within FADE_MARGIN of the lowest it gets in the FADE_AHEAD
    after. A track that stops rather than fades is there at once. `stop` should come before the needle
    is off the record (see `find_segments`), or its silence would look like the fade still falling."""
    from scipy.ndimage import median_filter

    if upper is None or stop - end < FPS // 2:
        return end
    hi = min(stop, end + int((FADE_LOOK + FADE_AHEAD) * FPS))
    med = median_filter(upper[end:hi], size=FPS // 4, mode="nearest")
    ahead = int(FADE_AHEAD * FPS)
    for k in range(min(len(med), int(FADE_LOOK * FPS))):
        if med[k] <= med[k:k + ahead].min() + FADE_MARGIN:
            return end + k
    return end


def skip_lead_in(db: np.ndarray, first: int, n: int, *, quiet: float | None = None) -> int:
    """If the recording opens with the lead-in groove's noise (after the needle drop, before the music),
    the first track starts where the music does: at the first sound above the groove's noise (see
    `sound_threshold`) that isn't the needle drop's thump or a pop (see `sound_after`). The noise's
    level is the quietest fifth of its half-second medians, and what its crackle reaches is measured
    over the first second after the needle drop, so an intro starting soon after doesn't count as
    crackle. A quiet intro isn't skipped, as it's well above the noise. The turntable's own sounds
    aren't the music either (see `_after_turntable`): the needle drop and what rings on after it, and
    a sound of up to TURNTABLE_MAX with only the groove's noise for GROOVE_GAP after it, such as the
    low rumble of the arm settling. The music is where the level stays loud for LOUD_HOLD.
    With `quiet` (the level of the gap before `first` at a split), it's only a lead-in if that gap is
    NEEDLE_UP_DB under the groove's noise: the needle was off the record. Reversed, it's a run-out."""
    from scipy.ndimage import median_filter

    if n - first < 4 * FPS:
        return first
    med = median_filter(db[first:n], size=FPS // 2, mode="nearest")
    body = float(np.median(med))
    loud = _loud_from(med, body - 20)
    if loud is None or loud < FPS // 2:
        return first
    noise = float(np.percentile(med[:loud], 20))
    if noise > body - 30:
        return first                      # what's before the loud part is quiet music, not groove noise
    if quiet is not None and (quiet > noise - NEEDLE_UP_DB
                              or np.count_nonzero(np.abs(med[:loud] - noise) <= 6) < GROOVE_GAP * FPS):
        return first                      # an ordinary gap between tracks, or a fade into silence: no groove
    skip = min(FPS * 3 // 10, loud)
    groove = slice(skip, min(loud, skip + FPS))
    steady = db[first + groove.start:first + groove.stop][med[groove] <= noise + 6]
    ceiling = float(np.percentile(steady, CEILING_PCT)) if len(steady) >= FPS // 4 else noise
    threshold = sound_threshold(noise, ceiling)
    # The needle drop: a thump of up to NEEDLE_DROP with only the groove after it. (The first hit of a
    # hi-hat intro, which the next one soon follows, isn't one.)
    after = first
    thump = _event_end(db, first, threshold, NEEDLE_DROP)
    if thump is not None and onset_after(db, thump, threshold, thump + int(POP_CLEAR * FPS)) is None:
        after = thump
    limit = first + loud + FPS // 10
    start = sound_after(db, after, threshold, limit)
    if start is None:
        return first
    # The needle drop, however short, and what rings on after it (it's the first sound: `first`).
    if (later := _after_turntable(db, first, threshold, limit, shortest=0.0)) is not None and later > start:
        start = later
    while (later := _after_turntable(db, start, threshold, limit)) is not None:
        start = later
    return start


def _after_turntable(db: np.ndarray, start: int, threshold: float, limit: int,
                     shortest: float = TURNTABLE_MIN) -> int | None:
    """If the sound at `start` is the turntable's (the arm settling after the needle drop, the needle
    lift): sound lasting `shortest` to TURNTABLE_MAX, its dips under GROOVE_GAP aside, then only the
    groove's noise for GROOVE_GAP before the next sound. Returns where that next sound starts. Short
    hits, however far apart, are left to `sound_after`, and an intro of hits less than GROOVE_GAP apart
    runs on into the music, so it's longer than a turntable's sound."""
    gap = int(GROOVE_GAP * FPS)
    window = db[start:min(limit, start + int(TURNTABLE_MAX * FPS) + gap)]
    idx = np.flatnonzero(window > threshold)
    if not len(idx):
        return None
    idx = np.append(idx, len(window) + gap)         # nothing after the window counts as quiet here
    breaks = np.flatnonzero(np.diff(idx) >= gap)
    end = start + int(idx[breaks[0]]) + 1
    if not shortest * FPS <= end - start <= TURNTABLE_MAX * FPS:
        return None
    later = sound_after(db, end, threshold, limit)
    return later if later is not None and later - end >= gap else None


def _loud_runs(med: np.ndarray, level: float) -> list[tuple[int, int]]:
    """The stretches of `med` above `level`, as (first frame, frame after), joined across dips under
    DIP_LOUD."""
    above = np.concatenate([[False], med > level, [False]])
    edges = np.flatnonzero(np.diff(above.astype(int)))
    runs: list[tuple[int, int]] = []
    for a, b in zip(edges[::2], edges[1::2]):
        if runs and a - runs[-1][1] < DIP_LOUD * FPS:
            runs[-1] = (runs[-1][0], int(b))
        else:
            runs.append((int(a), int(b)))
    return runs


def _loud_from(med: np.ndarray, level: float) -> int | None:
    """The first frame of `med` from which it stays above `level` for LOUD_HOLD (dips under DIP_LOUD
    aside): where the music is, not a short sound from the turntable that's nearly as loud."""
    runs = _loud_runs(med, level)
    held = [a for a, b in runs if b - a >= LOUD_HOLD * FPS]
    return held[0] if held else (runs[0][0] if runs else None)


def _needle_up_in_gap(half: np.ndarray, med: np.ndarray, c: Candidate, lo: int, hi: int) -> Candidate:
    """A split placed by the tracks' lengths can land on a side change's run-out groove, as quiet as an
    ordinary gap. If the gap it's in (from the music before it to the music after, as `_music_between`
    has it, within frames `lo` to `hi`; `half`: levels over half a second) holds the needle off the
    record, NEEDLE_UP_DB quieter, the split is there instead, so the run-out and the lead-in groove are
    left out of the tracks (see `track_end`, `track_start`). Otherwise it stays where it is."""
    f = min(max(int(round(c.time * FPS)), lo), hi - 1)
    level = sound_threshold(float(half[f]))
    before = [e for s, e in _loud_runs(med[lo:f], level) if e - s >= LOUD_HOLD * FPS]
    after = [s for s, e in _loud_runs(med[f:hi], level) if e - s >= LOUD_HOLD * FPS]
    if not before or not after:
        return c                                     # not in a gap between music
    a, b = lo + before[-1], f + after[0]
    q = a + int(np.argmin(half[a:b]))
    return Candidate(time=q / FPS, level=float(half[q])) if half[q] <= c.level - NEEDLE_UP_DB else c


def _music_between(med: np.ndarray, a: int, b: int, quiet: float) -> bool:
    """Whether there's music between frames `a` and `b` of `med` (levels as medians over half a second),
    two quiet spots whose louder level is `quiet`: sound over that (see `sound_threshold`) held for
    LOUD_HOLD, longer than any of the turntable's sounds. Without it they're one gap, such as a side
    change, where the run-out groove is as quiet as an ordinary gap between tracks."""
    lo, hi = min(a, b), max(a, b)
    return any(e - s >= LOUD_HOLD * FPS for s, e in _loud_runs(med[lo:hi], sound_threshold(quiet)))


def last_track_end(db: np.ndarray, start: int, n: int, floor: float) -> int:
    """Where the last track's sound ends (frame). If the recording ends on a steady noise, such as the
    run-out groove, the track ends where the level first falls to within 6 dB of that noise after the
    music, so run-out clicks and the needle lift after it don't count. If the needle was lifted and the
    recording went on, that noise is the groove's before the lift (`lifted_at`), not the quiet after
    it. A fade-out keeps its tail until it reaches the noise. Levels are medians over 0.5 s."""
    from scipy.ndimage import median_filter

    if n - start < 2 * FPS:
        return n
    n = lifted_at(db, start, n)
    med = median_filter(db[start:n], size=FPS // 2, mode="nearest")
    body = float(np.median(med))
    loud = last_above(med, 0, len(med), body - 20)
    threshold = max(floor + 12, -70.0)
    if loud is not None and len(med) - loud > 2 * FPS:
        plateau = float(np.median(med[max(loud, len(med) - 3 * FPS):]))
        if plateau < body - 20:
            threshold = max(threshold, plateau + 6)
            below = np.flatnonzero(med[loud:] < threshold)
            if len(below):
                return start + loud + int(below[0])
    end = last_above(med, 0, len(med), threshold)
    return start + end + 1 if end is not None else n


def lifted_at(db: np.ndarray, start: int, n: int) -> int:
    """Where the groove's noise ends (frame), between `start` and `n`, when the needle was lifted and the
    recording went on (`_groove_ends`); `n` when it wasn't."""
    from scipy.ndimage import median_filter

    return start + _groove_ends(median_filter(db[start:n], size=FPS // 2, mode="nearest"))


def _groove_ends(med: np.ndarray) -> int:
    """Where the groove's noise ends, in `med` (levels as medians over 0.5 s), when the needle was lifted
    and the recording went on. Its end is then the needle off the record: NEEDLE_UP_DB or more under the
    groove's noise (itself 20 dB or more under the music, as in `last_track_end`), after a sudden drop.
    Half a second after the drop the level is already that far down, where a fade-out falls slowly. The
    groove's level is taken over the LIFT_LOOK seconds before the drop, at its LIFT_PERCENTILE, so the
    lift's own sound, louder and short, doesn't count; and that sound is left out too: the groove ends where
    the level was last within 6 dB of it for a quarter of a second. Without such a drop, the whole of `med`."""
    from scipy.ndimage import maximum_filter1d, minimum_filter1d

    n = len(med)
    if n < 2 * FPS:
        return n
    quiet = float(np.median(med[-FPS // 2:]))           # the last half second: the recording may stop soon after
    above = np.flatnonzero(med >= quiet + NEEDLE_UP_DB)
    if not len(above) or above[-1] + 1 >= n:
        return n
    drop = int(above[-1]) + 1
    look = max(0, drop - LIFT_LOOK * FPS)
    groove = float(np.percentile(med[look:drop], LIFT_PERCENTILE))
    if groove > float(np.median(med[:drop])) - 20 or med[min(drop + FPS // 2, n - 1)] > groove - NEEDLE_UP_DB:
        return n                    # the music's own end, or a fade-out
    near = np.abs(med[look:drop] - groove) <= 6
    held = maximum_filter1d(minimum_filter1d(near.astype(np.int8), FPS // 4), FPS // 4)   # a quarter of a second
    ends = np.flatnonzero(held)
    return look + int(ends[-1]) + 1 if len(ends) else drop


def _needle_up_after(half: np.ndarray, frame: int, stop: int) -> int:
    """The first frame from `frame` (before `stop`) where the level over half a second is NEEDLE_UP_DB
    under what it is just after `frame`, where the music's sound ended (half a second on, clear of the
    music): the needle's off the record, or it's digital silence. The groove's noise never falls that far."""
    if stop - frame <= FPS // 2:
        return stop
    hits = np.flatnonzero(half[frame:stop] <= half[frame + FPS // 2] - NEEDLE_UP_DB)
    return frame + int(hits[0]) if len(hits) else stop


def _override(overrides: dict[int, float], i: int, half: np.ndarray) -> Candidate | None:
    if i not in overrides:
        return None
    f = min(max(int(round(overrides[i] * FPS)), 0), len(half) - 1)
    return Candidate(time=f / FPS, level=float(half[f]))


def is_abrupt_end(db: np.ndarray, end: int) -> bool:
    """The music is still loud in its last 0.3 s (it stops rather than fading out)."""
    tail = db[max(0, end - 30):end]
    if not len(tail):
        return False
    return float(to_db((10 ** (tail / 10)).mean())) > -30


def cut_off_warning(seg: Segment) -> str | None:
    """Whether the track looks cut off, or too long. Its length is the file's, from its in point to its
    out point, as the track list shows it, so the two always say the same."""
    if not seg.reference:
        if seg.abrupt_end:
            return "stops abruptly: check it isn't cut off"
        return None
    d = seg.file_diff
    if d < -10 or (d < -3.5 and seg.abrupt_end):
        how = "stops abruptly" if seg.abrupt_end else "is short"
        return f"may be cut off: it {how} and is {-d:.1f} s shorter than the release ({length_vs_release(seg)})"
    if d > 6:
        return f"is {d:.1f} s longer than the release ({length_vs_release(seg)}); it may include part of another track"
    return None


def rival_flag(rivals: list[Candidate], offset: float) -> str:
    """Why a track change is to check when other quiet spots could be it: up to three of them, in recording time
    (`offset` is the start point, s)."""
    when = sorted(format_length(offset + r.time) for r in rivals[:3])
    if len(when) == 1:
        return f"another spot almost as quiet, at {when[0]}, could be the change"
    return f"other spots almost as quiet, at {', '.join(when[:-1])} and {when[-1]}, could be the change"


def length_vs_release(seg: Segment) -> str:
    """'5:55 against 5:58': the file's length and the release's, as m:ss."""
    return f"{format_length(seg.file_length)} against {format_length(seg.reference or 0.0)}"


def level_profile(db: np.ndarray, center: float, span: float = 8.0, step: float = 0.25) -> str:
    """'t:level' pairs around a time, for the review prompt."""
    s = smooth_db(db, int(step * FPS))
    out = []
    t = center - span
    while t <= center + span:
        i = int(round(t * FPS))
        if 0 <= i < len(s):
            out.append(f"{t:.2f}:{s[i]:.0f}")
        t += step
    return " ".join(out)


def peak_db(path: Path, start: float | None = None, end: float | None = None) -> float:
    args = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    # (-vn: with nothing to write, ffmpeg would decode a video or a cover in the file too, and stop if it can't.)
    proc = run_ffmpeg([*args, "-i", str(path), "-vn", "-af",
                       "astats=measure_perchannel=none:measure_overall=Peak_level", "-f", "null", "-"])
    m = re.findall(r"Peak level dB:\s*(-?[\d.]+|-inf)", proc.stderr)
    if not m:
        raise LeadertapeError(f"Couldn't measure the level of {path.name}.")
    return float(m[-1]) if m[-1] != "-inf" else SILENCE_DB


def loudness(path: Path, start: float | None = None, end: float | None = None) -> tuple[float, float]:
    """(integrated loudness in LUFS, true peak in dBTP), by EBU R128 with 4x oversampled peaks."""
    args = ["-v", "info", "-nostats"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    proc = run_ffmpeg([*args, "-i", str(path), "-vn", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"])
    summary = proc.stderr[proc.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s*(-?[\d.]+|-inf|nan) LUFS", summary)
    tp = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+|-inf) dBFS", summary)
    if not i or not tp:
        raise LeadertapeError(f"Couldn't measure the loudness of {path.name}.")
    to_f = lambda v: SILENCE_DB if v in ("-inf", "nan") else float(v)
    return to_f(i.group(1)), to_f(tp.group(1))


def fixed_point(info: dict) -> bool:
    """Whether a file (as `probe` reads it) holds whole-number samples, as PCM, FLAC and ALAC do, which can't
    go over full scale: not floating point, and not lossy (decoded, an MP3 can)."""
    return info.get("bits") is not None and not info.get("codec", "").startswith("pcm_f")


MP3_RATES = (32000, 44100, 48000)   # the sample rates of an MPEG-1 Layer III file: the only ones that take 320 kbps


def mp3_rate(sample_rate: int) -> int:
    """The rate to make the MP3s at: the recording's, if an MP3 can have it; else 44.1 kHz for its multiples
    (88.2 and 176.4 kHz, and 22.05 kHz, which as an MP3 is limited to 160 kbps), and 48 kHz for the rest (96 and
    192 kHz). Going down by a whole factor keeps everything a 320 kbps MP3 can hold."""
    if sample_rate in MP3_RATES:
        return sample_rate
    return 44100 if sample_rate % 11025 == 0 else 48000


def encode(src: Path, dest: Path, fmt: "Format", *, sample_rate: int, start: float | None = None,
           end: float | None = None, bits: int = 24, mp3: str = "320", gain_db: float = 0.0, fade_in: float = 0.0,
           fade_out: float = 0.0, duration: float | None = None, metadata: dict[str, str] | None = None) -> None:
    """Encode `src` (or its `start`..`end`, in seconds) to `dest` as `fmt` at `sample_rate`, turned up or down
    by `gain_db` and resampled (`resampler`) if that isn't src's rate. `fade_in` / `fade_out` fade the lead and
    tail around the music (the silence or groove noise kept before and after it) along a cubic curve, so the
    file doesn't start or stop on a jump in the noise; `duration` is the encoded stretch's length. A gain of 0
    leaves every sample between the fades as it was.
    A lossless file is `bits` deep: 16-bit is dithered (TPDF), as everything before it is floating point; 24-bit
    needs none, as the record's own noise is far above its last bit. An MP3 is 320, 256 or 192 kbps, or V0. `metadata`
    (ffmpeg's names) is written as the format's own tags, for a WAV its RIFF INFO; `tagging` writes the rest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    span = [*(["-ss", f"{start:.6f}"] if start is not None else []), *(["-to", f"{end:.6f}"] if end is not None else [])]
    filters = [f"volume={gain_db:.4f}dB:precision=float"] if gain_db else []
    if fade_in > 0.01:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}:curve=cub")
    if fade_out > 0.01 and duration:
        filters.append(f"afade=t=out:st={max(0.0, duration - fade_out):.3f}:d={fade_out:.3f}:curve=cub")
    rate = f"osr={sample_rate}:{resampler()}"
    if fmt.lossless:
        sample_fmt = "s16" if bits == 16 else "s32"
        filters.append(f"aresample={rate}:osf={sample_fmt}" + (":dither_method=triangular" if bits == 16 else ""))
        codec = ["-c:a", fmt.codec.format(bits=bits), "-bits_per_raw_sample", str(bits)]
    else:
        filters.append(f"aresample={rate}")
        codec = ["-c:a", fmt.codec, *(["-q:a", "0"] if mp3 == "v0" else ["-b:a", f"{mp3}k"]), "-id3v2_version", "3"]
    tags = [arg for k, v in (metadata or {}).items() if v for arg in ("-metadata", f"{k}={v}")]
    run_ffmpeg(["-v", "error", "-y", *span, "-i", str(src), "-map_metadata", "-1", "-map", "0:a:0",
                "-af", ",".join(filters), *codec, "-fflags", "+bitexact", *tags, str(dest)], length=duration)
    if fmt.key == "wav":
        plain_wav_header(dest)


def plain_wav_header(path: Path) -> None:
    """Make a WAV's format chunk a plain PCM one. ffmpeg writes WAVE_FORMAT_EXTENSIBLE for more than 16 bits,
    which some players (older CDJs among them) won't open. The 40-byte chunk becomes a 16-byte one and a JUNK
    chunk filling the rest, which every reader skips, so nothing else in the file moves."""
    import struct
    with path.open("r+b") as f:
        head = f.read(4096)
        i = head.find(b"fmt ")
        if head[:4] != b"RIFF" or i < 12:
            return
        size = struct.unpack("<I", head[i + 4:i + 8])[0]
        tag = struct.unpack("<H", head[i + 8:i + 10])[0]
        if size != 40 or tag != 0xFFFE or head[i + 32:i + 34] != b"\x01\x00":     # extensible, and its subformat is PCM
            return
        f.seek(i)
        f.write(b"fmt " + struct.pack("<I", 16) + head[i + 8:i + 10].replace(b"\xfe\xff", b"\x01\x00")
                + head[i + 10:i + 24] + b"JUNK" + struct.pack("<I", 16) + bytes(16))
