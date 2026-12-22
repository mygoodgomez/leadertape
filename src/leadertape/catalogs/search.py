"""Searching the catalogs for a release, from the release info box: a line of words (the artist and album, say), a
catalogue number or a barcode, and the releases found, grouped by album.

Each catalog that can be searched (services.Catalog.search) gives its own hits, one a pressing. Here they're put
together: a Discogs master and a MusicBrainz release group are one album when the artist and the title match (after
`norm` and `album_base`), and the same pressing in both is one row, by its barcode, or else its label and catalogue
number together (as `musicbrainz.same_pressing` finds it). A merged row shows Discogs's data and picks Discogs's link:
Decision: Discogs's link wins, as rips keep the link picked (missing lengths still come from MusicBrainz, as now).

The pressings in an album go vinyl first, then the earliest; on the same year, rows in both catalogs first, then
Discogs's alone, then MusicBrainz's. The albums go as the catalogs found them, Discogs's first, except that those with
every word of the line in them (in their artist, title, labels or catalogue numbers) go first, and when there are any,
only those show, with any that a catalogue number or barcode found: a catalog's search finds every release with any
one of the words in it.

`Searches` asks every catalog at once, each in a thread of its own, and keeps what they answered for a while, so the
same words aren't asked for twice, and "Back to the results" asks for nothing.
"""

import hashlib
import re
import threading
import time
import urllib.parse
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

from .. import LeadertapeError, paths
from . import metadata
from .metadata import album_base, norm

SHOWN = 5                       # pressings shown of each album, before "N more pressings"
CATNO_AT_MOST = 16              # a line this short is searched as a catalogue number too
BARCODE_DIGITS = 11             # a run of this many digits or more is searched as a barcode


@dataclass
class Hit:
    """One pressing, as one catalog's search found it."""
    source: str                 # "discogs" or "musicbrainz"
    id: str                     # the catalog's own id for it
    link: str                   # its page: what a pick puts in the box
    artist: str
    title: str
    year: str = ""              # "2019", or ""
    date: str = ""              # as precise as the catalog has it ("2019-05-03"): for the order
    country: str = ""
    label: str = ""
    catno: str = ""
    barcode: str = ""           # digits only
    formats: list[str] = field(default_factory=list)    # ["Vinyl", '12"', "EP"], as the catalog says them
    vinyl: bool = False
    tracks: int | None = None   # how many, when the search says (MusicBrainz's does, Discogs's doesn't)
    have: int = 0               # how many people have it in their collections there (Discogs's), for the order
    cover: str | None = None    # a small picture of it, as the engine serves it (`cover_path`)
    album: str = ""             # its album at the catalog, for the rest of its pressings: "discogs:master:123",
                                # "musicbrainz:release-group:<id>", or "" for one with none


@dataclass
class Row:
    """A pressing as the list shows it: Discogs's hit, MusicBrainz's, or both when they're the same pressing."""
    discogs: Hit | None = None
    musicbrainz: Hit | None = None

    @property
    def shown(self) -> Hit:
        """The hit whose data is shown, and whose link a pick puts in the box: Discogs's, when there's one."""
        return self.discogs or self.musicbrainz     # type: ignore[return-value]

    @property
    def tracks(self) -> int | None:
        return self.shown.tracks if self.shown.tracks is not None else (self.musicbrainz and self.musicbrainz.tracks)

    def key(self) -> tuple:
        """Vinyl first, then the earliest; on the same date, in both catalogs, then Discogs's, then MusicBrainz's, and
        the one most people have first (of pressings that look the same, the page shows the first)."""
        both = self.discogs is not None and self.musicbrainz is not None
        return (not self.vinyl, dated(self.date), 0 if both else 1 if self.discogs else 2, -self.shown.have)

    @property
    def vinyl(self) -> bool:
        return any(h.vinyl for h in (self.discogs, self.musicbrainz) if h)

    @property
    def date(self) -> str:
        """The earliest the two say."""
        return min((dated(h.date or h.year) for h in (self.discogs, self.musicbrainz) if h), default=dated(""))


@dataclass
class Album:
    """One album's pressings found: its artist and title, and its rows in order."""
    artist: str
    title: str
    rows: list[Row]
    albums: list[str]           # its albums at the catalogs (Hit.album), for the rest of its pressings
    found: int = 0              # where the catalogs' answers first had it (Discogs's, then MusicBrainz's)

    @property
    def first(self) -> Row:
        return self.rows[0]


def dated(text: str) -> str:
    """A date to order by: "1997", "1997-01", "1997-01-20"; none goes last."""
    return text if re.match(r"\d{4}", text or "") else "9999"


def catno_key(text: str) -> str:
    """A catalogue number as it's compared: its letters and digits, in capitals ("FER 004" is "FER004")."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def barcode_key(text: str) -> str:
    return re.sub(r"\D", "", text or "").lstrip("0")


def words(text: str) -> list[str]:
    """`norm`'s words, with every dash a space first ("85–92" is "85 92", as "85-92" is)."""
    return norm(re.sub(r"[\u2010-\u2015\u2212]", " ", text)).split()


def album_key(artist: str, title: str) -> tuple[str, str]:
    """Two hits are of one album when this is the same: the artist and the title, after norm and album_base."""
    return " ".join(words(artist)), " ".join(words(album_base(title)))


def cover_path(what: str) -> str:
    """Where the page gets a hit's small picture: from the engine, which fetches it (and keeps it a while). `what` is a
    Discogs picture's address, or "mb:<release>:<release group>" for the Cover Art Archive's."""
    return "/api/search/cover?" + urllib.parse.urlencode({"of": what})


def same_pressing(a: Hit, b: Hit) -> bool:
    """Whether two hits are the same pressing: the same barcode, or else the same label and catalogue number."""
    if a.barcode and b.barcode:
        return barcode_key(a.barcode) == barcode_key(b.barcode)
    return bool(a.catno and b.catno and a.label and b.label) and catno_key(a.catno) == catno_key(b.catno) \
        and norm(a.label) == norm(b.label)


def wanted(line: str) -> dict[str, str]:
    """What a line asks for: "words" always; "catno" too when it's short (16 characters or fewer, whatever its shape:
    "FER004", "BF-123", "12 GO 7"); "barcode" when it has a run of 11 digits or more (spaces between them allowed)."""
    line = " ".join(line.split())
    out = {"words": line}
    if len(line) <= CATNO_AT_MOST:
        out["catno"] = line
    digits = re.sub(r"[\s-]", "", line)
    if re.fullmatch(r"\d{%d,}" % BARCODE_DIGITS, digits):
        out["barcode"] = digits
    return out


def grouped(hits: list[Hit]) -> list[Album]:
    """The hits, as albums of rows, in the order they were found: Discogs's first, so a MusicBrainz hit of the same
    pressing joins its row."""
    albums: dict[tuple[str, str], Album] = {}
    for h in sorted(hits, key=lambda h: h.source != "discogs"):
        album = albums.get(album_key(h.artist, h.title))
        if album is None:
            album = albums[album_key(h.artist, h.title)] = Album(artist=h.artist, title=h.title, rows=[], albums=[],
                                                                 found=len(albums))
        if h.album and h.album not in album.albums:
            album.albums.append(h.album)
        twin = None
        if h.source == "musicbrainz":
            twin = next((r for r in album.rows if r.discogs and not r.musicbrainz and same_pressing(r.discogs, h)), None)
        elif any(r.discogs and r.discogs.id == h.id for r in album.rows):
            continue                                    # (found by two of its searches)
        if twin:
            twin.musicbrainz = h
        elif not (h.source == "musicbrainz" and any(r.musicbrainz and r.musicbrainz.id == h.id for r in album.rows)):
            album.rows.append(Row(discogs=h) if h.source == "discogs" else Row(musicbrainz=h))
    for album in albums.values():
        album.rows.sort(key=Row.key)
    return list(albums.values())


def has_every_word(album: Album, line: str) -> bool:
    """Whether every word of the line is in the album's artist, title, or a pressing's label or catalogue number."""
    there = set(words(" ".join([album.artist, album.title, *(f"{h.label} {h.catno} {catno_key(h.catno)}"
                                                               for r in album.rows for h in (r.discogs, r.musicbrainz) if h)])))
    return set(words(line)) <= there


def by_code(album: Album, line: str) -> bool:
    """Whether a pressing of it has the line as its catalogue number or barcode."""
    want = wanted(line)
    return any(h and (("catno" in want and catno_key(h.catno) == catno_key(want["catno"]))
                      or ("barcode" in want and barcode_key(h.barcode) == barcode_key(want["barcode"])))
               for r in album.rows for h in (r.discogs, r.musicbrainz))


def ordered(albums: list[Album], line: str) -> list[Album]:
    """The albums to show, in order (see the top of this module)."""
    every = [a for a in albums if has_every_word(a, line) or by_code(a, line)]
    return sorted(every or albums, key=lambda a: (not has_every_word(a, line), a.found))


# --- asking the catalogs -------------------------------------------------------------------------------------------

FIRST_WAIT = 1.5                # (s) the list shows once every catalog has answered, or this long after asking
LAST_WAIT = 10.0                # (s) a catalog's answer after this isn't waited for
KEPT_FOR = 30 * 60              # (s) a search's answers are kept this long (Discogs's terms: 6 hours at most)
KEPT = 30                       # and this many searches at most


@dataclass
class Run:
    """One line asked of every catalog: each one's answer, as it comes."""
    line: str
    started: float
    asked: dict[str, Future]    # catalog label → its answer (a list of hits), or the error it raised

    def hits(self) -> tuple[list[Hit], list[str], list[str]]:
        """What's come so far: the hits, the catalogs still to answer, and those that couldn't."""
        hits, waiting, failed = [], [], []
        for label, f in self.asked.items():
            if not f.done():
                waiting.append(label)
            elif f.exception() is not None:
                failed.append(label)
            else:
                hits += f.result()
        return hits, waiting, failed


@dataclass
class Answer:
    line: str
    albums: list[Album]
    waiting: list[str]          # catalogs still to answer: ask again for what they add
    failed: list[str]           # catalogs that couldn't answer
    asked: list[str]            # every catalog asked


class Searches:
    """The searches from the release info box: each line asked of every catalog that can search (`catalogs()`, each
    with a `search(line, turn)`), at once, and kept a while (see above)."""

    def __init__(self, catalogs):
        self.catalogs = catalogs
        self.runs: OrderedDict[str, Run] = OrderedDict()
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="search")

    def ask(self, line: str, *, again: bool = False) -> Answer:
        """The albums found for `line`: once every catalog has answered, or 1.5 s after it was first asked, with what
        had come by then. `again`: asked once more for what was still to come, which is waited for (10 s at most)."""
        line = " ".join(line.split())
        if not line:
            raise LeadertapeError("Nothing to search for.")
        run = self._run(line)
        wait_until = run.started + (LAST_WAIT if again else FIRST_WAIT)
        for f in run.asked.values():
            try:
                f.exception(timeout=max(0.0, wait_until - time.monotonic()))
            except TimeoutError:
                break
        hits, waiting, failed = run.hits()
        if time.monotonic() >= run.started + LAST_WAIT:
            failed, waiting = failed + waiting, []
        return Answer(line=line, albums=ordered(grouped(hits), line), waiting=waiting, failed=failed,
                      asked=list(run.asked))

    def _run(self, line: str) -> Run:
        from . import musicbrainz            # (imported here: it imports this module)
        with self.lock:
            now = time.monotonic()
            for old in [k for k, r in self.runs.items() if now - r.started > KEPT_FOR]:
                del self.runs[old]
            run = self.runs.get(line)
            if run is None or any(f.done() and f.exception() is not None for f in run.asked.values()):
                mine = musicbrainz.turn()
                run = Run(line=line, started=now, asked={
                    c.label: self.pool.submit(c.search, line, mine) for c in self.catalogs() if c.searchable
                    and hasattr(c, "search")})
                self.runs[line] = run
            self.runs.move_to_end(line)
            while len(self.runs) > KEPT:
                self.runs.popitem(last=False)
            return run

    def pressings(self, albums: list[str], artist: str, title: str) -> list[Album]:
        """Every pressing of an album, from its albums at the catalogs (Album.albums), merged as a search's are."""
        from . import musicbrainz
        mine = musicbrainz.turn()
        asked = []
        for album in albums:
            source, _, rest = album.partition(":")
            cat = next((c for c in self.catalogs() if c.name == source and hasattr(c, "pressings")), None)
            if cat:
                asked.append(self.pool.submit(cat.pressings, rest.rpartition(":")[2], artist, mine))
        hits = []
        for f in asked:
            try:
                hits += f.result(timeout=LAST_WAIT)
            except Exception:  # noqa: BLE001  (a catalog that can't answer: the rows already shown stay)
                continue
        for h in hits:                       # (all of this album, whatever each pressing's own title says)
            h.artist, h.title = artist, title
        return grouped(hits)


# --- the pressings' small pictures ---------------------------------------------------------------------------------

class Covers:
    """A pressing's small picture (`cover_path`), fetched by the engine and kept in the cache: a Discogs picture for
    up to 6 hours (Discogs's terms), the Cover Art Archive's for a week. That there's none is kept a day."""
    KEPT_FOR = {"discogs": 6 * 3600, "musicbrainz": 7 * 86400}
    NONE_KEPT_FOR = 86400
    ARCHIVE = "https://coverartarchive.org"

    def __init__(self):
        self.lock = threading.Lock()

    @staticmethod
    def discogs(url: str) -> bool:
        """Whether `url` is a Discogs picture: only those are fetched for the page, nothing else."""
        return bool(re.match(r"https://i\.discogs\.com/[\w./%:~=+-]+$", url or ""))

    def get(self, what: str):
        """The picture's file, or None when there's none (or it can't be had just now)."""
        mb = re.fullmatch(r"mb:([0-9a-f-]{36}):([0-9a-f-]{36})?", what or "")
        if not (mb or self.discogs(what)):
            return None
        kind = "musicbrainz" if mb else "discogs"
        folder = paths.cache() / "search-covers"
        name = hashlib.sha256(what.encode()).hexdigest()[:32]
        path, none = folder / f"{name}.jpg", folder / f"{name}.none"
        now = time.time()
        if path.exists() and now - path.stat().st_mtime < self.KEPT_FOR[kind]:
            return path
        if none.exists() and now - none.stat().st_mtime < self.NONE_KEPT_FOR:
            return None
        urls = [what] if not mb else [f"{self.ARCHIVE}/release/{mb[1]}/front-250"] + (
            [f"{self.ARCHIVE}/release-group/{mb[2]}/front-250"] if mb[2] else [])
        for url in urls:
            try:
                body = metadata.fetch(url, attempts=1)
            except LeadertapeError:
                continue
            if body[:3] == b"\xff\xd8\xff" or body[:8] == b"\x89PNG\r\n\x1a\n":
                folder.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(f".{threading.get_ident()}.part")
                tmp.write_bytes(body)
                tmp.replace(path)
                return path
        folder.mkdir(parents=True, exist_ok=True)
        none.touch()
        return None
