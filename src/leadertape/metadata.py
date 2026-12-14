"""Release metadata from the iTunes Search API and Bandcamp pages."""

import difflib
import html
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import LeadertapeError

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
STOREFRONTS = ["us", "gb", "de", "nl", "fr", "ca", "au", "jp"]
ART_SIZE = 1400          # the largest cover asked of a catalog (and the largest a catalog's is made: see art.py)


@dataclass
class Track:
    number: int
    title: str
    artist: str
    duration: float | None          # seconds
    clip_url: str | None = None      # Apple's 30 s preview
    position: str = ""               # vinyl side and track, e.g. "A1" (Discogs)


@dataclass
class Release:
    artist: str
    album: str
    year: str
    genre: str
    total: int
    tracks: list[Track]
    art_url: str | None              # the catalog's cover, or an Art: line's: a link, or a file's path
    source: str                      # "apple", "bandcamp" or "web"
    source_url: str | None = None
    label: str | None = None
    style_hints: list[str] = field(default_factory=list)
    format: str = ""                 # e.g. 'Vinyl 12" 33 ⅓ RPM EP' (Discogs)
    art_file: Path | None = None     # a cover chosen in the page (kept in the rip's folder): beats `art_url`

    def track(self, title: str) -> Track | None:
        return best_title_match(title, self.tracks)


MAX_DOWNLOAD = 50 * 1024 * 1024     # bytes: far more than a page, a cover or a preview clip


class TooBig(LeadertapeError):
    """A download past MAX_DOWNLOAD."""


def too_big(url: str) -> TooBig:
    return TooBig(f"Didn't download {url}: it's more than {MAX_DOWNLOAD // (1024 * 1024)} MB, far more than a page, "
                  "a cover or a preview clip should be.")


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
        except Exception as e:  # network hiccups and 403/429 from the iTunes API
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


def itunes_release(artist: str, album: str, titles: list[str]) -> Release | None:
    """Find the release on Apple Music, trying several storefronts."""
    want_artist, want_album = norm(artist), norm(album_base(album))
    for country in STOREFRONTS:
        ids: list[int] = []
        terms = [f"{artist} {album_base(album)}"] + [f"{artist} {t}" for t in titles[:2]]
        for term, entity in zip(terms, ["album", "song", "song"]):
            q = urllib.parse.urlencode({"term": term, "entity": entity, "limit": 25, "country": country})
            for r in fetch_json(f"https://itunes.apple.com/search?{q}").get("results", []):
                if (norm(album_base(r.get("collectionName", ""))) == want_album
                        and (norm(r.get("artistName", "")) == want_artist or want_artist in norm(r.get("artistName", "")))
                        and r["collectionId"] not in ids):
                    ids.append(r["collectionId"])
            if ids:
                break
        for cid in ids:
            rel = itunes_lookup(cid, country)
            if rel and all(rel.track(t) for t in titles):
                return rel
    return None


def itunes_lookup(collection_id: int, country: str) -> Release | None:
    q = urllib.parse.urlencode({"id": collection_id, "entity": "song", "country": country, "limit": 200})
    results = fetch_json(f"https://itunes.apple.com/lookup?{q}").get("results", [])
    if not results:
        return None
    album = results[0]
    songs = sorted((r for r in results[1:] if r.get("wrapperType") == "track"),
                   key=lambda r: (r.get("discNumber", 1), r.get("trackNumber", 0)))
    tracks = [Track(number=r["trackNumber"], title=r["trackName"], artist=r["artistName"],
                    duration=r.get("trackTimeMillis", 0) / 1000 or None, clip_url=r.get("previewUrl"))
              for r in songs]
    art = album.get("artworkUrl100")
    return Release(
        artist=album["artistName"], album=album["collectionName"], year=album.get("releaseDate", "")[:4],
        genre=album.get("primaryGenreName", ""), total=album.get("trackCount", len(tracks)), tracks=tracks,
        art_url=art.replace("100x100bb", f"{ART_SIZE}x{ART_SIZE}bb") if art else None, source="apple",
        source_url=album.get("collectionViewUrl"), label=album.get("copyright"),
    )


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
