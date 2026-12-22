"""Release metadata from the Discogs API, for vinyl-only records.

Discogs answers 401 to every call that isn't signed, even for a single release. A call is signed with a personal
token, if one is saved (free: discogs.com/settings/developers → "Generate new token"; saved in Settings, or put in
the DISCOGS_TOKEN environment variable or as DISCOGS_TOKEN=... in the .env file, paths.env_file()); otherwise with
Leadertape's own app key (issue vinylrip#83). The app's key and secret are never in the repo: they're kept in
src/leadertape/discogs-app.json, which git ignores, and mac/build.sh puts it in the app (LEADERTAPE_DISCOGS_APP
names another file, or one that isn't there, for none). Run from source without it, Discogs needs a token.

A person is asked for a token only when it's needed: run from source without the key, or once Discogs has turned the
key away (revoked, say), which is remembered until Leadertape quits (`key_state`). Until then, Settings asks nothing.

Both answer releases, masters and searches, with covers. Discogs limits each to 60 calls a minute, counted for each
address calls come from: so everyone using the app's key has their own 60.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .. import LeadertapeError, paths
from . import search as search_
from .metadata import Release, Track, best_title_match, client, norm

API = "https://api.discogs.com"


KEY = "DISCOGS_TOKEN"
APP_FILE = "LEADERTAPE_DISCOGS_APP"     # where the app's key is, if not here:
KEY_FILE = Path(__file__).parents[1] / "discogs-app.json"       # leadertape/, where git and the wheel leave it out by name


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


def app_key() -> tuple[str, str] | None:
    """Leadertape's own Discogs key and secret, if this copy has them (see above)."""
    path = Path(os.environ.get(APP_FILE) or KEY_FILE).expanduser()
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    key, secret = d.get("key"), d.get("secret")
    return (key, secret) if isinstance(key, str) and isinstance(secret, str) and key and secret else None


_turned_away = False        # Discogs has refused the app's key since Leadertape started


def key_state() -> str:
    """The app's key: "yes" (this copy has it, and Discogs hasn't refused it), "turned_away" (refused), "none"."""
    if not app_key():
        return "none"
    return "turned_away" if _turned_away else "yes"


def usable() -> bool:
    """Whether Discogs can be asked: with a token, or the app's key while Discogs takes it."""
    return bool(token()) or key_state() == "yes"


NO_KEY = ("Discogs needs a token to read a link or look a release up. Make a free one at "
          "https://www.discogs.com/settings/developers and save it in Settings, or paste the release's Discogs page "
          "instead of its link.")


TURNED_AWAY = "Discogs turned Leadertape's key away. " + NO_KEY.split(". ", 1)[1]


QUICK_TIMEOUT = 5.0         # (s) a search from the release info box: one try, no longer
REST = 60.0                 # (s) a search lets Discogs be, once it's said it's at its limit
_rest_until = 0.0           # (time.monotonic) until when


def _get(path: str, params: dict | None = None, *, quick: bool = False) -> dict:
    """Discogs's answer. ID tracks is patient: it waits out the limit and tries again. A search from the release info
    box (`quick`) asks once, for 5 s at most, and once Discogs says it's at its limit, it's let be for a minute."""
    global _turned_away, _rest_until
    tok, app = token(), app_key()
    if not tok and (not app or _turned_away):
        raise LeadertapeError(TURNED_AWAY if app else NO_KEY)
    if quick and time.monotonic() < _rest_until:
        raise LeadertapeError("Discogs is at its limit for a minute.")
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": client(),
               "Authorization": f"Discogs token={tok}" if tok else f"Discogs key={app[0]}, secret={app[1]}"}
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(1 if quick else 4):
        try:
            with urllib.request.urlopen(req, timeout=QUICK_TIMEOUT if quick else 30) as r:
                if r.headers.get("X-Discogs-Ratelimit-Remaining") == "0":
                    if quick:
                        _rest_until = time.monotonic() + REST
                    else:
                        time.sleep(60)
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429 and quick:
                _rest_until = time.monotonic() + REST
                raise LeadertapeError("Discogs is at its limit for a minute.") from e
            if e.code == 429 and attempt < 3:
                time.sleep(20 * (attempt + 1))
                continue
            if e.code in (401, 403) and not tok:      # the app's key, no longer let in
                _turned_away = True
                raise LeadertapeError(TURNED_AWAY) from e
            if e.code in (401, 403):
                raise LeadertapeError("Discogs rejected the token. Check it in Settings, or in the DISCOGS_TOKEN "
                                    "environment variable if you set one.") from e
            if e.code == 404:
                raise LeadertapeError(f"Discogs has no {path.strip('/').replace('s/', ' ', 1)}; check the link.") from e
            raise LeadertapeError(f"Discogs API error {e.code} for {path}") from e
        except urllib.error.URLError as e:
            if quick or attempt == 3:
                raise LeadertapeError(f"Couldn't reach Discogs: {e}") from e
            time.sleep(3)
        except (OSError, ValueError) as e:      # (a timeout while reading, or not JSON)
            if quick:
                raise LeadertapeError(f"Couldn't reach Discogs: {e}") from e
            raise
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
                                                       "per_page": 25}).get("versions", [])
    vinyl = [v for v in versions if "Vinyl" in (v.get("major_formats") or []) or "Vinyl" in (v.get("format") or "")]
    dated = sorted(vinyl, key=lambda v: str(v.get("released") or "9999"))
    if dated:
        return int(dated[0]["id"])
    return int(_get(f"/masters/{master_id}")["main_release"])


_masters: dict[int, int] = {}       # a release read → its master, if it has one (for its other pressings)


def master_of(release_id: int) -> int | None:
    """The master of a release `get_release` read, if it has one."""
    return _masters.get(release_id)


def get_release(release_id: int) -> Release:
    d = _get(f"/releases/{release_id}")
    if d.get("master_id"):
        _masters[release_id] = int(d["master_id"])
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
    barcodes = [re.sub(r"\D", "", i.get("value") or "") for i in d.get("identifiers") or [] if i.get("type") == "Barcode"]
    return Release(
        artist=main_artist, album=d.get("title", ""), year=str(d.get("year") or ""),
        genre="", total=len(tracks), tracks=tracks, art_url=(primary.get("uri") or None) if primary else None,
        source="discogs", source_url=d.get("uri"), label=label,
        style_hints=list(d.get("styles") or []) + list(d.get("genres") or []), format=formats,
        barcode=next((b for b in barcodes if len(b) >= 8), ""),
        catnos=[(clean_artist(l.get("name", "")), l.get("catno", "")) for l in labels
                if l.get("catno") and l["catno"].strip().lower() != "none"],
    )


def find_release(artist: str, album: str, titles: list[str], catno: str = "") -> Release | None:
    """The vinyl release whose tracklist has every recorded title. The earliest pressing wins."""
    if not usable():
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


# --- the search from the release info box (see search.py) ---------------------------------------------------------

SITE = "https://www.discogs.com"


def search(line: str) -> list[search_.Hit]:
    """The pressings a line typed in the release info box finds: its words, and when it's short its catalogue number
    without spaces or dashes too ("WARP CD 21" as "WARPCD21": the words alone find it as written only), and a barcode
    as one. One request for the words; one more for each of the others it needs."""
    want = search_.wanted(line)
    asks = [{"q": want["words"]}]
    if "catno" in want and search_.catno_key(want["catno"]) != want["catno"].upper():
        asks.append({"catno": search_.catno_key(want["catno"])})
    if "barcode" in want:
        asks.append({"barcode": want["barcode"]})
    hits: list[search_.Hit] = []
    for ask in asks:
        for r in _get("/database/search", {**ask, "type": "release", "per_page": 50}, quick=True).get("results", []):
            if r.get("type", "release") == "release" and r.get("id") and not any(h.id == str(r["id"]) for h in hits):
                hits.append(_hit(r))
    return hits


def pressings(master_id: int, artist: str) -> list[search_.Hit]:
    """Every pressing of a master (its versions), as hits of `artist`'s: one request."""
    got = _get(f"/masters/{master_id}/versions", {"per_page": 100, "sort": "released", "sort_order": "asc"}, quick=True)
    return [_hit({**v, "title": f"{artist} - {v.get('title', '')}", "master_id": master_id,
                  "format": [f.strip() for f in re.split(r",\s*", v.get("format") or "") if f.strip()]
                            + list(v.get("major_formats") or []),
                  "label": [v["label"]] if v.get("label") else [], "year": (v.get("released") or "")[:4],
                  "community": {"have": ((v.get("stats") or {}).get("community") or {}).get("in_collection")}})
            for v in got.get("versions", []) if v.get("id")]


def _hit(r: dict) -> search_.Hit:
    """A search's result (or a master's version) as a hit. Its formats are what's written beside Discogs's words for it
    ("Clear", "180 gr", which a search's result has and a version doesn't), first, as what most often tells a pressing
    from the others, then those words."""
    artist, _, title = (r.get("title") or "").partition(" - ")
    written = [t.strip() for f in r.get("formats") or [] if isinstance(f, dict) for t in (f.get("text") or "").split(",")]
    formats = list(dict.fromkeys(f for f in [*written, *(r.get("format") or [])] if f))
    barcode = next((d for b in r.get("barcode") or [] if len(d := re.sub(r"\D", "", b)) >= 8), "")
    catno = (r.get("catno") or "").strip()
    uri = r.get("uri") or f"/release/{r['id']}"
    thumb = r.get("thumb") or ""
    year = "" if str(r.get("year") or "0") == "0" else str(r["year"])
    return search_.Hit(
        source="discogs", id=str(r["id"]), link=uri if uri.startswith("http") else SITE + uri,
        artist=clean_artist(artist), title=title or artist, year=year, date=year, country=r.get("country") or "", label=clean_artist((r.get("label") or [""])[0]),
        catno="" if catno.lower() == "none" else catno, barcode=barcode, formats=formats,
        vinyl="Vinyl" in formats, have=int((r.get("community") or {}).get("have") or 0), cover=search_.cover_path(thumb) if thumb and "spacer.gif" not in thumb else None,
        album=f"discogs:master:{r['master_id']}" if r.get("master_id") else "")
