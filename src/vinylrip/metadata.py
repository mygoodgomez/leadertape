"""Release metadata from the iTunes Search API and Bandcamp pages."""

import difflib
import hashlib
import html
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import VinylripError

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
STOREFRONTS = ["us", "gb", "de", "nl", "fr", "ca", "au", "jp"]
ART_SIZE = 1400          # a catalog's cover is cropped to a square and brought down to this, never up
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}   # covers tagged as they are
MAX_COVER = 20 * 1024 ** 2   # a cover goes into every file
IMAGE_KINDS = "a JPEG, PNG, HEIC, WebP, AVIF, GIF, TIFF or BMP"     # what's taken as a cover, for messages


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


def fetch(url: str, *, attempts: int = 3) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:  # network hiccups and 403/429 from the iTunes API
            if i == attempts - 1:
                raise VinylripError(f"Couldn't download {url}: {e}") from e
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
        raise VinylripError(f"{url} doesn't look like a Bandcamp album or track page.")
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


def image_type(path: Path) -> str | None:
    """A cover's MIME type, "image/jpeg" or "image/png", from its first bytes; None for anything else. These
    are the two that ID3, FLAC pictures and MP4 `covr` all hold, and every DJ app reads."""
    with path.open("rb") as f:
        head = f.read(8)
    return next((t for magic, t in IMAGE_TYPES.items() if head.startswith(magic)), None)


def as_cover(src: Path, dest_stem: Path) -> Path:
    """An image that isn't a JPEG or PNG (HEIC, WebP, AVIF, GIF, TIFF, BMP: anything ffmpeg reads) made into one
    every format's tags hold, at its own size, as `dest_stem` with .jpg or .png. A photo (stored as YUV with no
    transparency, as HEIC, AVIF and most WebPs are) becomes a JPEG at high quality; the rest a PNG, losslessly
    and keeping any transparency, unless that's over MAX_COVER: then a JPEG. Its first frame, if it moves.
    Raises VinylripError if ffmpeg can't read it."""
    import subprocess

    from .audio import run_ffmpeg

    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=pix_fmt",
                            "-of", "csv=p=0", str(src)], capture_output=True, text=True)
    pix = probe.stdout.strip().split("\n")[0].strip(",") if probe.returncode == 0 else ""
    if not pix or image_size(src) is None:
        raise VinylripError("not an image ffmpeg reads")
    photo = pix.startswith("yuv") and not pix.startswith("yuva")
    part = dest_stem.with_name(f".{dest_stem.name}.{os.getpid()}.{threading.get_ident()}.part")
    jpeg, png = part.with_suffix(".jpg"), part.with_suffix(".png")       # made whole, then named
    try:
        if not photo:
            run_ffmpeg(["-v", "error", "-y", "-i", str(src), "-frames:v", "1", "-update", "1", str(png)])
            if png.stat().st_size <= MAX_COVER:
                return png.replace(dest_stem.with_suffix(".png"))
        run_ffmpeg(["-v", "error", "-y", "-i", str(src), "-frames:v", "1", "-update", "1", "-q:v", "2", str(jpeg)])
        return jpeg.replace(dest_stem.with_suffix(".jpg"))
    finally:
        jpeg.unlink(missing_ok=True)
        png.unlink(missing_ok=True)


def is_link(art: str) -> bool:
    return bool(re.match(r"https?://", art, re.I))


def cover(rel: Release, cache: Path, fetch=fetch) -> Path | None:
    """The image a release's files are tagged with, or None when it has none. One chosen in the page, or an
    Art: line's JPEG or PNG, is used as it is (an Art: line's other image is made into one once, in `cache`).
    A link's (the catalog's, or an Art: line's) is downloaded once into
    `cache`, made square and no bigger than 1400 (`download_art`). Raises when it can't be had."""
    if rel.art_file:
        if not rel.art_file.is_file():
            raise VinylripError(f"the cover chosen for it, {rel.art_file.name}, isn't in the rip's folder any more")
        return rel.art_file
    if not rel.art_url:
        return None
    if not is_link(rel.art_url):
        path = Path(rel.art_url).expanduser()
        if not path.is_file():
            raise VinylripError(f"{path} isn't there any more")
        if image_type(path):
            return path
        from .inputs import sha256

        stem = cache / f"art-{sha256(path)[:16]}"
        made = next((p for p in (stem.with_suffix(".jpg"), stem.with_suffix(".png")) if p.exists()), None)
        return made or as_cover(path, stem)
    dest = cache / f"art-{hashlib.sha256(rel.art_url.encode()).hexdigest()[:16]}.jpg"
    return dest if dest.exists() else download_art(rel.art_url, dest, fetch)


def download_art(url: str, dest: Path, fetch=fetch) -> Path:
    """Save a catalog's cover as a JPEG: the middle square of it, brought down to 1400×1400 if it's bigger,
    and left at its size if it's smaller (scaling up adds bytes to every file, not detail)."""
    from .audio import run_ffmpeg

    raw = dest.with_name(f".{dest.name}.{os.getpid()}.{threading.get_ident()}.orig")
    tmp = raw.with_suffix(".jpg")
    try:
        raw.write_bytes(fetch(url))
        size = image_size(raw)
        if size is None:
            raise VinylripError(f"{url} isn't an image")
        w, h = size
        if image_type(raw) == "image/jpeg" and w == h <= ART_SIZE:
            raw.replace(dest)  # already right: don't recompress
            return dest
        side = min(w, h, ART_SIZE)
        run_ffmpeg(["-v", "error", "-y", "-i", str(raw), "-vf",
                    f"crop={min(w, h)}:{min(w, h)},scale={side}:{side}:flags=lanczos",
                    "-q:v", "2", "-frames:v", "1", str(tmp)])
        tmp.replace(dest)
        return dest
    finally:
        raw.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)


def image_size(path: Path) -> tuple[int, int] | None:
    import subprocess

    proc = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                           str(path)], capture_output=True, text=True)
    try:
        w, h = proc.stdout.strip().split(",")[:2]
        size = int(w), int(h)
    except ValueError:
        return None
    return size if min(size) > 0 else None       # ffprobe reads a damaged JPEG's header as 0×0


def decodes(path: Path) -> bool:
    """Whether ffmpeg can decode the image at `path` (its header can be fine when the rest isn't)."""
    import subprocess

    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "null", "-"],
                          capture_output=True).returncode == 0
