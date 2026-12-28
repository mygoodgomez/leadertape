"""Tags, in each format's own fields: ID3v2.3 for MP3, and in AIFF's `ID3 ` chunk and WAV's `id3 ` chunk;
Vorbis comments and a picture block for FLAC; MP4 atoms for ALAC. A WAV also gets the plainest of them in its
RIFF INFO chunk, which ffmpeg writes when it's encoded (`ffmpeg_metadata`), as apps read WAV tags inconsistently.

Each writer maps the same `Tags`, so a tag added there (BPM, key) is a line per writer."""

import re
from dataclasses import dataclass
from pathlib import Path

from mutagen.aiff import AIFF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, TYER
from mutagen.mp4 import MP4, MP4Cover
from mutagen.wave import WAVE

from .art import image_size, image_type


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
    art: Path | None = None             # a JPEG or PNG, tagged as it is

    @property
    def track(self) -> str:
        return (f"{self.number}/{self.total}" if self.total else str(self.number)) if self.number else ""


def write(path: Path, tags: Tags) -> None:
    """Tag the file at `path`, by its extension, replacing any tags it has."""
    writer = WRITERS.get(path.suffix.lower())
    if writer is None:
        raise ValueError(f"No tags for {path.suffix} files.")
    writer(path, tags)


def ffmpeg_metadata(tags: Tags) -> dict[str, str]:
    """The plainest tags, as ffmpeg's metadata names, for it to write when encoding: in a WAV, they're its RIFF
    INFO (INAM, IART, IPRD, IPRT, ICRD, IGNR). The writers below replace them in the other formats."""
    return {"title": tags.title, "artist": tags.artist, "album": tags.album, "track": tags.track,
            "date": tags.year, "genre": tags.genre}


def art_type(path: Path) -> str:
    return image_type(path) or "image/jpeg"


def id3_frames(t: Tags) -> list:
    frames = [kind(encoding=3, text=text) for kind, text in ((TIT2, t.title), (TPE1, t.artist), (TPE2, t.album_artist),
                                                             (TALB, t.album)) if text]
    if t.number:
        frames.append(TRCK(encoding=3, text=t.track))
    if t.year:
        # The year twice. TYER is the frame ID3v2.3 has for it, and what keeps to 2.3 reads only that. TDRC is 2.4's,
        # and some DJ software reads the year from it in a 2.3 tag all the same. (mutagen's `update_to_v23` would
        # make the first from the second, and take the second out.)
        frames.append(TDRC(encoding=3, text=t.year))
        four = re.search(r"\d{4}", t.year)
        if four:
            frames.append(TYER(encoding=3, text=four[0]))
    if t.genre:
        frames.append(TCON(encoding=3, text=t.genre))
    if t.art is not None:
        frames.append(APIC(encoding=3, mime=art_type(t.art), type=3, desc="Cover", data=t.art.read_bytes()))
    return frames


def write_mp3(path: Path, t: Tags) -> None:
    tags = ID3()
    for frame in id3_frames(t):
        tags.add(frame)
    tags.save(path, v2_version=3)


def write_id3_chunk(path: Path, t: Tags) -> None:
    """An AIFF's or WAV's tags: ID3, in a chunk of its own."""
    f = (AIFF if path.suffix.lower() == ".aiff" else WAVE)(path)
    if f.tags is None:
        f.add_tags()
    f.tags.clear()
    for frame in id3_frames(t):
        f.tags.add(frame)
    f.save(v2_version=3)


def write_flac(path: Path, t: Tags) -> None:
    f = FLAC(path)
    if f.tags is None:
        f.add_tags()
    f.tags.clear()          # ffmpeg's encoder tag
    f.clear_pictures()
    for name, text in (("TITLE", t.title), ("ARTIST", t.artist), ("ALBUMARTIST", t.album_artist), ("ALBUM", t.album)):
        if text:
            f[name] = text
    if t.number:
        f["TRACKNUMBER"] = str(t.number)
        if t.total:
            f["TRACKTOTAL"] = f["TOTALTRACKS"] = str(t.total)
    if t.year:
        f["DATE"] = t.year
    if t.genre:
        f["GENRE"] = t.genre
    if t.art is not None:
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, art_type(t.art), "Cover", t.art.read_bytes()
        pic.width, pic.height = image_size(t.art) or (0, 0)
        pic.depth = 24
        f.add_picture(pic)
    f.save()


def write_mp4(path: Path, t: Tags) -> None:
    f = MP4(path)
    if f.tags is None:
        f.add_tags()
    f.tags.clear()
    for name, text in (("\xa9nam", t.title), ("\xa9ART", t.artist), ("aART", t.album_artist), ("\xa9alb", t.album)):
        if text:
            f[name] = [text]
    if t.number:
        f["trkn"] = [(t.number, t.total or 0)]
    if t.year:
        f["\xa9day"] = [t.year]
    if t.genre:
        f["\xa9gen"] = [t.genre]
    if t.art is not None:
        kind = MP4Cover.FORMAT_PNG if art_type(t.art) == "image/png" else MP4Cover.FORMAT_JPEG
        f["covr"] = [MP4Cover(t.art.read_bytes(), imageformat=kind)]
    f.save()


WRITERS = {".mp3": write_mp3, ".aiff": write_id3_chunk, ".wav": write_id3_chunk, ".flac": write_flac, ".m4a": write_mp4}


def safe_filename(text: str) -> str:
    """Make a string usable as a macOS/Windows file name, keeping it readable."""
    text = re.sub(r'[/\\:*?"<>|]', "-", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    return text[:200] or "Untitled"
