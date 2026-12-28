"""The track list as it's made: the tracks ID tracks found, with what the person did to them. A track can be split in
two, where what's after a time is a track of its own, and joined with the next, so the two are one file.

`Plan.items` is that list, in the order of the recording. A track split off is an `Item` with the time it was split at
(`cut`), and a track that's joined isn't in the list itself: it's one of the `parts` of the one it's in. What's kept of
both is only what the person did: the time of each split, and which tracks are joined to the one before them (`joined`).
The list is worked out from that each time the tracks are placed, so it holds whatever ID tracks finds.

Each function takes the plan it changes (the methods of `Plan` that have these names), so this module needs nothing of
plan.py's when it's loaded.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING

from .. import LeadertapeError
from ..inputs import format_time
from ..sound.sound_types import Candidate, Segment
from .sources import SILENT, Source, at_time

if TYPE_CHECKING:
    from ..catalogs.metadata import Release, Track
    from .plan import Item, Plan

FITS_S = 6.0        # (s) what's split off is a track of the release that wasn't found, if it's within this of its length
LETTERS = "bcdefghijklmnopqrstuvwxyz"


def flat(items: list[Item]) -> list[Item]:
    """Every track, those joined to another too, in order."""
    return [x for it in items for x in (it, *it.parts)]


def found_tracks(items: list[Item]) -> list[Item]:
    """Those ID tracks found, in order: without the ones the person split off."""
    return [it for it in flat(items) if it.cut is None]


def before_change(items: list[Item], index: int) -> str | None:
    """The id of the found track that ends where track `index` does, which what's kept of the change after it is kept
    by: None when it ends where the next was split off."""
    if index + 1 < len(items) and items[index + 1].cut is not None:
        return None
    return found_tracks(items[:index + 1])[-1].id


# --- working out the list -----------------------------------------------------------------------------------------

def arranged(items: list[Item], segments: dict[str, Segment]) -> list[Item]:
    """The list, from every track there is (`items`, in any arrangement) and where the found ones are (`segments`, by
    id): in the order they start, with each that's joined in the one before it."""
    found, at = found_tracks(items), 0.0
    starts: list[tuple[float, Item]] = []
    for it in found:
        starts.append((at, it))
        if (seg := segments[it.id]).split_after:
            at = seg.split_after.time
    starts += [(it.cut, it) for it in flat(items) if it.cut is not None]
    out: list[Item] = []
    for _, it in sorted(starts, key=lambda s: s[0]):
        it.parts = []
        if it.joined and out:
            out[-1].parts.append(it)
        else:
            out.append(it)
    return out


def settle_in(plan: Plan) -> None:
    """What each track is called, which another's being split or joined never changes. And what a track that was split off
    takes from those around it: its side and its recording, and its place on the record, which is what it's called by if
    the release doesn't have it."""
    every, last = flat(plan.items), None
    for it in every:
        it.unlisted = plan.found[it.release_id].not_released
    for n, it in enumerate(found_tracks(plan.items), 1):
        it.place = ""
        it.called = "" if it.extra else it.position or str(it.track.number if it.track and it.track.number else n)
    for k, it in enumerate(every):
        if it.cut is not None and last is not None:
            it.side, it.recording = last.side, last.recording
        if it.cut is not None or it.extra:
            it.place = place_of(it, every[:k], every[k + 1:], plan.found[it.release_id].tracks) if it.extra else ""
            it.called = it.position or str(it.track.number if it.track else "")
        last = it
    call_by_place([it for it in plan.items if it.unlisted], {side.id: side.name for side in plan.sides})


def call_by_place(items: list[Item], sides: dict[str | None, str]) -> None:
    """Call these tracks of a record that isn't released by their places on it: the letter of its side (`sides`: by its
    id; none, with only one) and its number there. So one that's split or joined moves those after it on, until their
    files are made: one whose files are keeps its name, and one between two of those has the first's with a letter (A2b).
    One joined to another is no track of the record's: it's called by the one it's in."""
    def number(name: str) -> int:
        return int(re.search(r"\d+", name)[0])

    last: dict[str, str] = {}                            # the last one's name, on each side
    for k, it in enumerate(items):
        side = sides.get(it.side) or ""
        was = last.get(side, f"{side}0")
        then = next((number(x.made_as) for x in items[k + 1:] if x.made_as and (sides.get(x.side) or "") == side), None)
        if it.made_as:
            it.place = it.made_as
        elif then is None or number(was) + 1 < then:
            it.place = f"{side}{number(was) + 1}"
        else:
            taken = {x.made_as for x in items} | {x.place for x in items[:k]}
            stem = f"{side}{number(was)}"
            it.place = next((f"{stem}{x}" for x in LETTERS if f"{stem}{x}" not in taken), f"{stem}z")
        last[side] = it.called = it.place
        for x, p in zip(LETTERS, it.parts):
            p.place = p.called = f"{re.sub('[a-z]$', '', it.place)}{x}"


def place_of(it: Item, before: list[Item], after: list[Item], tracks: list[Track]) -> str:
    """Where on the record a track the release doesn't have is: after the last of its side, the next number there (B3
    after B2, or 5 after track 4 with no sides); between two of them, the one before it with a letter (A1b), as every
    number is taken. No other track's changes."""
    def parsed(name: str) -> tuple[str, int]:
        m = re.match(r"\s*([A-Za-z]*)\s*(\d*)", name)
        return m[1].upper(), int(m[2] or 1)

    if not before:                      # (the first of all: before the first number there)
        return parsed(next((x.called for x in after if x.called), ""))[0] + "0"
    was = before[-1].called
    side = parsed(was)[0]
    if not any(x.cut is None and x.release_id == it.release_id and parsed(x.called)[0] == side for x in after):
        taken = [parsed(x.called) for x in before if x.release_id == it.release_id]
        taken += [parsed(t.position or str(t.number)) for t in tracks]
        return f"{side}{max((n for s, n in taken if s == side), default=0) + 1}"
    stem, names = re.sub(r"(?<=\d)[a-z]$", "", was), {x.called for x in (*before, *after)}
    return next((f"{stem}{x}" for x in LETTERS if f"{stem}{x}" not in names), f"{stem}z")


def place_tracks(plan: Plan) -> None:
    """Work out the list, and where each of its tracks starts and ends by itself: a found one as ID tracks has it, and
    either side of a split as any track's are, by where the music stops before it and starts after it. Each recording's
    are placed by themselves, in it."""
    from .sound_code import mixes, track_edges
    every, found = plan.sources, found_tracks(plan.items)
    placed: dict[str, Segment] = {}                      # (in their own recording's time)
    for on in every:
        here = [it for it in found if plan.source_of(it).n == on.n]
        if not here:
            continue
        sound, upper = on.sound_db()
        # (Those of a record that isn't released stay where they were found: with no lengths, any other gap could be one.)
        moved = {i: at - on.base for i, it in enumerate(here) if (at := plan.overrides.get(it.id, it.change)) is not None}
        placed |= zip((it.id for it in here), (mixes.find_segments if mixes.is_mix(here) else track_edges.find_segments)(
            sound, [it.length_as_found for it in here], overrides=moved, upper=upper, offset=plan.offset + on.base))
    segments = up_to_the_next(every, [(plan.source_of(it).n, it.id, placed[it.id]) for it in found])
    plan.items = arranged(plan.items, segments)
    on = [at_time(every, it.cut) if it.cut is not None else plan.source_of(it) for it in plan.items]
    ends = [placed[found_tracks(plan.items[:i + 1])[-1].id] for i in range(len(plan.items))]
    begins: list[Segment] = []
    for it, s in zip(plan.items, on):
        begins.append(placed[it.id] if it.cut is None
                      else track_edges.around_cut(*s.sound_db(), it.cut - s.base, begins[-1].music_start))
    for i, (it, s) in enumerate(zip(plan.items, on)):
        split_next = i + 1 < len(plan.items) and plan.items[i + 1].cut is not None
        seg = track_edges.stretch(s.sound_db()[0], begins[i], begins[i + 1] if split_next else ends[i], it.reference)
        it.segment = seg.moved(s.base)
        if seg.split_after is None:
            it.segment.split_after = segments[found_tracks(plan.items[:i + 1])[-1].id].split_after
    settle_in(plan)


def up_to_the_next(every: list[Source], placed: list[tuple[int, str, Segment]]) -> dict[str, Segment]:
    """Tracks placed in their own recordings (each with which that is, and its id), on the timeline: and the last on a
    recording has the change after it where the next recording starts, which no track goes past."""
    out = {}
    for k, (n, id, seg) in enumerate(placed):
        seg = seg.moved(every[n].base)
        if k + 1 < len(placed) and placed[k + 1][0] != n:
            seg = dataclasses.replace(seg, split_after=Candidate(every[n + 1].base, SILENT))
        out[id] = seg
    return out


def meet(plan: Plan) -> bool:
    """Put the end of each track that runs straight into the next where that one starts, once they're placed. With no gap
    between two of them, that's the change itself, unless the start was set by hand; and if the person said that they don't
    run on, each has a little more either side of it. Whether there was any."""
    any_met = False
    for i, (a, b) in enumerate(zip(plan.items, plan.items[1:])):
        one, two = a.segment, b.segment
        change, more = one.split_after and one.split_after.time, plan.shared(i)
        if plan.runs_on(i):
            if one.runs_on and b.trim_in is None:
                two.cut_start = two.music_start = change
            one.cut_end = two.cut_start
            one.music_end = one.cut_end if one.runs_on else min(one.music_end, one.cut_end)
        elif more:
            if a.last.trim_out is None:
                one.music_end, one.cut_end = change, change + more
            if b.trim_in is None:
                two.cut_start, two.music_start = change - more, change
        else:
            continue
        any_met = True
    return any_met


# --- splitting and joining ----------------------------------------------------------------------------------------

def split(plan: Plan, index: int, time_in_recording: float, *, start_there: bool = True) -> None:
    """Split track `index` in two at this time (s, on the timeline): what's after it is a track of its own. That starts there,
    as if set by hand (`start_there`), or where its music does. It's a track of the release's that isn't on the recording
    if one is about as long (one joined to it here first), else one the release doesn't have."""
    from .plan import MIN_TRACK
    it, t = plan.track(index), time_in_recording - plan.offset
    seg = it.segment
    if not seg.cut_start + MIN_TRACK <= t <= seg.cut_end - MIN_TRACK:
        raise LeadertapeError(f"{format_time(time_in_recording)} isn't in “{it.out_title}”, or it's too near its start or "
                              f"end: both halves have to be at least {MIN_TRACK:g} s long.")
    length = (seg.cut_end - t) * (plan.speed_fix(index) or 1.0)
    cleaned, end, runs_on = cleaned_ids(plan), it.last.trim_out, it.last.runs_on
    new = next((p for k, p in enumerate(it.parts) if fits(length, [x.length_given for x in it.parts[k:]])), None)
    if new is not None:
        found = found_tracks(plan.items)
        plan.overrides[next(a.id for a, b in zip(found, found[1:]) if b is new)] = t
        new.joined = False
    else:
        new = split_off(plan, f"split {time_in_recording:.3f}", t, it.release_id, missing_track(plan, it, length))
        new.make = it.make
        plan.items.insert(index + 1, new)
    plan.resegment()                                     # (first, to know which half each track joined to it is in)
    # An end set by hand is where the second half ends; the first ends where its music does.
    it.last.trim_out, new.last.trim_out = None, end
    it.last.runs_on, new.last.runs_on = None, runs_on
    new.trim_in = t if start_there else None
    replace(plan, cleaned | ({new.id} if it.id in cleaned else set()))


def split_off(plan: Plan, id: str, at: float, release: str, track: Track | None) -> Item:
    """A track split off at `at` (s, analysed audio)."""
    from .plan import Item
    taken, one, n = {it.id for it in flat(plan.items)}, id, 1
    while one in taken:
        n += 1
        one = f"{id} ({n})"
    catno = next((it.catno for it in plan.items if it.release_id == release), "")
    return Item(**row_of(plan.found[release], track, catno), id=one, release_id=release, track=track, cut=at)


def row_of(rel: Release, track: Track | None, catno: str) -> dict:
    """What a track that was split off has of its release, as a found one has from the tracklist."""
    from ..catalogs import discogs
    return {"title": track.title if track else "", "artist": discogs.clean_artist((track and track.artist) or rel.artist),
            "album": rel.album, "listed": None, "catno": catno}


def fits(length: float, given: list[float | None]) -> bool:
    return all(given) and abs(length - sum(given)) <= FITS_S


def missing_track(plan: Plan, it: Item, length: float) -> Track | None:
    """The track of `it`'s release that isn't on the recording and is nearest to this long, if one is near enough: of two
    as near, the first."""
    on = {id(x.track) for x in flat(plan.items) if x.track}
    near = [t for t in plan.releases[it.release_id].tracks if id(t) not in on and fits(length, [t.duration])]
    return min(near, key=lambda t: abs(t.duration - length), default=None)


def at_a_join(plan: Plan, index: int) -> bool:
    """Whether the change after track `index` is where one recording ends and the next begins."""
    return index + 1 < len(plan.items) and plan.items[index].recording != plan.items[index + 1].recording


def can_join(plan: Plan, index: int) -> bool:
    """Whether track `index` can be joined with the next: there is one, on the same side of the same record. One split
    off can always be put back."""
    if not 0 <= index < len(plan.items) - 1:
        return False
    a, b = plan.items[index], plan.items[index + 1]
    return b.cut is not None or (a.release_id, a.recording, a.side) == (b.release_id, b.recording, b.side)


def join(plan: Plan, index: int) -> None:
    """Join track `index` with the next: the two are one file, with the first's title. A track that was split off is
    put back as it was."""
    it = plan.track(index)
    if not can_join(plan, index):
        raise LeadertapeError(f"“{it.out_title}” can't be joined: there's no track after it on its side.")
    following, cleaned = plan.items[index + 1], cleaned_ids(plan)
    if following.cut is None:
        following.joined = True
    else:
        if following.parts:                       # (they're joined to this one now, with where the last of them ends)
            it.parts += following.parts
        else:
            it.last.trim_out, it.last.runs_on = following.trim_out, following.runs_on
        plan.items.remove(following)
    replace(plan, cleaned)


def separate(plan: Plan, id: str) -> None:
    """Make a track that's joined to the one before it a track of its own again, as it was."""
    host = next((it for it in plan.items if any(p.id == id for p in it.parts)), None)
    if host is None:
        raise LeadertapeError("That track isn't joined to another.")
    cleaned = cleaned_ids(plan)
    next(p for p in host.parts if p.id == id).joined = False
    replace(plan, cleaned | ({id} if host.id in cleaned else set()))


def replace(plan: Plan, cleaned: set[str]) -> None:
    """Place the tracks again after a change to which there are. `cleaned`: the ids of those the cleanup is for, which the
    plan has by their place in the list."""
    plan.resegment()
    clean = plan.options.clean
    if clean and clean.tracks is not None:
        clean.tracks = {n for n, it in enumerate(plan.items, 1) if it.id in cleaned} or {0}


def cleaned_ids(plan: Plan) -> set[str]:
    clean = plan.options.clean
    return {it.id for n, it in enumerate(plan.items, 1) if not clean or clean.tracks is None or n in clean.tracks}


# --- as it's kept, and taken back ---------------------------------------------------------------------------------

def cuts(plan: Plan) -> list[dict]:
    """Each track the person split off, as it's saved."""
    return [{"id": it.id, "at": it.cut, "release_id": it.release_id, "release_track": plan.release_track(it)}
            for it in plan.items if it.cut is not None]


def saved_cuts(tracks: list[dict], cuts: list[dict], found: dict[str, Release]) -> list[dict]:
    """What a saved plan has of each track split off (`cuts`), as it has of those ID tracks found (`tracks`)."""
    catno = {t["release_id"]: t["catno"] for t in reversed(tracks)}
    out = []
    for c in cuts:
        rel, n = found[c["release_id"]], c["release_track"]
        out.append({**row_of(rel, None if n is None else rel.tracks[n], catno.get(c["release_id"], "")),
                    "id": c["id"], "release_id": c["release_id"], "release_track": n, "cut": c["at"]})
    return out


def arrangement(plan: Plan) -> dict:
    """Everything the person set that a split or a join changes, for the page to send back to undo one (`rearrange`)."""
    every = flat(plan.items)
    return {
        "cuts": [{**c, "tags": it.tags, "make": it.make}
                 for c, it in zip(cuts(plan), (it for it in plan.items if it.cut is not None))],
        "joined": [it.id for it in every if it.joined],
        "trims": {it.id: {"start": it.trim_in, "end": it.trim_out} for it in every
                  if it.trim_in is not None or it.trim_out is not None},
        "runs_on": {it.id: it.runs_on for it in every if it.runs_on is not None},
        "changes": dict(plan.overrides),
        "cleaned": sorted(cleaned_ids(plan)) if plan.options.clean and plan.options.clean.tracks is not None else None}


def rearrange(plan: Plan, was: dict) -> None:
    """Put the tracks back as an `arrangement` has them."""
    there, cleaned = {it.id: it for it in flat(plan.items)}, was["cleaned"]
    found, new = found_tracks(plan.items), []
    for c in was["cuts"]:
        rel, n = plan.found.get(c["release_id"]), c["release_track"]
        if rel is None or (n is not None and not 0 <= n < len(rel.tracks)):
            raise LeadertapeError("That can't be undone: the tracks have been ID'd again since.")
        it = there.get(c["id"]) or split_off(plan, c["id"], c["at"], c["release_id"], None if n is None else rel.tracks[n])
        it.cut, it.tags, it.make = c["at"], dict(c["tags"]), c["make"]
        new.append(it)
    for it in (*found, *new):
        it.parts = []
        trim = was["trims"].get(it.id, {})
        it.trim_in, it.trim_out, it.joined = trim.get("start"), trim.get("end"), it.id in was["joined"]
        it.runs_on = was["runs_on"].get(it.id)
    plan.items, plan.overrides = [*found, *new], dict(was["changes"])
    replace(plan, {it.id for it in plan.items} if cleaned is None else set(cleaned))


# --- which of the release's a track is ----------------------------------------------------------------------------

def set_which(plan: Plan, index: int, release_track: int | None) -> None:
    """Say that track `index` is this one of its release's (its place in the release's list), or none of them: it has that
    one's title, artist and number, and is compared with its length. Where it starts and ends doesn't change, nor does
    any other track."""
    it = plan.track(index)
    rel = plan.found[it.release_id]
    if release_track is not None and not 0 <= release_track < len(rel.tracks):
        raise LeadertapeError("That isn't one of the release's tracks.")
    become(it, rel, release_track)
    if it.track is not None:             # (a title typed for one the release doesn't have is all there is of it)
        it.tags = {}
    plan.resegment()


def become(it: Item, rel: Release, release_track: int | None) -> None:
    """Make a track this one of its release's, keeping what ID tracks had it as."""
    was = it.as_found or {"title": it.title, "artist": it.artist, "listed": it.listed, "track": it.track}
    it.track = None if release_track is None else rel.tracks[release_track]
    it.as_found = None if it.cut is not None or it.track is was["track"] else was
    row = was if it.track is was["track"] else {**row_of(rel, it.track, it.catno), "listed": None}
    it.title, it.artist, it.listed = row["title"], row["artist"], row["listed"]


def not_recorded(plan: Plan) -> list[str]:
    """The tracks on the releases that aren't on the recording, a line for each release: as ID tracks had it, but for what
    the person said since of which track is which."""
    if not any((it.cut is not None and it.track) or it.as_found for it in flat(plan.items)):
        return plan.unrecorded
    names = {key: f"{rel.artist} – {rel.album}: " for key, rel in plan.found.items()}
    out = []
    for key, rel in plan.found.items():
        on = {id(x.track) for x in flat(plan.items) if x.release_id == key and x.track}
        if missing := [t.title for t in rel.tracks if id(t) not in on]:
            out.append(names[key] + ", ".join(missing))
    return out + [line for line in plan.unrecorded if not line.startswith(tuple(names.values()))]


def joined_note(plan: Plan) -> list[str]:
    """What the report says of the tracks that are joined."""
    said = [f"{name(it)} has {' and '.join(name(p) for p in it.parts)} in it" for it in plan.items if it.parts and it.make]
    return [f"Joined into one file: {'; '.join(said)}."] if said else []


def quoted(titles: list[str]) -> str:
    """Tracks one after another, by their titles: “A”, “A” and “B”, or “A” to “D”."""
    ends = [f"“{title}”" for title in ([titles[0], titles[-1]] if len(titles) > 1 else titles)]
    return (" and " if len(titles) == 2 else " to ").join(ends)


def name(it: Item) -> str:
    return f"{it.position} {it.out_title}" if it.position and it.position != it.out_title else f"“{it.out_title}”"
