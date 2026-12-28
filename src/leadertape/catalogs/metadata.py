"""What a release is (`Release`, `Track`), downloads, matching titles, and reading Bandcamp pages."""

import difflib
import functools
import html
import importlib.metadata
import json
import re
import time
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .. import LeadertapeError

# Bandcamp's pages and the covers are downloaded as a browser asks for them (`fetch`). The catalogs' APIs are asked
# as Leadertape, by name (`client`).
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
ART_SIZE = 1400          # the largest a catalog's cover is made (see art.py)


@functools.cache
def client() -> str:
    """The User-Agent Leadertape asks the catalogs' APIs with: its name, its version and where to find it, as
    MusicBrainz asks of every client ("Leadertape/1.0.1 ( https://leadertape.app )"). Nothing about the person."""
    try:
        version = importlib.metadata.version("leadertape")
    except importlib.metadata.PackageNotFoundError:      # run from a checkout that isn't installed
        version = "0"
    return f"Leadertape/{version} ( https://leadertape.app )"


@dataclass
class Track:
    number: int
    title: str
    artist: str
    duration: float | None          # seconds
    position: str = ""               # vinyl side and track, e.g. "A1" (Discogs, MusicBrainz)


@dataclass
class Release:
    artist: str
    album: str
    year: str
    genre: str
    total: int
    tracks: list[Track]
    art_url: str | None              # the catalog's cover, or an Art: line's: a link, or a file's path
    source: str                      # "discogs", "musicbrainz" or "bandcamp" ("apple" in older rips); "tracklist", for one no
                                     # catalog has; "typed", for one that wasn't to be looked up; or "none": not released
    source_url: str | None = None
    label: str | None = None
    style_hints: list[str] = field(default_factory=list)
    format: str = ""                 # e.g. 'Vinyl 12" 33 ⅓ RPM EP' (Discogs)
    art_file: Path | None = None     # a cover chosen in the page (kept in the rip's folder): beats `art_url`
    barcode: str = ""                # its barcode, digits only, if the catalog gives one (Discogs)
    catnos: list[tuple[str, str]] = field(default_factory=list)    # (label, catalogue number) pairs (Discogs)

    def track(self, title: str) -> Track | None:
        return best_title_match(title, self.tracks)

    @property
    def not_released(self) -> bool:
        """There's no release: its tracks are those found from the gaps in the recording, and `tracks` is empty."""
        return self.source == "none"

    @property
    def looked_up(self) -> bool:
        """Whether a catalog was asked about it. If not, there's nothing to ask for that it doesn't have: a link, a genre, a
        cover."""
        return self.source not in ("none", "typed")

    @property
    def key(self) -> str:
        """What a plan calls it (`find_releases` tells two of a name apart)."""
        return f"{self.artist} — {self.album}" if self.artist or self.album else "Not released"


MAX_DOWNLOAD = 50 * 1024 * 1024     # bytes: far more than a page or a cover


class TooBig(LeadertapeError):
    """A download past MAX_DOWNLOAD."""


def too_big(url: str) -> TooBig:
    return TooBig(f"Didn't download {url}: it's more than {MAX_DOWNLOAD // (1024 * 1024)} MB, far more than a page "
                  "or a cover should be.")


def fetch(url: str, *, attempts: int = 3) -> bytes:
    """What's at `url`, tried `attempts` times. Raises TooBig past MAX_DOWNLOAD, without reading the rest (or any of
    it, when the server says its length first), and LeadertapeError when it can't be downloaded."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                length = r.headers.get("Content-Length") if getattr(r, "headers", None) else None
                if length and length.strip().isdigit() and int(length) > MAX_DOWNLOAD:
                    raise too_big(url)
                body = r.read(MAX_DOWNLOAD + 1)
                if len(body) > MAX_DOWNLOAD:
                    raise too_big(url)
                return body
        except TooBig:
            raise
        except Exception as e:  # network hiccups, and a server too busy to answer
            if i == attempts - 1:
                raise LeadertapeError(f"Couldn't download {url}: {e}") from e
            time.sleep(2 * (i + 1))
    raise AssertionError


def fetch_json(url: str) -> dict:
    return json.loads(fetch(url))


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def album_base(album: str) -> str:
    return re.sub(r"\s+-\s+(ep|single)$", "", album.strip(), flags=re.I)


def similar(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def best_title_match(title: str, tracks: list[Track], cutoff: float = 0.8) -> Track | None:
    scored = sorted(((similar(title, t.title), t) for t in tracks), key=lambda x: -x[0])
    if scored and scored[0][0] >= cutoff:
        return scored[0][1]
    return None


def bandcamp_release(url: str) -> Release:
    """Read an album page on Bandcamp (tracklist, lengths, date, tags and art). Its audio streams are
    never downloaded: Bandcamp's terms allow them for personal listening only."""
    page = fetch(url).decode("utf-8", errors="replace")
    m = re.search(r'data-tralbum="([^"]+)"', page)
    if not m:
        raise LeadertapeError(f"{url} doesn't look like a Bandcamp album or track page.")
    tralbum = json.loads(html.unescape(m.group(1)))
    ld = {}
    m = re.search(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', page, re.S)
    if m:
        try:
            ld = json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    tracks = []
    for t in tralbum.get("trackinfo", []):
        position, artist, title = split_bandcamp_title(t["title"], t.get("artist") or tralbum.get("artist", ""))
        tracks.append(Track(number=t.get("track_num") or len(tracks) + 1, title=title, artist=artist,
                            duration=t.get("duration") or None, position=position))
    date = tralbum.get("album_release_date") or ld.get("datePublished") or ""
    year = (re.search(r"\b(19|20)\d{2}\b", date) or [""])[0]
    art_id = tralbum.get("art_id")
    keywords = ld.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.split(",")]
    return Release(
        artist=tralbum.get("artist", ""), album=(tralbum.get("current") or {}).get("title", ""), year=year,
        genre="", total=len(tracks), tracks=tracks,
        art_url=f"https://f4.bcbits.com/img/a{art_id}_0.jpg" if art_id else None,
        source="bandcamp", source_url=url, label=(ld.get("publisher") or {}).get("name"),
        style_hints=list(keywords),
    )


def split_bandcamp_title(title: str, artist: str) -> tuple[str, str, str]:
    """(position, artist, title). Labels often title tracks "A1 Artist - Title" or "B2. Title"."""
    position = ""
    m = re.match(r"^([A-H]\d{1,2})[.:)]?\s+(.+)$", title.strip())
    if m:
        position, title = m.group(1), m.group(2)
    if " - " in title:
        head, rest = title.split(" - ", 1)
        if artist and norm(head) == norm(artist):
            title = rest
        elif not artist:
            artist, title = head, rest
    return position, artist, title.strip()
