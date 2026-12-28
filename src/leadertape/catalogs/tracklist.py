"""The tracklist, as text: Leadertape's own format, a release link, a tracklist copied from a page (Discogs
above all), or something typed by hand.

Leadertape's format:

    Artist: DJ Chupacabra
    Album: Modem
    Cat: HAWS009

    A1  Modem               5:41
    A2  Second Track        6:02
    B1  Another One         4:30

`Artist:` and `Album:` apply to the tracks below them; a new `Album:` partway down starts another release.
Without `Artist:` (a compilation), each track is written `Artist – Title`. One track per line, in the
order they were recorded. The vinyl position (A1, B2, 1.) and the length (m:ss) are optional. Lines
starting with # are ignored. The older form, one `Title | Artist | Album | m:ss` line per track, is read too.

More header lines, all optional: `Cat:` (catalogue number), `Link:` (a Bandcamp, Discogs or MusicBrainz
page for the release), `Year:`, `Genre:`, `Label:`, `Style:` (style tags, which choose the genre),
`Art:` (a cover image URL) and `Tracks:` (which of the release's tracks were recorded, by position:
`Tracks: A1, B2`). Header names may be misspelt a little ("Albm:").

`Lookup: none` says there's no release to look up. Over a list, it's used as it's typed, and no catalog is asked. With no
tracks listed, the record is one that isn't released (a white label, a dubplate): its tracks are found from the gaps in
the recording, as many as `Count: 4` says, or, without it, as many as there are.

Leniency, for text that isn't in that form:
- A link on its own is a release: its whole tracklist, and the recording decides which tracks are on it.
- A tracklist copied from a Discogs release page: the title line ("Artist – Album"), the Label, Released
  and Style lines, and the tracks, without the credits, headings and the sections after the tracklist.
  It's the whole release, as with a link.
- Typed by hand: a first line "Artist – Album" (a catalogue number or year in brackets after it is read
  too), a line "Side A" before numbered tracks, lengths in brackets or in their own line, any kind of dash.

A mix's tracks can each have the time they start, first on the line and before `Artist – Title`: m:ss or h:mm:ss, on every
line, the first 0:00 and each later than the last. That's the one form: times that aren't so aren't start times.

`parse` returns a `Tracklist` of `Block`s, one per release, and `notes` saying what it assumed or left
out, for the page to show. It raises `Unreadable` with what to add when it can't make out the tracks; when
it's a choice between a few readings (is this line the artist or the album?), with a `Question` too, whose
answers each change a line or two (`answered`).
"""

import difflib
import re
from dataclasses import dataclass, field

from .. import LeadertapeError


@dataclass
class Answer:
    """One answer to a `Question`, as the lines it changes: `lines` go in before line `at`, and the lines `drop`
    go. An Artist: line goes in before the release's first line, so it heads the release rather than starting
    another."""
    label: str                                   # as its button says it: "The artist"
    at: int                                      # line numbers count from 1, as `parse` counts them
    lines: list[str]
    drop: list[int]
    type_after: str = ""                         # the first of `lines`, when what it needs is still to be typed ("Artist: ")


@dataclass
class Question:
    """What the text leaves open, when one of a few answers settles it."""
    ask: str                                     # "Is “Mojo Rhythm” the artist or the album?"
    why: str                                     # why it can't tell
    answers: list[Answer]


class Unreadable(LeadertapeError):
    """The text has no tracks or link that Leadertape can use. `question`: what to ask, when an answer would do."""

    def __init__(self, message: str, question: Question | None = None):
        super().__init__(message)
        self.question = question


def caret(text: str, answer: Answer) -> int | None:
    """Where in `text`, as `answer` changes it (`answered`), what's still missing is typed; None when nothing is."""
    if not answer.type_after:
        return None
    return sum(len(line) + 1 for line in text.splitlines()[:answer.at - 1]) + len(answer.type_after)


def answered(text: str, answer: Answer) -> str:
    """`text` as `answer` changes it."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if n == answer.at:
            out += answer.lines
        if n not in answer.drop:
            out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


@dataclass
class Row:
    position: str
    title: str
    artist: str                  # the track's artist ("" when the release's applies)
    time: str                    # how long it is: m:ss, or ""
    line: int = 0                # where it is in the text
    starts: str = ""             # when it starts, in a mix whose every track says: m:ss or h:mm:ss


@dataclass
class Block:
    """One release: what the text says about it, and its tracks."""
    artist: str = ""
    album: str = ""
    catno: str = ""
    link: str = ""
    year: str = ""
    genre: str = ""
    label: str = ""
    styles: list[str] = field(default_factory=list)
    art: str = ""
    only: list[str] = field(default_factory=list)     # `Tracks:`: the positions (or titles) recorded
    rows: list[Row] = field(default_factory=list)
    whole: bool = False           # the rows (or the link's) are the release's whole tracklist, not what was recorded

    def has_release_info(self) -> bool:
        return bool(self.rows or self.link)

    @property
    def mix(self) -> bool:
        """Whether its tracks each have the time they start."""
        return any(r.starts for r in self.rows)


@dataclass
class Tracklist:
    blocks: list[Block]
    source: str = "other"         # where the text came from: Leadertape (its format), discogs, bandcamp, other
    notes: list[str] = field(default_factory=list)
    lookup: bool = True           # false (`Lookup: none`): no catalog is asked about what's typed
    count: int | None = None      # `Count:`: how many tracks to find, for a record that isn't released

    @property
    def not_released(self) -> bool:
        """Nothing to look up and nothing listed: its tracks are found from the gaps in the recording."""
        return not self.lookup and not any(b.has_release_info() for b in self.blocks)

    def tracks(self) -> int:
        return sum(len(b.rows) for b in self.blocks)

    def rows(self) -> list[Row]:
        """Every release's tracks, in the order they're listed. (In the older form, a release's needn't be together.)"""
        return sorted((r for b in self.blocks for r in b.rows), key=lambda r: r.line)


# --- reading pieces of a line ---------------------------------------------------------------------

DASHES = "–—−‒‐"
DASH = re.compile(r"\s+[-–—−‒‐]\s+")            # a dash between words, with spaces round it
URL = re.compile(r"^<?((?:https?://)?(?:[\w-]+\.)*(?:discogs\.com|musicbrainz\.org|bandcamp\.com)/\S*|https?://\S+)>?$", re.I)
# A1, B2, A1a, AA1; or a lone side letter (A to H) or number marked off by a dot, a bracket, a dash, a tab or two spaces.
POSITION = re.compile(
    r"^(?:((?:[A-P]|AA|BB)\d{1,2}[a-z]?|[a-h]\d{1,2})(?=[\s.):–—-])|([A-H]|AA|BB|\d{1,3})(?=[.)]|:(?!\d\d\b)|\s*[–—-]\s|\t|\s\s))"
    r"[.):]?\s*(?:[–—-]\s+)?")
NUMBERED = re.compile(r"^(\d{1,3})[.)]?\s+(?=\S)")      # "01 Title", when every track is numbered so
LONE_POSITION = re.compile(r"^(?:(?:[A-P]|AA|BB)\d{1,2}[a-z]?|[A-H]|AA|BB|\d{1,3})[.):]?$")
TIME_TEXT = r"(\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}['′]\d{2}(?:[\"″]|'')?)"
TIME = re.compile(r"\s*(?:\(" + TIME_TEXT + r"\)|\[" + TIME_TEXT + r"\]|" + TIME_TEXT + r")(?:\s*min\.?)?$", re.I)
LONE_TIME = re.compile(r"^\(?\[?" + TIME_TEXT + r"\]?\)?(?:\s*min\.?)?$", re.I)
STARTS = re.compile(r"^(\d{1,3}:[0-5]\d|\d{1,2}:[0-5]\d:[0-5]\d)\s+(?=\S)")       # the time a mix's track starts, first on its line
SIDE = re.compile(r"^(?:side\s*([A-H1-8])|([A-H])\s*[-–]?\s*side)\s*:?$", re.I)
CATNO = re.compile(r"^[A-Z0-9][A-Z0-9 .\-/]{1,16}$")
YEAR = re.compile(r"\b(19[4-9]\d|20[0-4]\d)\b")
PRICE = re.compile(r"^(?:[£$€¥]\s?\d|\d+[.,]\d{2}\s?(?:€|£|\$|eur|usd|gbp)\b)", re.I)
COUNT_LINE = re.compile(r"^(?:have|want|avg rating|ratings?|last sold|lowest|median|highest|for sale)\b.*$", re.I)
VARIOUS = {"various", "various artists", "va", "v a", "v.a."}

HEADER_KEYS = {
    "artist": "artist", "artists": "artist", "album artist": "artist", "release artist": "artist", "by": "artist",
    "album": "album", "release": "album", "release title": "album", "title": "album", "record": "album",
    "ep": "album", "lp": "album",
    "cat": "catno", "catno": "catno", "cat no": "catno", "cat number": "catno", "catalog": "catno",
    "catalogue": "catno", "catalog no": "catno", "catalogue no": "catno", "catalog number": "catno",
    "catalogue number": "catno", "catalog#": "catno", "cat#": "catno",
    "label": "label", "labels": "label", "record label": "label",
    "year": "year", "released": "year", "release date": "year", "date": "year",
    "genre": "genre", "genres": "genre",
    "style": "style", "styles": "style", "tags": "style",
    "link": "link", "url": "link", "source": "link", "discogs": "link", "bandcamp": "link", "musicbrainz": "link",
    "art": "art", "artwork": "art", "cover": "art",
    "tracks": "only", "recorded": "only", "recorded tracks": "only",
    "lookup": "lookup", "look up": "lookup",
    "count": "count", "track count": "count", "number of tracks": "count",
    # On Discogs pages, and nothing to Leadertape
    "format": "ignore", "country": "ignore", "series": "ignore", "notes": "ignore", "speed": "ignore",
    "rpm": "ignore", "barcode": "ignore", "comment": "ignore", "comments": "ignore",
}
# What two of them can say. (Beside a tab, anything else is a track with that title: "Lookup", then its length.)
SAYS = {"lookup": re.compile(r"(none|no|off)|yes|on", re.I), "count": re.compile(r"([1-9]\d?)(?:\s*tracks?)?", re.I)}
DISCOGS_KEYS = {"label", "format", "country", "released", "genre", "style"}   # as a Discogs page has them
HEADER = re.compile(r"^([A-Za-z][A-Za-z .#]{0,22}?)\s*(?::|\t)\s*(.*)$")

# Lines on a page that aren't tracks. Compared without case or punctuation at the ends.
NOISE = {
    "tracklist", "tracklisting", "track list", "track listing", "tracks", "hide credits", "show credits",
    "buy", "buy now", "buy track", "buy digital album", "buy digital track", "buy vinyl", "buy record", "lyrics", "info",
    "play", "share", "embed", "wishlist", "add to cart", "add to basket", "add to wantlist", "add to collection",
    "in stock", "out of stock", "sold out", "pre-order", "preorder", "listen", "preview", "digital album",
    "digital track", "streaming + download", "send as gift", "supported by", "edit release", "data quality",
    "copy", "more images", "image", "images", "explore", "vinyl", "cd", "cassette", "download", "release",
    "marketplace", "sell this", "add to list", "follow", "go", "name your price", "free download",
    "includes unlimited streaming via the free bandcamp app, plus high-quality download in mp3, flac and more.",
    "position", "title", "duration", "artist",
}
# A Discogs page's cover, as it copies: the image's caption, "Artist - Title album cover", on a line of its own
# before the tracks. Not the release's name (that's the line above it), and not a track.
COVER_CAPTION = re.compile(r".+\s[-–—]\s.+\salbum cover", re.IGNORECASE)
# Discogs sections that come after the tracklist: nothing after them is a track.
AFTER_TRACKS = {"credits", "notes", "barcode and other identifiers", "companies, etc.", "companies etc",
                "other versions", "versions", "reviews", "videos", "lists", "contributors", "recommendations",
                "statistics", "release notes", "more from this artist", "more from this label"}
ROLES = {   # Discogs credit roles that stand on their own ("Producer – X"); any role ending "By" counts too
    "producer", "co-producer", "executive-producer", "executive producer", "remix", "engineer", "featuring",
    "vocals", "lead vocals", "keyboards", "synthesizer", "artwork", "design", "performer", "other", "bass",
    "guitar", "drums", "percussion", "drum programming", "mastering", "mixing", "lyrics", "music", "written",
    "arranger", "composer", "lacquer cut", "photography", "liner notes", "programming", "edit", "dj mix",
}
HEADING_CELLS = {"position", "pos", "#", "no", "title", "track", "artist", "duration", "time", "length"}


def clean_line(line: str) -> str:
    line = line.replace(" ", " ").replace("​", "").replace("﻿", "").rstrip()
    return line.strip(" ")


def simple(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().strip(".:;,").strip()).lower()


def is_time(text: str) -> bool:
    return bool(LONE_TIME.match(text.strip()))


def norm_time(text: str) -> str:
    """'05:41', "5'41\"" or '(5:41)' → '5:41'."""
    m = re.search(r"(\d{1,2})[:'′](\d{2})(?::(\d{2}))?", text)
    if not m:
        return ""
    a, b, c = m.groups()
    return f"{int(a)}:{b}:{c}" if c else f"{int(a)}:{b}"


def seconds(time: str) -> int:
    """'1:02:03' → 3723."""
    out = 0
    for part in time.split(":"):
        out = out * 60 + int(part)
    return out


def header_key(name: str) -> tuple[str | None, str]:
    """('artist', '') for 'Artist', or for a near miss such as 'Artsit' ('artist', 'Artsit')."""
    key = re.sub(r"\s+", " ", name.strip().lower().rstrip(".")).replace(" #", "#").replace(".", "")
    if key in HEADER_KEYS:
        return HEADER_KEYS[key], ""
    if len(key) >= 4:
        close = difflib.get_close_matches(key, [k for k in HEADER_KEYS if len(k) >= 4], n=1, cutoff=0.8)
        if close:
            return HEADER_KEYS[close[0]], name.strip()
    return None, ""


def year_of(text: str) -> str:
    m = YEAR.search(text)
    return m.group(1) if m else ""


def is_various(artist: str) -> bool:
    return simple(artist) in VARIOUS


def same_artist(a: str, b: str) -> bool:
    def n(s):
        return re.sub(r"[^a-z0-9]+", "", re.sub(r"\s*\(\d+\)$", "", s.replace("*", "")).lower())
    return n(a) == n(b) and bool(n(a))


def split_header(text: str) -> tuple[str, str, str, str]:
    """'Artist – Album (CAT001)' → (artist, album, catno, year). A year or catalogue number in brackets at
    the end is taken off the album."""
    catno = year = ""
    while m := re.search(r"\s*[(\[]([^()\[\]]+)[)\]]\s*$", text):
        inside = m.group(1).strip()
        if re.fullmatch(r"(19|20)\d{2}", inside):
            year = inside
        elif CATNO.match(inside) and re.search(r"\d", inside) and re.search(r"[A-Z]", inside) and inside == inside.upper():
            catno = inside
        else:
            break
        text = text[:m.start()]
    parts = DASH.split(text.strip(), maxsplit=1)
    if len(parts) == 2 and simple(parts[1]) not in ("ep", "single", "lp", "album"):
        return parts[0].strip(), parts[1].strip(), catno, year
    return "", text.strip(), catno, year


def nothing() -> str:
    """Said when the text has neither tracks nor a link."""
    from . import links
    return (f"No tracks or release link found. Paste a {links.sources()} link, or the tracklist: an “Artist – Album” "
            "line, then one track per line.")


# --- the parser -----------------------------------------------------------------------------------

@dataclass
class _Line:
    n: int
    text: str
    cells: list[str]            # tab-separated cells, when there are tabs
    position: str = ""          # from a lone position line before it
    time: str = ""              # from a lone time (or a credit line ending in one) after it
    side: str = ""              # from a "Side A" line before it
    starts: str = ""            # a mix's track: the time it starts, taken off the front of `text`


def parse(text: str) -> Tracklist:
    """The tracklist in `text`. Raises Unreadable, saying what to add, if there are no tracks or links."""
    raw = [(n, clean_line(line)) for n, line in enumerate(text.splitlines(), 1)]
    lines = [(n, line) for n, line in raw if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        raise Unreadable("The tracklist is empty.")
    if all(line.count("|") == 3 for _, line in lines):
        return piped(lines)
    return _Parser(text.splitlines()).run(lines)


class _Parser:
    def __init__(self, raw: list[str]):
        self.raw = raw                               # every line, as it's typed
        self.blocks: list[Block] = [Block()]
        self.entries: list[list[_Line | tuple]] = [[]]   # per block, in order: _Line or ("key", ...)
        self.notes: list[str] = []
        self.discogs_keys: set[str] = set()
        self.artist_blank = False                    # an Artist: line with nothing after it: who it's by is still to be typed
        self.page = False                    # credits, headings or shop buttons: copied from a page
        self.bandcamp = False
        self.typed_header = False            # an Artist: or Album: line
        self.stopped = False                 # past the tracklist on a Discogs page
        self.lookup = True
        self.count: int | None = None

    @property
    def block(self) -> Block:
        return self.blocks[-1]

    def new_block(self) -> None:
        """A new release starts; the artist carries on, as it does in Leadertape's format."""
        self.blocks.append(Block(artist=self.block.artist))
        self.entries.append([])

    def started(self) -> bool:
        b = self.block
        return bool(b.rows or any(isinstance(e, _Line) for e in self.entries[-1]) or b.link)

    def run(self, lines: list[tuple[int, str]]) -> Tracklist:
        pending_key = None
        pending_pos = ""
        side = ""
        for n, line in lines:
            stripped = line.strip()
            low = simple(stripped)
            # A link, on its own or after Link:
            if URL.match(stripped) and " " not in stripped:
                self.set_link(stripped.strip("<>"))
                pending_key = None
                continue
            if low == "artist" and stripped.endswith(":"):
                self.artist_blank = True
            # The heading row of a table: Position, Title, Duration
            if all(simple(c) in HEADING_CELLS for c in re.split(r"\t+|\s{2,}", stripped)):
                continue
            # A header: Key: value, or Key: then the value on the next line (as Discogs pages copy)
            if m := HEADER.match(stripped):
                key, fuzzy = header_key(m.group(1))
                value = m.group(2).strip()
                if key in SAYS and value and not SAYS[key].fullmatch(value) and "\t" in stripped:
                    key = None
                if key:
                    if fuzzy:
                        self.notes.append(f"Read “{fuzzy}” as {key_name(key)}.")
                    if simple(m.group(1)) in DISCOGS_KEYS:
                        self.discogs_keys.add(simple(m.group(1)))
                    if value:
                        self.header(key, value, n)
                        pending_key = None
                    else:
                        pending_key = key
                    continue
            if pending_key:
                key, pending_key = pending_key, None
                if not (POSITION.match(stripped) or LONE_TIME.match(stripped)):
                    self.header(key, stripped, n)
                    continue
            if low in AFTER_TRACKS and self.started():
                self.stopped, self.page = True, True
                continue
            if self.stopped:
                continue
            if COVER_CAPTION.fullmatch(stripped) and not self.block.rows:
                self.page = True
                continue
            if low in NOISE or PRICE.match(stripped) or COUNT_LINE.match(stripped):
                if low in ("tracklist", "hide credits", "show credits", "buy track", "buy digital album", "lyrics"):
                    self.page = True
                    self.bandcamp |= low in ("buy track", "buy digital album", "lyrics")
                continue
            if m := SIDE.match(stripped):
                side = (m.group(1) or m.group(2)).upper()
                if side.isdigit():
                    side = "ABCDEFGH"[int(side) - 1]
                continue
            if LONE_TIME.match(stripped):
                self.attach_time(stripped)
                continue
            if self.is_credit(stripped):
                self.page = True
                if m := TIME.search(stripped):
                    self.attach_time(m.group(0))
                continue
            if LONE_POSITION.match(stripped):
                pending_pos = stripped.rstrip(".):")
                continue
            cells = [c.strip() for c in line.split("\t")]
            cells = [c for c in cells if c and c not in ("–", "-", "—")]
            self.entries[-1].append(_Line(n, stripped, cells if len(cells) > 1 else [], pending_pos, "", side))
            pending_pos = ""
        return self.finish()

    def set_link(self, url: str) -> None:
        """A link belongs to the release it's in; a second link starts another release."""
        if not url.lower().startswith("http"):
            url = "https://" + url
        if self.block.link:
            self.new_block()
        self.block.link = url

    def header(self, key: str, value: str, n: int) -> None:
        b = self.block
        if key in ("artist", "album"):
            self.typed_header = True
            if key == "album" and (b.album or b.rows or any(isinstance(e, _Line) for e in self.entries[-1])):
                self.new_block()
            elif key == "artist" and (b.rows or any(isinstance(e, _Line) for e in self.entries[-1])):
                self.new_block()
            setattr(self.block, key, value)
        elif key == "catno":
            self.block.catno = value
        elif key == "label":
            # Discogs: "Haws – HAWS009, Other Label – X"
            first = value.split(",")[0].strip()
            parts = DASH.split(first, maxsplit=1)
            self.block.label = parts[0].strip()
            if len(parts) == 2 and not self.block.catno and simple(parts[1]) not in ("none", "no cat"):
                self.block.catno = parts[1].strip()
        elif key == "year":
            self.block.year = year_of(value) or self.block.year
        elif key == "genre":
            self.block.genre = value
        elif key == "style":
            self.block.styles += [s.strip() for s in re.split(r"[,;/]", value) if s.strip()]
        elif key == "link":
            if URL.match(value):
                self.set_link(value.strip("<>"))
            else:
                self.notes.append(f"Left out “{value}”: it isn't a link.")
        elif key == "art":
            self.block.art = value.strip("<>")
        elif key in SAYS:
            said = SAYS[key].fullmatch(value)
            if not said:
                self.notes.append(f"Left out “{key_name(key)}: {value}”: it says “none”, or nothing." if key == "lookup" else
                                  f"Left out “{key_name(key)}: {value}”: it isn't a number of tracks, 1 to 99.")
            elif key == "lookup":
                self.lookup = not said[1]
            else:
                self.count = int(said[1])
        elif key == "only":
            self.block.only += [t.strip().rstrip(".") for t in re.split(r",|\s+(?=[A-Z]{0,2}\d)", value) if t.strip()]

    def attach_time(self, text: str) -> None:
        """A length on its own line, or at the end of a credit: the track before it."""
        for e in reversed(self.entries[-1]):
            if isinstance(e, _Line):
                if not e.time and not TIME.search(e.text) and not (e.cells and is_time(e.cells[-1])):
                    e.time = norm_time(text)
                return

    @staticmethod
    def is_credit(line: str) -> bool:
        """'Written-By – Someone', 'Producer [Additional] – X', 'Mixed By, Mastered By – Y' (Discogs credits)."""
        if POSITION.match(line) or STARTS.match(line):
            return False
        parts = DASH.split(line, maxsplit=1)
        if len(parts) != 2:
            return False
        roles = [simple(r) for r in re.sub(r"\[[^\]]*\]", "", parts[0]).split(",")]
        return all(r in ROLES or re.search(r"[- ]by$", r) for r in roles) and bool(roles)

    # --- after reading every line --------------------------------------------------------------------

    def finish(self) -> Tracklist:
        discogs = len(self.discogs_keys) >= 2
        page = self.page or discogs
        for block, entries in zip(self.blocks, self.entries):
            self.make_rows(block, [e for e in entries if isinstance(e, _Line)], page)
        rows = [r for b in self.blocks for r in b.rows]
        if self.count and not self.lookup and len(rows) == 1 and rows[0].artist and not (rows[0].position or rows[0].time):
            self.blocks = [Block(artist=rows[0].artist, album=rows[0].title)]      # (its first line, over no tracks)
        blocks = [b for b in self.blocks if b.has_release_info()]
        if not blocks and not self.lookup:
            return self.not_released()
        for b in self.blocks:
            if not b.has_release_info() and (b.artist or b.album) and b is not self.blocks[-1]:
                self.notes.append(f"Left out {b.artist or b.album}: no tracks under it.")
        if not blocks:
            last = self.blocks[-1]
            if self.count:
                raise Unreadable("“Count:” is for a record that isn't released: add a “Lookup: none” line, or type the "
                                 "tracks, one a line.")
            if last.artist or last.album:
                raise Unreadable("The tracklist has no tracks under its Artist: and Album: lines.")
            raise Unreadable(nothing())
        from . import links
        for b in blocks:
            if b.link and links.kind(b.link) is None:
                if not b.rows:
                    raise Unreadable(f"{b.link}: {links.unknown()}")
                self.notes.append(f"Left out the link {b.link}: {links.unknown()}")
                b.link = ""
            if b.link and not b.rows:
                b.whole = not b.only
            elif page and not b.only and not b.mix:
                b.whole = True
            if self.lookup and not (b.artist or b.album or b.link) and not any(r.artist or r.position or r.time for r in b.rows):
                raise Unreadable(nothing())
            for r in b.rows if self.lookup else ():      # (who it's by is needed to look it up, not to use it as it is)
                if not (r.artist or b.artist or b.link) and self.artist_blank:
                    raise Unreadable("Type the artist after “Artist:”.")
                if not (r.artist or b.artist or b.link):
                    raise Unreadable(f"Line {r.line} has no artist: add an Artist: line, or write the first line "
                                     "as “Artist – Album”, or the track as “Artist – Title”.")
        if len(blocks) > 1 and any(b.mix for b in blocks):
            raise Unreadable("Start times are for a mix in a rip of its own, and this lists more than one release.")
        if self.count:
            self.notes.append(f"Left out “Count: {self.count}”: the tracks are listed." if any(b.rows for b in blocks) else
                              f"Left out “Count: {self.count}”: the release says how many there are.")
        if not self.lookup and any(b.link for b in blocks):
            self.notes.append("A link is read, whatever “Lookup:” says.")
        source = ("discogs" if discogs else "bandcamp" if self.bandcamp else
                  "leadertape" if self.typed_header and not page else "other")
        return Tracklist(blocks=blocks, source=source, notes=list(dict.fromkeys(self.notes)), lookup=self.lookup)

    def not_released(self) -> Tracklist:
        """A record there's nothing to look up or type of, but for what its files are to be tagged with."""
        block = next((b for b in reversed(self.blocks) if b.artist or b.album), self.blocks[-1])
        if block.only:
            raise Unreadable(f"“Tracks: {', '.join(block.only)}” is which of a release's tracks were recorded. For how many "
                             "there are, write “Count: 4”.")
        return Tracklist(blocks=[block], source="leadertape", notes=list(dict.fromkeys(self.notes)), lookup=False,
                         count=self.count)

    def make_rows(self, block: Block, lines: list[_Line], page: bool) -> None:
        if not lines:
            return
        marked = [ln for ln in lines if self.has_position(ln) or self.has_time(ln) or STARTS.match(ln.text)]
        # Lines before the first track with a position or length, when there are such tracks: the release's
        # title line (and things copied with it), unless Artist: and Album: were given.
        lead: list[_Line] = []
        if marked and not (block.artist and block.album):
            first = lines.index(marked[0])
            lead, lines = lines[:first], lines[first:]
        elif not marked and not (block.artist or block.album) and len(lines) > 1:
            # Typed by hand with no positions or lengths: a first line "Artist – Album" is the title.
            if DASH.search(lines[0].text) and not all(DASH.search(ln.text) for ln in lines[1:]):
                lead, lines = lines[:1], lines[1:]
        if lead:
            self.title_from(block, lead, lines)
        self.read_starts(lines)
        numbered = bool(lines) and all(NUMBERED.match(ln.text) or ln.position for ln in lines)
        rows = [self.row(ln, numbered, block) for ln in lines]
        rows = [r for r in rows if r is not None]
        if page and rows:
            with_pos = [r for r in rows if r.position]
            if len(with_pos) >= 0.7 * len(rows) and len(with_pos) < len(rows):
                left = [r for r in rows if not r.position]
                self.notes.append("Left out " + ", ".join(f"“{r.title}”" for r in left)
                                  + ": no position, so taken for a heading.")
                rows = with_pos
        block.rows += rows

    def read_starts(self, lines: list[_Line]) -> None:
        """The time each of a mix's tracks starts, off the front of its line: when every one has one, the first is 0:00, and
        each is later than the last. If they all have one and it isn't so, it asks; if some do, they're left as they are."""
        timed = [(ln, m) for ln in lines if (m := STARTS.match(ln.text)) and not is_time(ln.text[m.end():])]
        if not timed:
            return
        if len(timed) < len(lines):
            self.notes.append((f"“{timed[0][0].text}” starts with a time, read as part of its title" if len(timed) == 1 else
                               f"{len(timed)} tracks start with a time, read as part of their titles")
                              + ": in a mix's list, every track has the time it starts.")
            return
        times = [m[1] for _, m in timed]
        back = next(((a, b) for a, b in zip(times, times[1:]) if seconds(b) <= seconds(a)), None)
        if back or seconds(times[0]):
            wrong = f"{back[1]} comes after {back[0]}" if back and not seconds(times[0]) else f"the first is {times[0]}, not 0:00"
            raise self.not_starts(f"These look like start times, but {wrong}.", timed)
        for ln, m in timed:
            ln.starts, ln.text = norm_time(m[1]), ln.text[m.end():]
            ln.cells = ln.cells[1:] if len(ln.cells) > 2 else []

    def not_starts(self, says: str, timed: list[tuple[_Line, re.Match]]) -> Unreadable:
        """What there is to ask of times that every track has and that can't be when each starts: they could be lengths, if
        none is 0:00."""
        first, last, found = timed[0][0].n, timed[-1][0].n, {ln.n: m for ln, m in timed}

        def without(then: str) -> list[str]:
            return [re.sub(r"^\s*\S+\s+", "", self.raw[n - 1]).rstrip() + then.format(found[n][1]) if n in found else self.raw[n - 1]
                    for n in range(first, last + 1)]
        why = "In a mix's list the first track starts at 0:00, and each one after it later than the last. A length goes at the end of its line."
        answers = [Answer("Leave them out", first, without(""), list(range(first, last + 1)))]
        if all(seconds(m[1]) for m in found.values()):
            answers.insert(0, Answer("They're lengths", first, without("  {}"), list(range(first, last + 1))))
        return Unreadable(f"{says} {why}", Question(says, why, answers))

    def has_position(self, ln: _Line) -> bool:
        if ln.position:
            return True
        if ln.cells:
            return bool(LONE_POSITION.match(ln.cells[0]))
        return bool(POSITION.match(ln.text))

    def has_time(self, ln: _Line) -> bool:
        return bool(ln.time or (ln.cells and is_time(ln.cells[-1])) or TIME.search(ln.text))

    def title_from(self, block: Block, lead: list[_Line], rows: list[_Line]) -> None:
        """The release's artist and album from the lines before its tracks."""
        top = lead[0].n if lead else 0                  # the release's first line, where an Artist: line goes
        used: list[_Line] = []
        for ln in lead:
            if m := re.fullmatch(r"by\s+(.+)", ln.text, re.I):          # Bandcamp: "by Artist"
                block.artist = block.artist or m.group(1).strip()
                used.append(ln)
            elif m := re.fullmatch(r"(?:(.+?)\s*[·•|]\s*)?((?:19|20)\d{2})", ln.text):   # "Electronic · 2019"
                block.year = block.year or m.group(2)
                if m.group(1):
                    block.styles.append(m.group(1).strip())
                used.append(ln)
        lead = [ln for ln in lead if ln not in used]
        dashed = [ln for ln in lead if DASH.search(ln.text) and split_header(ln.text)[0]]
        if dashed:
            ln = dashed[-1]
            artist, album, catno, year = split_header(ln.text)
            block.artist = block.artist or artist
            block.album = block.album or album
            block.catno = block.catno or catno
            block.year = block.year or year
            used.append(ln)
        elif lead and block.artist and not block.album:
            block.album = split_header(lead[0].text)[1]
            used.append(lead[0])
        elif len(lead) >= 2 and not (block.artist or block.album):
            la, lb = lead[-2], lead[-1]
            a, b = la.text, lb.text
            raise Unreadable(f"Which is the artist and which the album: “{a}” or “{b}”? Write them as one line, "
                             "“Artist – Album”, or add Artist: and Album: lines.",
                             Question(f"Which is the artist: “{a}” or “{b}”?",
                                      "There are two names before the tracks, and nothing says which is which.",
                                      # As one line in the second's place, "Artist – Album": any lines
                                      # before stay the release's lead, as they were.
                                      [Answer(f"“{a}”", lb.n, [f"{a} – {b}"], [la.n, lb.n]),
                                       Answer(f"“{b}”", lb.n, [f"{b} – {a}"], [la.n, lb.n])]))
        elif len(lead) == 1:
            text = lead[0].text
            if block.album and not block.artist:
                block.artist = text
            elif not block.album and rows and all(DASH.search(ln.text) for ln in rows):
                block.album = split_header(text)[1]          # a compilation: its tracks name their artists
            elif not block.album:
                n = lead[0].n
                raise Unreadable(f"Is “{text}” the artist or the album? Write it as “Artist – Album”, "
                                 "or add Artist: and Album: lines.",
                                 Question(f"Is “{text}” the artist or the album?",
                                          "The line before the tracks has one name, and the tracks don't say who "
                                          "they're by.",
                                          [Answer("The artist", top, [f"Artist: {text}"], [n]),
                                           # (Then the artist is still missing: the caret's put where it goes.)
                                           Answer("The album", top, ["Artist: ", f"Album: {text}"], [n], "Artist: ")]))
            used.append(lead[0])
        lead = [ln for ln in lead if ln not in used]
        left = [ln.text for ln in lead]
        if left:
            self.notes.append("Left out " + ", ".join(f"“{t}”" for t in left[:4])
                              + (f" and {len(left) - 4} more lines" if len(left) > 4 else "")
                              + ": not tracks.")

    def row(self, ln: _Line, numbered: bool, block: Block) -> Row | None:
        position, time, artist = ln.position, ln.time, ""
        if ln.cells:
            cells = list(ln.cells)
            if not position and LONE_POSITION.match(cells[0]) and len(cells) > 1:
                position = cells.pop(0).rstrip(".):")
            if is_time(cells[-1]) and len(cells) > 1:
                time = time or norm_time(cells.pop())
            if len(cells) >= 2:
                artist, title = cells[0].rstrip(" " + DASHES + "-"), " ".join(cells[1:])
            else:
                title = cells[0]
        else:
            title = ln.text
            if not position:
                # (After a mix's start time, one letter and a dash is an artist's name.)
                if (m := (NUMBERED if numbered else POSITION).match(title)) and not (ln.starts and m[0].strip(" -–—").isalpha()):
                    position, title = next(g for g in m.groups() if g), title[m.end():]
            if m := TIME.search(title):
                time = time or norm_time(m.group(0))
                title = title[:m.start()]
        title = title.strip().strip(DASHES + "-").strip()
        if position.isdigit() and ln.side:
            position = f"{ln.side}{int(position)}"
        if not artist:
            parts = DASH.split(title, maxsplit=1)
            if len(parts) == 2:
                head, rest = parts[0].strip(), parts[1].strip()
                if block.artist and same_artist(head, block.artist):
                    title = rest
                elif not block.artist or is_various(block.artist) or ln.starts:      # (a mix's track is by whoever its line says)
                    artist, title = head, rest
        if artist and block.artist and same_artist(artist, block.artist):
            artist = ""
        if not title:
            if position or time:
                self.notes.append(f"Left out line {ln.n} (“{ln.text}”): no title.")
            return None
        return Row(position=position, title=title, artist=artist, time=time, line=ln.n, starts=ln.starts)


def key_name(key: str) -> str:
    return {"catno": "Cat", "only": "Tracks", "style": "Style", "art": "Art"}.get(key, key.capitalize())


def piped(lines: list[tuple[int, str]]) -> Tracklist:
    """The older form: Title | Artist | Album | m:ss, one per line."""
    blocks: dict[tuple[str, str], Block] = {}
    for n, line in lines:
        title, artist, album, time = (p.strip() for p in line.split("|"))
        b = blocks.setdefault((artist, album), Block(artist=artist, album=album))
        b.rows.append(Row(position="", title=title, artist="", time=norm_time(time), line=n))
    return Tracklist(blocks=list(blocks.values()), source="leadertape")


# --- describing what was read, for the page ------------------------------------------------------

def describe(t: Tracklist) -> list[str]:
    """One line per release: what Leadertape will do with it."""
    if t.not_released:
        return [f"{' – '.join(x for x in (t.blocks[0].artist, t.blocks[0].album) if x) or 'Not released'}: {from_gaps(t)}"]
    out = []
    for b in t.blocks:
        name = " – ".join(x for x in (b.artist, b.album) if x) or "A release"
        out.append(what(b) if b.link and not b.rows else f"{name}: {what(b)}")
    return out


def from_gaps(t: Tracklist) -> str:
    """What Leadertape will do for a record that isn't released."""
    return (f"{t.count} track{'s' if t.count != 1 else ''}" if t.count else "its tracks") + ", found from the gaps in the recording"


def what(b: Block) -> str:
    """What Leadertape will do with release `b`, as `describe` says it after the release's name ("4 tracks"), or,
    for a link with no tracks listed, on its own ("Discogs release 123: the whole release; …")."""
    from . import links

    if b.link:
        where = links.describe(b.link)
        if b.rows:
            return (f"{len(b.rows)} track{'s' if len(b.rows) != 1 else ''}, looked up on {where}"
                    + (" (the whole release; the recording shows which are on it)" if b.whole else ""))
        if b.only:
            return f"{where}: tracks {', '.join(b.only)}"
        return f"{where}: the whole release; the recording shows which tracks are on it"
    n = len(b.rows)
    if b.mix:
        return f"{n} tracks, each with the time it starts" if n > 1 else "1 track, with the time it starts"
    return f"{n} track{'s' if n != 1 else ''}" + (" (the whole release; the recording shows which are on it)"
                                                    if b.whole else "")
