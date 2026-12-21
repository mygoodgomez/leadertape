"""Optional cleanup of the recording before it's cut into tracks, and optional loudness per track.

Nothing here runs unless asked for. The repair steps run in the order declick → decrackle → derumble →
mono bass → dehiss, over a track at a time (`Cleaner`), so each track can be made as soon as it's cleaned.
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
- Dehiss uses ffmpeg (afftdn), with the noise's shape and level learned from a gap: afftdn learns the shape
  itself, but not the level, which Leadertape measures and gives it (`afftdn_noise_floor`).
No plugins are needed.
"""

import functools
import hashlib
import json
import math
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import LeadertapeError, audio, clicks, crackle, events

LEVELS = ("gentle", "normal", "strong")

# Starting points, to be checked on a genuinely dirty record by listening to the "(removed)" files.
# Declick's levels and decrackle's (how far above the music's unpredictable part) are in clicks.LEVELS and
# crackle.LEVELS.
DERUMBLE_HZ, DERUMBLE_ORDER = 20, 8                                # −3 dB at 20 Hz, 48 dB/octave below
MONO_BASS_HZ = (40.0, 300.0)                                       # where mono bass can start

PRESETS = {
    "light": {"derumble": True, "declick": "gentle"},
    "standard": {"derumble": True, "declick": "normal"},
    "heavy": {"derumble": True, "declick": "normal", "decrackle": "gentle", "dehiss": 8.0},
}


@dataclass
class CleanSpec:
    derumble: bool = False
    declick: str | None = None          # gentle | normal | strong | marked (only the clicks marked by hand)
    decrackle: str | None = None        # gentle | normal | strong
    dehiss: float | None = None         # dB of reduction, 3–12
    mono_bass: float | None = None      # Hz: below this, the side channel is removed
    tracks: set[int] | None = None      # positions in the recording (1 = first); None = all

    @property
    def any(self) -> bool:
        return bool(self.derumble or self.declick or self.decrackle or self.dehiss or self.mono_bass)


def check_mono_bass(hz: float | None) -> None:
    lo, hi = MONO_BASS_HZ
    if hz is not None and not lo <= hz <= hi:
        raise LeadertapeError(f"Mono bass takes {lo:g} to {hi:g} Hz.")


@dataclass
class EqSpec:
    """A tone control for every track, applied before loudness and limiting: a low shelf, a bell and a high
    shelf, each flat at 0 dB. They're ffmpeg's lowshelf and highshelf with a slope of 1 and its equalizer
    with a Q, which are the browser's lowshelf, highshelf and peaking filters (the RBJ cookbook's), so the
    page can play the EQ live."""
    low_shelf_hz: float = 100.0
    low_shelf_db: float = 0.0
    bell_hz: float = 3000.0
    bell_db: float = 0.0
    bell_q: float = 1.0
    high_shelf_hz: float = 6000.0
    high_shelf_db: float = 0.0

    def ffmpeg_filter(self) -> str:
        bands = []
        if self.low_shelf_db:
            bands.append(f"lowshelf=f={self.low_shelf_hz:.1f}:g={self.low_shelf_db:.2f}:t=s:w=1")
        if self.bell_db:
            bands.append(f"equalizer=f={self.bell_hz:.1f}:g={self.bell_db:.2f}:t=q:w={self.bell_q:.3f}")
        if self.high_shelf_db:
            bands.append(f"highshelf=f={self.high_shelf_hz:.1f}:g={self.high_shelf_db:.2f}:t=s:w=1")
        return ",".join(bands) or "anull"

    def describe(self) -> str:
        bands = []
        if self.low_shelf_db:
            bands.append(f"low shelf {self.low_shelf_db:+.1f} dB below {self.low_shelf_hz:.0f} Hz")
        if self.bell_db:
            bands.append(f"bell {self.bell_db:+.1f} dB at {hz_text(self.bell_hz)} (Q {self.bell_q:.1f})")
        if self.high_shelf_db:
            bands.append(f"high shelf {self.high_shelf_db:+.1f} dB above {self.high_shelf_hz / 1000:.1f} kHz")
        return "EQ: " + (", ".join(bands) or "flat")


def hz_text(hz: float) -> str:
    return f"{hz / 1000:.1f} kHz" if hz >= 1000 else f"{hz:.0f} Hz"


# Where each band can be, and how far it can cut or boost.
LOW_SHELF_HZ = (20.0, 500.0)
BELL_HZ = (100.0, 10000.0)
BELL_Q = (0.3, 4.0)              # wide to narrow
HIGH_SHELF_HZ = (1000.0, 16000.0)
EQ_DB = (-6.0, 4.0)


def float_filters(*filters: str) -> str:
    """Filters joined for ffmpeg's -af, run in floating point. ffmpeg filters work in the sample format they're
    given, and a 24-bit recording's is integer, which clips at full scale: in float, an EQ boost or a filter's
    overshoot goes over 0 dBFS instead, to be turned down later."""
    return ",".join(["aformat=sample_fmts=flt", *filters])


def apply_eq(src: Path, start: float, end: float, dest: Path, eq: EqSpec) -> None:
    """src from start to end with the EQ, as a float WAV."""
    audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src),
                      "-af", float_filters(eq.ffmpeg_filter()), "-c:a", "pcm_f32le", str(dest)], length=end - start)


@dataclass
class LoudSpec:
    target_lufs: float = -9.5
    ceiling_dbtp: float = -1.0
    max_gr_db: float = 4.0


@dataclass
class Stage:
    step: str                           # declick | decrackle | derumble | mono_bass | dehiss
    engine: str                         # targeted (declick) | crackle | fir (derumble, mono bass) | ffmpeg
    params: dict = field(default_factory=dict)

    def describe(self) -> str:
        p = ", ".join(f"{k} {v}" for k, v in self.params.items())
        engine = "ffmpeg" if self.engine == "ffmpeg" else "Leadertape"
        return f"{self.step.replace('_', ' ')} ({engine}{': ' + p if p else ''})"


def plan(spec: CleanSpec, notes: list[str]) -> list[Stage]:
    """The stages to run, in order. (`notes` is for anything about them the report should say.)"""
    stages: list[Stage] = []
    if spec.declick in clicks.LEVELS:             # ("marked": only the clicks marked by hand, which aren't a stage)
        stages.append(Stage("declick", "targeted", {"k": clicks.LEVELS[spec.declick]}))
    dehiss_db = float(np.clip(spec.dehiss, 3, 12)) if spec.dehiss else None
    if spec.decrackle:
        stages.append(Stage("decrackle", "crackle", {"k": crackle.LEVELS[spec.decrackle]}))
    if spec.derumble:
        stages.append(Stage("derumble", "fir", {"cutoff_hz": DERUMBLE_HZ, "order": DERUMBLE_ORDER}))
    if spec.mono_bass:
        stages.append(Stage("mono_bass", "fir", {"below_hz": spec.mono_bass}))
    if dehiss_db:
        stages.append(Stage("dehiss", "ffmpeg", {"nr": dehiss_db, "gs": 8}))
    return stages


def chain_key(stages: list[Stage], gap: tuple[float, float] | None) -> str:
    """Names the cleaned file: changes with the chain, its settings, the noise gap and the detectors' versions."""
    data = []
    for s in stages:
        d = asdict(s)
        if s.step == "declick":
            d["detector"] = clicks.VERSION
        if s.step == "decrackle":
            d["detector"] = crackle.VERSION
        if s.step == "dehiss":
            d["version"] = HISS_VERSION
        data.append(d)
    data.append(gap)
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:12]


# --- ffmpeg stages ------------------------------------------------------------------------------------

HISS_VERSION = 2              # how dehiss runs (2: given the hiss's level): cleaned audio made before is made again
HISS_AT_DB = -50.0            # the hiss is turned to this level for afftdn (its own default), and back after...
HISS_MARGIN_DB = 3.0          # ...with the noise floor set this far above it: at the floor exactly, afftdn falls
                              # short of the dB asked for (6.5 of 8 on plain noise); a starting point, set by ear


def ffmpeg_filter(stage: Stage, hiss_db: float | None = None) -> str:
    """The stage as ffmpeg filters. Dehiss is given the hiss's level, `hiss_db` (`afftdn_noise_floor`), when it's
    known: the audio is turned up or down so the hiss sits at HISS_AT_DB, afftdn's noise floor is set there (plus
    HISS_MARGIN_DB), and the audio is turned back by as much. afftdn learns only the noise's shape and keeps its
    floor at −50 dB whatever the record, so without this, a quiet record's music is taken for hiss and a noisy
    record's hiss is left. Turning the audio, not the floor, keeps the floor in afftdn's range (−80 to −20 dB)
    and makes the filter act alike on every rip; the chain runs in float, so nothing clips in between."""
    p = stage.params
    if stage.step == "dehiss":
        denoise = f"afftdn=nt=v:nr={p['nr']}:gs={p['gs']}:tn=0"
        if hiss_db is None:
            return denoise
        gain = HISS_AT_DB - hiss_db
        return (f"volume={gain:.3f}dB:precision=float,{denoise}:nf={HISS_AT_DB + HISS_MARGIN_DB:g},"
                f"volume={-gain:.3f}dB:precision=float")
    raise AssertionError(stage.step)


def afftdn_bands(sr: int) -> tuple[int, int, np.ndarray, list[int]]:
    """afftdn's frames at `sr`, as af_afftdn.c sets them up: (hop, window length, the window, and the FFT bins
    that bound its 15 noise bands)."""
    hop = sr // 80                                           # sample_advance
    win = 3 * hop                                            # window_length
    nfft = 1 << int(win).bit_length()                        # fft_length2
    window = np.sqrt(8.0 / (9.0 * nfft)) * np.sin(np.arange(win) * np.pi / win) ** 2
    centre = [80]
    for _ in range(14):                                      # the band centres, rounded as config_input() does
        c = round(1.5 * centre[-1] + 5.0)
        if c < 1000:
            c = 10 * (c // 10)
        elif c < 5000:
            c = 50 * ((c + 20) // 50)
        elif c < 15000:
            c = 100 * ((c + 45) // 100)
        else:
            c = 1000 * ((c + 495) // 1000)
        centre.append(c)
    hz = [c / 1.224745 for c in centre] + [centre[-1] * 1.224745]
    edges = [min(nfft, nfft * min(round(h), sr // 2) // sr) for h in hz]
    return hop, win, window, edges


def afftdn_noise_floor(noise: np.ndarray, sr: int) -> float | None:
    """The noise floor (dB, as afftdn's `nf` counts it) of `noise`, (channels, n): the mean of the 15 band levels
    afftdn measures when it learns a noise, which af_afftdn.c's set_noise_profile() subtracts, keeping only the
    shape. afftdn has one floor for every channel, so it's the mean over them. None for too little audio, or
    digital silence."""
    hop, win, window, edges = afftdn_bands(sr)
    if noise.shape[1] < win + 4 * hop:
        return None
    nfft = 1 << int(win).bit_length()
    floor = (1 << 48) * np.exp(-23.025558369790467) * 0.5 * (window ** 2).sum()
    levels = []
    for x in noise:
        frames = np.lib.stride_tricks.sliding_window_view(x.astype(np.float64), win)[::hop] * window * (1 << 23)
        power = (np.abs(np.fft.rfft(frames, nfft, axis=1)) ** 2).mean(axis=0)
        bands = np.array([power[edges[i]:max(edges[i] + 1, edges[i + 1])].mean() for i in range(15)])
        if not np.all(bands > 0):
            return None
        levels.append(np.mean(10 * np.log10(bands / floor) - 100))
    return float(np.mean(levels))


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


def run_ffmpeg_pass(src: Path, dest: Path, stages: list[Stage], gap: tuple[float, float] | None, info: dict,
                    gap_src: Path | None = None) -> None:
    """One ffmpeg run over the whole file. If it reduces noise, the noise profile is learned from `gap`
    (a stretch of surface noise between tracks, in `gap_src`, by default `src`), which is played first
    and then cut off again."""
    sr = info["sample_rate"]
    src, dest = src.resolve(), dest.resolve()           # ffmpeg runs in dest's folder
    gap_src = (gap_src or src).resolve()
    nr_at = next((i for i, s in enumerate(stages) if s.step == "dehiss"), None)
    hiss_db = None
    if nr_at is not None and gap:                         # the hiss's level, over what afftdn learns from (below)
        hiss_db = afftdn_noise_floor(read_segment(gap_src, gap[0] + 0.05, gap[1] - 0.05, info), sr)
    filters = [ffmpeg_filter(s, hiss_db if s.step == "dehiss" else None) for s in stages]
    out = ["-c:a", "pcm_f32le", "-rf64", "auto", dest.name]
    if nr_at is None:
        args = ["-i", str(src), "-af", float_filters(*filters), *out]
    else:
        delay = afftdn_delay(sr)
        before, denoise, after = filters[:nr_at], filters[nr_at], filters[nr_at + 1:]
        if gap:
            g0, g1 = gap
            gap_samples = int((g1 - g0) * sr)
            commands = dest.with_suffix(".cmds")
            commands.write_text(f"0.05 afftdn sn start;\n{(g1 - g0) - 0.05:.3f} afftdn sn stop;\n")
            head = (f"[0:a]atrim=end_sample={gap_samples},asetpts=PTS-STARTPTS[gap];"
                    f"[gap][1:a]concat=n=2:v=0:a=1,")
            learn = [f"asendcmd=f={commands.name}"]
            inputs = ["-ss", f"{g0:.6f}", "-t", f"{g1 - g0 + 0.5:.6f}", "-i", str(gap_src), "-i", str(src)]
        else:
            gap_samples, head, learn, inputs = 0, "[0:a]", [], ["-i", str(src)]
        graph = head + float_filters(f"apad=pad_len={delay}", *before, *learn, denoise, *after,
                                     f"atrim=start_sample={gap_samples + delay}", "asetpts=PTS-STARTPTS") + "[out]"
        args = [*inputs, "-filter_complex", graph, "-map", "[out]", *out]
    try:
        audio.run_ffmpeg(["-v", "error", "-y", *args], cwd=dest.parent, length=info["duration"])
    finally:
        dest.with_suffix(".cmds").unlink(missing_ok=True)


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

def find_gap(segments: list, offset: float, db: np.ndarray) -> tuple[float, float] | None:
    """The longest stretch of plain surface noise (s, in the recording), if any: between tracks, or in
    the lead-in groove before the first track or the run-out after the last."""
    from scipy.ndimage import median_filter

    fps = audio.FPS
    med = median_filter(db, size=fps // 4, mode="nearest")

    def stretch(edge: int, step: int) -> int:
        """From `edge`, walk away from the music while the level stays near the noise beside it."""
        ref_lo, ref_hi = sorted((edge, edge + step * fps // 2))
        ref = float(np.median(med[max(0, ref_lo):max(0, min(len(med), ref_hi))] if ref_hi > ref_lo else [-200]))
        i = edge
        while 0 <= i + step < len(med) and abs(med[i + step] - ref) < 8:
            i += step
        return i

    best = None
    spans = []
    lead_end = int((segments[0].music_start - 0.15) * fps)
    if lead_end > fps:                                 # lead-in: back to just after the needle drop
        spans.append((stretch(lead_end, -1) / fps + 0.3, lead_end / fps))
    spans += [(a.music_end + 0.15, b.music_start - 0.15) for a, b in zip(segments, segments[1:])]
    out_start = int((segments[-1].music_end + 0.3) * fps)
    if out_start < len(med) - fps:                     # run-out: up to just before the needle lift
        spans.append((out_start / fps, stretch(out_start, 1) / fps - 0.3))
    for g0, g1 in spans:
        if g1 - g0 < 0.5:
            continue
        lv = db[int(g0 * audio.FPS):int(g1 * audio.FPS)]
        if not len(lv) or np.median(lv) < -95:       # digital silence or interface noise, not the record
            continue
        if lv.max() - np.median(lv) > 15:           # a click or a tail of music: not a clean profile
            continue
        if best is None or g1 - g0 > best[1] - best[0]:
            best = (g0, g1)
    if best is None:
        return None
    g0, g1 = best
    g1 = min(g1, g0 + 10.0)                          # 10 s of noise is plenty
    return round(g0 + offset, 3), round(g1 + offset, 3)


MARGIN = 2.0     # (s) cleaned either side of a stretch, then left out: more than any pass needs at an edge
                 # (derumble's and mono bass's filters, one FIR a channel together, reach 0.5 s each way,
                 # declick 0.3 s (clicks.CONTEXT), decrackle 0.1 s)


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
    cleaned with MARGIN either side, so it comes out as it would from cleaning the whole recording.

    Clicks marked by hand (`marks`) are repaired first, on the recording as it is (clicks.repair_marked). They're
    not part of the chain's key, so marking one makes only the stretches it's in again, and the gap is cleaned
    without them, so what's learned from it doesn't change.

    The noise reduction (afftdn) learns the noise from the gap (`find_gap`) as the earlier passes leave it, as
    it did when the whole recording was cleaned in one go: the gap goes through those passes first, once.
    Cleaned stretches stay in `workdir` (named by the chain and where they are), so a make that was stopped
    picks up where it left off: `forget` removes them."""

    def __init__(self, src: Path, workdir: Path, stages: list[Stage], gap: tuple[float, float] | None,
                 notes: list[str], marks: list[clicks.Marked] | None = None):
        self.src, self.workdir, self.gap, self.notes = src, workdir, gap, notes
        self.info = audio.probe(src)
        self.key = chain_key(stages, gap)
        self.passes = passes_of(stages)
        self.marks = sorted(marks or [], key=lambda m: m.start)
        self.clicks = 0                                  # repaired by declick, in the stretches cleaned
        self.marked = 0                                  # marked by hand and repaired, in them
        self._patches: dict[int, np.ndarray] = {}        # each marked click's window, repaired (by its start)
        self._noise: list[Path] | None = None            # the gap's audio as each pass gets it
        self._noise_at: tuple[float, float] | None = None

    def describe(self) -> str:
        return " → ".join([*(["clicks marked by hand (Leadertape)"] if self.marks else []),
                           *(s.describe() for group in self.passes for s in group)])

    def _marks_in(self, a: int, b: int) -> list[clicks.Marked]:
        """The marked clicks whose windows are in samples a..b of the recording."""
        return [m for m in self.marks if a <= m.start and m.end <= b]

    def span(self, start: float, end: float, *, refresh: bool = False) -> tuple[Path, float]:
        """start..end (s, in the recording) cleaned: a 32-bit float WAV that starts `offset` s into the recording
        (MARGIN before `start`, or at 0). Returns (file, offset). Says how far it's got (events.progress)."""
        sr = self.info["sample_rate"]
        a = max(0, math.floor((start - MARGIN) * sr))
        b = min(round(self.info["duration"] * sr), math.ceil((end + MARGIN) * sr))
        marks = self._marks_in(a, b)
        key = self.key
        if marks:                       # (the marks in it, and how they're repaired, name it too)
            key += "-" + hashlib.sha256(json.dumps([clicks.MARK_VERSION, *map(asdict, marks)]).encode()).hexdigest()[:8]
        dest = self.workdir / f"clean-{key}-{a}-{b}.wav"
        counted = dest.with_suffix(".json")
        if dest.exists() and counted.exists() and not refresh:
            done = json.loads(counted.read_text())
            self.clicks += done["clicks"]
            self.marked += done.get("marked", 0)
            events.progress(1.0)
            return dest, a / sr
        before, marked = self.clicks, self.marked
        self._chain(a / sr, b / sr, dest, self._gap_noise)
        lag = alignment_lag(self.src, dest, self.info, a / sr, (b - a) / sr)
        if lag:
            dest.unlink()
            raise LeadertapeError(f"the cleaned audio came out {lag} samples out of step with the original")
        counted.write_text(json.dumps({"clicks": self.clicks - before, "marked": self.marked - marked}))
        return dest, a / sr

    def note_clicks(self) -> None:
        by_hand = f"{self.marked} marked by hand"
        if any(g[0].engine == "targeted" for g in self.passes):
            self.notes.append(f"Declick repaired {self.clicks} click{'s' if self.clicks != 1 else ''} "
                              f"in the tracks it cleaned{f', and {by_hand}' if self.marks else ''}.")
        elif self.marks:
            self.notes.append(f"{self.marked} click{'s' if self.marked != 1 else ''} marked by hand "
                              f"{'were' if self.marked != 1 else 'was'} cleaned.")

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

    def _gap_noise(self, i: int, inputs: list[Path]) -> tuple[Path, tuple[float, float]] | tuple[None, None]:
        """The gap as pass i gets it, cleaned by the passes before (once, then kept), and where it is in that file."""
        if not self.gap:
            return None, None
        if self._noise is None:
            g0, g1 = self.gap
            a = max(0.0, g0 - MARGIN)
            b = min(self.info["duration"], g1 + 0.5 + MARGIN)   # run_ffmpeg_pass reads half a second past the gap
            at = (g0 - a, g1 - a)
            with events.reporting(None):                          # a few seconds, within the first track's cleaning
                self._noise = self._chain(a, b, self.workdir / f"noise-{self.key}.wav",
                                          lambda j, own: (own[j], at), keep=True)
            self._noise_at = at
        return self._noise[i], self._noise_at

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
        else:
            learns = any(s.step == "dehiss" for s in group)
            gap_src, gap = noise() if learns else (None, None)
            run_ffmpeg_pass(src, dest, group, gap, info, gap_src=gap_src)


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


def read_segment(path: Path, start: float | None, end: float | None, info: dict) -> np.ndarray:
    """Float32 samples at the recording's rate and channel count, shape (channels, n)."""
    ch, sr = info["channels"], info["sample_rate"]
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{start:.6f}"]
    if end is not None:
        args += ["-to", f"{end:.6f}"]
    args += ["-i", str(path)]
    args += ["-ac", str(ch), "-ar", str(sr), "-f", "f32le", "-"]
    proc = subprocess.run(args, capture_output=True)
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't read {path.name}: {proc.stderr.decode(errors='replace')[-300:]}")
    x = np.frombuffer(proc.stdout, dtype=np.float32)
    return x[: len(x) // ch * ch].reshape(-1, ch).T


def alignment_lag(original: Path, cleaned: Path, info: dict, offset: float = 0.0, length: float | None = None) -> int:
    """How many samples the cleaned file is shifted from the original (0 when aligned). The cleaned file can be
    `length` s of it from `offset` s on.

    Phase-only correlation of the mid (the mean of the channels), above 500 Hz, away from the low end that
    derumble and mono bass take out. It can't see the side's timing: mono bass, the one step that filters the
    side on its own, leaves the mid exactly as it was, so its own tests check the side is in step."""
    lags = []
    for frac in (0.2, 0.5, 0.8):
        t = (info["duration"] if length is None else length) * frac
        a = read_segment(original, offset + t, offset + t + 4, info).mean(axis=0)
        b = read_segment(cleaned, t, t + 4, info).mean(axis=0)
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

@dataclass
class TrackCleanStats:
    removed_db: float       # level of what was taken out, relative to the track (dB)
    repairs_per_min: float  # short bursts taken out above 1 kHz: mostly clicks and crackle
    on_hits_pct: float      # share of those bursts that sit on a drum hit (rough)
    hf_change_db: float     # change in 8–16 kHz energy
    lf_change_db: float     # change in 40–60 Hz energy


REPAIR_DB = -45.0           # a removed burst louder than this (above 1 kHz) counts as a repair
FRAME = 0.002               # 2 ms frames for finding repairs and drum hits


def track_stats(original: Path, cleaned: Path, start: float, end: float, info: dict,
                removed_file: Path | None = None, offset: float = 0.0) -> TrackCleanStats:
    """Compare the cleaned track with the original, a chunk at a time; optionally save the difference. Every
    step leaves what it doesn't take out in step, so the difference is what was taken out. The cleaned file
    starts `offset` s into the original."""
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
            writer.stdin.close()
            writer.wait()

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


def stat_warnings(s: TrackCleanStats) -> list[str]:
    out = []
    if s.repairs_per_min > 30 and s.on_hits_pct > 50:
        out.append(f"{s.on_hits_pct:.0f}% of the {s.repairs_per_min:.0f} repairs a minute sit on drum hits; "
                   "the declick setting may be catching hats or claps (listen to the removed file)")
    if s.hf_change_db < -1.0:
        out.append(f"8–16 kHz dropped {-s.hf_change_db:.1f} dB; the cleanup may be dulling the highs")
    if abs(s.lf_change_db) > 0.5:
        out.append(f"40–60 Hz changed {s.lf_change_db:+.1f} dB; the kick and bass shouldn't change")
    return out


# --- loudness -----------------------------------------------------------------------------------------

LIMITER = "leadertape"           # what limits; "alimiter" only when it fails
LIMITER_NAMES = {"leadertape": "Leadertape's true-peak limiter", "alimiter": "ffmpeg alimiter",
                 "vinylrip": "Leadertape's true-peak limiter"}      # the same, in plans from before the app's new name


def limiter_name(limiter: str) -> str:
    """A limiter's name, as a report gives it: as a plan saved it, if it's one Leadertape no longer knows."""
    return LIMITER_NAMES.get(limiter, limiter)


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


def plan_chain(spec: "CleanSpec | None", loud: "LoudSpec | None", offset: float, segments: list, db: np.ndarray,
               notes: list[str]) -> tuple[list[Stage], tuple[float, float] | None, list[str]]:
    """The cleanup stages, the noise-profile stretch (if a stage needs one) and the report's description of
    the cleanup and loudness settings. `offset` is the start point (s)."""
    from .inputs import format_time

    stages: list[Stage] = []
    gap = None
    chain: list[str] = []
    if spec and spec.any:
        stages = plan(spec, notes)
        chain = [s.describe() for s in stages]
        if any(s.step == "dehiss" for s in stages):
            gap = find_gap(segments, offset, db)
            chain.append(f"noise profile learned from {format_time(gap[0])}–{format_time(gap[1])}" if gap else
                         "no clean gap between tracks, so noise reduction used ffmpeg's built-in vinyl noise profile, "
                         "at a level not measured on this record")
        if spec.declick == "marked":
            chain.append("clicks: only those marked by hand")
        if spec.tracks:
            chain.append("cleaned tracks: " + ", ".join(str(n) for n in sorted(spec.tracks)))
    if loud:
        chain.append(f"loudness: {loud.target_lufs:g} LUFS per track, true peak ≤ {loud.ceiling_dbtp:g} dBTP, "
                     f"at most {loud.max_gr_db:g} dB of limiting ({LIMITER_NAMES[LIMITER]} when limiting is needed)")
    return stages, gap, chain
