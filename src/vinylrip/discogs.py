"""Release metadata from the Discogs API, for vinyl-only records.

The API needs a personal access token (free: discogs.com/settings/developers → "Generate new token").
Put it in the DISCOGS_TOKEN environment variable or in ~/.config/vinylrip/discogs_token.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import VinylripError, paths
from .metadata import Release, Track, best_title_match, norm

API = "https://api.discogs.com"
USER_AGENT = "vinylrip/0.1"


def save_token(value: str | None) -> None:
    """Save the token where `token()` finds it (readable by you only), or remove it."""
    path = paths.discogs_token_file()
    if not value:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(value.strip() + "\n")
    tmp.replace(path)


def token() -> str | None:
    t = os.environ.get("DISCOGS_TOKEN")
    path = paths.discogs_token_file()
    if not t and path.exists():
        t = path.read_text().strip()
    return t or None


def _get(path: str, params: dict | None = None) -> dict:
    tok = token()
    if not tok:
        raise VinylripError("No Discogs token.")
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Authorization": f"Discogs token={tok}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.headers.get("X-Discogs-Ratelimit-Remaining") == "0":
                    time.sleep(60)
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(20 * (attempt + 1))
                continue
            if e.code in (401, 403):
                raise VinylripError("Discogs rejected the token; check DISCOGS_TOKEN or ~/.config/vinylrip/discogs_token.") from e
            raise VinylripError(f"Discogs API error {e.code} for {path}") from e
        except urllib.error.URLError as e:
            if attempt == 3:
                raise VinylripError(f"Couldn't reach Discogs: {e}") from e
            time.sleep(3)
    raise AssertionError


def clean_artist(name: str) -> str:
    """'Martinez (2)' → 'Martinez'; drop the '*' Discogs adds to name variations."""
    return re.sub(r"\s*\(\d+\)$", "", name.replace("*", "")).strip()


def parse_duration(text: str) -> float | None:
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{2})", (text or "").strip())
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s)


def release_id_from_url(url: str) -> int | None:
    m = re.search(r"discogs\.com/(?:[^/]+/)?release/(\d+)", url or "")
    return int(m.group(1)) if m else None


def get_release(release_id: int) -> Release:
    d = _get(f"/releases/{release_id}")
    main_artist = clean_artist(" ".join(a["name"] + (f" {a['join']}" if a.get("join") and a["join"] != "," else "")
                                        for a in d.get("artists", [])).strip()) or "Various"
    tracks = []
    for t in d.get("tracklist", []):
        if t.get("type_", "track") != "track":
            continue
        artist = main_artist
        if t.get("artists"):
            artist = clean_artist(" ".join(a["name"] for a in t["artists"]))
        tracks.append(Track(number=len(tracks) + 1, title=t["title"], artist=artist,
                            duration=parse_duration(t.get("duration", "")), position=t.get("position", "")))
    images = d.get("images") or []
    primary = next((i for i in images if i.get("type") == "primary"), images[0] if images else None)
    labels = d.get("labels") or []
    label = ", ".join(f"{l['name']} – {l.get('catno', '')}".strip(" –") for l in labels[:2]) or None
    formats = ", ".join(" ".join([f.get("name", "")] + f.get("descriptions", [])) for f in d.get("formats", []))
    return Release(
        artist=main_artist, album=d.get("title", ""), year=str(d.get("year") or ""),
        genre="", total=len(tracks), tracks=tracks, art_url=primary.get("uri") if primary else None,
        source="discogs", source_url=d.get("uri"), label=label,
        style_hints=list(d.get("styles") or []) + list(d.get("genres") or []), format=formats,
    )


def find_release(artist: str, album: str, titles: list[str], catno: str = "") -> Release | None:
    """The vinyl release whose tracklist has every recorded title. The earliest pressing wins."""
    if not token():
        return None
    queries = []
    if catno:
        queries.append({"catno": catno, "type": "release"})
    queries += [
        {"artist": artist, "release_title": album, "type": "release", "format": "Vinyl"},
        {"artist": artist, "track": titles[0], "type": "release", "format": "Vinyl"},
        {"artist": artist, "release_title": album, "type": "release"},
    ]
    seen: set[int] = set()
    for q in queries:
        results = _get("/database/search", {**q, "per_page": 15}).get("results", [])
        candidates = []
        for r in results:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            title = r.get("title", "")  # "Artist - Title"
            if norm(clean_artist(artist)) not in norm(title):
                continue
            candidates.append(r)
        candidates.sort(key=lambda r: (int(r.get("year") or 9999), "Vinyl" not in (r.get("format") or [])))
        for r in candidates[:5]:
            rel = get_release(r["id"])
            if all(best_title_match(t, rel.tracks) for t in titles):
                return rel
    return None
