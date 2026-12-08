"""Short listening previews: any stretch of the recording as it is, cleaned, or what the cleanup removes.

Only the requested window (plus a little context) is processed, so a preview takes seconds rather than
the minutes a whole-recording clean takes. The planned gain for the track the window starts in is
applied (with the limiter, for --loud), so it sounds roughly like the MP3 will. The limiter's make-up
gain isn't repeated here, so a limited track's preview can be a few tenths of a dB quieter.
"""

import tempfile
from pathlib import Path

import numpy as np

from . import VinylripError, audio, clean, events
from .plan import Plan

MAX_SECONDS = 60.0
PRE_ROLL = 2.0          # context processed before the window and then dropped (filters settle, clicks have sides)
VARIANTS = ("original", "cleaned", "removed")


def track_at(plan: Plan, t: float) -> int:
    """The index of the track playing at t (s, recording), or the nearest one."""
    rel = t - plan.offset
    for i, it in enumerate(plan.items):
        if it.segment.cut_start <= rel < it.segment.cut_end:
            return i
    return min(range(len(plan.items)), key=lambda i: min(abs(rel - plan.items[i].segment.cut_start),
                                                         abs(rel - plan.items[i].segment.cut_end)))


def planned_gain(plan: Plan, index: int) -> tuple[float, str]:
    """(gain dB, limiter) as render will choose them, from the original track's loudness or peak."""
    seg = plan.items[index].segment
    start, end = plan.offset + seg.cut_start, plan.offset + seg.cut_end
    loud = plan.options.loud
    if loud:
        lufs, tp = audio.loudness(plan.recording, start, end)
        gain, limited, _ = clean.plan_gain(lufs, tp, loud)
        return gain, clean.limiter_choice(loud) if limited else ""
    if plan.options.output.level == "as-recorded":
        return 0.0, ""          # (the original can't be over full scale; what the cleanup does to it is heard as it is)
    return audio.PEAK_TARGET_DB - audio.peak_db(plan.recording, start, end), ""


def clean_window(plan: Plan, src: Path, dest: Path, workdir: Path) -> None:
    """Run the plan's cleanup chain over a short file (a slice of the recording)."""
    info = audio.probe(src)
    current = src
    groups: list[list[clean.Stage]] = []
    for st in plan.stages:
        if groups and groups[-1][0].engine == st.engine:
            groups[-1].append(st)
        else:
            groups.append([st])
    for i, group in enumerate(groups):
        out = workdir / f"pass{i}.wav"
        if group[0].engine == "fir":
            clean.run_fir_pass(current, out, group[0], info)
        elif group[0].engine == "targeted":
            clean.run_targeted_pass(current, out, group[0], info)
        elif group[0].engine == "plugin":
            try:
                clean.run_worker(current, out, clean.plugin_specs(group), timeout=300)
            except VinylripError:
                clean.run_ffmpeg_pass(current, out, [clean.ffmpeg_equivalent(s) for s in group], plan.gap, info,
                                      gap_src=plan.recording)
        else:
            clean.run_ffmpeg_pass(current, out, group, plan.gap, info, gap_src=plan.recording)
        current = out
    if current == src:
        audio.run_ffmpeg(["-v", "error", "-y", "-i", str(src), "-c:a", "pcm_f32le", str(dest)])
    else:
        current.replace(dest)


def preview(plan: Plan, start: float, end: float, variant: str, dest: Path, *, level_match: bool = True,
            gain: tuple[float, str] | None = None) -> Path:
    """Write `variant` of start..end (s, recording) to `dest` as a 16-bit WAV. `gain` is the (dB, limiter)
    from `planned_gain`, if already known."""
    if variant not in VARIANTS:
        raise VinylripError(f"Unknown preview {variant!r}; use one of {', '.join(VARIANTS)}.")
    duration = plan.info["duration"]
    start, end = max(0.0, start), min(duration, end)
    if not 0 < end - start <= MAX_SECONDS:
        raise VinylripError(f"A preview must be between 0 and {MAX_SECONDS:g} s long.")
    if variant == "removed" and not plan.stages:
        raise VinylripError("This rip has no cleanup steps, so nothing is removed.")
    gain, limiter = (gain or planned_gain(plan, track_at(plan, start))) if level_match else (0.0, "")
    ceiling = plan.options.loud.ceiling_dbtp if plan.options.loud else 0.0
    lo = max(0.0, start - PRE_ROLL)
    with tempfile.TemporaryDirectory(prefix="vinylrip-preview-") as tmp:
        work = Path(tmp)
        raw = work / "raw.wav"
        audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{lo:.6f}", "-to", f"{end:.6f}", "-i", str(plan.recording),
                          "-c:a", "pcm_f32le", str(raw)])
        events.checkpoint()
        a, b = start - lo, end - lo
        if variant == "original":
            body = raw
        else:
            cleaned = work / "cleaned.wav"
            clean_window(plan, raw, cleaned, work)
            body = cleaned
        if variant == "removed":
            info = audio.probe(raw)
            x = clean.read_segment(raw, a, b, info).astype(np.float64)
            y = clean.read_segment(cleaned, a, b, info).astype(np.float64)
            pcm = ((x - y) * 10 ** (gain / 20)).T
            audio.run_ffmpeg(["-v", "error", "-y", "-f", "f64le", "-ar", str(info["sample_rate"]),
                              "-ac", str(info["channels"]), "-i", "pipe:0", "-c:a", "pcm_s16le", str(dest)],
                             input=np.ascontiguousarray(pcm).tobytes())
        elif limiter:
            limited = work / "limited.wav"
            clean.render_loud(body, a, b, limited, gain, ceiling, limiter)
            audio.run_ffmpeg(["-v", "error", "-y", "-i", str(limited), "-c:a", "pcm_s16le", str(dest)])
        else:
            audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{a:.6f}", "-to", f"{b:.6f}", "-i", str(body),
                              "-af", f"volume={gain:.3f}dB", "-c:a", "pcm_s16le", str(dest)])
    return dest
