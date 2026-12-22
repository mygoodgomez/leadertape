"""Release metadata from MusicBrainz, a free, open music catalog: its web service needs no key or token, and it has
many vinyl releases, with their sides (A1, B2), lengths, labels, catalogue numbers and barcodes. Covers come from the
Cover Art Archive, which keeps them for MusicBrainz's releases.

Three ways in:
- A release link (`musicbrainz.org/release/<id>`): `get_release`.
- A lookup by artist and album, after Discogs: `find_release`, the Vinyl release whose tracklist has every
  recorded title, the earliest when there are several, as Discogs's is found.
- A Discogs release with no lengths, or missing some: `same_pressing` finds the very same pressing here, by its
  barcode, else its label and catalogue number together, and only when exactly one Vinyl release has them and the
  same tracks, so another pressing's lengths are never taken.

Being a good client, as MusicBrainz asks: no more than one request a second (`_get` spaces them, across threads), a
User-Agent naming Leadertape, its version and its site (`metadata.client`), and nothing asked twice: each answer is
kept in the cache (`paths.cache()`, `musicbrainz/`) for a week.
"""

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import LeadertapeError, paths
from . import search as search_
from .metadata import Release, Track, best_title_match, client, norm

API = "https://musicbrainz.org/ws/2"
SITE = "https://musicbrainz.org"
COVERS = "https://coverartarchive.org"
SPACING = 1.0               # (s) between requests, at least: MusicBrainz's limit
KEPT_FOR = 7 * 24 * 3600    # (s) how long an answer is kept in the cache
VINYL = '(Vinyl OR "7\\" Vinyl" OR "10\\" Vinyl" OR "12\\" Vinyl")'     # the formats searched for
RELEASE = re.compile(r"musicbrainz\.org/(?:[a-z-]+/)?release/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
                     re.I)
INCLUDES = "recordings+artist-credits+labels+tags+release-groups"

_lock = threading.Lock()
_last = -SPACING            # when the last request went (time.monotonic)


def release_id_from_url(url: str) -> str | None:
    m = RELEASE.search(url or "")
    return m.group(1).lower() if m else None


def _cached(url: str):
    path = paths.cache() / "musicbrainz" / f"{hashlib.sha256(url.encode()).hexdigest()[:16]}.json"
    try:
        if time.time() - path.stat().st_mtime < KEPT_FOR:
            return path, json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    return path, None


QUICK_TURN = 1.5            # (s) how long a search from the release info box waits for its turn, at most
QUICK_TIMEOUT = 8.0         # (s) and for the answer: MusicBrainz's searches took 0.8 to 5.9 s, 2.4 s typically
_newest = 0                 # the newest quick search: one still waiting for its turn when a newer comes gives way


class GaveWay(LeadertapeError):
    """A quick search that didn't get its turn in time, or that a newer one replaced."""


def _get(path: str, params: dict, *, quick: int = 0) -> dict:
    """MusicBrainz's answer, as JSON: from the cache, or asked, a second after the last request at least (the turn
    is shared with ID tracks on other rips). It answers 503 when it's busy (or asked too often): asked again a little
    later, three times. A search from the release info box (`quick`: its number, from `turn`) waits 1.5 s for its turn
    at most, and gives way to a newer one; it's asked once, for 8 s at most."""
    global _last
    url = f"{API}{path}?" + urllib.parse.urlencode({**params, "fmt": "json"})
    kept, answer = _cached(url)
    if answer is not None:
        return answer
    req = urllib.request.Request(url, headers={"User-Agent": client(), "Accept": "application/json"})
    if quick:
        answer = _quick(req, path, quick)
        _keep(kept, answer)
        return answer
    wait = 0.0
    for attempt in range(4):
        with _lock:
            time.sleep(max(wait, _last + SPACING - time.monotonic(), 0.0))
            _last = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    answer = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise LeadertapeError(f"MusicBrainz has no {path.strip('/').split('/')[0]} "
                                          f"{path.rstrip('/').rsplit('/', 1)[-1]}; check the link.") from e
                if e.code not in (429, 503) or attempt == 3:
                    raise LeadertapeError(f"MusicBrainz answered {e.code} for {path}") from e
                after = (e.headers.get("Retry-After") or "") if e.headers else ""
                wait = min(float(after), 10.0) if after.strip().isdigit() else 2.0 * (attempt + 1)
            except (urllib.error.URLError, OSError, ValueError) as e:
                if attempt == 3:
                    raise LeadertapeError(f"Couldn't reach MusicBrainz: {e}") from e
                wait = 2.0
    _keep(kept, answer)
    return answer


def _keep(kept, answer: dict) -> None:
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(answer))
    except OSError:
        pass                # not kept: asked again next time


def turn() -> int:
    """A number for a new quick search: one still waiting for its turn with an older number gives way."""
    global _newest
    _newest += 1
    return _newest


def _quick(req: urllib.request.Request, path: str, mine: int) -> dict:
    global _last
    waited = time.monotonic()
    if not _lock.acquire(timeout=QUICK_TURN):
        raise GaveWay("MusicBrainz was busy with another request.")
    try:
        pause = _last + SPACING - time.monotonic()
        if mine != _newest or time.monotonic() - waited + max(pause, 0) > QUICK_TURN:
            raise GaveWay("A newer search, or MusicBrainz's turn didn't come in time.")
        time.sleep(max(pause, 0.0))
        _last = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=QUICK_TIMEOUT) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise LeadertapeError(f"MusicBrainz answered {e.code} for {path}") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise LeadertapeError(f"Couldn't reach MusicBrainz: {e}") from e
    finally:
        _lock.release()


def search(query: str, limit: int = 25) -> list[dict]:
    """The releases a search finds (Lucene syntax: `barcode:…`, `label:"…" AND catno:"…"`), best first."""
    return _get("/release/", {"query": query, "limit": limit}).get("releases") or []


def quoted(text: str) -> str:
    """`text` as one phrase in a search."""
    return '"' + re.sub(r'(["\\])', r"\\\1", text.strip()) + '"'


def credited(credits: list[dict]) -> str:
    """Artists as MusicBrainz credits them, each with the words joining it to the next: "A & B", "A feat. B"."""
    return "".join((c.get("name") or (c.get("artist") or {}).get("name") or "") + (c.get("joinphrase") or "")
                   for c in credits or []).strip()


def is_vinyl(release: dict) -> bool:
    """Whether a release (a search's or a lookup's) is on vinyl: every medium of it that says its format."""
    formats = [m.get("format") for m in release.get("media") or [] if m.get("format")]
    return bool(formats) and all("Vinyl" in f for f in formats)


def group_of(release_id: str) -> str | None:
    """The release group of a release `get_release` read (its answer is kept: no request)."""
    return (_get(f"/release/{release_id}", {"inc": INCLUDES}).get("release-group") or {}).get("id")


def get_release(release_id: str) -> Release:
    d = _get(f"/release/{release_id}", {"inc": INCLUDES})
    artist = credited(d.get("artist-credit")) or "Various Artists"
    media = d.get("media") or []
    tracks = []
    for medium in media:
        for t in medium.get("tracks") or []:
            number = str(t.get("number") or t.get("position") or "").strip()
            if len(media) > 1 and number.isdigit():
                number = f"{medium.get('position', 1)}-{number}"      # a second disc's 1, 2…: as Discogs writes it
            length = t.get("length")
            tracks.append(Track(number=len(tracks) + 1, title=t.get("title") or (t.get("recording") or {}).get("title", ""),
                                artist=credited(t.get("artist-credit")) or artist,
                                duration=length / 1000 if length else None, position=number))
    infos = d.get("label-info") or []
    catnos = [((i.get("label") or {}).get("name") or "", i.get("catalog-number") or "") for i in infos]
    label = ", ".join(f"{name} – {catno}".strip(" –") for name, catno in catnos[:2] if name or catno) or None
    group = d.get("release-group") or {}
    tags = sorted([t for t in (d.get("tags") or []) + (group.get("tags") or []) if (t.get("count") or 0) > 0],
                  key=lambda t: -t["count"])
    art = d.get("cover-art-archive") or {}
    formats = [m.get("format") for m in media if m.get("format")]
    return Release(
        artist=artist, album=d.get("title", ""), year=(d.get("date") or "")[:4], genre="", total=len(tracks),
        tracks=tracks, art_url=f"{COVERS}/release/{d['id']}/front-1200" if art.get("front") else None,
        source="musicbrainz", source_url=f"{SITE}/release/{d['id']}", label=label,
        style_hints=list(dict.fromkeys(t["name"] for t in tags)),
        format=", ".join(f"{formats.count(f)}×{f}" if formats.count(f) > 1 else f for f in dict.fromkeys(formats)),
        barcode=re.sub(r"\D", "", d.get("barcode") or ""), catnos=[c for c in catnos if c[1]],
    )


def find_release(artist: str, album: str, titles: list[str], catno: str = "") -> Release | None:
    """The Vinyl release whose tracklist has every recorded title. The earliest pressing wins."""
    if not album and not catno:
        return None
    queries = [f"catno:{quoted(catno)}"] if catno else []
    if album:
        queries.append(f"release:{quoted(album)} AND artist:{quoted(artist)} AND format:{VINYL}")
    seen: set[str] = set()
    for q in queries:
        candidates = []
        for r in search(q):
            if r["id"] in seen or not is_vinyl(r) or norm(artist) not in norm(credited(r.get("artist-credit"))):
                continue
            seen.add(r["id"])
            candidates.append(r)
        candidates.sort(key=lambda r: r.get("date") or "9999")
        for r in candidates[:5]:
            rel = get_release(r["id"])
            if all(best_title_match(t, rel.tracks) for t in titles):
                return rel
    return None


def same_pressing(rel: Release) -> Release | None:
    """The release here that's the very pressing `rel` is (another catalog's, as Discogs's): found by its barcode,
    else by its label and catalogue number together, and only when exactly one Vinyl release has them, with as many
    tracks, at the same positions (A1, A2, B1…), and titles that match as a lookup matches them. Many vinyl releases
    here are numbered 1, 2, 3… with no sides: those are the same positions, in order. Else None."""
    if code := rel.barcode.lstrip("0"):
        query = f"barcode:{rel.barcode}"
        same = lambda r: re.sub(r"\D", "", r.get("barcode") or "").lstrip("0") == code      # noqa: E731
    elif rel.catnos:
        name, catno = rel.catnos[0]
        query = f"label:{quoted(name)} AND catno:{quoted(catno)}"
        same = lambda r: any(norm(name) == norm((i.get("label") or {}).get("name") or "")      # noqa: E731
                             and _catno(catno) == _catno(i.get("catalog-number") or "")
                             for i in r.get("label-info") or [])
    else:
        return None
    found = [r for r in search(query) if is_vinyl(r) and same(r)]
    if len(found) != 1:
        return None
    other = get_release(found[0]["id"])
    numbered = _numbered_through(other)
    if len(other.tracks) != len(rel.tracks) or not all(
            (numbered or _position(a.position) == _position(b.position)) and best_title_match(a.title, [b])
            for a, b in zip(rel.tracks, other.tracks)):
        return None
    return other


def _numbered_through(rel: Release) -> bool:
    """Whether its tracks are numbered 1, 2, 3… in order, with no sides. On a second disc (2-1, 2-2…) they may go on
    from the first's, or start at 1 again."""
    disc, last = None, 0
    for t in rel.tracks:
        m = re.fullmatch(r"(?:(\d+)-)?(\d+)", _position(t.position))
        if not m:
            return False
        on, number = m.group(1), int(m.group(2))
        if number != last + 1 and not (number == 1 and on != disc):
            return False
        disc, last = on, number
    return True


def _catno(text: str) -> str:
    """A catalogue number as it's compared: its letters and digits, in capitals ("PAMPA 031" is "PAMPA031")."""
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _position(text: str) -> str:
    return re.sub(r"[\s.]", "", text or "").upper()


# --- the search from the release info box (see search.py) ---------------------------------------------------------

def query(line: str) -> str:
    """The one MusicBrainz search for a line typed in the release info box. Its search looks only at the title when no
    field is named, so every word goes in a field: each word is in the release's title, artist, label or catalogue
    number. A short line is a catalogue number too, as written and without spaces or dashes ("KDJ 19" is written
    "KDJ19" in some), and a run of 11 digits a barcode."""
    want = search_.wanted(line)
    words = [w for w in want["words"].split() if re.search(r"\w", w)]
    ors = []
    if words:
        ors.append("(" + " AND ".join("(" + " OR ".join(f"{f}:{quoted(w)}" for f in ("release", "artist", "label", "catno"))
                                      + ")" for w in words) + ")")
    if "catno" in want:
        ors += list(dict.fromkeys(f"catno:{quoted(c)}" for c in (want["catno"], search_.catno_key(want["catno"])) if c))
    if "barcode" in want:
        ors.append(f"barcode:{want['barcode']}")
    return " OR ".join(ors)


def search_line(line: str, mine: int) -> list[search_.Hit]:
    """The pressings a line typed in the release info box finds (`query`): one request, a quick one (`_get`)."""
    return [_hit(r) for r in _get("/release/", {"query": query(line), "limit": 50}, quick=mine).get("releases") or []]


def pressings(group_id: str, mine: int) -> list[search_.Hit]:
    """Every release of a release group: one request, a quick one."""
    got = _get("/release", {"release-group": group_id, "inc": "labels+media+artist-credits", "limit": 100}, quick=mine)
    return [_hit({**r, "release-group": {"id": group_id}}) for r in got.get("releases") or []]


def _hit(r: dict) -> search_.Hit:
    """A search's (or a release group's) release as a hit. Its picture is the Cover Art Archive's small front, the
    release group's when the release has none (see search.cover_path)."""
    info = next((i for i in r.get("label-info") or [] if i.get("catalog-number")), (r.get("label-info") or [{}])[0])
    media = r.get("media") or []
    formats = [m.get("format") for m in media if m.get("format")]
    group = (r.get("release-group") or {}).get("id") or ""
    tracks = r.get("track-count") or sum(m.get("track-count") or 0 for m in media) or None
    return search_.Hit(
        source="musicbrainz", id=r["id"], link=f"{SITE}/release/{r['id']}", artist=credited(r.get("artist-credit")),
        title=r.get("title") or "", year=(r.get("date") or "")[:4], date=r.get("date") or "", country=r.get("country") or "",
        label=((info.get("label") or {}).get("name") or ""), catno=info.get("catalog-number") or "",
        barcode=re.sub(r"\D", "", r.get("barcode") or ""),
        formats=[f"{formats.count(f)}×{f}" if formats.count(f) > 1 else f for f in dict.fromkeys(formats)],
        vinyl=is_vinyl(r), tracks=tracks, cover=search_.cover_path(f"mb:{r['id']}:{group}"),
        album=f"musicbrainz:release-group:{group}" if group else "")
