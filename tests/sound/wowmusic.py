"""Synthetic sides for the wow tests: dance music (a kick, hats, a short bass, detuned pads, a lead with vibrato,
surface noise and clicks) played from a record that may be off-centre. Everything tonal is made at the record's own
time, read through the wow (`Wow.record_time`), so the pitch moves exactly as an off-centre record moves it; the
noise and the drums' hits don't need it."""

import math
from dataclasses import dataclass

import numpy as np

LAP = {"33⅓": (100 / 3) / 60, "45": 0.75}


@dataclass
class Wow:
    """A record `offset` mm off-centre, at `rpm` on a deck running `speed` (1.003 is 0.3% fast), its grooves going
    from `r0` mm at the side's start to `r1` at its end; `phase` (degrees) where the first turn starts. The speed
    swings by ±offset/r, deeper towards the label, plus a little of its 2nd harmonic (`second`, as a share)."""
    offset: float = 0.0
    rpm: str = "33⅓"
    speed: float = 1.0
    r0: float = 100.0
    r1: float = 65.0
    phase: float = 40.0
    second: float = 0.1

    @property
    def lap_hz(self) -> float:
        return LAP[self.rpm] * self.speed

    def depth(self, u):
        """± fraction at the place u (0–1) in the side."""
        return self.offset / (self.r0 + (self.r1 - self.r0) * np.asarray(u))

    def d(self, t, length):
        """The speed's swing (a fraction) at time t (s) in a side `length` s long."""
        u = np.clip(t / length, 0, 1)
        theta = 2 * np.pi * self.lap_hz * t
        ph = math.radians(self.phase)
        return self.depth(u) * (np.cos(theta - ph) + self.second * np.cos(2 * theta - 2 * ph + 1.0))

    def record_time(self, n, sr, length=None):
        """The record's time (s) under the needle at each of n samples of the recording."""
        length = length or n / sr
        t = np.arange(n) / sr
        return self.speed * t + np.cumsum(self.d(t, length)) / sr


def tone(tau, f, level=1.0, phase=0.0):
    return level * np.sin(2 * np.pi * f * tau + phase)


def note_hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def side(secs, sr=8000, wow=Wow(), bpm=126.0, seed=1, start_offset=0.0, length=None, pads=True, drums=True,
         bare=None, lfo=0.0, lead=True, noise=True, bass=True):
    """`secs` of music at `sr`, through `wow`. `bare`: (from, to) s with no pads or lead (drums and a short bass
    only). `lfo`: a pitch wobble on the pads, in cents, once a bar. `start_offset`: where in the side (s) this
    starts, and `length` the side's whole length, so a track can be made as part of a longer side."""
    rng = np.random.default_rng(seed)
    n = int(secs * sr)
    length = length or secs
    t_rec = start_offset + np.arange(n) / sr
    full = wow.record_time(int((start_offset + secs) * sr) + 1, sr, length)
    tau = full[int(start_offset * sr):int(start_offset * sr) + n] if len(full) >= n else t_rec
    x = np.zeros(n)
    beat = 60.0 / bpm
    bar = 4 * beat
    in_bare = np.zeros(n, bool) if bare is None else (tau >= bare[0]) & (tau < bare[1])
    if pads:
        chords = [[57, 60, 64], [53, 57, 60], [55, 59, 62], [52, 55, 59]]
        bend = lfo / 1200 * np.log(2) * np.sin(2 * np.pi * tau / bar)     # cents → a share of the frequency
        bars = (tau // (2 * bar)).astype(int)
        bent = 2 * np.pi * np.cumsum(bend) / sr
        for c in range(4):
            on = (bars % 4 == c) & ~in_bare
            if not on.any():
                continue
            env = np.convolve(on.astype(float), np.ones(int(0.05 * sr)) / int(0.05 * sr), mode="same")
            idx = np.flatnonzero(env > 0)
            e, ta, bb = env[idx], tau[idx], bent[idx]
            for m in chords[c]:
                for det in (-6, 0, 7):
                    f = note_hz(m) * 2 ** (det / 1200)
                    ph = rng.uniform(0, 2 * np.pi)
                    for h in range(1, 7):
                        if f * h > sr / 2 - 200:
                            break
                        x[idx] += e * 0.03 / h * np.sin(h * (2 * np.pi * f * ta + f * bb + ph))
    if lead:
        on = ((tau // (8 * bar)) % 2 == 1) & ~in_bare
        vib = 0.012 * np.sin(2 * np.pi * 5.5 * tau)
        f = note_hz(72)
        phase = 2 * np.pi * f * tau + 2 * np.pi * f * np.cumsum(vib) / sr
        for h in (1, 2, 3):
            x += on * 0.04 / h * np.sin(h * phase)
    if bass:
        step = beat / 4
        k = (tau // step).astype(int)
        frac = tau - k * step
        env = np.exp(-frac / 0.05) * (k % 4 != 0)
        notes = np.array([45, 45, 48, 43])[(k // 16) % 4]
        f = note_hz(notes)
        x += env * 0.12 * np.sin(2 * np.pi * f * frac)
    if drums:
        kb = (tau // beat).astype(int)
        frac = tau - kb * beat
        sweep = 50 + 70 * np.exp(-frac / 0.03)
        x += 0.5 * np.exp(-frac / 0.12) * np.sin(2 * np.pi * np.cumsum(sweep) / sr)
        hat = rng.normal(0, 1, n)
        hat = hat - np.convolve(hat, np.ones(4) / 4, mode="same")
        off = tau - (np.floor(tau / beat - 0.5) + 0.5) * beat
        x += 0.08 * np.exp(-off / 0.02) * hat
    if noise:
        x += rng.normal(0, 0.002, n)
        for at in rng.integers(0, n - 10, int(secs * 2)):
            x[at:at + 3] += rng.choice([-1, 1]) * 0.2
    return x.astype(np.float32)


def tone_3150(n, sr, wow, length=None, f=3150.0):
    """A 3150 Hz test tone through the same wow, as IEC 60386 measures wow."""
    return np.sin(2 * np.pi * f * wow.record_time(n, sr, length)).astype(np.float32)


def tone_wow(x, sr, f=3150.0, skip=1.0):
    """The tone's speed swing: its peak deviation from its median frequency (a fraction), from its phase."""
    from scipy.signal import hilbert
    z = hilbert(x.astype(np.float64))
    inst = np.diff(np.unwrap(np.angle(z))) * sr / (2 * np.pi)
    k = int(0.05 * sr)
    smooth = np.convolve(inst, np.ones(k) / k, mode="valid")
    s = int(skip * sr)
    smooth = smooth[s:len(smooth) - s]
    return float(np.max(np.abs(smooth / np.median(smooth) - 1)))


def side_of_tracks(wow, sr, tracks, gap=3.0, lead=2.0, tail=4.0, lfo=0.0, seed=0, **kw):
    """A side: groove noise, then each (seconds, bpm) track with `gap` s of groove between, then the run-out; all
    through `wow`, its turns counted from the side's start. Returns (audio, each track's (start, end) s in it)."""
    rng = np.random.default_rng(seed)
    groove = lambda secs: rng.normal(0, 0.002, int(secs * sr)).astype(np.float32)
    length = lead + sum(s for s, _ in tracks) + gap * (len(tracks) - 1) + tail
    parts, spans, at = [groove(lead)], [], lead
    for i, (secs, bpm) in enumerate(tracks):
        if i:
            parts.append(groove(gap))
            at += gap
        parts.append(side(secs, sr, wow, bpm=bpm, seed=seed * 10 + i + 1, start_offset=at, length=length, lfo=lfo, **kw))
        spans.append((at, at + secs))
        at += secs
    parts.append(groove(tail))
    return np.concatenate(parts), spans


def write_recording(path, sides, sr=16000, needle_up=6.0):
    """A stereo recording of `sides` (each audio from `side_of_tracks`), the needle up (the interface's noise)
    between them, as 24-bit WAV or AIFF by its name. Returns where each side starts in it (s)."""
    import subprocess
    quiet = lambda secs: np.random.default_rng(9).normal(0, 1e-5, int(secs * sr)).astype(np.float32)
    parts, starts, at = [quiet(1.0)], [], 1.0
    for i, x in enumerate(sides):
        if i:
            parts.append(quiet(needle_up))
            at += needle_up
        starts.append(at)
        parts.append(x)
        at += len(x) / sr
    parts.append(quiet(1.0))
    x = np.concatenate(parts)
    codec = "pcm_s24be" if str(path).endswith((".aif", ".aiff")) else "pcm_s24le"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", codec, str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return starts
