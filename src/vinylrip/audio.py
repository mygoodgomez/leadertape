"""Reading the recording, finding where each track starts and ends, and encoding the MP3s."""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import VinylripError, events

ANALYSIS_SR = 8000          # analysis copy: mono, 8 kHz
FPS = 100                   # level frames per second (10 ms)
PAD = 0.2                   # silence kept before and after each track (s)
PEAK_TARGET_DB = -1.0       # loudest sample in each MP3
SILENCE_DB = -180.0


def run_ffmpeg(args: list[str], cwd: Path | None = None, input: bytes | None = None) -> subprocess.CompletedProcess:
    """Run ffmpeg (text output). `input` is raw bytes for `-i pipe:0`."""
    cmd = ["ffmpeg", "-hide_banner", *([] if input is not None else ["-nostdin"]), *args]
    try:
        proc = events.run(cmd, cwd=cwd, input=input, text=input is None)
    except FileNotFoundError as e:
        raise VinylripError("ffmpeg isn't installed (brew install ffmpeg).") from e
    if input is not None:
        proc.stdout, proc.stderr = (b.decode(errors="replace") if b else "" for b in (proc.stdout, proc.stderr))
    if proc.returncode != 0:
        raise VinylripError(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
    return proc


def probe(path: Path) -> dict:
    proc = subprocess.run(
        # The first audio stream: an MP3 or FLAC can also carry its cover art as a picture stream.
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels:format=duration",
         "-of", "default=nw=1", str(path)],
        capture_output=True, text=True,
    )
    info = dict(line.split("=", 1) for line in proc.stdout.split() if "=" in line)
    return {"sample_rate": int(info["sample_rate"]), "channels": int(info["channels"]),
            "duration": float(info["duration"])}


def decode_mono(path: Path, start: float = 0.0, duration: float | None = None) -> np.ndarray:
    """Mono float32 at ANALYSIS_SR, from `start` seconds on."""
    args = ["-v", "error", "-ss", f"{start:.3f}"]
    if duration is not None:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", str(path), "-ac", "1", "-ar", str(ANALYSIS_SR), "-f", "f32le", "-"]
    try:
        proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True)
    except FileNotFoundError as e:
        raise VinylripError("ffmpeg isn't installed (brew install ffmpeg).") from e
    if proc.returncode != 0:
        raise VinylripError(f"ffmpeg couldn't decode {path.name}: {proc.stderr.decode(errors='replace')[-800:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def level_db(x: np.ndarray, sr: int = ANALYSIS_SR, fps: int = FPS) -> np.ndarray:
    """RMS level in dBFS per 1/fps-second frame."""
    hop = sr // fps
    n = len(x) // hop
    power = (x[: n * hop].astype(np.float64).reshape(n, hop) ** 2).mean(axis=1)
    return to_db(power)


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


def split_threshold(floor_level: float) -> float:
    """Level that counts as 'sound' next to a split point whose quietest stretch is `floor_level`."""
    return float(np.clip(floor_level + 12, -70, -35))


def find_segments(db: np.ndarray, references: list[float | None], *,
                  overrides: dict[int, float] | None = None) -> list[Segment]:
    """Split the recording into len(references) tracks played back to back.

    With every track length known, each split is the quietest stretch near where the previous track's
    start plus its length lands, so any gap (a side change, a pause) is handled. With any length
    unknown (vinyl-only releases often have none), the splits are the clearest gaps in the recording.
    `overrides` maps a split index to a split time in seconds, chosen by the review step.
    """
    overrides = overrides or {}
    n = len(db)
    floor = noise_floor(db)
    music_thr = max(floor + 20, -55.0)
    half = smooth_db(db, FPS // 2)
    first = onset_after(smooth_db(db, 5), 0, music_thr)
    if first is None:
        raise VinylripError("The recording is silent after the start point.")
    first = skip_lead_in(db, first, n)
    count = len(references)

    splits: list[tuple[Candidate, list[Candidate], list[str]]] = []
    if all(r for r in references):
        start = first
        for i, ref in enumerate(references[:-1]):
            if start is None or start >= n - FPS:
                raise VinylripError(f"The recording ran out after {i} of {count} tracks; "
                                    "is a track in the tracklist missing from the recording?")
            expected = start + int(ref * FPS)
            lo = max(start + int(0.5 * ref * FPS), expected - 25 * FPS)
            hi = min(n - 1, expected + 20 * FPS)
            if hi <= lo:
                raise VinylripError("The recording is shorter than the tracklist.")
            cands = [Candidate(time=(lo + j) / FPS, level=float(half[lo + j]))
                     for j in local_minima(half[lo:hi], 2 * FPS)]
            chosen = _override(overrides, i, half) or cands[0]
            flags = []
            rivals = [x for x in cands if abs(x.time - chosen.time) > 3 and x.level - chosen.level < 6]
            if rivals and chosen.level > -60:
                flags.append("another quiet point nearby is almost as quiet; the split could be at "
                             + ", ".join(f"{r.time:.1f}s" for r in rivals))
            splits.append((chosen, cands, flags))
            start = onset_after(db, int(round(chosen.time * FPS)), split_threshold(chosen.level))
    elif count > 1:
        last = last_above(db, first, n, max(floor + 12, -70.0)) or n
        lo, hi = first + 45 * FPS, last - 45 * FPS
        if hi <= lo:
            raise VinylripError("The recording is too short for the tracklist.")
        pool = [lo + j for j in local_minima(half[lo:hi], 30 * FPS, count=3 * count)]
        if len(pool) < count - 1:
            raise VinylripError(f"Couldn't find {count - 1} gaps between tracks in the recording.")
        chosen_frames = sorted(pool[: count - 1])
        spare = [Candidate(time=f / FPS, level=float(half[f])) for f in pool[count - 1:]]
        weakest = max(float(half[f]) for f in chosen_frames)
        for i, f in enumerate(chosen_frames):
            c = Candidate(time=f / FPS, level=float(half[f]))
            # Without track lengths, any quiet point could be a split: offer them all, in time order.
            cands = [c] + sorted(spare, key=lambda s: s.time)
            chosen = _override(overrides, i, half) or c
            flags = ["track lengths unknown, so this split comes from the gaps alone"]
            if spare and c.level == weakest and min(s.level for s in spare) - weakest < 6:
                flags.append("one of the other quiet points is almost as quiet as this gap")
            splits.append((chosen, cands, flags))

    segments: list[Segment] = []
    start = first
    cut_floor = 0
    for i in range(count):
        ref = references[i]
        if start is None or start >= n:
            raise VinylripError(f"The recording ran out after {i} of {count} tracks.")
        if i < count - 1:
            chosen, cands, flags = splits[i]
            c = int(round(chosen.time * FPS))
            thr = split_threshold(chosen.level)
            end = last_above(db, start, c, thr)
            end = (end + 1) if end is not None else c
            seg = Segment(music_start=start / FPS, music_end=end / FPS,
                          cut_start=max(cut_floor, start - PAD * FPS) / FPS, cut_end=min(c, end + PAD * FPS) / FPS,
                          reference=ref, split_after=chosen, candidates=cands, flags=list(flags))
            if chosen.level > -45:
                seg.flags.append(f"no real gap before the next track (quietest point {chosen.level:.0f} dBFS); "
                                 "the tracks may run together")
            cut_floor = c
            start = onset_after(db, c, thr)
        else:
            end = last_track_end(db, start, n, floor)
            seg = Segment(music_start=start / FPS, music_end=end / FPS,
                          cut_start=max(cut_floor, start - PAD * FPS) / FPS, cut_end=min(n, end + PAD * FPS) / FPS,
                          reference=ref)
            if n - end > 60 * FPS:
                tail = onset_after(smooth_db(db, 5), end + FPS, music_thr)
                if tail is not None:
                    seg.flags.append(f"there's more sound after the last track, at {tail / FPS:.0f}s")
        seg.abrupt_end = is_abrupt_end(db, int(round(seg.music_end * FPS)))
        segments.append(seg)
    return segments


def skip_lead_in(db: np.ndarray, first: int, n: int) -> int:
    """If the recording opens with the lead-in groove's noise (after the needle drop, before the music),
    the first track starts where the music does: the first 50 ms that stay 6 dB above that noise,
    ignoring the needle drop's thump. Clicks in the lead-in are too short to count. A quiet intro isn't
    skipped, as it's well above the noise."""
    from scipy.ndimage import median_filter

    if n - first < 4 * FPS:
        return first
    med = median_filter(db[first:n], size=FPS // 2, mode="nearest")
    body = float(np.median(med))
    loud = onset_after(med, 0, body - 20)
    if loud is None or loud < FPS // 2:
        return first
    noise = float(np.percentile(med[:loud], 20))
    if noise > body - 30:
        return first                      # what's before the loud part is quiet music, not groove noise
    skip = min(FPS * 3 // 10, loud)                    # the needle drop's own thump
    above = db[first + skip:first + loud + FPS // 10] > noise + 6
    run = np.convolve(above.astype(int), np.ones(5, dtype=int), mode="valid")
    starts = np.flatnonzero(run == 5)
    return first + skip + int(starts[0]) if len(starts) else first


def last_track_end(db: np.ndarray, start: int, n: int, floor: float) -> int:
    """Where the last track's sound ends (frame). If the recording ends on a steady noise, such as the
    run-out groove, the track ends where the level first falls to within 6 dB of that noise after the
    music, so run-out clicks and the needle lift after it don't count. A fade-out keeps its tail until
    it reaches the noise. Levels are medians over 0.5 s."""
    from scipy.ndimage import median_filter

    if n - start < 2 * FPS:
        return n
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
    if not seg.reference:
        if seg.abrupt_end:
            return "stops abruptly (no track length to compare with); check its ending"
        return None
    d = seg.length_diff
    if d < -10 or (d < -3.5 and seg.abrupt_end):
        how = "stops abruptly" if seg.abrupt_end else "is short"
        return f"may be cut off: it {how} and is {-d:.1f}s shorter than the release's {seg.reference:.0f}s"
    if d > 6:
        return f"is {d:.1f}s longer than the release; it may include part of another track"
    return None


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
    proc = run_ffmpeg([*args, "-i", str(path), "-af",
                       "astats=measure_perchannel=none:measure_overall=Peak_level", "-f", "null", "-"])
    m = re.findall(r"Peak level dB:\s*(-?[\d.]+|-inf)", proc.stderr)
    if not m:
        raise VinylripError(f"Couldn't measure the level of {path.name}.")
    return float(m[-1]) if m[-1] != "-inf" else SILENCE_DB


def loudness(path: Path, start: float | None = None, end: float | None = None) -> tuple[float, float]:
    """(integrated loudness in LUFS, true peak in dBTP), by EBU R128 with 4x oversampled peaks."""
    args = ["-v", "info", "-nostats"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    proc = run_ffmpeg([*args, "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"])
    summary = proc.stderr[proc.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s*(-?[\d.]+|-inf|nan) LUFS", summary)
    tp = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+|-inf) dBFS", summary)
    if not i or not tp:
        raise VinylripError(f"Couldn't measure the loudness of {path.name}.")
    to_f = lambda v: SILENCE_DB if v in ("-inf", "nan") else float(v)
    return to_f(i.group(1)), to_f(tp.group(1))


def encode_mp3(src: Path, dest: Path, start: float | None, end: float | None, gain_db: float, sample_rate: int,
               fade_in: float = 0.0, fade_out: float = 0.0, duration: float | None = None) -> None:
    """Encode src (or its start..end) to a 320 kbps MP3. `fade_in` / `fade_out` fade the lead and tail
    around the music (the silence or groove noise kept before and after it) along a cubic curve, so
    the file doesn't start or stop on a jump in the noise; `duration` is the length being encoded."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    span = []
    if start is not None:
        span += ["-ss", f"{start:.3f}"]
    if end is not None:
        span += ["-to", f"{end:.3f}"]
    filters = [f"volume={gain_db:.3f}dB"]
    if fade_in > 0.01:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}:curve=cub")
    if fade_out > 0.01 and duration:
        filters.append(f"afade=t=out:st={max(0.0, duration - fade_out):.3f}:d={fade_out:.3f}:curve=cub")
    run_ffmpeg([
        "-v", "error", "-y", *span, "-i", str(src),
        "-map_metadata", "-1", "-map", "0:a:0", "-af", ",".join(filters),
        "-c:a", "libmp3lame", "-b:a", "320k", "-ar", str(sample_rate), "-id3v2_version", "3", str(dest),
    ])
