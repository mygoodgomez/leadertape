"""ID3 tags."""

import re
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK


def write_tags(path: Path, *, title: str, artist: str, album_artist: str, album: str,
               number: int, total: int, year: str, genre: str, art: Path | None) -> None:
    tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.add(TPE2(encoding=3, text=album_artist))
    tags.add(TALB(encoding=3, text=album))
    if number:
        tags.add(TRCK(encoding=3, text=f"{number}/{total}" if total else str(number)))
    if year:
        tags.add(TDRC(encoding=3, text=year))
    if genre:
        tags.add(TCON(encoding=3, text=genre))
    if art is not None:
        tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=art.read_bytes()))
    tags.save(path, v2_version=3)


def safe_filename(text: str) -> str:
    """Make a string usable as a macOS/Windows file name, keeping it readable."""
    text = re.sub(r'[/\\:*?"<>|]', "-", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    return text[:200] or "Untitled"
