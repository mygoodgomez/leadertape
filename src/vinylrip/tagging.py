"""Tags, in each format's own fields: ID3v2.3 for MP3, and in AIFF's `ID3 ` chunk and WAV's `id3 ` chunk;
Vorbis comments and a picture block for FLAC; MP4 atoms for ALAC. A WAV also gets the plainest of them in its
RIFF INFO chunk, which ffmpeg writes when it's encoded (`riff_info`), as apps read WAV tags inconsistently.

Each writer maps the same `Tags`, so a tag added there (BPM, key) is a line per writer."""

import re
from dataclasses import dataclass
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK


@dataclass
class Tags:
    title: str
    artist: str
    album_artist: str
    album: str
    number: int = 0
    total: int = 0
    year: str = ""
    genre: str = ""
    art: Path | None = None             # a JPEG

    @property
    def track(self) -> str:
        return (f"{self.number}/{self.total}" if self.total else str(self.number)) if self.number else ""


def write_tags(path: Path, *, title: str, artist: str, album_artist: str, album: str,
               number: int, total: int, year: str, genre: str, art: Path | None) -> None:
    write(path, Tags(title=title, artist=artist, album_artist=album_artist, album=album, number=number, total=total,
                     year=year, genre=genre, art=art))


def write(path: Path, tags: Tags) -> None:
    """Tag the file at `path`, by its extension, replacing any tags it has."""
    writer = WRITERS.get(path.suffix.lower())
    if writer is None:
        raise ValueError(f"No tags for {path.suffix} files.")
    writer(path, tags)


def riff_info(tags: Tags) -> dict[str, str]:
    """A WAV's RIFF INFO, as ffmpeg's metadata names (INAM, IART, IPRD, IPRT, ICRD, IGNR)."""
    return {"title": tags.title, "artist": tags.artist, "album": tags.album, "track": tags.track,
            "date": tags.year, "genre": tags.genre}


def id3_frames(t: Tags) -> list:
    frames = [TIT2(encoding=3, text=t.title), TPE1(encoding=3, text=t.artist), TPE2(encoding=3, text=t.album_artist),
              TALB(encoding=3, text=t.album)]
    if t.number:
        frames.append(TRCK(encoding=3, text=t.track))
    if t.year:
        frames.append(TDRC(encoding=3, text=t.year))
    if t.genre:
        frames.append(TCON(encoding=3, text=t.genre))
    if t.art is not None:
        frames.append(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=t.art.read_bytes()))
    return frames


def write_mp3(path: Path, t: Tags) -> None:
    tags = ID3()
    for frame in id3_frames(t):
        tags.add(frame)
    tags.save(path, v2_version=3)


def write_iff(cls):
    """A writer for an AIFF or WAV file, whose ID3 tag is a chunk (mutagen's `aiff` and `wave`)."""
    def write(path: Path, t: Tags) -> None:
        f = cls(path)
        if f.tags is None:
            f.add_tags()
        f.tags.clear()
        for frame in id3_frames(t):
            f.tags.add(frame)
        f.save(v2_version=3)
    return write


def write_flac(path: Path, t: Tags) -> None:
    from mutagen.flac import FLAC, Picture
    f = FLAC(path)
    if f.tags is None:
        f.add_tags()
    f.tags.clear()          # ffmpeg's encoder tag
    f.clear_pictures()
    f["TITLE"], f["ARTIST"], f["ALBUMARTIST"], f["ALBUM"] = t.title, t.artist, t.album_artist, t.album
    if t.number:
        f["TRACKNUMBER"] = str(t.number)
        if t.total:
            f["TRACKTOTAL"] = f["TOTALTRACKS"] = str(t.total)
    if t.year:
        f["DATE"] = t.year
    if t.genre:
        f["GENRE"] = t.genre
    if t.art is not None:
        from .metadata import image_size
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, "image/jpeg", "Cover", t.art.read_bytes()
        pic.width, pic.height = image_size(t.art) or (0, 0)
        pic.depth = 24
        f.add_picture(pic)
    f.save()


def write_mp4(path: Path, t: Tags) -> None:
    from mutagen.mp4 import MP4, MP4Cover
    f = MP4(path)
    if f.tags is None:
        f.add_tags()
    f.tags.clear()
    f["\xa9nam"], f["\xa9ART"], f["aART"], f["\xa9alb"] = [t.title], [t.artist], [t.album_artist], [t.album]
    if t.number:
        f["trkn"] = [(t.number, t.total or 0)]
    if t.year:
        f["\xa9day"] = [t.year]
    if t.genre:
        f["\xa9gen"] = [t.genre]
    if t.art is not None:
        f["covr"] = [MP4Cover(t.art.read_bytes(), imageformat=MP4Cover.FORMAT_JPEG)]
    f.save()


def _writers() -> dict:
    from mutagen.aiff import AIFF
    from mutagen.wave import WAVE
    return {".mp3": write_mp3, ".aiff": write_iff(AIFF), ".aif": write_iff(AIFF), ".wav": write_iff(WAVE),
            ".flac": write_flac, ".m4a": write_mp4}


WRITERS = _writers()


def safe_filename(text: str) -> str:
    """Make a string usable as a macOS/Windows file name, keeping it readable."""
    text = re.sub(r'[/\\:*?"<>|]', "-", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    return text[:200] or "Untitled"
