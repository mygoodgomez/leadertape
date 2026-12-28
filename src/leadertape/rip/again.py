"""ID tracks run again on a rip whose tracks were ID'd, for another release, or with another recording added to it: what
the person did to the tracks, taken from the plan as it was to the new one (`keep`).

A recording that both have is the same, so what's about a moment in it goes by time: where a track starts or ends, a change moved,
where a track was split or joined, a click marked. What's about a track (its tags, whether it's made and cleaned) goes to
the same track of the new release: the one with its title, or else its position (its number, on a release with none). The
rest is the rip's, and stays."""

import copy
import dataclasses
from dataclasses import dataclass

from .. import LeadertapeError
from ..catalogs.metadata import Track, similar
from ..inputs import format_length
from ..sound.sound_types import Segment
from . import arranging
from .plan import Item, Plan, moved_mark, split_id

NEAR = 30.0         # (s) a start or an end set by hand is the new track's whose own is at most this far from it...
SAME = 2.0          # (s) ...or the one that's where it was before it was moved, to within this
ALIKE = 0.8         # how alike two titles are, at least, to be the same track's

Places = dict[str, Segment]             # where tracks are, by id


@dataclass
class Kept:
    """What the page says was kept: start and end points set by hand, and tracks left out."""
    edges: bool = False
    left_out: bool = False


def keep(old: Plan, new: Plan) -> Kept:
    """Give the new plan what the person did to the old. What there's no place for in it is said in its notes; what was
    done in a recording that it hasn't got goes with that."""
    old = moved_onto(old, new)
    for on in old.sources:
        on.sound_db()                                # (worked out once, for the copies too)
    by_itself = _places(old, {})                     # each old track where Leadertape would have it by itself...
    now = _places(old, old.overrides)                # ...and with the changes between them where they were moved to
    same = same_tracks(old, new, now)
    lost: list[str] = []

    _keep_settings(old, new)
    _keep_releases(old, new)
    new.marks = copy.deepcopy(old.marks)
    new.report.settled |= old.report.settled | {_renamed(check, same) for check in old.report.settled}

    _keep_changes(old, new, by_itself)
    for it in arranging.flat(old.items):
        if it.cut is not None and not _starts_a_new_track(it, old, new, by_itself):
            _keep_cut(it, old, new, lost)
    _keep_edges(old, new, by_itself, lost)
    _keep_which(old, new, now)
    for it in arranging.found_tracks(old.items):
        if to := same.get(it.id):
            to.make = it.make
            if to.track is None or not it.unlisted:      # (a title typed for want of one goes, once the release has one)
                to.tags = {k: v for k, v in it.tags.items() if v != getattr(to.track, k, None)}
    _keep_joins(old, new, now, lost)
    _keep_runs_on(old, new, now)
    _keep_cleaned(old, new, same)

    new.report.notes += lost
    every = arranging.flat(new.items)
    return Kept(edges=bool(new.overrides) or any(it.trim_in is not None or it.trim_out is not None or it.cut is not None
                                                 for it in every),
                left_out=any(not it.make for it in every))


def moved_onto(old: Plan, new: Plan) -> Plan:
    """The old plan with its recordings where the new one has them on its timeline, and without those it hasn't got."""
    now = {r.checksum: r.at for r in new.recordings}
    if all(now.get(r.checksum) == r.at for r in old.recordings):
        return old                                   # (another was added after them, at most)
    old = copy.deepcopy(old)
    by = {r.checksum: now[r.checksum] - r.at for r in old.recordings if r.checksum in now}
    first = old.recordings[0].checksum
    there = lambda x: (x.recording or first) in by                                          # noqa: E731
    every = {it.id: it for it in arranging.flat(old.items)}
    changes = {c.id: every[c.track] for c in old.report.checks if c.kind == "split" and c.track in every}
    settled = set()
    for id in old.report.settled:                    # (a check on a change is known by when that is)
        if id in changes and there(changes[id]):
            settled.add(split_id(float(id.split(":")[1].split()[0]) + by[changes[id].recording]))
        elif id.split(":")[0] not in ("split", "hum", "channels"):
            settled.add(id)
    old.report.settled = settled
    fixed = {(f.kind, f.recording or first) for f in old.fixing()}
    old.overrides = {id: t + by[every[id].recording] for id, t in old.overrides.items() if id in every and there(every[id])}
    old.marks = [moved_mark(m, by[m.recording or first]) for m in old.marks if there(m)]
    for it in every.values():
        if there(it) and (later := by[it.recording or first]):
            it.segment = it.segment and it.segment.moved(later)
            for name in ("change", "split", "trim_in", "trim_out", "cut"):
                if (t := getattr(it, name)) is not None:
                    setattr(it, name, t + later)
    where = {r.checksum: r for r in old.recordings}
    old.items = [it for r in new.recordings for it in old.items if (it.recording or first) == r.checksum]
    old.recordings = [dataclasses.replace(where[r.checksum], at=r.at) for r in new.recordings if r.checksum in where]
    old.faults = [f for f in old.faults if there(f)]
    old.options.fixes = {old.fault_key(f) for f in old.faults if (f.kind, f.recording or first) in fixed}
    if old.offset:                                   # (another may be the one that's read from the start point)
        old.levels = {}
    return old


def _places(plan: Plan, overrides: dict[str, float]) -> Places:
    """Where each of its tracks would be with no start or end set by hand, none joined, and these changes moved."""
    alone = copy.deepcopy(plan)
    alone.overrides = dict(overrides)
    for it in arranging.flat(alone.items):
        it.trim_in = it.trim_out = None
        it.joined = False
    arranging.place_tracks(alone)
    return {it.id: it.segment for it in alone.items}


# --- which track is which -----------------------------------------------------------------------------------------

def same_tracks(old: Plan, new: Plan, now: Places) -> dict[str, Item]:
    """The new plan's track for each the old plan found (by its id): the one with its title, or else its position. For one
    the person said is another of its release's, it's the one that's the same stretch of the recording; and so it is for
    every track, to or from a record that isn't released, whose tracks are only called by their places."""
    olds, news, out = arranging.found_tracks(old.items), arranging.found_tracks(new.items), {}
    by_time = {it.id for it in olds if it.as_found or it.unlisted or news[0].unlisted}

    def pair(alike) -> None:
        for n, it in enumerate(olds):
            if it.id in out:
                continue
            free = [(alike(it, to), -abs(k - n), k) for k, to in enumerate(news) if all(to is not x for x in out.values())]
            if free and (best := max(free))[0]:
                out[it.id] = news[best[2]]

    def by_title(it: Item, to: Item) -> float:
        score = 0 if it.id in by_time else similar(it.title, to.title)
        return score + (it.position == to.position) if score >= ALIKE else 0           # (of two with one title, its place)

    for it in olds:
        if it.id in by_time and (to := _same_stretch(now[it.id], news)) and all(to is not x for x in out.values()):
            out[it.id] = to
    pair(by_title)
    pair(lambda it, to: it.id not in by_time and bool(it.called) and it.called.upper() == to.called.upper())
    return out


def _same_stretch(seg: Segment, tracks: list[Item]) -> Item | None:
    """The track that's mostly this stretch of the recording, as it is mostly that track."""
    def shared(it: Item) -> float:
        a, b = it.segment, seg
        both = min(a.cut_end, b.cut_end) - max(a.cut_start, b.cut_start)
        return both / max(a.cut_end - a.cut_start, b.cut_end - b.cut_start)
    best = max(tracks, key=shared)
    return best if shared(best) > 0.5 else None


def _same_in(track: Track, tracks: list[Track]) -> int | None:
    """Which of these is the same track: by its title, or else its position."""
    alike = [(similar(track.title, t.title), t.position == track.position, -n) for n, t in enumerate(tracks)]
    if alike and (best := max(alike))[0] >= ALIKE:
        return -best[2]
    place = lambda t: (t.position or str(t.number)).upper()                          # noqa: E731
    return next((n for n, t in enumerate(tracks) if place(t) == place(track)), None)


def _lists_the_same(old: Plan, new: Plan, was: str, now: str) -> bool:
    """Whether two releases have the same tracks, so one that isn't on the first isn't on the second either."""
    return [t.title for t in old.found[was].tracks] == [t.title for t in new.found[now].tracks]


def _renamed(check: str, same: dict[str, Item]) -> str:
    """The id of a check that was dismissed, about its track as the new plan names it."""
    kind, _, rest = check.partition(":")
    for was, it in same.items():
        if rest == was or rest.startswith(f"{was}:"):
            return f"{kind}:{it.id}{rest[len(was):]}"
    return check


# --- the rip's own ------------------------------------------------------------------------------------------------

def _keep_settings(old: Plan, new: Plan) -> None:
    """The EQ, the output, and the corrections that are on, of what there still is to correct. (The cleanup goes by the
    list of tracks, once that's done: `_keep_cleaned`.)"""
    was, now = old.options, new.options
    now.eq, now.output, now.speed, now.keep_removed = copy.deepcopy((was.eq, was.output, was.speed, was.keep_removed))
    fixed = {(f.kind, old.source_of(f).checksum) for f in old.fixing()}
    now.fixes = {new.fault_key(f) for f in new.faults if (f.kind, new.source_of(f).checksum) in fixed}
    now.fix_wow = was.fix_wow and not new.wow_why()
    now.fix_speed = was.fix_speed and not new.speed_why()


def _keep_releases(old: Plan, new: Plan) -> None:
    """What was changed of a release's info, when the new one has the same artist and album."""
    for key, edits in old.release_edits.items():
        index = next((i for i, it in enumerate(new.items) if it.release_id == key), None)
        if index is None:
            continue
        if tags := {"album_artist" if name == "artist" else name: v for name, v in edits.items() if name != "art_file"}:
            new.set_tags(index, **tags)
        if "art_file" in edits:
            new.set_cover(key, old.releases[key].art_file)


def _keep_cleaned(old: Plan, new: Plan, same: dict[str, Item]) -> None:
    """The cleanup, for every track but those it wasn't for before."""
    clean = copy.deepcopy(old.options.clean)
    if clean and clean.tracks is not None:
        on = arranging.cleaned_ids(old)
        off = {same[it.id].id if it.id in same else it.id for it in old.items if it.id not in on}
        those = {n for n, it in enumerate(new.items, 1) if it.id not in off}
        clean.tracks = None if len(those) == len(new.items) else those or {0}
    new.set_cleanup(clean, copy.deepcopy(old.options.loud))


# --- what goes by time --------------------------------------------------------------------------------------------

def _nearest(at: float, was: float, places: list[float | None], others: list[float]) -> int | None:
    """Which of these (each new track's own start, say) is the one the person put at `at`, that was at `was`: the one
    that's there by itself now, or that's still where it was, or else the nearest to where it was put, if it's near
    enough. Not one that's another old track's (`others`: their own starts)."""
    def its_own(place: float) -> bool:
        return min(abs(place - at), abs(place - was)) <= min((abs(place - x) for x in others), default=NEAR)
    for want, within in ((at, SAME), (was, SAME), (at, NEAR)):
        near = [i for i, place in enumerate(places)
                if place is not None and abs(place - want) <= within and its_own(place)]
        if near:
            return min(near, key=lambda i: abs(places[i] - want))
    return None


def _keep_changes(old: Plan, new: Plan, by_itself: Places) -> None:
    """The changes between tracks that were moved by hand."""
    places = [it.segment.split_after.time if it.segment.split_after and not arranging.at_a_join(new, i) else None
              for i, it in enumerate(new.items)]
    had = {id: seg.split_after.time for id, seg in by_itself.items() if seg.split_after}
    for id, at in old.overrides.items():
        if id not in had:
            continue
        i = _nearest(at, had[id], places, [time for x, time in had.items() if x != id])
        if i is not None:
            new.overrides[new.items[i].id] = at
    if new.overrides:
        new.resegment()


def _starts_a_new_track(it: Item, old: Plan, new: Plan, by_itself: Places) -> bool:
    """Whether the new release has a track of its own where this one was split off: one that starts about there, where ID
    tracks had none start before. Then it's that track, with the release's title."""
    had = [by_itself[x.id].cut_start for x in arranging.found_tracks(old.items)]
    return any(abs(x.segment.cut_start - it.cut) <= NEAR and all(abs(x.segment.cut_start - at) > SAME for at in had)
               for x in new.items[1:] if x.cut is None)


def _keep_cut(it: Item, old: Plan, new: Plan, lost: list[str]) -> None:
    """Split the new track that plays where this one was split off, in the same place."""
    index = next((i for i, x in enumerate(new.items) if x.segment.cut_start <= it.cut < x.segment.cut_end), None)
    try:
        if index is None:
            raise LeadertapeError("No track plays there.")
        new.split(index, it.cut + new.offset, start_there=False)
    except LeadertapeError:
        lost.append(f"The split at {format_length(it.cut + new.offset)} wasn't kept: no track of this release plays there.")
        return
    to = new.items[index + 1]
    to.id, to.make = it.id, it.make
    rel = new.found[to.release_id]
    if it.track is not None and (n := _same_in(it.track, rel.tracks)) is not None:
        arranging.become(to, rel, n)
    elif it.track is None and _lists_the_same(old, new, it.release_id, to.release_id):
        arranging.become(to, rel, None)
    if to.track is None or it.track is not None:         # (a title typed for want of one goes, once the release has one)
        to.tags = dict(it.tags)
    new.resegment()


def _keep_edges(old: Plan, new: Plan, by_itself: Places, lost: list[str]) -> None:
    """The starts and ends set by hand. The changes between the new tracks are moved as far as those need."""
    own = {"start": [it.segment.cut_start for it in new.items], "end": [it.segment.cut_end for it in new.items]}
    put: dict[str, dict[int, float]] = {"start": {}, "end": {}}

    def not_kept(edge: str, at: float) -> None:
        lost.append(f"The {edge} you'd set at {format_length(at + new.offset)} wasn't kept: no track of this release "
                    f"{edge}s near there.")

    had = {"start": {id: seg.cut_start for id, seg in by_itself.items()},
           "end": {id: seg.cut_end for id, seg in by_itself.items()}}
    for it in arranging.flat(old.items):
        for edge, at in (("start", it.trim_in), ("end", it.trim_out)):
            if at is None:
                continue
            i = _nearest(at, had[edge][it.id], own[edge], [time for id, time in had[edge].items() if id != it.id])
            if i is None or i in put[edge]:
                not_kept(edge, at)
            else:
                put[edge][i] = at
    for i, it in enumerate(new.items[:-1]):
        change = it.segment.split_after
        if new.items[i + 1].cut is not None or change is None or arranging.at_a_join(new, i):
            continue
        at = min(max(change.time, put["end"].get(i, 0.0)), put["start"].get(i + 1, change.time))
        if at != change.time:
            new.overrides[arranging.before_change(new.items, i)] = at
    new.resegment()
    for edge, those in put.items():
        for i, at in those.items():
            try:
                new.set_trim(i, **{edge: at + new.offset})
            except LeadertapeError:                      # (next to nothing of the track would be left)
                not_kept(edge, at)


def _keep_which(old: Plan, new: Plan, now: Places) -> None:
    """Which of its release's tracks the person said a track is: that one of the new release's, for the new track that's
    the same stretch of the recording."""
    for it in arranging.found_tracks(old.items):
        to = it.as_found and _same_stretch(now[it.id], new.items)
        if not to:
            continue
        rel = new.found[to.release_id]
        if it.track is not None and (n := _same_in(it.track, rel.tracks)) is not None:
            arranging.become(to, rel, n)
        elif it.track is None and _lists_the_same(old, new, it.release_id, to.release_id):
            arranging.become(to, rel, None)
    new.resegment()


def _keep_runs_on(old: Plan, new: Plan, now: Places) -> None:
    """Which tracks the person said run straight into the next, or don't: for the new track that ends where the old one did."""
    ends = [it.segment.split_after and it.segment.split_after.time for it in new.items]
    for it in arranging.flat(old.items):
        at = it.runs_on is not None and now[it.id].split_after
        if at and (near := [i for i, end in enumerate(ends) if end is not None and abs(end - at.time) <= SAME]):
            new.items[min(near, key=lambda i: abs(ends[i] - at.time))].last.runs_on = it.runs_on
    new.resegment()


def _keep_joins(old: Plan, new: Plan, now: Places, lost: list[str]) -> None:
    """Join the new tracks where the old ones were joined, if the new release still has two there."""
    for it in arranging.flat(old.items):
        if not it.joined:
            continue
        when = now[it.id].cut_start
        starts = [x.segment.cut_start for x in new.items]
        i = min(range(1, len(starts)), key=lambda n: abs(starts[n] - when), default=None)
        if i is None or min(now, key=lambda id: abs(now[id].cut_start - starts[i])) != it.id:
            continue                                     # (they're one there: what starts next is another)
        if arranging.can_join(new, i - 1):
            new.join(i - 1)
        else:
            lost.append(f"{arranging.name(new.items[i - 1])} and {arranging.name(new.items[i])} aren't joined any more: "
                        "they're on two sides of this release.")
