"""Release metadata from the Discogs API, for vinyl-only records.

Every API call needs a personal access token (free: discogs.com/settings/developers → "Generate new token"):
Discogs answers 401 without one, even for a single release.
Save it in Settings, or put it in the DISCOGS_TOKEN environment variable or as DISCOGS_TOKEN=... in the .env file
(paths.env_file() says where that is).
Reading a release by its link works without one, at a lower rate and without its cover image.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import LeadertapeError, paths
from .metadata import Release, Track, best_title_match, norm

API = "https://api.discogs.com"
USER_AGENT = "Leadertape/0.1"


KEY = "DISCOGS_TOKEN"


def _env_lines() -> list[str]:
    path = paths.env_file()
    return path.read_text().splitlines() if path.exists() else []


def save_token(value: str | None) -> None:
    """Save the token in .env, where `token()` finds it (readable by you only), or remove it. Other lines in
    .env are kept."""
    path = paths.env_file()
    lines = [ln for ln in _env_lines() if ln.split("=", 1)[0].strip() != KEY]
    if value:
        lines.append(f"{KEY}={value.strip()}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text("".join(ln + "\n" for ln in lines))
    tmp.replace(path)


def token() -> str | None:
    t = os.environ.get(KEY)
    if not t:
        for ln in _env_lines():
            name, _, val = ln.partition("=")
            if name.strip() == KEY:
                t = val.strip().strip("\"'")
    return t or None


def _get(path: str, params: dict | None = None, *, need_token: bool = True) -> dict:
    tok = token()
    if not tok and need_token:
        raise LeadertapeError("No Discogs token.")
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": USER_AGENT}
    if tok:
        headers["Authorization"] = f"Discogs token={tok}"
    req = urllib.request.Request(url, headers=headers)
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
            if e.code in (401, 403) and not tok:
                raise LeadertapeError("Discogs needs a token to read a link. Make a free one at "
                                    "https://www.discogs.com/settings/developers and save it in Settings, "
                                    "or paste the release's Discogs page instead of its link.") from e
            if e.code in (401, 403):
                raise LeadertapeError("Discogs rejected the token. Check it in Settings, or in the DISCOGS_TOKEN "
                                    "environment variable if you set one.") from e
            if e.code == 404:
                raise LeadertapeError(f"Discogs has no {path.strip('/').replace('s/', ' ', 1)}; check the link.") from e
            raise LeadertapeError(f"Discogs API error {e.code} for {path}") from e
        except urllib.error.URLError as e:
            if attempt == 3:
                raise LeadertapeError(f"Couldn't reach Discogs: {e}") from e
            time.sleep(3)
    raise AssertionError


def credited(artists: list[dict]) -> str:
    """Artists as Discogs credits them, each with the word joining it to the next: "David Paglia, Jay Prouty",
    "A & B", "A Feat. B"."""
    out = ""
    for i, a in enumerate(artists):
        out += clean_artist(a.get("name", ""))
        join = (a.get("join") or "").strip()
        if join and i < len(artists) - 1:
            out += ", " if join == "," else f" {join} "
    return out.strip()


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
    m = re.search(r"discogs\.com/(?:.*/)?release/(\d+)", url or "")
    return int(m.group(1)) if m else None


def master_id_from_url(url: str) -> int | None:
    m = re.search(r"discogs\.com/(?:.*/)?master/(\d+)", url or "")
    return int(m.group(1)) if m else None


def earliest_vinyl(master_id: int) -> int:
    """A master's earliest vinyl pressing, else its main release."""
    versions = _get(f"/masters/{master_id}/versions", {"format": "Vinyl", "sort": "released", "sort_order": "asc",
                                                       "per_page": 25}, need_token=False).get("versions", [])
    vinyl = [v for v in versions if "Vinyl" in (v.get("major_formats") or []) or "Vinyl" in (v.get("format") or "")]
    dated = sorted(vinyl, key=lambda v: str(v.get("released") or "9999"))
    if dated:
        return int(dated[0]["id"])
    return int(_get(f"/masters/{master_id}", need_token=False)["main_release"])


def get_release(release_id: int) -> Release:
    d = _get(f"/releases/{release_id}", need_token=False)
    main_artist = credited(d.get("artists", [])) or "Various"
    tracks = []
    for t in d.get("tracklist", []):
        if t.get("type_", "track") != "track":
            continue
        artist = main_artist
        if t.get("artists"):
            artist = credited(t["artists"])
        tracks.append(Track(number=len(tracks) + 1, title=t["title"], artist=artist,
                            duration=parse_duration(t.get("duration", "")), position=t.get("position", "")))
    images = d.get("images") or []
    primary = next((i for i in images if i.get("type") == "primary"), images[0] if images else None)
    labels = d.get("labels") or []
    label = ", ".join(f"{l['name']} – {l.get('catno', '')}".strip(" –") for l in labels[:2]) or None
    formats = ", ".join(" ".join([f.get("name", "")] + f.get("descriptions", [])) for f in d.get("formats", []))
    return Release(
        artist=main_artist, album=d.get("title", ""), year=str(d.get("year") or ""),
        genre="", total=len(tracks), tracks=tracks, art_url=(primary.get("uri") or None) if primary else None,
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
