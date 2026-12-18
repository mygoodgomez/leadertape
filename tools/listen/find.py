"""Find where two variants of a recording differ most, as windows ready for a session file.

    python tools/listen/find.py SESSION.json --b branch [--a main] [--recording KEY] [--from S] [--to S]
                                [--count 8] [--length 15] [--above HZ] [--below HZ] [--relative] [--add]

Both variants (by name, from the session; --a is "original" unless given) process the recording, or --from..--to of
it, a chunk at a time, and the difference between them (a minus b, sample by sample) is measured in short frames.
The windows are the --count stretches, --length s long and not overlapping, where that difference is loudest:
as a level (dBFS RMS), or with --relative, relative to the music's level in --a (so a change in quiet music counts
as much as one in loud; stretches with the music below -50 dBFS are left out then). --above and --below measure it in
a band only: above 4000 Hz for crackle and hiss, below 300 Hz for rumble and mono bass.

The windows are printed as JSON (with each one's levels in its note), or with --add, added to the session's windows.
"""

import argparse
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from listening import ListenError, Recording, Renderer, Variant, load_session, probe  # noqa: E402

HOP = 0.1          # (s) frames the difference is measured in, and the steps a window can start at
QUIET_DB = -50.0   # with --relative, a window whose music is quieter than this isn't picked


@dataclass
class Found:
    start: float
    end: float
    diff_db: float          # the difference's level, dBFS RMS (in the band, if any)
    music_db: float         # variant a's level there, the same way
    rank: int = 0

    @property
    def relative_db(self) -> float:
        return self.diff_db - self.music_db


def band_filter(sr: int, above: float | None, below: float | None):
    """Second-order sections for the band (4th-order Butterworth), or None for all of it."""
    from scipy.signal import butter
    if above and below:
        return butter(4, [above, below], "bandpass", fs=sr, output="sos")
    if above:
        return butter(4, above, "highpass", fs=sr, output="sos")
    if below:
        return butter(4, below, "lowpass", fs=sr, output="sos")
    return None


class FrameEnergy:
    """Sums the energy of the difference and of the music in HOP-long frames, a chunk at a time, keeping the band
    filter's state from chunk to chunk so it runs as if over the whole recording at once."""

    def __init__(self, sr: int, channels: int, sos):
        self.sr, self.ch, self.sos = sr, channels, sos
        self.hop = int(round(HOP * sr))
        self.zd = self.zx = None
        self.rest_d = self.rest_x = np.zeros((channels, 0))
        self.diff: list[float] = []
        self.music: list[float] = []

    def _band(self, x: np.ndarray, z):
        from scipy.signal import sosfilt
        if self.sos is None:
            return x, None
        if z is None:
            z = np.zeros((self.sos.shape[0], self.ch, 2))
        y, z = sosfilt(self.sos, x, axis=1, zi=z)
        return y, z

    def add(self, a: np.ndarray, b: np.ndarray) -> None:
        a, b = a.astype(np.float64), b.astype(np.float64)
        d, self.zd = self._band(a - b, self.zd)
        x, self.zx = self._band(a, self.zx)
        d = np.concatenate([self.rest_d, d], axis=1)
        x = np.concatenate([self.rest_x, x], axis=1)
        frames = d.shape[1] // self.hop
        cut = frames * self.hop
        self.diff += list((d[:, :cut] ** 2).reshape(self.ch, frames, self.hop).sum(axis=(0, 2)))
        self.music += list((x[:, :cut] ** 2).reshape(self.ch, frames, self.hop).sum(axis=(0, 2)))
        self.rest_d, self.rest_x = d[:, cut:], x[:, cut:]


def pick(diff: np.ndarray, music: np.ndarray, *, frames: int, count: int, relative: bool, per_frame: int,
         first: float = 0.0) -> list[Found]:
    """The `count` windows of `frames` frames, not overlapping, where the difference is loudest. `per_frame` is
    samples × channels in a frame (for a level in dBFS RMS); `first` is where frame 0 starts (s)."""
    if len(diff) < frames:
        frames = len(diff)
    if frames == 0:
        return []
    cd = np.concatenate([[0.0], np.cumsum(diff)])
    cm = np.concatenate([[0.0], np.cumsum(music)])
    sums_d = cd[frames:] - cd[:-frames]
    sums_m = cm[frames:] - cm[:-frames]
    norm = frames * per_frame
    with np.errstate(divide="ignore"):
        diff_db = 10 * np.log10(np.maximum(sums_d, 0) / norm)
        music_db = 10 * np.log10(np.maximum(sums_m, 0) / norm)
    score = diff_db - music_db if relative else diff_db.copy()
    score[~np.isfinite(diff_db)] = -np.inf
    if relative:
        score[~(music_db > QUIET_DB)] = -np.inf
    taken = np.zeros(len(diff), dtype=bool)
    found: list[Found] = []
    for i in np.argsort(-score, kind="stable"):
        if len(found) == count or not np.isfinite(score[i]):
            break
        if taken[i:i + frames].any():
            continue
        taken[i:i + frames] = True
        found.append(Found(round(first + i * HOP, 2), round(first + (i + frames) * HOP, 2),
                           round(float(diff_db[i]), 1), round(float(music_db[i]), 1)))
    for r, f in enumerate(found, 1):
        f.rank = r
    return found


def scan(renderer: Renderer, rec: Recording, a: Variant, b: Variant, start: float, end: float | None, *,
         chunk: float, sos_for, log=print) -> tuple[FrameEnergy, float]:
    info = probe(rec.path)
    sr = info["sample_rate"]
    s0 = round(start * sr)
    s_end = round(min(end if end is not None else info["duration"], info["duration"]) * sr)
    energy = FrameEnergy(sr, info["channels"], sos_for(sr))
    step = round(chunk * sr)
    t = s0
    while t < s_end:
        t1 = min(t + step, s_end)
        x, _ = renderer.render(a, rec, t, t1, info)
        y, _ = renderer.render(b, rec, t, t1, info)
        energy.add(x, y)
        log(f"  {t1 / sr:7.1f} / {s_end / sr:.1f} s")
        t = t1
    return energy, s0 / sr


def fmt(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def band_text(above: float | None, below: float | None) -> str:
    hz = lambda f: f"{f / 1000:g} kHz" if f >= 1000 else f"{f:g} Hz"
    if above and below:
        return f" in {hz(above)}–{hz(below)}"
    return f" above {hz(above)}" if above else (f" below {hz(below)}" if below else "")


def as_windows(found: list[Found], rec: Recording, a: str, b: str, band: str, relative: bool) -> list[dict]:
    out = []
    for f in sorted(found, key=lambda f: f.start):
        note = (f"{a} vs {b}: #{f.rank} by {'relative ' if relative else ''}difference{band}; difference "
                f"{f.diff_db:.1f} dBFS, {f.relative_db:+.1f} dB vs the music")
        out.append({"recording": rec.key, "start": f.start, "end": f.end,
                    "label": f"{rec.key} {fmt(f.start)}", "note": note})
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("session", type=Path)
    p.add_argument("--a", default="original", help="a variant's name (default: original)")
    p.add_argument("--b", required=True, help="the other variant's name")
    p.add_argument("--recording", help="a key in the session's recordings, or a path (needed if it has several)")
    p.add_argument("--from", dest="start", type=float, default=0.0, help="start (s)")
    p.add_argument("--to", dest="end", type=float, help="end (s)")
    p.add_argument("--count", type=int, default=8)
    p.add_argument("--length", type=float, default=15.0, help="window length (s)")
    p.add_argument("--above", type=float, help="measure only above this (Hz)")
    p.add_argument("--below", type=float, help="measure only below this (Hz)")
    p.add_argument("--relative", action="store_true", help="rank by the difference relative to the music")
    p.add_argument("--chunk", type=float, default=60.0, help="processed a chunk this long at a time (s)")
    p.add_argument("--add", action="store_true", help="add the windows to the session file")
    args = p.parse_args(argv)
    log = lambda s: print(s, file=sys.stderr)
    work = Path(tempfile.mkdtemp(prefix="leadertape-listen-"))
    try:
        session = load_session(args.session)
        rec = session.recording(args.recording)
        a, b = session.variant(args.a), session.variant(args.b)
        log(f"{rec.path.name}: {a.name} vs {b.name}")
        with Renderer(work) as renderer:
            energy, first = scan(renderer, rec, a, b, args.start, args.end, chunk=args.chunk,
                                 sos_for=lambda sr: band_filter(sr, args.above, args.below), log=log)
        found = pick(np.array(energy.diff), np.array(energy.music), frames=max(1, round(args.length / HOP)),
                     count=args.count, relative=args.relative, per_frame=energy.hop * energy.ch, first=first)
    except ListenError as e:
        log(f"error: {e}")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    windows = as_windows(found, rec, a.name, b.name, band_text(args.above, args.below), args.relative)
    for w in windows:
        log(f"  {fmt(w['start'])}–{fmt(w['end'])}  {w['note']}")
    if args.add:
        raw = json.loads(args.session.read_text())
        raw.setdefault("windows", []).extend(windows)
        args.session.write_text(json.dumps(raw, indent=2) + "\n")
        log(f"Added {len(windows)} windows to {args.session}.")
    else:
        print(json.dumps(windows, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
