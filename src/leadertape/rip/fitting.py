"""Whether a release picked in the release info box fits the recording: whether its track lengths line up with the
gaps in the music (`recorded.fit`), before ID tracks puts starts and ends where that release says.

A release that doesn't fit is often another pressing of the same album (a test pressing with a track fewer, a CD
with a bonus track, a radio edit): up to two other pressings are read, vinyl first, then the earliest, and the first
that fits is named. Each is a request to the catalog, so only the pick is checked, never every result.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from .. import LeadertapeError, paths
from ..catalogs import links, musicbrainz, search
from ..catalogs.metadata import Release
from ..catalogs.services import Services
from ..events import log
from ..sound import track_edges
from . import recorded, recording_cache, release_info

OTHERS = 2                  # other pressings read, at most, for one that fits


@dataclass
class Checked:
    fits: bool | None       # None: it couldn't be told (no lengths, or the catalog couldn't be reached)
    says: str               # what the page says about it: why it doesn't fit, or why it couldn't be told
    other: str = ""         # a pressing that fits, when one was found: its link
    speed: bool = False     # it doesn't fit as recorded, but would with a side at the right speed (`says` says which)


def check(recording: Path, start: float, link: str, services: Services) -> Checked:
    """Whether the release at `link` fits the recording (read from `start`, in seconds)."""
    try:
        unreached: list[str] = []
        rel = release_info.read_link(link, services, unreached)
    except LeadertapeError as e:
        return Checked(fits=None, says=f"Couldn't check it against the recording: {e}")
    lengths = [t.duration for t in rel.tracks]
    if not any(lengths) and unreached:
        # (Its lengths would have come from another catalog, which didn't answer: not the release's doing. ID tracks
        # reads it again, and asks again.)
        return Checked(fits=None, says=f"Its lengths come from {' or '.join(unreached)}, which couldn't be reached "
                                       "just now, so it can't be checked against the recording.")
    if not any(lengths):
        return Checked(fits=None, says="It has no track lengths, so it can't be checked against the recording.")
    db = sound(recording, start)
    fit = recorded.fit(lengths, db, [side(t.position) for t in rel.tracks])
    if fit.adds_up:
        return Checked(fits=None, says="Its lengths add up to the music on the recording, but some of its tracks run "
                                       "into each other with no gap, so they can't be checked one by one.")
    if fit.fits is not False:
        return Checked(fits=True, says="")
    if fit.speeds:
        return Checked(fits=False, says=wrong_speed(rel, fit), speed=True)
    other = next((o for o in others(rel, link, services) if recorded.fit([t.duration for t in o.tracks], db).fits), None)
    return Checked(fits=False, says=misfit(rel, other), other=other.source_url or "" if other else "")


def sound(recording: Path, start: float):
    """The recording's level, as ID tracks reads it (its analysis copy, kept in the cache for ID tracks too)."""
    cache = paths.cache_folder(recording_cache.recording_checksum(recording))
    cache.mkdir(parents=True, exist_ok=True)
    x, _, _ = recording_cache.analysis_copy(recording.resolve(), cache, start)
    return track_edges.sound_db(x)


def side(position: str) -> str:
    """A track's side, from its position ("B" for B2), or "" for none."""
    m = re.match(r"\s*([A-Za-z]+)", position or "")
    return m.group(1).upper() if m else ""


def wrong_speed(rel: Release, fit: recorded.Fit) -> str:
    """"Side B looks to have been recorded at 33⅓ rpm, though it plays at 45: its music runs 12:01, where its tracks
    add up to 9:03. …\""""
    says = []
    for name, ratio in fit.speeds.items():
        at, plays = ("33⅓", "45") if ratio > 1 else ("45", "33⅓")
        said = (f"{f'Side {name}' if name else 'The recording'} looks to have been recorded at {at} rpm, though it "
                f"plays at {plays}")
        # (The stretches of music that are only this side's tracks: one with another side's too says nothing of it.)
        here = [(k, j, m) for (k, j), m in zip(fit.runs, fit.music)
                if all(side(t.position) == name for t in rel.tracks[k:j])]
        if here:
            tracks = [t for k, j, _ in here for t in rel.tracks[k:j]]
            listed = "its track is" if len(tracks) == 1 else "its tracks add up to"
            said += (f": its music runs {clock(sum(m for *_, m in here))}, where {listed} "
                     f"{clock(sum(t.duration or 0 for t in tracks))}")
        says.append(said + ".")
    return " ".join(says) + (" Recorded at the right speed, it would fit; as it is, ID tracks could put starts and "
                             "ends in the wrong places.")


def clock(seconds: float) -> str:
    s = round(seconds)
    return f"{s // 60}:{s % 60:02d}"


def misfit(rel: Release, other: Release | None) -> str:
    """"Its tracks don't line up with the gaps in the recording, … FER004TP lists 3 tracks; FER004, which fits,
    lists 4.\""""
    def named(r: Release) -> str:
        return catno(r) or "This pressing"
    says = ("Its tracks don't line up with the gaps in the recording, so ID tracks could put starts and ends in the "
            f"wrong places. {named(rel)} lists {count(rel)}")
    if other is not None:
        name = catno(other) or "another pressing"
        says += f"; {name}, which fits, lists {len(other.tracks)}"
    return says + "."


def count(rel: Release) -> str:
    return f"{len(rel.tracks)} track" + ("" if len(rel.tracks) == 1 else "s")


def catno(rel: Release) -> str:
    return next((c for _, c in rel.catnos if c), "") or (rel.label or "").rpartition(" – ")[2]


def others(rel: Release, link: str, services: Services):
    """Up to two other pressings of the same album, read, with lengths: vinyl first, then the earliest; not one with
    the same catalogue number (its tracks are the same)."""
    kind = links.kind(link)
    cat = next((c for c in services.catalogs if c.name == kind and hasattr(c, "pressings")), None)
    if cat is None:
        return
    try:
        album = cat.album(rel)
        hits = cat.pressings(album, rel.artist, musicbrainz.turn()) if album else []
    except LeadertapeError as e:
        log(f"  Couldn't list the other pressings: {e}")
        return
    mine = search.catno_key(catno(rel))
    tried = 0
    for h in sorted(hits, key=lambda h: (not h.vinyl, search.dated(h.date or h.year))):
        if tried == OTHERS:
            return
        if h.link.rstrip("/") == (rel.source_url or link).rstrip("/") or (mine and search.catno_key(h.catno) == mine):
            continue
        tried += 1
        try:
            other = release_info.read_link(h.link, services)
        except LeadertapeError:
            continue
        if any(t.duration for t in other.tracks):
            yield other

