"""Optional cleanup of the recording before it's cut into tracks, and optional loudness per track.

Nothing here runs unless asked for. The repair steps run in the order declick → decrackle → derumble →
mono bass → dehiss, over a track at a time (`Cleaner`), so each track can be made as soon as it's cleaned. A fault
of the setup that's being fixed (the channels, mains hum: hum.py) is fixed before them, on every track, cleaned or not.
Each comes out as a 32-bit float WAV, in step with the recording, so every split point found on the original
still applies. Loudness is set per track when encoding.

Backends:
- Declick is Leadertape's own (clicks.py): it finds the clicks the music can't explain, keeps off drum hits
  and synths, and splits each click from the music in a few samples around it. ffmpeg's adeclick isn't used:
  on a techno record, at every setting that removed anything, nearly all it removed was drum transients.
- Decrackle is Leadertape's own too (crackle.py): it finds the impulses the music can't explain and rebuilds
  only those samples.
- The limiter (for loudness) is Leadertape's own true-peak limiter (limiter.py); ffmpeg's alimiter only if it
  fails.
- Derumble is Leadertape's own: a zero-phase high-pass (a long symmetric FIR), so it takes rumble out
  without shifting the bass in time, which would change the kick's shape and raise the peaks.
- Mono bass is Leadertape's own too, built the same way: a zero-phase high-pass on the side channel only, so
  the mid is left exactly as it was and the side keeps its timing against it.
- Dehiss is Leadertape's own (hiss.py): it learns the hiss from a stretch of plain groove noise (`find_gap`),
  works in mid and side, and turns what it judges to be hiss down by exactly the dB asked for. A recording with
  no clean stretch uses ffmpeg's afftdn with its built-in vinyl noise profile, as before.
No plugins are needed.
"""

import contextlib
import functools
import hashlib
import json
import math
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from ... import LeadertapeError, events
from .. import audio, track_edges
from ..sound_types import (BELL_HZ, BELL_Q, DEHISS_DB, DEHISS_DEFAULT, DERUMBLE_HZ,  # noqa: F401  (exported from here too)
                           DERUMBLE_ORDER, EQ_DB, HIGH_SHELF_HZ, LEVELS, LIMITER_NAMES, LOW_SHELF_HZ, MONO_BASS_HZ,
                           PRESETS, CleanSpec, EqSpec, HumAt, LoudSpec, NoiseMap, Stage, TrackCleanStats, check_mono_bass,
                           hz_text, limiter_name, mixed, plan_stages as plan, without_gap)
from . import clicks, crackle, hiss, hum

def float_filters(*filters: str) -> str:
    """Filters joined for ffmpeg's -af, run in floating point. ffmpeg filters work in the sample format they're
    given, and a 24-bit recording's is integer, which clips at full scale: in float, an EQ boost or a filter's
    overshoot goes over 0 dBFS instead, to be turned down later."""
    return ",".join(["aformat=sample_fmts=flt", *filters])


def apply_eq(src: Path, start: float, end: float, dest: Path, eq: EqSpec) -> None:
    """src from start to end with the EQ, as a float WAV."""
    audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src),
                      "-af", float_filters(eq.ffmpeg_filter()), "-c:a", "pcm_f32le", str(dest)], length=end - start)


def chain_key(stages: list[Stage], gap: tuple[float, float] | None, noise: "NoiseMap | None" = None) -> str:
    """Names the cleaned file: changes with the chain, its settings, the noise gap (or every stretch of groove noise)
    and the detectors' versions."""
    data = []
    for s in stages:
        d = asdict(s)
        if s.step == "declick":
            d["detector"] = clicks.VERSION
        if s.step == "decrackle":
            d["detector"] = crackle.VERSION
        if s.step == "dehiss":
            d["version"] = hiss.VERSION if s.engine == "hiss" else AFFTDN_VERSION
        if s.step == "hum":
            d["version"] = hum.VERSION
        data.append(d)
    data.append(gap)
    if noise and len(noise.stretches) > 1:              # (one stretch is the gap: named as before)
        data.append(asdict(noise))
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:12]


# --- ffmpeg stages ------------------------------------------------------------------------------------

AFFTDN_VERSION = 3            # how afftdn's dehiss runs (3: only with no stretch of groove noise, its built-in
                              # vinyl profile): cleaned audio made before is made again


def ffmpeg_filter(stage: Stage) -> str:
    """The stage as ffmpeg filters: afftdn with its built-in vinyl noise profile (`without_gap`)."""
    p = stage.params
    if stage.step == "dehiss":
        return f"afftdn=nt=v:nr={p['nr']}:gs={p['gs']}:tn=0"
    raise AssertionError(stage.step)


@functools.lru_cache
def afftdn_delay(sample_rate: int) -> int:
    """afftdn delays its output (1200 samples at 48 kHz) without changing the length: measure it."""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.05, 2 * sample_rate).astype(np.float32)
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sample_rate), "-ac", "1", "-i", "pipe:0",
         "-af", "afftdn=nt=v:nr=8", "-f", "f32le", "-"], input=x.tobytes(), capture_output=True)
    y = np.frombuffer(proc.stdout, dtype=np.float32)
    n = len(x)
    c = np.fft.irfft(np.fft.rfft(y[:n], 2 * n) * np.conj(np.fft.rfft(x, 2 * n)))
    k = int(np.argmax(c))
    return max(0, k if k < n else k - 2 * n)


def run_ffmpeg_pass(src: Path, dest: Path, stages: list[Stage], info: dict) -> None:
    """One ffmpeg run over the whole file. afftdn delays what it gives (`afftdn_delay`): the input is padded by as
    much and the start cut off again, so it comes out in step."""
    src, dest = src.resolve(), dest.resolve()           # ffmpeg runs in dest's folder
    filters = [ffmpeg_filter(s) for s in stages]
    if any(s.step == "dehiss" for s in stages):
        delay = afftdn_delay(info["sample_rate"])
        filters = [f"apad=pad_len={delay}", *filters, f"atrim=start_sample={delay}", "asetpts=PTS-STARTPTS"]
    audio.run_ffmpeg(["-v", "error", "-y", "-i", str(src), "-af", float_filters(*filters),
                      "-c:a", "pcm_f32le", "-rf64", "auto", dest.name], cwd=dest.parent, length=info["duration"])


# --- a fault of the setup, fixed ----------------------------------------------------------------------

def fix_channels(x: np.ndarray, stages: list[Stage]) -> np.ndarray:
    """The two channels as `stages` make them: one turned upside down or up, or in place of the other. Turned upside
    down, or used on both sides, its samples are the same ones."""
    return np.stack([x[of] if gain == 1.0 else x[of] * np.float32(gain) for of, gain in mixed(stages)])


def fixed(x: np.ndarray, sr: int, stages: list[Stage], at: float) -> np.ndarray:
    """`x`, which starts at `at` (s, recording), with the faults in `stages` fixed. Right from `fix_context` in."""
    if channels := [s for s in stages if s.engine == "channels"]:
        x = fix_channels(x, channels)
    for s in stages:
        if s.engine == "hum":
            x = without_hum(x, sr, s, at).astype(np.float32)
    return x


def fix_context(stages: list[Stage]) -> float:
    """What the fixes need to see either side of a stretch (s)."""
    return hum.CONTEXT if any(s.engine == "hum" for s in stages) else 0.0


def asked(fixes: list[Stage], stages: list[Stage]) -> list[dict]:
    """The stages as a slice to listen to is named by."""
    return [{**asdict(s), **({"version": hum.VERSION} if s.engine == "hum" else {})} for s in [*fixes, *stages]]


def run_channels_pass(src: Path, dest: Path, stages: list[Stage], info: dict) -> None:
    run_chunked(src, dest, info, 0, lambda x, lead, keep, _at: fix_channels(x[:, lead:lead + keep], stages))


def run_hum_pass(src: Path, dest: Path, stage: Stage, info: dict, at: int = 0) -> None:
    """Take the hum out of the whole file a chunk at a time (hum.py), src starting at sample `at` of the recording."""
    sr = info["sample_rate"]
    run_chunked(src, dest, info, math.ceil(hum.CONTEXT * sr), lambda x, lead, keep, start:
                without_hum(x, sr, stage, (at + start) / sr)[:, lead:lead + keep])


def without_hum(x: np.ndarray, sr: int, stage: Stage, at: float) -> np.ndarray:
    p = stage.params
    return hum.taken_out(x, sr, p["harmonics"], p["mains"], [HumAt(*h) for h in p["heard"]], at)


def hum_turned_down(src: Path, stages: list[Stage], info: dict) -> float:
    """How much quieter the fix makes the hum between the tracks (dB), measured as it was found. `stages`: the fixes."""
    stage, channels = stages[-1], stages[:-1]
    sr, before, after = info["sample_rate"], [], []
    for middle, _, _ in stage.params["heard"]:
        a = max(0.0, middle - hum.CONTEXT - hum.PIECE / 2)
        x = read_segment(src, a, middle + hum.CONTEXT + hum.PIECE / 2, info)
        if channels:
            x = fix_channels(x, channels)
        i, j = round((middle - a - hum.PIECE / 2) * sr), round((middle - a + hum.PIECE / 2) * sr)
        for heard, y in ((before, x), (after, without_hum(x, sr, stage, a))):
            heard.append(hum.measure(y[:, max(i, 0):j], sr, stage.params["mains"], stage.params["harmonics"], middle))
    return hum.turned_down(before, after)


# --- derumble and mono bass ---------------------------------------------------------------------------

def butterworth_highpass(f: np.ndarray, cutoff_hz: float, order: int) -> np.ndarray:
    """A Butterworth high-pass's magnitude at frequencies `f`: −3 dB at the cutoff, 6 × order dB/octave below."""
    with np.errstate(divide="ignore"):
        return 1 / np.sqrt(1 + (cutoff_hz / f) ** (2 * order))


@functools.lru_cache
def zero_phase_fir(sample_rate: int, highpasses: tuple[tuple[float, int], ...]) -> np.ndarray:
    """A zero-phase high-pass: the Butterworth magnitudes of `highpasses` ((cutoff Hz, order) each) multiplied
    together, with no phase shift, as a symmetric FIR a second long, so it's as sharp at any sample rate. Its
    only cost is that it rings a little before a sudden sound, at the frequencies it removes."""
    n = sample_rate | 1                                   # odd: symmetric about the middle tap
    f = np.fft.rfftfreq(n, 1 / sample_rate)
    mag = np.ones_like(f)
    for cutoff_hz, order in highpasses:
        mag *= butterworth_highpass(f, cutoff_hz, order)
    mag[0] = 0.0
    return np.fft.fftshift(np.fft.irfft(mag, n)) * np.blackman(n)


def derumble_fir(sample_rate: int, cutoff_hz: float, order: int) -> np.ndarray:
    """Derumble's filter: a Butterworth's magnitude, −3 dB at the cutoff, with no phase shift."""
    return zero_phase_fir(sample_rate, ((cutoff_hz, order),))


def mono_bass_highpasses(below_hz: float) -> tuple[tuple[float, int], ...]:
    """Mono bass's filter on the side: a 2nd-order Butterworth's magnitude squared, 1 / (1 + (fc / f)^4), −6 dB
    at the cutoff and 24 dB/octave below (the magnitude of the two 2-pole high-passes it was once made of)."""
    return ((below_hz, 2), (below_hz, 2))


def fir_filters(stages: list[Stage], info: dict) -> tuple[np.ndarray | None, np.ndarray | None]:
    """The fir pass's stages as one filter for the mid and one for the side (None: left as it is). Derumble is
    on both; mono bass multiplies its magnitude into the side's, so the pass is one convolution per channel. On
    a recording that isn't stereo there's no side, and mono bass does nothing."""
    mid = tuple((s.params["cutoff_hz"], s.params["order"]) for s in stages if s.step == "derumble")
    side = mid
    if info["channels"] == 2:
        for s in stages:
            if s.step == "mono_bass":
                side += mono_bass_highpasses(s.params["below_hz"])
    sr = info["sample_rate"]
    h_mid = zero_phase_fir(sr, mid) if mid else None
    return h_mid, (h_mid if side == mid else zero_phase_fir(sr, side))


def run_fir_pass(src: Path, dest: Path, stages: list[Stage], info: dict) -> None:
    """Derumble and mono bass over the whole file, a chunk at a time, with half the filters' length of context
    either side, so it comes out the same as filtering it in one go: in step and the same length. With mono bass,
    the left and right are made mid and side, filtered apart, and made left and right again: with derumble off,
    the mid comes through as it was, sample for sample."""
    from scipy.signal import oaconvolve
    mid, side = fir_filters(stages, info)
    if mid is None and side is None:
        shutil.copyfile(src, dest)                         # mono bass on a recording with no side
        return
    if side is mid:                                       # the same filter on every channel: derumble alone
        half = len(mid) // 2
        run_chunked(src, dest, info, half, lambda x, lead, keep, _at:
                    oaconvolve(x, mid[None, :], mode="full", axes=1)[:, half + lead:half + lead + keep])
        return
    half = len(side) // 2

    def process(x, lead, keep, _at):
        x = x.astype(np.float64)
        m, s = (x[0] + x[1]) / 2, (x[0] - x[1]) / 2
        s = oaconvolve(s, side, mode="full")[half + lead:half + lead + keep]
        m = m[lead:lead + keep] if mid is None else oaconvolve(m, mid, mode="full")[half + lead:half + lead + keep]
        return np.stack([m + s, m - s])

    run_chunked(src, dest, info, half, process)


def run_chunked(src: Path, dest: Path, info: dict, margin: int, process, chunk: float = 20.0) -> None:
    """Rewrite the whole file a chunk at a time. `process(x, lead, keep, at)` gets a chunk with up to `margin`
    samples of context either side (`lead` of them before), starting at sample `at` of the file, and returns its
    `keep` samples from `lead` on."""
    sr, ch = info["sample_rate"], info["channels"]
    step = int(chunk * sr)
    total = int(round(info["duration"] * sr))
    writer = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
         "-i", "pipe:0", "-c:a", "pcm_f32le", "-rf64", "auto", str(dest)], stdin=subprocess.PIPE)
    try:
        first = 0
        while first < total:
            events.checkpoint()
            lo = max(0, first - margin)
            x = read_segment(src, lo / sr, (first + step + margin) / sr, info)
            if x.shape[1] <= first - lo:
                break
            lead = first - lo
            keep = min(step, x.shape[1] - lead)
            y = process(x, lead, keep, lo)
            writer.stdin.write(np.ascontiguousarray(y.T, dtype=np.float32).tobytes())
            first += keep
            events.progress(first / total)
    finally:
        writer.stdin.close()
        writer.wait()
    if writer.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't write {dest.name}")


# --- the whole recording ------------------------------------------------------------------------------

GAP_MAX = 10.0       # (s) of a stretch of groove noise used: plenty to learn the noise from


def noise_map(segments: list, offset: float, sound: np.ndarray) -> NoiseMap | None:
    """Every stretch of plain groove noise (s, in the recording): the lead-in groove before the first track, each gap
    between tracks, the run-out after the last. A gap where the needle was off the record (a side change) gives the
    run-out before the lift and the lead-in after the drop, each on its own side. None if there's none.

    `sound` is the level of what's heard (`track_edges.sound_db`), without rumble: a lead-in's or a run-out's is often
    far louder than its hiss, and comes and goes with the record's warps, so by the plain level the groove's noise seemed
    to end within a second, or wasn't found at all."""
    from scipy.ndimage import median_filter

    fps = track_edges.FPS
    med = median_filter(sound, size=fps // 4, mode="nearest")

    def stretch(edge: int, step: int) -> int:
        """From `edge`, walk away from the music while the level stays near the noise beside it."""
        ref_lo, ref_hi = sorted((edge, edge + step * fps // 2))
        ref = float(np.median(med[max(0, ref_lo):max(0, min(len(med), ref_hi))] if ref_hi > ref_lo else [-200]))
        i = edge
        while 0 <= i + step < len(med) and abs(med[i + step] - ref) < 8:
            i += step
        return i

    spans, sides = [], []
    lead_end = int((segments[0].music_start - 0.15) * fps)
    if lead_end > fps:                                 # lead-in: back to just after the needle drop
        spans.append((stretch(lead_end, -1) / fps + 0.3, lead_end / fps))
    for a, b in zip(segments, segments[1:]):
        g0, g1 = int((a.music_end + 0.15) * fps), int((b.music_start - 0.15) * fps)
        out, back = stretch(g0, 1), stretch(g1, -1)
        if g1 - g0 > fps and out < back:               # the walks don't meet: the needle may have been up between
            lifted = med[out + 1:back]
            noise = min(np.median(med[g0:out + 1]), np.median(med[back:g1 + 1]))
            if len(lifted) and lifted.min() <= noise - track_edges.NEEDLE_UP_DB:
                spans += [(g0 / fps, out / fps - 0.3), (back / fps + 0.3, g1 / fps)]   # (off the lift and drop)
                low = out + 1 + int(np.argmin(lifted))
                sides.append(round(low / fps + offset, 3))
                continue
        spans.append((g0 / fps, g1 / fps))
    out_start = int((segments[-1].music_end + 0.3) * fps)
    if out_start < len(med) - fps:                     # run-out: up to just before the needle lift
        spans.append((out_start / fps, stretch(out_start, 1) / fps - 0.3))
    kept, steady = [], []
    for g0, g1 in spans:
        if g1 - g0 < 0.5:
            continue
        lv = sound[int(g0 * fps):int(g1 * fps)]
        if not len(lv) or np.median(lv) < -95:       # digital silence or interface noise, not the record
            continue
        kept.append((g0, g1))
        if lv.max() - np.median(lv) <= 15:          # no click or tail of music in it: the one to learn from alone
            steady.append((g0, g1))
    if not steady:
        return None
    # The longest clean one first (`find_gap`'s, chosen by its whole length); the rest are learned from if they sound
    # like plain hiss (`run_hiss_pass`): a click is left out of what's learned, a tail of music isn't.
    longest = max(steady, key=lambda g: g[1] - g[0])
    kept.remove(longest)
    return NoiseMap([(round(g0 + offset, 3), round(min(g1, g0 + GAP_MAX) + offset, 3)) for g0, g1 in [longest, *kept]],
                    sides)


def find_gap(segments: list, offset: float, sound: np.ndarray) -> tuple[float, float] | None:
    """The longest stretch of plain surface noise (s, in the recording), if any (`noise_map`'s first)."""
    found = noise_map(segments, offset, sound)
    return found.stretches[0] if found else None


MARGIN = 2.0     # (s) cleaned either side of a stretch, then left out: more than any pass needs at an edge
                 # (derumble's and mono bass's filters, one FIR a channel together, reach 0.5 s each way,
                 # declick 0.3 s (clicks.CONTEXT), decrackle 0.1 s, dehiss 0.1 s (hiss.CONTEXT)). Taking hum out needs
                 # hum.CONTEXT more, only when it's done


def passes_of(stages: list[Stage]) -> list[list[Stage]]:
    """The chain as passes: stages next to each other with the same engine run as one."""
    passes: list[list[Stage]] = []
    for st in stages:
        if passes and passes[-1][0].engine == st.engine:
            passes[-1].append(st)
        else:
            passes.append([st])
    return passes


def cut(src: Path, start: float, end: float, dest: Path) -> None:
    """start..end (s) of src, as a 32-bit float WAV."""
    audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src),
                      "-map", "0:a:0", "-c:a", "pcm_f32le", "-rf64", "auto", str(dest)], length=end - start)


class Cleaner:
    """Runs the chain over a stretch of the recording at a time: a track, or a preview's window. Each stretch is
    cleaned with `margin` either side, so it comes out as it would from cleaning the whole recording.

    Clicks marked by hand (`marks`) are repaired first, on the recording as it is (clicks.repair_marked). They're
    not part of the chain's key, so marking one makes only the stretches it's in again, and the stretches of groove
    noise are cleaned without them, so what's learned from them doesn't change.

    Dehiss learns the hiss from every stretch of groove noise (`noise_map`; or the one gap, `find_gap`) as the
    earlier passes leave it, as it would when the whole recording was cleaned in one go: each stretch goes through
    those passes first, once.
    Cleaned stretches stay in `workdir` (named by the chain and where they are), so a make that was stopped
    picks up where it left off: `forget` removes them."""

    def __init__(self, src: Path, workdir: Path, stages: list[Stage], gap: tuple[float, float] | None,
                 notes: list[str], noise: "NoiseMap | dict | None" = None,
                 marks: list[clicks.Marked] | None = None):
        self.src, self.workdir, self.gap, self.notes = src, workdir, gap, notes
        self.map = NoiseMap.of(noise) or (NoiseMap([gap]) if gap else None)
        self.info = audio.probe(src)
        self.key = chain_key(stages, gap, self.map)
        self.passes = passes_of(stages)
        self.margin = MARGIN + fix_context(stages)
        channels = [s for s in stages if s.engine == "channels"]
        # The channel to see that it's in step by, when the two are changed: one that's still itself, the same way up.
        self.same = next(c for c, (of, gain) in enumerate(mixed(channels)) if of == c and gain > 0) if channels else None
        self.marks = sorted(marks or [], key=lambda m: m.start)
        self.clicks = 0                                  # repaired by declick, in the stretches cleaned
        self.marked = 0                                  # marked by hand and repaired, in them
        self._patches: dict[int, np.ndarray] = {}        # each marked click's window, repaired (by its start)
        self.hiss: HissCheck | None = None               # how dehiss went, on the stretch last cleaned
        self.reached: list[HissCheck] = []               # how dehiss went, on each stretch cleaned
        self._noise: list[list[Path]] | None = None      # each stretch's audio as each pass gets it
        self._noise_at: list[tuple[float, float]] = []   # and where the stretch is in those files
        self._learned: dict = {}                         # what dehiss learned from each (`Learned.memo`)

    def describe(self) -> str:
        return " → ".join([*(["clicks marked by hand (Leadertape)"] if self.marks else []),
                           *(s.describe() for group in self.passes for s in group)])

    def _marks_in(self, a: int, b: int) -> list[clicks.Marked]:
        """The marked clicks whose windows are in samples a..b of the recording."""
        return [m for m in self.marks if a <= m.start and m.end <= b]

    def span(self, start: float, end: float, *, refresh: bool = False) -> tuple[Path, float]:
        """start..end (s, in the recording) cleaned: a 32-bit float WAV that starts `offset` s into the recording
        (`margin` before `start`, or at 0). Returns (file, offset). Says how far it's got (events.progress)."""
        sr = self.info["sample_rate"]
        a = max(0, math.floor((start - self.margin) * sr))
        b = min(round(self.info["duration"] * sr), math.ceil((end + self.margin) * sr))
        marks = self._marks_in(a, b)
        key = self.key
        if marks:                       # (the marks in it, and how they're repaired, name it too)
            key += "-" + hashlib.sha256(json.dumps([clicks.MARK_VERSION, *map(asdict, marks)]).encode()).hexdigest()[:8]
        dest = self.workdir / f"clean-{key}-{a}-{b}.wav"
        counted = dest.with_suffix(".json")
        self.hiss = None
        if dest.exists() and counted.exists() and not refresh:
            kept = json.loads(counted.read_text())
            self.clicks += kept["clicks"]
            self.marked += kept.get("marked", 0)
            self.hiss = HissCheck(**kept["hiss"]) if kept.get("hiss") else None
            self._reached()
            events.progress(1.0)
            return dest, a / sr
        before, marked = self.clicks, self.marked
        self._chain(a / sr, b / sr, dest, self._gap_noise)
        lag = alignment_lag(self.src, dest, self.info, a / sr, (b - a) / sr, self.same)
        if lag:
            dest.unlink()
            raise LeadertapeError(f"the cleaned audio came out {lag} samples out of step with the original")
        counted.write_text(json.dumps({"clicks": self.clicks - before, "marked": self.marked - marked,
                                       "hiss": self.hiss and asdict(self.hiss)}))
        self._reached()
        return dest, a / sr

    def span_again(self, start: float, end: float) -> tuple[Path, float]:
        """`span` for a stretch that's counted already, by a make this one goes on with: not again."""
        was = self.clicks, self.marked, self.hiss, list(self.reached)
        try:
            return self.span(start, end)
        finally:
            self.clicks, self.marked, self.hiss, self.reached = was

    def _reached(self) -> None:
        if self.hiss:
            self.reached.append(self.hiss)

    def counted(self, clicks: int = 0, marked: int = 0) -> dict:
        """What was counted in the stretch last cleaned, `clicks` and `marked` before it: for `count`, in another make."""
        return {"clicks": self.clicks - clicks, "marked": self.marked - marked, "hiss": self.hiss and asdict(self.hiss)}

    def count(self, counted: dict) -> None:
        """A stretch cleaned before, by a make this one goes on with: it counts as if it had been cleaned here."""
        self.clicks += counted["clicks"]
        self.marked += counted["marked"]
        self.hiss = HissCheck(**counted["hiss"]) if counted["hiss"] else None
        self._reached()

    def note_clicks(self) -> None:
        """The report's notes on what was repaired: declick's clicks and the clicks marked by hand, and how far dehiss
        turned the hiss down."""
        by_hand = f"{self.marked} marked by hand"
        if any(g[0].engine == "targeted" for g in self.passes):
            self.notes.append(f"Declick repaired {self.clicks} click{'s' if self.clicks != 1 else ''} "
                              f"in the tracks it cleaned{f', and {by_hand}' if self.marks else ''}.")
        elif self.marks:
            self.notes.append(f"{self.marked} click{'s' if self.marked != 1 else ''} marked by hand "
                              f"{'were' if self.marked != 1 else 'was'} cleaned.")
        nr = next((s.params["nr"] for g in self.passes for s in g if s.engine == "hiss"), None)
        if nr is not None and self.reached:
            last = self.reached[-1]
            some = (f"{last.learned} of the {last.of} stretches of groove noise (the rest weren't plain hiss)"
                    if last.learned < last.of else
                    f"the {last.of} stretches of groove noise" if last.of > 1 else "the stretch of groove noise")
            self.notes.append(f"Dehiss learned the hiss from {some}, and turned it down "
                              f"{min(c.reached_db for c in self.reached):.1f} dB above 1 kHz ({nr:g} dB asked for).")

    def forget(self) -> None:
        """Remove the cleaned audio (1–2 GB of float audio for a whole record) and the gap's."""
        for f in [*self.workdir.glob("clean-*"), *self.workdir.glob("noise-*")]:
            f.unlink(missing_ok=True)
        self._noise = None

    def _chain(self, a: float, b: float, dest: Path, noise, keep: bool = False) -> list[Path]:
        """Clean a..b (s) of the recording into `dest`. `noise(i, inputs)` is the (file, (start, end)) to learn the
        noise from in pass i, given the files each pass so far was given. Returns those files, which are kept
        with `keep` (else removed as it goes), and leaves marked clicks alone: that's the gap's own cleaning."""
        parts = events.Parts(1 + len(self.passes))
        current = dest.with_name(f"{dest.stem}-in.wav")
        with parts.next():
            cut(self.src, a, b, current)
        info = audio.probe(current)
        sr = info["sample_rate"]
        marks = [] if keep else self._marks_in(round(a * sr), round(a * sr) + round(info["duration"] * sr))
        if marks:
            marked = current.with_name(f"{dest.stem}-marked.wav")
            self.marked += run_marked_pass(current, marked, info, round(a * sr), [(m, self._patch(m)) for m in marks])
            current.unlink()
            current = marked
        inputs: list[Path] = []
        for i in range(len(self.passes)):
            inputs.append(current)
            out = dest.with_name(f"{dest.stem}-{i}.wav")
            with parts.next():
                self._pass(i, current, out, info, lambda: noise(i, inputs), count=not keep,
                           at=round(a * info["sample_rate"]))
            if not keep:
                current.unlink()
            current = out
        current.replace(dest)
        return inputs

    def _patch(self, m: clicks.Marked) -> np.ndarray:
        """The marked click's window repaired, from the recording around it (once, then kept)."""
        if m.start not in self._patches:
            sr = self.info["sample_rate"]
            ctx = round(clicks.CONTEXT * sr)
            lo, hi = max(0, m.start - ctx), min(round(self.info["duration"] * sr), m.end + ctx)
            self._patches[m.start] = clicks.repair_marked(read_segment(self.src, lo / sr, hi / sr, self.info), sr, lo, m)
        return self._patches[m.start]

    def _gap_noise(self, i: int, inputs: list[Path]) -> "Learned":
        """Each stretch of groove noise as pass i gets it, cleaned by the passes before (once, then kept)."""
        if not self.map:
            return Learned([], [])
        if self._noise is None:
            self._noise = []
            for k, (g0, g1) in enumerate(self.map.stretches):
                a = max(0.0, g0 - self.margin)
                b = min(self.info["duration"], g1 + self.margin)
                at = (g0 - a, g1 - a)
                with events.reporting(None):                      # a few seconds each, within the first track's
                    self._noise.append(self._chain(a, b, self.workdir / f"noise-{self.key}-{k}.wav",
                                                   lambda j, own, at=at, g=(g0, g1): Learned([(own[j], at, g)], []),
                                                   keep=True))
                self._noise_at.append(at)
        return Learned([(files[i], at, g) for files, at, g in zip(self._noise, self._noise_at, self.map.stretches)],
                       self.map.sides, self._learned)

    def _pass(self, i: int, src: Path, dest: Path, info: dict, noise, count: bool, at: int = 0) -> None:
        """Pass i of the chain, src → dest, src starting at sample `at` of the recording. `noise()` gives what the
        noise reduction learns from."""
        group = self.passes[i]
        engine = group[0].engine
        if engine == "fir":
            run_fir_pass(src, dest, group, info)
        elif engine == "targeted":
            found = run_targeted_pass(src, dest, group[0], info, at)
            if count:
                self.clicks += found
        elif engine == "crackle":
            run_crackle_pass(src, dest, group[0], info)
        elif engine == "channels":
            run_channels_pass(src, dest, group, info)
        elif engine == "hum":
            run_hum_pass(src, dest, group[0], info, at)
        elif engine == "hiss":
            check = run_hiss_pass(src, dest, group[0], info, noise(), at)
            if count:
                self.hiss = check
        else:
            run_ffmpeg_pass(src, dest, group, info)


def run_targeted_pass(src: Path, dest: Path, stage: Stage, info: dict, at: int = 0) -> int:
    """Declick the whole file a chunk at a time, with clicks.CONTEXT either side, src starting at sample `at` of
    the recording (so it comes out as it would in one go, and as a preview of the same place does). Returns the
    count."""
    sr = info["sample_rate"]
    found = 0

    def process(x, lead, keep, start):
        nonlocal found
        y, spots = clicks.repair(x, sr, stage.params["k"], at + start)
        found += sum(1 for c in spots if lead <= c.start < lead + keep)
        return y[:, lead:lead + keep]

    try:
        run_chunked(src, dest, info, int(clicks.CONTEXT * sr), process)
    except LeadertapeError:
        raise LeadertapeError("ffmpeg couldn't write the declicked audio") from None
    return found


def run_marked_pass(src: Path, dest: Path, info: dict, at: int, patches: list[tuple[clicks.Marked, np.ndarray]]) -> int:
    """Put each marked click's repaired window (`patches`) in place, src starting at sample `at` of the recording.
    Returns how many."""
    def process(x, lead, keep, start):
        y = x[:, lead:lead + keep].copy()
        a = at + start + lead                   # the recording's sample at y[:, 0]
        for m, patch in patches:
            s, e = max(m.start, a), min(m.end, a + keep)
            if s < e:
                y[:, s - a:e - a] = patch[:, s - m.start:e - m.start]
        return y

    try:
        run_chunked(src, dest, info, 0, process)
    except LeadertapeError:
        raise LeadertapeError("ffmpeg couldn't write the audio with the marked clicks repaired") from None
    return len(patches)


def run_crackle_pass(src: Path, dest: Path, stage: Stage, info: dict) -> None:
    """Decrackle the whole file a chunk at a time (crackle.py), with 0.1 s of context either side: more than
    its AR blocks (20 ms), its onset test (20 ms before a sound, 10 ms after) and each repair need."""
    sr = info["sample_rate"]

    def process(x, lead, keep, _at):
        y, _ = crackle.repair(x, sr, stage.params["k"])
        return y[:, lead:lead + keep]

    try:
        run_chunked(src, dest, info, int(0.1 * sr), process)
    except LeadertapeError:
        raise LeadertapeError("ffmpeg couldn't write the decrackled audio") from None


@dataclass
class Learned:
    """What dehiss learns from: each stretch of groove noise as (the file it's in, where it is in that file (s),
    where it is in the recording (s)), and where the sides change (s)."""
    stretches: list[tuple[Path, tuple[float, float], tuple[float, float]]]
    sides: list[float]
    memo: dict = field(default_factory=dict)       # what's learned from each, kept for the next track


@dataclass
class HissCheck:
    """How dehiss went, for the report: how far it turned plain groove noise down (`reached_db`, the least over the
    stretches), the most it takes out of plain groove noise anywhere (`most`), and what it took out of the stretch
    it cleaned (`removed`); both as power above 1 kHz per sample."""
    reached_db: float
    most: float
    removed: float
    learned: int = 1        # how many stretches of groove noise it learned from...
    of: int = 1             # ...of how many there were (the rest weren't plain hiss)


MUSIC_WENT_DB = 1.5     # dehiss taking out this much more than plain groove noise gives anywhere: music went too.
                        # (What it takes out tops out about 2.4 dB over, from broadband sound a few dB over the
                        # hiss, which it partly takes for hiss: an ambient pad, a reverb's tail. Music well over the
                        # hiss, or under it, takes out less.)


def hiss_warning(check: HissCheck | None) -> str | None:
    """The report's warning for a track whose dehiss took out more than the hiss could have been, if it did."""
    if not check or check.most <= 0 or check.removed <= 0:
        return None
    over = 10 * math.log10(check.removed / check.most)
    if over < MUSIC_WENT_DB:
        return None
    return (f"dehiss took out {over:.1f} dB more above 1 kHz than this record's groove noise holds anywhere; it may "
            "be taking some music (listen to the removed file, or lower Hiss)")


def run_hiss_pass(src: Path, dest: Path, stage: Stage, info: dict, learned: Learned, at: int = 0) -> HissCheck:
    """Dehiss the whole file a chunk at a time (hiss.py), with hiss.CONTEXT either side, src starting at sample
    `at` of the recording, the hiss learned from each stretch of groove noise (as the passes before left it) and
    blended between them (`hiss.Blend`); from one, that one's. Returns how it went."""
    sr, nr = info["sample_rate"], stage.params["nr"]
    found, reached, most = [], [], 0.0
    for path, (r0, r1), (g0, g1) in learned.stretches:
        key = (str(path), r0, r1, nr)
        if key not in learned.memo:
            x = read_segment(path, r0 + 0.05, r1 - 0.05, info)
            p = hiss.profile(x, sr)
            down = taken = 0.0
            hisslike = False
            if p is not None:
                y = hiss.reduce(x, p, sr, nr)
                down, taken = hiss.reached(x, y, sr), hiss.above(x - y, sr)
                hisslike = down >= hiss.HISS_LIKE * nr and hiss.peak_db(p, sr) < hiss.SMOOTH_DB
            learned.memo[key] = p, down, taken, hisslike
        p, down, taken, hisslike = learned.memo[key]
        if p is not None and (not found or hisslike):                       # (the first is always learned from)
            found.append(((g0 + g1) / 2, p))
            reached.append(down)
            most = max(most, taken)
    if not found:
        raise LeadertapeError("there was no stretch of groove noise to learn the hiss from")
    noise = found[0][1] if len(found) == 1 else hiss.Blend(found, learned.sides, fallback=found[0][1])
    removed = []

    def process(x, lead, keep, start):
        y = hiss.reduce(x, noise, sr, nr, at + start)[:, lead:lead + keep]
        removed.append((hiss.above(x[:, lead:lead + keep] - y, sr), keep))
        return y

    try:                                          # (20 s chunks at 48 kHz, shorter above it: as much memory)
        run_chunked(src, dest, info, int(hiss.CONTEXT * sr), process, chunk=min(20.0, 20.0 * 48000 / sr))
    except LeadertapeError:
        raise LeadertapeError("ffmpeg couldn't write the dehissed audio") from None
    n = sum(k for _, k in removed)
    return HissCheck(min(reached) if reached else nr, most, sum(p * k for p, k in removed) / n if n else 0.0,
                     len(found), len(learned.stretches))


def read_segment(path: Path, start: float | None, end: float | None, info: dict) -> np.ndarray:
    """Float32 samples at the recording's rate and channel count, shape (channels, n)."""
    proc = subprocess.run(_reading(path, start, end, info), capture_output=True)
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't read {path.name}: {proc.stderr.decode(errors='replace')[-300:]}")
    return _samples(proc.stdout, info)


def _samples(raw: bytes, info: dict) -> np.ndarray:
    x, ch = np.frombuffer(raw, dtype=np.float32), info["channels"]
    return x[: len(x) // ch * ch].reshape(-1, ch).T


def _reading(path: Path, start: float | None, end: float | None, info: dict) -> list[str]:
    """The command that reads a file's samples to its output, as 32-bit floats."""
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{start:.6f}"]
    if end is not None:
        args += ["-to", f"{end:.6f}"]
    return [*args, "-i", str(path), "-ac", str(info["channels"]), "-ar", str(info["sample_rate"]), "-f", "f32le", "-"]


def alignment_lag(original: Path, cleaned: Path, info: dict, offset: float = 0.0, length: float | None = None,
                  channel: int | None = None) -> int:
    """How many samples the cleaned file is shifted from the original (0 when aligned). The cleaned file can be
    `length` s of it from `offset` s on. `channel`: the one to go by, when a fix changes the other against it.

    Phase-only correlation of the mid (the mean of the channels), above 500 Hz, away from the low end that
    derumble and mono bass take out. It can't see the side's timing: mono bass, the one step that filters the
    side on its own, leaves the mid exactly as it was, so its own tests check the side is in step."""
    lags = []
    for frac in (0.2, 0.5, 0.8):
        t = (info["duration"] if length is None else length) * frac
        a, b = read_segment(original, offset + t, offset + t + 4, info), read_segment(cleaned, t, t + 4, info)
        a, b = (a.mean(axis=0), b.mean(axis=0)) if channel is None else (a[channel], b[channel])
        n = min(len(a), len(b))
        if n < 1000 or np.abs(a[:n]).max() < 1e-3:
            continue
        cross = np.fft.rfft(b[:n], 2 * n) * np.conj(np.fft.rfft(a[:n], 2 * n))
        cross[: int(500 / info["sample_rate"] * 2 * n)] = 0
        c = np.fft.irfft(cross / (np.abs(cross) + 1e-12))
        k = int(np.argmax(c))
        lags.append(k if k < n else k - 2 * n)
    off = [l for l in lags if abs(l) > 1]
    return off[0] if off else 0


# --- what the cleanup took out ------------------------------------------------------------------------

REPAIR_DB = -45.0           # a removed burst louder than this (above 1 kHz) counts as a repair
FRAME = 0.002               # 2 ms frames for finding repairs and drum hits


def track_stats(original: Path, cleaned: Path, start: float, end: float, info: dict,
                removed_file: Path | None = None, offset: float = 0.0,
                fixed: tuple[Path, float] | None = None) -> TrackCleanStats:
    """Compare the cleaned track with the original, a chunk at a time; optionally save the difference. Every
    step leaves what it doesn't take out in step, so the difference is what was taken out. The cleaned file
    starts `offset` s into the original. `fixed`: with a fault of the setup fixed, the original with that alone (the
    file, and where it starts in the original), which the cleanup's figures are then against."""
    from scipy.signal import butter, sosfilt, welch

    sr, ch = info["sample_rate"], info["channels"]
    hp = butter(4, 1000, "highpass", fs=sr, output="sos")
    zi_r = zi_a = None
    sum_a = sum_r = 0.0
    psd_a = psd_b = None
    repairs = on_hits = 0
    prev_active = False
    hop = int(FRAME * sr)
    writer = None
    if removed_file is not None:
        removed_file.parent.mkdir(parents=True, exist_ok=True)
        writer = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
             "-i", "pipe:0", "-c:a", "pcm_s24le", str(removed_file)], stdin=subprocess.PIPE)
    try:
        t = start
        while t < end - 0.01:
            t1 = min(t + 20.0, end)
            a = read_segment(original, t, t1, info)
            b = read_segment(cleaned, t - offset, t1 - offset, info)
            n = min(a.shape[1], b.shape[1])
            a, b = a[:, :n].astype(np.float64), b[:, :n].astype(np.float64)
            r = a - b
            if writer:
                writer.stdin.write(r.T.astype(np.float32).tobytes())
            if fixed:
                a = read_segment(fixed[0], t - fixed[1], t1 - fixed[1], info)[:, :n].astype(np.float64)
                n = a.shape[1]
                b = b[:, :n]
                r = a - b
            sum_a += float((a ** 2).sum())
            sum_r += float((r ** 2).sum())
            if n >= 8192:
                _, pa = welch(a.mean(axis=0), sr, nperseg=8192)
                f, pb = welch(b.mean(axis=0), sr, nperseg=8192)
                psd_a = pa * n if psd_a is None else psd_a + pa * n
                psd_b = pb * n if psd_b is None else psd_b + pb * n
            # Repairs: frames where the removed signal above 1 kHz is loud.
            if zi_r is None:
                zi_r = np.zeros((hp.shape[0], 2, ch))
                zi_a = np.zeros((hp.shape[0], 2, ch))
            rh, zi_r = sosfilt(hp, r.T, axis=0, zi=zi_r)
            ah, zi_a = sosfilt(hp, a.T, axis=0, zi=zi_a)
            frames = n // hop
            if frames < 2:
                break
            r_pk = np.abs(rh[: frames * hop]).max(axis=1).reshape(frames, hop).max(axis=1)
            active = 20 * np.log10(r_pk + 1e-12) > REPAIR_DB
            starts = np.flatnonzero(active & ~np.concatenate([[prev_active], active[:-1]]))
            prev_active = bool(active[-1])
            # Drum hits: the high band jumps 9 dB above the previous 50 ms and stays within 6 dB of
            # that for 10 ms. A click is over in a millisecond or two, so it doesn't count.
            a_lv = 10 * np.log10((ah[: frames * hop] ** 2).mean(axis=1).reshape(frames, hop).mean(axis=1) + 1e-20)
            csum = np.concatenate([[0.0], np.cumsum(a_lv)])
            idx = np.arange(frames)
            lo = np.maximum(0, idx - 25)
            ref = np.where(idx > 0, (csum[idx] - csum[lo]) / np.maximum(idx - lo, 1), a_lv[0])
            ahead = np.lib.stride_tricks.sliding_window_view(np.concatenate([a_lv, np.full(5, -200.0)]), 6)[:, 1:]
            sustained = ahead.min(axis=1) >= a_lv - 6
            hits = np.flatnonzero((a_lv - ref > 9) & (a_lv > -45) & sustained)
            repairs += len(starts)
            if len(hits):
                near = np.abs(starts[:, None] - hits[None, :]).min(axis=1) <= 5 if len(starts) else np.array([])
                on_hits += int(np.sum(near))
            t = t1
    finally:
        if writer:
            try:
                writer.stdin.close()
            finally:
                writer.wait()
    if writer and writer.returncode:
        raise LeadertapeError("ffmpeg couldn't write the removed audio")

    def band(psd, lo, hi):
        sel = (f >= lo) & (f < min(hi, sr / 2 - 1))
        return 10 * np.log10(psd[sel].sum() + 1e-30)

    minutes = max((end - start) / 60, 1e-6)
    return TrackCleanStats(
        removed_db=round(10 * np.log10((sum_r + 1e-20) / (sum_a + 1e-20)), 1),
        repairs_per_min=round(repairs / minutes, 1),
        on_hits_pct=round(100 * on_hits / repairs, 0) if repairs else 0.0,
        hf_change_db=round(band(psd_b, 8000, 16000) - band(psd_a, 8000, 16000), 2) if psd_a is not None else 0.0,
        lf_change_db=round(band(psd_b, 40, 60) - band(psd_a, 40, 60), 2) if psd_a is not None else 0.0,
    )


def stat_warnings(s: TrackCleanStats) -> dict[str, str]:
    """What there is to say of a track's cleanup: what it's about → what to say of it."""
    out = {}
    if s.repairs_per_min > 30 and s.on_hits_pct > 50:
        out["hits"] = (f"{s.on_hits_pct:.0f}% of the {s.repairs_per_min:.0f} repairs a minute sit on drum hits; "
                       "the declick setting may be catching hats or claps (listen to the removed file)")
    if s.hf_change_db < -1.0:
        out["highs"] = f"8–16 kHz dropped {-s.hf_change_db:.1f} dB; the cleanup may be dulling the highs"
    if abs(s.lf_change_db) > 0.5:
        out["bass"] = f"40–60 Hz changed {s.lf_change_db:+.1f} dB; the kick and bass shouldn't change"
    return out


# --- loudness -----------------------------------------------------------------------------------------

LIMITER = "leadertape"           # what limits; "alimiter" only when it fails
def plan_gain(lufs: float, true_peak: float, spec: LoudSpec) -> tuple[float, bool, bool]:
    """(gain in dB, whether a limiter is needed, whether the gain-reduction cap stopped it short).

    Plain gain when the target fits under the ceiling; otherwise gain into a limiter, with at most
    max_gr_db of limiting. A track already above the target isn't turned down, unless it's over the ceiling.
    """
    needed = spec.target_lufs - lufs
    headroom = spec.ceiling_dbtp - true_peak
    if needed <= headroom:
        return (needed if needed > 0 else min(0.0, headroom)), False, False
    gain = min(needed, headroom + spec.max_gr_db)
    return gain, True, needed > headroom + spec.max_gr_db


def render_loud(src: Path, start: float, end: float, dest: Path, gain_db: float, ceiling: float, limiter: str) -> None:
    """One track with gain and a true-peak limiter, as a float WAV, as long as start..end and in step with it."""
    if limiter == "leadertape":
        from . import limiter as true_peak_limiter
        info = audio.probe(src)
        if end - start > true_peak_limiter.LONG_S:
            _limit_long(src, start, end, dest, info, gain_db, ceiling)
            return
        x = read_segment(src, start, end, info)
        events.checkpoint()
        y, _ = true_peak_limiter.limit(x, info["sample_rate"], ceiling, gain_db)
        events.checkpoint()
        audio.run_ffmpeg(["-v", "error", "-y", "-f", "f32le", "-ar", str(info["sample_rate"]), "-ac", str(y.shape[0]),
                          "-i", "pipe:0", "-c:a", "pcm_f32le", "-rf64", "auto", str(dest)],
                         input=np.ascontiguousarray(y.T).tobytes(), length=end - start)
    elif limiter == "alimiter":
        # alimiter checks sample peaks only, so it runs at 192 kHz to catch the peaks between samples
        # (resampled with soxr when ffmpeg has it: see audio.resampler).
        sr = audio.probe(src)["sample_rate"]
        audio.run_ffmpeg([
            "-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src), "-af",
            f"volume={gain_db:.3f}dB,aresample=192000:{audio.resampler()},"
            f"alimiter=limit={10 ** (ceiling / 20):.6f}:attack=5:release=100:level=false:latency=true,"
            f"aresample={sr}:{audio.resampler()}", "-c:a", "pcm_f32le", str(dest)], length=end - start)
    else:
        raise AssertionError(limiter)


def _limit_long(src: Path, start: float, end: float, dest: Path, info: dict, gain_db: float, ceiling: float) -> None:
    """`render_loud` with Leadertape's limiter, for what's too long to hold: read, limited and written a stretch at a time."""
    from . import limiter as true_peak_limiter
    sr, ch, done = info["sample_rate"], info["channels"], 0
    reader = subprocess.Popen(_reading(src, start, end, info), stdout=subprocess.PIPE)
    writer = subprocess.Popen(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
                               "-i", "pipe:0", *audio.FLOAT_WAV, str(dest)], stdin=subprocess.PIPE)
    try:
        for y in true_peak_limiter.limited(lambda n: _samples(reader.stdout.read(4 * ch * n), info), sr, ceiling, gain_db):
            writer.stdin.write(np.ascontiguousarray(y.T).tobytes())
            done += y.shape[1]
            events.progress(min(1.0, done / sr / (end - start)))
            events.checkpoint()
    except BaseException:
        reader.kill()
        writer.kill()
        raise
    finally:
        reader.stdout.close()
        with contextlib.suppress(BrokenPipeError):
            writer.stdin.close()
        ended = reader.wait(), writer.wait()
    if any(ended):
        raise LeadertapeError(f"ffmpeg couldn't {'read ' + src.name if ended[0] else 'write ' + dest.name}")


def plan_chain(spec: "CleanSpec | None", loud: "LoudSpec | None", offset: float, segments: list, sound: np.ndarray | None,
               notes: list[str]) -> tuple[list[Stage], tuple[float, float] | None, NoiseMap | None, list[str]]:
    """The cleanup stages, the noise-profile stretch and every stretch of groove noise (if a stage needs them) and
    the report's description of the cleanup and loudness settings. `offset` is the start point (s), and `sound` the
    level of what's heard (`track_edges.sound_db`), which only dehiss needs."""
    from ...inputs import format_time

    stages: list[Stage] = []
    gap, noise = None, None
    chain: list[str] = []
    if spec and spec.any:
        stages = plan(spec, notes)
        chain = [s.describe() for s in stages]
        if any(s.step == "dehiss" for s in stages):
            noise = noise_map(segments, offset, sound) if segments else None
            gap = noise.stretches[0] if noise else None
            if gap is None:
                stages = [without_gap(s) for s in stages]
                chain = [s.describe() for s in stages]
            more = len(noise.stretches) if noise else 0
            chain.append(f"noise profile learned from the groove noise ({more} stretches found), the longest "
                         f"{format_time(gap[0])}–{format_time(gap[1])}" if more > 1 else
                         f"noise profile learned from {format_time(gap[0])}–{format_time(gap[1])}" if gap else
                         "no clean gap between tracks, so noise reduction used ffmpeg's built-in vinyl noise profile, "
                         "at a level not measured on this record")
        if spec.declick == "marked":
            chain.append("clicks: only those marked by hand")
        if spec.tracks:
            chain.append("cleaned tracks: " + ", ".join(str(n) for n in sorted(spec.tracks)))
    if loud:
        chain.append(f"loudness: {loud.target_lufs:g} LUFS per track, true peak ≤ {loud.ceiling_dbtp:g} dBTP, "
                     f"at most {loud.max_gr_db:g} dB of limiting ({LIMITER_NAMES[LIMITER]} when limiting is needed)")
    return stages, gap, noise, chain
