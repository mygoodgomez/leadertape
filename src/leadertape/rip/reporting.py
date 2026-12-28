"""The report on a rip: what was made (or would be, in a dry run), what to check, and how the cleanup and
loudness went.

It's gathered once, as data (`gather`), then written out as Markdown for the file beside the tracks and for
the CLI (`render_report`), or given to the web page as it is, so the two always say the same thing.
"""

from dataclasses import dataclass
from pathlib import Path

from ..inputs import format_time
from ..sound.sound_types import TrackCleanStats, limiter_name
from . import one_file, output
from .arranging import name
from .plan import Plan, Report, relative

ALL_CLEAR = "Every track change had a clear gap, and nothing looks cut off or out of place."
UNMODIFIED = "The original recording was not modified (checksum verified)."
UNMODIFIED_ALL = "The original recordings were not modified (checksums verified)."


@dataclass
class ReportRelease:
    artist: str
    album: str
    year: str
    genre: str
    total: int | None


@dataclass
class ReportTrack:
    artist: str
    title: str
    files: list[str]            # its file names, a format each, in the order the formats were chosen
    formats: list[str]          # those formats' names: "MP3", "AIFF"
    folder: str | None          # its folder's name, when it isn't the rip's (a subfolder per format)
    release: int                # its release, in `releases`
    number: int | None
    position: str               # "A1", or ""
    starts_at: str              # in the recording, from its start: "1:03.800"
    length: str                 # "1:00"
    vs_release: float | None    # its length against the release's, in seconds, when the release gives one
    # Once made:
    cleanup: TrackCleanStats | None
    lufs_before: float | None
    lufs_after: float | None
    gain: float
    limiting_db: float | None
    limiter: str | None         # the limiter's name, when one ran
    cap_hit: bool               # the limiting stopped at its cap, short of the loudness target
    true_peak: float | None


@dataclass
class ReportCleanup:
    steps: list[str]            # as they ran
    cleaned: bool               # cleanup was asked for: the tracks have its figures
    loud: bool                  # a loudness target was set: the tracks have LUFS, gain and limiting
    peak_format: str            # whose true peak the tracks give: "MP3", or the first format's
    measured: bool              # the files were made, so their figures are there


@dataclass
class ReportData:
    recording: str
    dry_run: bool
    out_dir: str
    making: str                 # "AIFF (24-bit, at most 48 kHz)"
    usual: bool                 # MP3s at 320 kbps, which the Markdown doesn't mention
    subfolders: bool            # each format in its own folder
    as_recorded: bool           # the level as recorded, with no gain
    releases: list[ReportRelease]
    tracks: list[ReportTrack]
    cleanup: ReportCleanup | None
    eq: str | None
    to_check: list[str]
    splits_to_check: list[str]
    notes: list[str]
    unrecorded: list[str]       # tracks on the releases that weren't recorded
    all_clear: str | None       # the line saying nothing needs checking, when nothing does
    closing: list[str]          # where it started, if not at the top, and that the recording wasn't touched


def gather(plan: Plan, *, dry_run: bool, report: Report | None = None) -> ReportData:
    """The report on `plan`: its make's (`report`, given as the make finishes or from a plan saved then) or,
    before one, the plan's own."""
    opts, spec = plan.options, plan.options.output
    report = report or plan.report
    release_of = {key: n for n, key in enumerate(plan.releases)}
    planned = plan.plan_files() if dry_run else [it.files for it in plan.items]
    peaked = "mp3" if "mp3" in spec.formats else spec.formats[0]     # whose true peak the tracks give
    tracks = []
    for i, (it, files) in enumerate(zip(plan.items, planned)):
        if not it.make:
            continue
        seg = it.segment
        folder = plan.folder_of(it)
        tracks.append(ReportTrack(
            artist=plan.artist_of(it), title=it.out_title,
            files=[f.name for f in files.values()], formats=[output.FORMATS[f].name for f in files],
            folder=relative(folder, plan.folder) if files and folder != plan.folder else None,
            release=release_of[it.release_id],
            number=(it.track.number or None) if it.track else None,
            position=it.position,
            starts_at=format_time(opts.start + seg.cut_start), length=format_time(plan.made_length(i))[:-4],
            vs_release=plan.made_diff(i) if seg.reference else None,
            cleanup=it.clean_stats, lufs_before=it.lufs_before, lufs_after=it.out_lufs,
            gain=it.gain,
            limiting_db=it.limiting_db if it.limiter else None,
            limiter=limiter_name(it.limiter) if it.limiter else None,
            cap_hit=it.cap_hit, true_peak=it.out_peak))
    left_out = [name(it) for it in plan.items if not it.make]
    checks, splits = report.actionable(), report.uncertain
    return ReportData(
        recording=", ".join(r.named for r in plan.recordings), dry_run=dry_run, out_dir=str(plan.folder), making=spec.describe(),
        usual=spec.formats == ["mp3"] and spec.mp3 == "320", subfolders=spec.subfolders,
        as_recorded=spec.level == "as-recorded" and not opts.loud,
        releases=[ReportRelease(r.artist, r.album, r.year, r.genre, r.total) for r in plan.releases.values()],
        tracks=tracks,
        cleanup=ReportCleanup(
            steps=list(report.chain), cleaned=bool(opts.clean and opts.clean.any), loud=bool(opts.loud),
            peak_format=output.FORMATS[peaked].name,
            measured=any(it.out_peak is not None for it in plan.items)) if report.chain else None,
        eq=opts.eq.describe() if opts.eq else None,
        to_check=checks, splits_to_check=list(splits), unrecorded=plan.not_recorded,
        notes=plan.notes(report) + one_file.said(plan, dry_run) + ([f"Left out, so not made: {', '.join(left_out)}."] if left_out else []),
        all_clear=None if checks or splits else ALL_CLEAR,
        closing=([f"Started at {format_time(opts.start)}; everything before it was ignored."] if opts.start else [])
        + [UNMODIFIED if len(plan.recordings) == 1 else UNMODIFIED_ALL])


# --- as Markdown -----------------------------------------------------------------------------------------------

def render_report(plan: Plan, *, dry_run: bool, report: Report | None = None) -> str:
    """The report as Markdown: the file beside the tracks, and what the CLI prints."""
    return markdown(gather(plan, dry_run=dry_run, report=report))


def markdown(r: ReportData) -> str:
    lines = [f"# Leadertape: {r.recording}", ""]
    if r.dry_run:
        lines += ["Dry run: nothing was encoded. These are the planned files.", ""]
    else:
        lines += [f"Files are in `{r.out_dir}`.", ""]
    if not r.usual:
        lines += [f"Made as {r.making}" + (", each format in its own folder." if r.subfolders else "."), ""]
    if r.as_recorded:
        lines += ["Volume: as recorded, with no gain.", ""]
    lines += ["| File | Release | # | Year | Genre | Starts at | Length | vs release |", "|---|---|---|---|---|---|---|---|"]
    for t in r.tracks:
        rel = r.releases[t.release]
        num = f"{t.number}/{rel.total}" if t.number else t.position or "?"
        if t.position and t.number:
            num += f" ({t.position})"
        lines.append(
            f"| {file_column(t)} | {rel.album} | {num} | {rel.year} | {rel.genre} | {t.starts_at} | {t.length} | "
            + (f"{t.vs_release:+.1f}s |" if t.vs_release is not None else "unknown |"))
    lines.append("")
    if r.cleanup:
        lines += cleanup_section(r.cleanup, r.tracks)
    if r.eq:
        lines += ["## EQ", "", f"- {r.eq}, on every track", ""]
    sections = [("Check these", r.to_check), ("Track changes to check", r.splits_to_check), ("Notes", r.notes),
                ("Tracks on these releases that weren't recorded", r.unrecorded)]
    for heading, entries in sections:
        if entries:
            lines += [f"## {heading}", ""] + [f"- {e}" for e in entries] + [""]
    if r.all_clear:
        lines += [r.all_clear, ""]
    lines += r.closing
    return "\n".join(lines) + "\n"


def file_column(t: ReportTrack) -> str:
    """A track's files: 'Artist - Title.mp3', or 'Artist - Title (AIFF, MP3)' for several formats, after its
    folder if that isn't the rip's; 'Artist - Title' when there are none."""
    if not t.files:
        return f"{t.artist} - {t.title}" if t.artist else t.title
    shown = t.files[0] if len(t.files) == 1 else f"{Path(t.files[0]).stem} ({', '.join(t.formats)})"
    return f"{t.folder}/{shown}" if t.folder else shown


def cleanup_section(c: ReportCleanup, tracks: list[ReportTrack]) -> list[str]:
    lines = ["## Cleanup and volume", ""] + [f"- {s}" for s in c.steps] + [""]
    if not c.measured:
        return lines
    cols = ["File"]
    if c.cleaned:
        cols += ["Removed", "Repairs/min", "On drum hits", "8–16 kHz", "40–60 Hz"]
    if c.loud:
        cols += ["LUFS before → after", "Gain", "Limiting"]
    cols += [f"{c.peak_format} true peak"]
    lines += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for t in tracks:
        row = [t.files[0] if t.files else t.title]
        if c.cleaned:
            s = t.cleanup
            row += ([f"{s.removed_db:.0f} dB", f"{s.repairs_per_min:.0f}", f"{s.on_hits_pct:.0f}%",
                     f"{s.hf_change_db:+.1f} dB", f"{s.lf_change_db:+.1f} dB"] if s else ["not cleaned", "", "", "", ""])
        if c.loud:
            row += [f"{t.lufs_before:.1f} → {t.lufs_after:.1f}", f"{t.gain:+.1f} dB",
                    (f"≈{t.limiting_db:.1f} dB ({t.limiter})" if t.limiter else "none")
                    + (" (cap reached)" if t.cap_hit else "")]
        row += [f"{t.true_peak:.1f} dBTP"]
        lines.append("| " + " | ".join(row) + " |")
    lines += ["", "“Removed” is the level of everything the cleanup took out, relative to the track. “Repairs” are short "
              "bursts it took out above 1 kHz (mostly clicks); many of them on drum hits suggests the declick setting "
              "is too strong. Listen with --keep-removed to be sure.", ""]
    return lines
