"""Making one track's files: corrected, with the EQ, at the level asked for, encoded in each format and tagged."""

from pathlib import Path

import numpy as np

from .. import LeadertapeError, events
from ..sound import audio, track_edges, wow
from ..sound.cleanup import clean
from . import output, tagging
from .plan import Item, Options, Report


def encode_track(it: Item, source: Path, start: float, end: float, info: dict, opts: Options, scratch: Path,
                 report: Report, tags: tagging.Tags, warp: wow.TimeMap | None = None, source_at: float = 0.0,
                 fixed: bool = False, turned: bool = False) -> np.ndarray | None:
    """Make one track's files (`it.files`, a path per format), tagged. With a time map (`warp`: the turntable's
    speed, its side's wow or both, being corrected), the track is first resampled through it, `source` starting
    `source_at` s into the recording. `fixed`: a fault of the setup is fixed in it; `turned`: its right channel is still
    upside down.
    Its gain is worked out once, after the EQ (if set), to the level asked for: a peak at −1 dBFS; as recorded; or
    towards a loudness target, through a limiter if needed, which renders the limited track to `scratch`. Each
    format is encoded from the track, or that render, with the gain and the fades. An MP3's true peak is checked,
    as encoding it makes new peaks, and it's encoded again quieter if needed: a lossless file's peaks are what was
    rendered. Says how far it's got (events.progress), counting the correction, the EQ, measuring, limiting and
    each format as a part. Returns the corrected track as the analysis copy has it (mono, ANALYSIS_SR), to measure
    what's left of the wow, when it was corrected."""
    spec = opts.output
    parts = events.Parts(bool(warp) + bool(opts.eq) + 1 + bool(opts.loud) + len(spec.formats))
    eq_file = warped = heard = None
    if warp:
        # Before the EQ, so everything after sees the track as it's made, once. The cleanup was done in the
        # recording's time, as the split points are.
        warped = scratch.with_name(f"{scratch.stem}-wow.wav")
        with parts.next():
            length = wow.render(source, source_at, source_at + start, source_at + end, warp, warped, info)
        source, start, end = warped, 0.0, length
        if warp.wow is not None:
            heard = audio.decode_mono(warped, turned=turned)
    if opts.eq:
        # The EQ comes first, so the loudness and the limiter see the track as it will sound.
        eq_file = scratch.with_name(f"{scratch.stem}-eq.wav")
        with parts.next():
            clean.apply_eq(source, start, end, eq_file, opts.eq)
        source, start, end = eq_file, 0.0, end - start
    limited = False
    if opts.loud:
        lufs, tp = audio.loudness(source, start, end)
        it.lufs_before = lufs
        it.gain, limited, it.cap_hit = clean.plan_gain(lufs, tp, opts.loud)
        headroom = opts.loud.ceiling_dbtp - tp
        if limited:
            it.limiter = clean.LIMITER
    elif spec.level == "as-recorded":
        # No gain, unless the EQ, the cleanup or a recording in floating point has it over full scale: then
        # only as much as brings it back.
        why = " and ".join(name for name, on in (("EQ", opts.eq), ("cleanup", it.cleaned), ("fix", fixed)) if on)
        peak = audio.peak_db(source, start, end) if why or not audio.fixed_point(info) else 0.0
        it.gain = audio.AS_RECORDED_MAX_DB - peak if peak > 0.0 else 0.0
        if it.gain:
            report.warn(f"“{it.title}” went over 0 dBFS{f' with the {why}' if why else ''} ({peak:+.2f} dBFS), "
                        f"so it was turned down {-it.gain:.2f} dB.", "loudness", it.id, about="over")
    else:
        it.gain = audio.PEAK_TARGET_DB - audio.peak_db(source, start, end)
    parts.skip()                        # measured (a quick read, with nothing to say how far it's got)
    ceiling = opts.loud.ceiling_dbtp if opts.loud else 0.0
    seg = it.segment
    stretch = warp.speed if warp else 1.0       # the speed corrected makes the fades longer or shorter with the track
    fades = dict(fade_in=(seg.music_start - seg.cut_start) * stretch, fade_out=(seg.cut_end - seg.music_end) * stretch,
                 duration=end - start)
    # An edge set by hand may be inside the music: fade it anyway, so the cut doesn't click.
    if it.trim_in is not None:
        fades["fade_in"] = max(fades["fade_in"], track_edges.PAD)
    if it.trim_out is not None:
        fades["fade_out"] = max(fades["fade_out"], track_edges.PAD)
    rate = output.lossless_rate(spec.rate, info["sample_rate"])
    metadata = tagging.ffmpeg_metadata(tags)

    def render_limited() -> None:
        try:
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)
        except LeadertapeError as e:
            if it.limiter == "alimiter":
                raise
            report.warn(f"“{it.title}”: {clean.LIMITER_NAMES[it.limiter]} failed ({e}); used ffmpeg's alimiter.",
                        "loudness", it.id, about="limiter")
            it.limiter = "alimiter"
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)

    def make(key: str, trim: float = 0.0) -> None:
        """Encode one format: from the limited render (its gain is in it), or from the track with its gain."""
        fmt = output.FORMATS[key]
        where = dict(src=scratch) if limited else dict(src=source, start=start, end=end)
        audio.encode(dest=it.files[key], fmt=fmt, sample_rate=rate if fmt.lossless else audio.mp3_rate(rate),
                     bits=spec.bits, mp3=spec.mp3, gain_db=trim if limited else it.gain + trim,
                     metadata=metadata, **where, **fades)

    try:
        if limited:
            # Limiting lowers the loudness, so measure the result and make up the shortfall,
            # never past the limiting cap.
            most = headroom + opts.loud.max_gr_db
            with parts.next():
                for _ in range(3):
                    render_limited()
                    got, _ = audio.loudness(scratch)
                    short = opts.loud.target_lufs - got
                    if short < 0.2 or it.gain >= most - 0.05:
                        break
                    it.gain = min(it.gain + short, most)
            it.cap_hit = short >= 0.2 and it.gain >= most - 0.05
            it.limiting_db = it.gain - headroom
        elif opts.loud:
            parts.skip()                # loud enough without the limiter
        lossless = [f for f in spec.formats if output.FORMATS[f].lossless]
        for f in lossless:
            with parts.next():
                make(f)
        if "mp3" in it.files:
            trim = 0.0
            with parts.next():
                for attempt in range(3):
                    if limited and attempt:
                        render_limited()
                    make("mp3", trim)
                    it.out_lufs, it.out_peak = audio.loudness(it.files["mp3"])
                    if it.out_peak < -0.1:
                        break
                    over = it.out_peak + 0.1 + 0.2
                    if limited:
                        ceiling -= over
                    else:
                        trim -= over
                else:
                    report.warn(f"{it.files['mp3'].name} still peaks at {it.out_peak:+.2f} dBTP.", "loudness", it.id,
                                about="peaks")
        else:
            it.out_lufs, it.out_peak = audio.loudness(it.files[lossless[0]])
    finally:
        scratch.unlink(missing_ok=True)
        for f in (eq_file, warped):
            if f:
                f.unlink(missing_ok=True)
    for path in it.files.values():
        tagging.write(path, tags)
    if it.cap_hit:
        report.warn(f"“{it.title}” reached the {opts.loud.max_gr_db:g} dB limiting cap, so it's quieter than the target "
                    f"({it.out_lufs:.1f} LUFS).", "limit_cap", it.id)
    return heard
