"""Finding the release for a tracklist: read from its link, or looked up in the catalogs (`services`), or, when none has
it, made from the tracklist itself. Nothing here needs the recording.
"""

import copy
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import LeadertapeError, inputs
from ..catalogs import discogs, genres, links, metadata, tracklist
from ..catalogs.services import Services
from ..events import log
from . import art
from .plan import NO_GENRE, Check, Item, Report


@dataclass
class Group:
    """One release's tracks, as the tracklist gives them, and the release they're from."""
    block: tracklist.Block
    items: list[Item]                       # (none of one that isn't released: they're found from the gaps, unreleased.py)
    lines: list[int] = field(default_factory=list)         # the line each is on in the tracklist; none for a link's own tracks
    release: metadata.Release | None = None
    whole: bool = False                     # its items are the whole release; the recording decides which are on it
    warnings: list[tuple[Item, str]] = field(default_factory=list)   # (item, text), raised once it's settled which
    #                                                                  tracks were recorded
    checks: list[Check] = field(default_factory=list)      # those raised about its release's tags and cover
    count: int | None = None                # how many tracks one that isn't released has, if that's given


def find_releases(text: str, report: Report, services: Services
                  ) -> tuple[list[Group], dict[str, metadata.Release]]:
    """The tracks a tracklist (`text`) names, a group for each release (`in_order` has them as they're listed); and the
    releases, by the key their tracks have as `release_id`. What's to say about it goes in the `report`; a tracklist or a
    link that can't be read raises. It takes nothing of the recording's: which of the tracks are on it is for
    `pipeline.analyse`, after."""
    tl = tracklist.parse(text)
    for line in tracklist.describe(tl) + tl.notes:
        log(f"  {line}")
    report.notes += tl.notes
    if tl.not_released:
        groups = [not_released(tl, report)]
    else:
        groups = [g for block in tl.blocks for g in groups_of(block, tl.source, report, services, lookup=tl.lookup)]
    releases: dict[str, metadata.Release] = {}
    for g in groups:
        key = g.release.key
        while key in releases and releases[key] is not g.release:
            key += " ·"
        releases[key] = g.release
        for it in g.items:
            it.release_id = key
        for c in g.checks:
            c.release = key
    name_tracks([it for g in groups for it in g.items], releases)
    return groups, releases


def in_order(groups: list[Group]) -> list[Item]:
    """Every group's tracks in the order they're listed, which is the order they were recorded in. A group's needn't be
    together: a compilation typed out has a group for each artist, wherever theirs are on it. A link's own tracks go where
    the link is, after what's listed before it."""
    placed, last = [], 0
    for g in groups:
        placed += zip(g.lines or [last] * len(g.items), g.items, strict=True)
        last = max([last, *g.lines])
    return [it for _, it in sorted(placed, key=lambda p: p[0])]


def name_tracks(items: list[Item], releases: dict[str, metadata.Release]) -> None:
    """Give each track its id: its release's key with its position there ("A1"), or its title for one with no position;
    or, for one that isn't on its release, a made-up one from the title it was given. So the same track has the same
    id whenever its tracks are ID'd, whichever of the others were recorded. Two alike on a release (a title it has
    twice) are told apart by which comes first on it, and a track that's in the tracklist twice by a number too."""
    taken = set()
    for it in items:
        label = lambda t: t.position.strip() or t.title                        # noqa: E731
        if it.track is None:
            name, n = f"{it.title} (not on it)", 1
        else:
            name, n = label(it.track), 0
            for t in releases[it.release_id].tracks:
                n += label(t) == name
                if t is it.track:
                    break
        name = f"{it.release_id} | {name}"
        it.id = name if n == 1 else f"{name} ({n})"
        while it.id in taken:
            n += 1
            it.id = f"{name} ({n})"
        taken.add(it.id)


def not_released(tl: tracklist.Tracklist, report: Report) -> Group:
    """A record that isn't released: a release of what the tracklist says of it, and no tracks."""
    block = tl.blocks[0]
    g = Group(block=block, items=[], count=tl.count, release=metadata.Release(
        artist=discogs.clean_artist(block.artist), album=block.album, year="", genre="", total=0, tracks=[], art_url=None,
        source="none"))
    finish_release(g, tl.source, report)
    return g


def groups_of(block: tracklist.Block, source: str, report: Report, services: Services, *, lookup: bool = True) -> list[Group]:
    """The tracks of one release in the tracklist, with the release found for them: read from its link,
    or looked up in the catalogs. A block with no release artist (a compilation typed out) is looked up
    per track artist, as before; but a mix is one release, whoever its tracks are by. Without `lookup`, one that's typed is
    used as it is."""
    if block.link:
        rel = read_link(block.link, services)
        g = Group(block=block, items=[], release=rel, whole=block.whole)
        if block.rows:
            for r in filter_only(block.rows, block, rel):
                g.lines.append(r.line)
                t = match_row(r, rel)
                it = item_of(r, block)
                it.track = t
                if t is None:
                    g.warnings.append((it, f"“{it.title}” isn't on the release at the link ({rel.album}); "
                                           "it gets no track number."))
                g.items.append(it)
        else:
            tracks = rel.tracks
            if block.only:
                tracks = [t for t in tracks if any(names_track(x, t) for x in block.only)]
                missing = [x for x in block.only if not any(names_track(x, t) for t in rel.tracks)]
                if missing:
                    raise LeadertapeError(f"Tracks: {', '.join(missing)} isn't on {rel.artist} – {rel.album}, whose "
                                        "tracks are " + ", ".join(t.position or str(t.number) for t in rel.tracks) + ".")
            g.items = [Item(title=t.title, artist=discogs.clean_artist(t.artist or rel.artist), album=rel.album,
                            listed=None, catno=block.catno, track=t) for t in tracks]
            g.whole = not block.only
        if block.album:
            rel.album = block.album                    # the album name typed with a link wins
        finish_release(g, source, report)
        return [g]

    rows = filter_only(block.rows, block, None)
    if block.artist or block.mix:
        parts = [rows]
    else:
        by_artist: dict[str, list[tracklist.Row]] = {}
        for r in rows:
            by_artist.setdefault(discogs.clean_artist(r.artist), []).append(r)
        parts = list(by_artist.values())
    groups = []
    for part in parts:
        g = Group(block=block, items=[item_of(r, block) for r in part], lines=[r.line for r in part], whole=block.whole)
        artist = discogs.clean_artist(block.artist)
        if block.mix:
            artist = artist or ("Various" if block.album else "")
            lookup = lookup and bool(artist)                # (there's nothing to find one with no name by)
        else:
            artist = artist or g.items[0].artist
        g.release = (find_release(artist, block.album, block.catno, g.items, source, report, services) if lookup else
                     typed_release(g.items, part, artist))
        for n, it in enumerate(g.items):
            # (By its place in one made from the list: two of its tracks can have one title.)
            it.track = g.release.tracks[n] if g.release.source in ("typed", "tracklist") else g.release.track(it.title)
            if it.track is None:
                g.warnings.append((it, f"“{it.title}” isn't in the tracklist found for {g.release.album}; "
                                       "it gets no track number."))
        finish_release(g, source, report)
        groups.append(g)
    return groups


def item_of(r: tracklist.Row, block: tracklist.Block) -> Item:
    return Item(title=r.title, artist=discogs.clean_artist(r.artist or block.artist), album=block.album,
                listed=inputs.parse_time(r.time) if r.time else None, catno=block.catno,
                starts=float(tracklist.seconds(r.starts)) if r.starts else None)


def names_track(name: str, t: metadata.Track) -> bool:
    """Whether a `Tracks:` entry (a position, a number or a title) names this track."""
    n = name.strip().rstrip(".").upper()
    return (bool(t.position) and n == t.position.upper()) or n == str(t.number) or (
        len(name) > 3 and metadata.similar(name, t.title) >= 0.8)


def filter_only(rows: list[tracklist.Row], block: tracklist.Block, rel: metadata.Release | None
                ) -> list[tracklist.Row]:
    """The rows a `Tracks:` line names (all of them without one)."""
    if not block.only:
        return rows
    def named(r: tracklist.Row, x: str) -> bool:
        x = x.strip().rstrip(".")
        return (bool(r.position) and x.upper() == r.position.upper()) or (len(x) > 3 and metadata.similar(x, r.title) >= 0.8)
    kept = [r for r in rows if any(named(r, x) for x in block.only)]
    missing = [x for x in block.only if not any(named(r, x) for r in rows)]
    if missing:
        raise LeadertapeError(f"Tracks: {', '.join(missing)} isn't among the tracks listed.")
    return kept


def match_row(r: tracklist.Row, rel: metadata.Release) -> metadata.Track | None:
    """The release's track for a row: by title, else by position."""
    t = rel.track(r.title)
    if t is None and r.position:
        t = next((t for t in rel.tracks if names_track(r.position, t)), None)
    return t


def read_link(url: str, services: Services, unreached: list[str] | None = None) -> metadata.Release:
    """The release at `url`, its missing lengths filled in where they can be (fill_lengths: a catalog asked for them
    that couldn't be reached goes in `unreached`)."""
    kind = links.kind(url)
    cat = next((c for c in services.catalogs if c.name == kind), None)
    if cat is None:
        raise LeadertapeError(f"{url}: {links.unknown()}")
    log(f"Reading {links.describe(url)}…", step="release")
    rel = cat.read(url)
    if rel is None or not rel.tracks:
        raise LeadertapeError(f"{url} has no tracklist Leadertape can read. Paste the tracklist instead.")
    rel.source_url = rel.source_url or url
    lengths = fill_lengths(rel, services, unreached)
    log(f"  Found on {cat.label}: {rel.source_url} ({rel.artist} – {rel.album}, {len(rel.tracks)} tracks"
        + (f"; the lengths from {lengths}" if lengths else "") + ")")
    return rel


def fill_lengths(rel: metadata.Release, services: Services, unreached: list[str] | None = None) -> str | None:
    """A release missing track lengths (as many Discogs vinyl releases are) gets them from the very same pressing in
    another catalog, when one can find it exactly (`Catalog.same_pressing`: MusicBrainz), and its cover if it has
    none. Only the lengths it's missing: its titles, artists, year, label and genre stay its own. Says where they're
    from ("MusicBrainz: <its link>"), or None when nothing was filled in. A catalog that can't be reached is let go:
    the release is used as it is (and its name goes in `unreached`)."""
    if not rel.tracks or all(t.duration for t in rel.tracks):
        return None
    for cat in services.catalogs:
        if cat.name == rel.source:
            continue
        try:
            same = cat.same_pressing(rel)
        except LeadertapeError as e:
            log(f"  Couldn't ask {cat.label} for the lengths: {e}")
            if unreached is not None:
                unreached.append(cat.label)
            continue
        if same is None or not any(not t.duration and o.duration for t, o in zip(rel.tracks, same.tracks)):
            continue
        for t, o in zip(rel.tracks, same.tracks):
            t.duration = t.duration or o.duration
        rel.art_url = rel.art_url or same.art_url
        return f"{cat.label}: {same.source_url}"
    return None


def find_release(artist: str, album: str, catno: str, members: list[Item], source: str, report: Report,
                 services: Services) -> metadata.Release:
    """Each searchable catalog in turn (Discogs with Leadertape's key or a token, then MusicBrainz). If none has it,
    the release is made from the tracklist itself."""
    titles = [it.title for it in members]
    first = members[0]
    log(f"Looking up {artist} – {album or '(no album name)'}…", step="release")
    searched = [c for c in services.catalogs if c.searchable]
    unreached = []
    for cat in searched:
        try:
            rel = looked_up(cat, artist, album, titles, catno, services)
        except LeadertapeError as e:          # offline, or the catalog is down: the tracklist is enough to go on
            log(f"  Couldn't search {cat.label}: {e}")
            unreached.append(cat.label)
            continue
        if rel:
            lengths = fill_lengths(rel, services)
            log(f"  Found on {cat.label}: {rel.source_url}" + (f" (the lengths from {lengths})" if lengths else ""))
            return keep_album(rel, first.album, source)
    hint = f"A {links.sources()} link fills in the rest."
    if not any(c.name == "discogs" for c in searched) and not report.discogs_hint_given:
        report.discogs_hint_given = True
        report.notes.append("No Discogs token is set, so Discogs wasn't searched. A free token lets Leadertape find "
                            "vinyl-only releases by itself (see the README).")   # (only a copy without the app's key)
    where = " or ".join(c.label for c in searched if c.label not in unreached)
    why = f"wasn't found on {where}" if where else "wasn't looked up"
    if unreached:
        why += f" ({' and '.join(unreached)} couldn't be reached)"
    report.warn(f"{album or first.title} {why}, so it is tagged from the tracklist alone. {hint}", "release",
                about="lookup", release=f"{artist} — {album}")
    return tracklist_release(members, artist)


LOOKUPS_KEPT_FOR = 6 * 3600        # (s) a lookup's release is kept this long (Discogs's terms: 6 hours at most)


def looked_up(cat, artist: str, album: str, titles: list[str], catno: str, services: Services
              ) -> metadata.Release | None:
    """`cat.find`'s release, kept a while in `services.lookups` when that's given: the same lookup isn't asked
    for again (the page's, then ID tracks'). A copy each time: the release found is changed as it's used."""
    if services.lookups is None:
        return cat.find(artist, album, titles, catno)
    key = (cat.name, artist, album, tuple(titles), catno)
    now = time.monotonic()
    for old in [k for k, (at, _) in services.lookups.items() if now - at > LOOKUPS_KEPT_FOR]:
        del services.lookups[old]
    if key not in services.lookups:
        services.lookups[key] = (now, cat.find(artist, album, titles, catno))
    return copy.deepcopy(services.lookups[key][1])


def lookup(text: str, services: Services) -> tuple[metadata.Release | None, str]:
    """The release ID tracks will look up for a typed list (one release, with its artist and album, and no link),
    as `find_release` will find it, and the line searched for it ("Artist Album"); (None, "") for anything else, or
    when no catalog finds it. A catalog that can't be reached raises, as in `find_release`."""
    try:
        t = tracklist.parse(text)
    except tracklist.Unreadable:
        return None, ""
    if not t.lookup or len(t.blocks) != 1 or t.blocks[0].link or not t.blocks[0].artist or not t.blocks[0].album:
        return None, ""
    block = t.blocks[0]
    members = [item_of(r, block) for r in filter_only(block.rows, block, None)]
    if not members:
        return None, ""
    artist, titles = discogs.clean_artist(block.artist), [it.title for it in members]
    line = f"{artist} {block.album}"
    unreached = None
    for cat in (c for c in services.catalogs if c.searchable):
        try:
            if rel := looked_up(cat, artist, block.album, titles, block.catno, services):
                return rel, line
        except LeadertapeError as e:
            unreached = unreached or e
    if unreached:
        raise unreached
    return None, line


def finish_release(g: Group, source: str, report: Report) -> None:
    """What the tracklist says about the release (Year:, Label:, Art:, Genre:, Style:) beats the catalog's;
    then the genre is chosen from the style tags."""
    rel, block = g.release, g.block
    key = rel.key                                # (find_releases puts right that of a second release of the name)
    rel.year = block.year or rel.year
    rel.label = block.label or rel.label
    name = f"{rel.artist} – {rel.album}"
    if block.art and not art.is_link(block.art):
        path = Path(block.art).expanduser()
        if not path.is_absolute():
            g.checks.append(report.warn(f"{name}: the Art: line's {block.art} needs its whole path, as in "
                                        "~/Pictures/cover.jpg.", "art", about="line", release=key))
        elif not path.is_file() or art.probe(path) is None:
            g.checks.append(report.warn(f"{name}: the Art: line's {block.art} isn't an image Leadertape can read "
                                        f"({art.IMAGE_KINDS}).", "art", about="line", release=key))
        else:
            rel.art_url = str(path)
    else:
        rel.art_url = block.art or rel.art_url
    if rel.source == "discogs" and not rel.art_url and not discogs.usable():
        report.notes.append(f"{name}: no cover, as Discogs only gives covers with a token. Choose one under "
                            "Edit release info, or give an Art: line with an image link or file.")
    typed = block.genre and source != "discogs"          # a Discogs page's Genre: is only "Electronic" and the like
    if typed:
        rel.genre = genres.broad(block.genre) or block.genre.strip()
        return
    tags = list(dict.fromkeys(block.styles + ([block.genre] if block.genre else []) + rel.style_hints))
    genre = genres.choose(tags)
    if not genre and rel.looked_up:
        said = ", ".join(tags)
        g.checks.append(report.warn(f"No genre for {name}" + (f" (it's tagged {said})" if said else "")
                                    + ": set one under Edit release info, or add a Genre: line.", "release",
                                    about=NO_GENRE, release=key))
    rel.genre = genre
    rel.style_hints = tags


def keep_album(rel: metadata.Release, album: str, source: str) -> metadata.Release:
    """A pasted Discogs page's album name wins (the vinyl release's own name); otherwise the source's."""
    if album and source == "discogs":
        rel.album = album
    rel.album = rel.album or album
    return rel


def typed_release(members: list[Item], rows: list[tracklist.Row], artist: str) -> metadata.Release:
    """The release of a list that isn't looked up: each track as it's typed, its position too."""
    rel = tracklist_release(members, artist)
    rel.source = "typed"
    for t, r in zip(rel.tracks, rows, strict=True):
        t.position = r.position
    return rel


def tracklist_release(members: list[Item], artist: str) -> metadata.Release:
    tracks = [metadata.Track(number=0, title=it.title, artist=it.artist, duration=it.listed) for it in members]
    return metadata.Release(artist=artist, album=members[0].album, year="", genre="", total=0,
                            tracks=tracks, art_url=None, source="tracklist")
