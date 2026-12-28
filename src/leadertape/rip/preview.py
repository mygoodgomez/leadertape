"""Short listening previews: any stretch of the recording as it is, cleaned, or what the cleanup removes.

Only the requested window (plus a little context) is processed, so a preview takes seconds. It's cleaned
as the make cleans each track (clean.Cleaner), so it sounds as the files will, and with the off-centre wow corrected
when that's on (wow.py): Cleaned, not Removed, which is what the cleanup and the fixes alone changed. The planned gain
for the track the window starts in is applied (with the limiter, for --loud), so it sounds roughly like the MP3 will. The limiter's make-up
gain isn't repeated here, so a limited track's preview can be a few tenths of a dB quieter.
"""

import tempfile
from pathlib import Path

import numpy as np

from .. import LeadertapeError, events
from ..sound import audio, wow
from ..sound.cleanup import clean
from .plan import Plan

MAX_SECONDS = 60.0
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
        return gain, clean.LIMITER if limited else ""
    if plan.options.output.level == "as-recorded":
        return 0.0, ""          # (the original can't be over full scale; what the cleanup does to it is heard as it is)
    return audio.PEAK_TARGET_DB - audio.peak_db(plan.recording, start, end), ""


def preview(plan: Plan, start: float, end: float, variant: str, dest: Path, *, level_match: bool = True,
            gain: tuple[float, str] | None = None) -> Path:
    """Write `variant` of start..end (s, recording) to `dest` as a 16-bit WAV. `gain` is the (dB, limiter)
    from `planned_gain`, if already known."""
    if variant not in VARIANTS:
        raise LeadertapeError(f"Unknown preview {variant!r}; use one of {', '.join(VARIANTS)}.")
    duration = plan.info["duration"]
    start, end = max(0.0, start), min(duration, end)
    if not 0 < end - start <= MAX_SECONDS:
        raise LeadertapeError(f"A preview must be between 0 and {MAX_SECONDS:g} s long.")
    marks = plan.marked()
    stages = [*plan.fix_stages, *plan.stages]
    if variant == "removed" and not stages and not plan.options.clean:    # (Only marked: nothing, or its marks)
        raise LeadertapeError("This rip has no cleanup steps, so nothing is removed.")
    gain, limiter = (gain or planned_gain(plan, track_at(plan, start))) if level_match else (0.0, "")
    ceiling = plan.options.loud.ceiling_dbtp if plan.options.loud else 0.0
    warp = time_map(plan, start) if variant == "cleaned" else None
    with tempfile.TemporaryDirectory(prefix="leadertape-preview-") as tmp:
        work = Path(tmp)
        raw = work / "raw.wav"
        if variant == "original":
            clean.cut(plan.recording, start, end, raw)
            body, a, b = raw, 0.0, end - start
        else:
            cleaner = clean.Cleaner(plan.recording, work, stages, plan.gap, [], plan.noise, marks)
            body, offset = cleaner.span(start, end)
            a, b = start - offset, end - offset
            if warp:
                # After the cleanup, as a track is made: the stretch as the files have it, within a couple of
                # milliseconds of the recording's time, so Original and Cleaned stay in place.
                warped = work / "wow.wav"
                length = wow.render(body, offset, start, end, warp, warped, audio.probe(body))
                body, a, b = warped, 0.0, length
        events.checkpoint()
        if variant == "removed":
            info = audio.probe(body)
            x = clean.read_segment(plan.recording, start, end, info).astype(np.float64)
            y = clean.read_segment(body, a, b, info).astype(np.float64)
            pcm = ((x - y) * 10 ** (gain / 20)).T
            pcm /= max(np.abs(pcm).max(), 1.0)           # (a channel turned over is taken out twice as loud as it was)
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


def time_map(plan: Plan, t: float) -> wow.TimeMap | None:
    """The time map Cleaned plays the stretch from `t` (s, recording) through: its track's wow, as it's made. Not
    the turntable's speed, if that's corrected too: Review plays in the recording's time, so every marker stays
    where it is, and a speed off by enough to correct is still too little to hear against the recording."""
    tm = plan.time_map(track_at(plan, t)) if plan.items and plan.options.fix_wow else None
    return wow.TimeMap(wow=tm.wow) if tm is not None and tm.wow is not None else None
