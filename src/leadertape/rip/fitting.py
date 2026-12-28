"""Whether a release picked in the release info box fits the recording: whether its track lengths line up with the
gaps in the music (`recorded.fit`), before ID tracks puts starts and ends where that release says.

A release that doesn't fit is often another pressing of the same album (a test pressing with a track fewer, a CD
with a bonus track, a radio edit): up to two other pressings are read, vinyl first, then the earliest, and the first
that fits is named. Each is a request to the catalog, so only the pick is checked, never every result.
"""

import re
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .. import LeadertapeError, paths
from ..catalogs import links, musicbrainz, search
from ..catalogs.metadata import Release
from ..catalogs.services import Services
from ..events import log
from ..sound import track_edges
from . import recorded, recording_cache, release_info

OTHERS = 2                  # other pressings read, at most, for one that fits
ANOTHER = "another pressing"        # one that fits, with no catalogue number to call it by


# After why it couldn't be told, what happens then.
BY_ITSELF = " ID tracks finds the gaps by itself, and you check them in Review."


@dataclass
class Checked:
    fits: bool | None       # None: it couldn't be told (no lengths, or the catalog couldn't be reached)
    says: str               # why, in a line: what fits, why it doesn't, or why it couldn't be told
    name: str = ""          # the release's catalogue number, when it has one
    tracks: int = 0         # how many it lists
    other: str = ""         # a pressing that fits, when one was found: its link
    other_name: str = ""    # and its catalogue number, or "another pressing"
    speed: bool = False     # it doesn't fit as recorded, but would with a side at the right speed (`says` says which)


def check(recordings: list[Path], start: float, link: str, services: Services) -> Checked:
    """Whether the release at `link` fits the recordings, in order (the first read from `start`, in seconds)."""
    try:
        unreached: list[str] = []
        rel = release_info.read_link(link, services, unreached)
    except LeadertapeError as e:
        return Checked(fits=None, says=str(e))
    lengths = [t.duration for t in rel.tracks]
    told = partial(Checked, name=catno(rel), tracks=len(rel.tracks))
    if not any(lengths) and unreached:
        # (Its lengths would have come from another catalog, which didn't answer: not the release's doing. ID tracks
        # reads it again, and asks again.)
        return told(fits=None, says=f"Its lengths come from {' or '.join(unreached)}, which couldn't be reached just now."
                                    + BY_ITSELF)
    if not any(lengths):
        return told(fits=None, says="It has no track lengths." + BY_ITSELF)
    db = [sound(recording, 0.0 if n else start) for n, recording in enumerate(recordings)]
    fit = recorded.fit(lengths, db, [side(t.position) for t in rel.tracks])
    if fit.adds_up:
        return told(fits=None, says=f"Its lengths add up to the music on the {those(recordings)}, but some of its tracks "
                                    "run into each other with no gap, so they can't be checked one by one.")
    if fit.fits is not False:
        return told(fits=True, says=fitted(len(fit.kept), len(rel.tracks), those(recordings)))
    if fit.speeds:
        return told(fits=False, says=wrong_speed(rel, fit), speed=True)
    other = next((o for o in others(rel, link, services) if recorded.fit([t.duration for t in o.tracks], db).fits), None)
    return told(fits=False, says=misfit(rel, other), other=other.source_url or "" if other else "",
                other_name=(catno(other) or ANOTHER) if other else "")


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


def those(recordings: list[Path]) -> str:
    return "recording" if len(recordings) == 1 else "recordings"


def fitted(kept: int, tracks: int, on: str = "recording") -> str:
    """"All 4 of its tracks end at a gap in the music.", or, with only a side of the record recorded, that those do."""
    if kept < tracks:
        return (f"{kept} of its {tracks} tracks {'is' if kept == 1 else 'are'} on the {on}, and "
                f"{'ends' if kept == 1 else 'each ends'} at a gap in the music.")
    return {1: "Its one track ends at a gap in the music.", 2: "Both of its tracks end at a gap in the music."}.get(
        tracks, f"All {tracks} of its tracks end at a gap in the music.")


def misfit(rel: Release, other: Release | None) -> str:
    """"It lists 2 tracks. FER004, which fits, lists 4.\""""
    if other is None:
        return f"It lists {count(len(rel.tracks))}, and the gaps don't line up."
    name = catno(other) or ANOTHER.capitalize()
    return f"It lists {count(len(rel.tracks))}. {name}, which fits, lists {len(other.tracks)}."


def count(tracks: int) -> str:
    return f"{tracks} track" + ("" if tracks == 1 else "s")


def catno(rel: Release) -> str:
    """Its catalogue number, on its own or at the end of its label ("Ferric Records – FER004"), or "" for none."""
    return next((c for _, c in rel.catnos if c), "") or (rel.label or "").partition(" – ")[2]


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

