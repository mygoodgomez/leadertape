"""The whole rip as one file, beside its tracks (`OutputSpec.one_file`): what's in it, where each track starts in it, what
it's called, and the cue sheet that goes with it. It's put together in making.py.

Each side is in it from the first of its tracks that's made to the last, as the record plays: with its gaps, and with a
track that's left out between two that aren't. What's before, between and after the sides isn't."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from ..inputs import format_time
from . import archive, arranging, output
from .plan import Item

if TYPE_CHECKING:
    from .plan import Plan

ID = "one file"          # what a make keeps it by, beside its tracks' ids
AROUND = 10.0            # what's between two tracks is cleaned with this much (s) of them, so there's music to go by
MOST = 4.2e9             # the most sound (bytes) an AIFF or a WAV can hold, with room for its tags: both count in 32 bits


class Bit(NamedTuple):
    """A stretch of a side (s, in its recording), made from one piece of audio."""
    start: float
    end: float
    of: tuple[float, float]      # the stretch that was cleaned to have it: the same, or all of some tracks that run on
    cleaned: bool


def sides(plan: Plan) -> list[range]:
    """Its tracks, by their places in the list, a side at a time: from the first that's made to the last."""
    out: list[range] = []
    for i, it in enumerate(plan.items):
        if not it.make:
            continue
        before = plan.items[out[-1].start] if out else None
        if before and (before.recording, before.side) == (it.recording, it.side):
            out[-1] = range(out[-1].start, i + 1)
        else:
            out.append(range(i, i + 1))
    return out


def left_in(plan: Plan) -> list[Item]:
    """The tracks that are left out, but are in it: between two that are made."""
    return [plan.items[i] for side in sides(plan) for i in side if not plan.items[i].make]


def span(plan: Plan, side: range) -> tuple[float, float]:
    """Where a side of it starts and ends (s, in its recording)."""
    on = plan.source_of(plan.items[side.start])
    return on.own(plan.items[side.start].segment.cut_start), on.own(plan.items[side[-1]].segment.cut_end)


def info(plan: Plan) -> dict:
    """What it's put together as: its recording's rate and channels, or with several that differ, the most of any."""
    every = [on.info for on in plan.sources if plan.tracks_on(on)] or [plan.info]
    return max(every, key=lambda i: i["sample_rate"]) | {"channels": max(i["channels"] for i in every)}


def starts(plan: Plan) -> tuple[list[tuple[Item, float]], float]:
    """Each track it has and where in it that starts (s), and how long it is: in whole samples, as it's made."""
    out, at, whole = [], 0, info(plan)["sample_rate"]
    for side in sides(plan):
        begins, ends = span(plan, side)
        warp, on = plan.time_map(side.start), plan.source_of(plan.items[side.start])
        rate = on.info["sample_rate"]

        def since(t: float) -> float:
            """In its samples, for a time in the recording."""
            return (warp.length(begins, t, rate) if warp else round(t * rate) - round(begins * rate)) * whole / rate

        out += [(plan.items[i], (at + since(on.own(plan.items[i].segment.cut_start))) / whole) for i in side]
        at += since(ends)
    return out, at / whole


def bits(plan: Plan, side: range, cleaned: Callable[[int], bool]) -> list[Bit]:
    """What a side of it is put together from, in order, one straight after another. A track is as it was cleaned for its own
    file (`cleaned`: whether the one at a place in the list was), with those it runs straight into; and what's between two is
    cleaned if both are."""
    blocks: list[tuple[list[int], bool]] = []
    together = {i: n for n, those in enumerate(plan.stretches()) for i in those}
    for i in side:
        if blocks and (last := blocks[-1][0][-1]) in together and together[last] == together.get(i) and blocks[-1][1] == cleaned(i):
            blocks[-1][0].append(i)
        else:
            blocks.append(([i], cleaned(i)))
    out: list[Bit] = []
    begins, ends = span(plan, side)
    at = begins
    for those, clean in blocks:
        of = span(plan, range(those[0], those[-1] + 1))
        if of[0] > at:
            around = max(begins, at - AROUND), min(ends, of[0] + AROUND)
            out.append(Bit(at, of[0], around, clean and out[-1].cleaned))
            at = of[0]
        if of[1] > at:                      # (two that share a moment: it's the first's)
            out.append(Bit(at, of[1], of, clean))
            at = of[1]
    return out


# --- what it's called, and its cue sheet ---------------------------------------------------------------------------

def album(plan: Plan) -> str:
    """The album it's of, or with several releases, the first's and how many more; or the rip's name, with none."""
    first = plan.making[0]
    more = len({it.release_id for it in plan.making}) - 1
    return (plan.values(first)["album"] or plan.rip_name) + (f" + {more} more" if more else "")


def title(plan: Plan) -> str:
    """What it's called where it's among the tracks."""
    return f"{album(plan)}, as one file"


def files(plan: Plan) -> dict[str, Path]:
    """Its file in each format, named after the album in the folder the first track's go in; none when it isn't asked for.
    Not in a format it's too long for."""
    spec, skip = plan.options.output, too_long_for(plan)
    if not spec.one_file or not plan.making:
        return {}
    folder = plan.out_dir
    taken = {name.lower() for where, name in plan.file_names() if where == folder}
    name = output.safe_filename(album(plan))
    if name.lower() in taken:                    # (a track with the album's name, in files named by their titles alone)
        name = output.free_name(f"{name} (one file)", taken)
    return {f: spec.path(folder, name, f) for f in spec.formats if f not in skip}


def too_long_for(plan: Plan) -> list[str]:
    """The formats that can't hold it: an AIFF or a WAV of a long rip at a high sample rate."""
    spec, of = plan.options.output, info(plan)
    seconds = sum(ends - begins for begins, ends in (span(plan, side) for side in sides(plan)))
    bytes_a_second = output.lossless_rate(spec.rate, of["sample_rate"]) * of["channels"] * spec.bits / 8
    return [f for f in spec.formats if f in ("aiff", "wav") and seconds * bytes_a_second > MOST]


def why_not(plan: Plan) -> str | None:
    """Why there's a format it isn't made in, when there is."""
    names = [output.FORMATS[f].name for f in too_long_for(plan)]
    return (f"The whole rip is too long for one {' or '.join(names)}, which can hold 4 GB. A lower sample rate or bit depth "
            "makes it smaller, and a FLAC or an ALAC can be any size.") if names and plan.options.output.one_file else None


def item(plan: Plan, made: dict[str, Path]) -> Item:
    """It, to be made as a track is."""
    return Item(title=title(plan), artist="", album=album(plan), listed=None, id=ID, files=made)


def cue_of(file: Path) -> Path:
    """The cue sheet that goes with one of them."""
    return file.with_suffix(".cue")


def said(plan: Plan, dry_run: bool) -> list[str]:
    """What the report says of it: which files it is, and how it came out."""
    made = files(plan) if dry_run else plan.one_file.files if plan.one_file else {}
    out = []
    if made:
        it, names = plan.one_file, arranging.quoted([f.name for f in made.values()])
        level = "" if dry_run else f" Its level: {it.gain:+.1f} dB, {it.out_lufs:.1f} LUFS."
        out.append(f"{'The whole rip as one file too' if dry_run else 'The whole rip is one file too'}: {names}, "
                   f"{format_time(starts(plan)[1])[:-4]} long, with a cue sheet of where each track starts in it.{level}")
        if inside := left_in(plan):
            out.append(f"{arranging.quoted([it.out_title for it in inside])} {'is' if len(inside) == 1 else 'are'} in that, "
                       "though left out of the files: it's the music between two tracks that aren't.")
    return out + [w for w in [why_not(plan)] if w]


def write_cues(plan: Plan, made: dict[str, Path]) -> None:
    """A cue sheet beside each: where each track it has starts."""
    tracks, _ = starts(plan)
    for file in made.values():
        archive.write_text(cue_of(file), archive.cue_sheet(plan, file, tracks, album(plan)))
