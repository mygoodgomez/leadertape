"""A tracklist written as text, instead of a screenshot.

    Artist: DJ Chupacabra
    Album: Modem
    Cat: HAWS009

    A1  Modem               5:41
    A2  Second Track        6:02
    B1  Another One         4:30

`Artist:` and `Album:` apply to the tracks below them; a new one partway down starts another release.
Without `Artist:` (a compilation), each track is written `Artist – Title`. One track per line, in the
order they were recorded. The vinyl position (A1, B2, 1.) and the length (m:ss) are optional. `Cat:` is
the catalogue number, also optional. Lines starting with # are ignored. The older form, one
`Title | Artist | Album | m:ss` line per track, is read too.

Text in neither form, such as a tracklist copied from a web page, isn't read here: Claude reads it.
"""

import re

from . import VinylripError


class Unreadable(VinylripError):
    """The text isn't in the format above (Claude can still read it)."""


HEADER = re.compile(r"^(artist|album|cat(?:alog(?:ue)?)?(?:\s*(?:no\.?|number|#))?)\s*:\s*(.*)$", re.I)
# A1, B2, A1a; or a lone side letter or number marked off by a dot, a bracket, a dash, a tab or two spaces.
POSITION = re.compile(r"^(?:([A-Z]\d{1,2}[a-z]?)(?=[\s.)–—-])|([A-Z]|\d{1,3})(?=[.)]|\s*[–—-]\s|\t|\s\s))[.)]?\s*(?:[–—-]\s+)?")
NUMBERED = re.compile(r"^(\d{1,3})\s+(?=\S)")      # "01 Title", when every track is numbered so
TIME = re.compile(r"\s*[(\[]?(\d{1,2}:\d{2}(?::\d{2})?)[)\]]?$")
DASH = re.compile(r"\s+[–—-]\s+")


def parse(text: str) -> dict:
    """The tracks, in the shape Claude gives for a screenshot: {source_app, catalog_number, tracks, problem}.
    Raises Unreadable if the text isn't in this format."""
    lines = [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1)]
    lines = [(n, line) for n, line in lines if line and not line.startswith("#")]
    if not lines:
        raise Unreadable("The tracklist is empty.")
    if all(line.count("|") == 3 for _, line in lines):
        return answer(piped(lines), "")
    if not any(HEADER.match(line) and HEADER.match(line)[1].lower() in ("artist", "album") for _, line in lines):
        raise Unreadable("The tracklist doesn't start with Artist: and Album: lines.")

    tracks_only = [line for _, line in lines if not HEADER.match(line)]
    numbered = bool(tracks_only) and all(NUMBERED.match(line) for line in tracks_only)
    artist = album = catno = ""
    rows = []
    for n, line in lines:
        if m := HEADER.match(line):
            key, value = m[1].lower(), m[2].strip()
            if key == "artist":
                artist = value
            elif key == "album":
                album = value
            else:
                catno = value
            continue
        position = ""
        if m := (NUMBERED if numbered else POSITION).match(line):
            position, line = next(g for g in m.groups() if g), line[m.end():]
        time = ""
        if m := TIME.search(line):
            time, line = m[1], line[:m.start()]
        title, by = line.strip(), artist
        if not artist:
            parts = DASH.split(title, maxsplit=1)
            if len(parts) != 2:
                raise Unreadable(f"Line {n} has no artist: add an Artist: line, or write it as “Artist – Title”.")
            by, title = parts[0].strip(), parts[1].strip()
        if not title:
            raise Unreadable(f"Line {n} has no title.")
        rows.append(row(position, title, by, album, time))
    if not rows:
        raise Unreadable("The tracklist has no tracks under its Artist: and Album: lines.")
    return answer(rows, catno)


def piped(lines: list[tuple[int, str]]) -> list[dict]:
    rows = []
    for _, line in lines:
        title, artist, album, time = (p.strip() for p in line.split("|"))
        rows.append(row("", title, artist, album, time))
    return rows


def row(position: str, title: str, artist: str, album: str, time: str) -> dict:
    return {"position": position, "title": title, "artist": artist, "album": album, "time": time, "truncated": False}


def answer(rows: list[dict], catno: str) -> dict:
    return {"source_app": "other", "catalog_number": catno, "tracks": rows, "problem": ""}
