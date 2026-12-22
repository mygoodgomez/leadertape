"""Covers: which image a release's files are tagged with, and making images into ones every format holds.

Only a JPEG or a PNG goes in every format's tags (ID3 `APIC`, FLAC pictures, MP4 `covr`) and is read by every
DJ app. So:
- A cover chosen in the page, or named by an Art: line, is tagged as it is if it's one of those two. Any other
  image ffmpeg reads (an iPhone's HEIC, WebP, AVIF, GIF, TIFF, BMP) is made into one once, at its own size
  (`as_cover`).
- A catalog's cover (or an Art: line's link) is downloaded once, and made square and no bigger than 1400×1400
  (`download_art`). It's never scaled up: that adds bytes to every file, not detail.

`probe` reads an image once, decoding its first frame, so a damaged file is found as soon as it's given.
"""

import hashlib
import json
import re
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .. import LeadertapeError
from ..catalogs.metadata import ART_SIZE, Release, fetch

MAX_COVER = 20 * 1024 ** 2   # a cover goes into every file
THUMB = 400                  # the page's copy of a cover, at most this wide and high (px)
IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}      # covers tagged as they are
IMAGE_KINDS = "a JPEG, PNG, HEIC, WebP, AVIF, GIF, TIFF or BMP"     # what's taken as a cover, for messages


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    pix_fmt: str             # as ffmpeg decodes it: "yuvj420p", "rgb24", "rgba"…

    @property
    def photo(self) -> bool:
        """Stored as YUV with no transparency, as a camera's HEIC, an AVIF or most WebPs are: a JPEG loses
        nothing that matters from it. Anything else (RGB, a palette, transparency) is kept as a PNG."""
        return self.pix_fmt.startswith("yuv") and not self.pix_fmt.startswith("yuva")


def probe(path: Path) -> Image | None:
    """The image at `path` (its first frame, if it moves), or None if ffmpeg can't decode it. One ffprobe call
    that decodes the frame, so a file whose header reads but whose picture doesn't (a damaged JPEG) is None."""
    proc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                           "-read_intervals", "%+#1", "-show_entries", "stream=width,height,pix_fmt,nb_read_frames",
                           "-of", "json", str(path)], capture_output=True, text=True)
    try:
        s = json.loads(proc.stdout)["streams"][0]
        image = Image(int(s["width"]), int(s["height"]), s["pix_fmt"])
        decoded = int(s["nb_read_frames"]) > 0
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return image if decoded and image.width > 0 and image.height > 0 else None


def image_size(path: Path) -> tuple[int, int] | None:
    image = probe(path)
    return (image.width, image.height) if image else None


def image_type(path: Path) -> str | None:
    """"image/jpeg" or "image/png", by the file's first bytes; None for any other kind of file."""
    with path.open("rb") as f:
        head = f.read(8)
    return next((t for magic, t in IMAGE_TYPES.items() if head.startswith(magic)), None)


def is_link(art: str) -> bool:
    return bool(re.match(r"https?://", art, re.I))


def _part(dest: Path, suffix: str) -> Path:
    """Where `dest` is made before it's named, so nothing ever reads it half-written."""
    return dest.with_name(f".{dest.name}.{secrets.token_hex(4)}{suffix}")


def _ffmpeg(*args: str) -> None:
    from ..sound.audio import run_ffmpeg
    run_ffmpeg(["-v", "error", "-y", *args])


def as_cover(src: Path, stem: Path, image: Image | None = None) -> Path:
    """`src`, an image that isn't a JPEG or PNG, made into one at its own size, as `stem` with .jpg or .png: a
    photo (`Image.photo`) a JPEG at high quality; the rest a PNG, losslessly and keeping any transparency,
    unless that's over MAX_COVER: then a JPEG. `image`: `probe(src)`, if it's been read already. Raises
    LeadertapeError if ffmpeg can't read it."""
    image = image or probe(src)
    if image is None:
        raise LeadertapeError(f"{src.name} isn't an image ffmpeg reads")
    if not image.photo:
        png = _part(stem, ".png")
        try:
            _ffmpeg("-i", str(src), "-frames:v", "1", "-update", "1", str(png))
            if png.stat().st_size <= MAX_COVER:
                return png.replace(stem.with_suffix(".png"))
        finally:
            png.unlink(missing_ok=True)
    jpeg = _part(stem, ".jpg")
    try:
        _ffmpeg("-i", str(src), "-frames:v", "1", "-update", "1", "-q:v", "2", str(jpeg))
        return jpeg.replace(stem.with_suffix(".jpg"))
    finally:
        jpeg.unlink(missing_ok=True)


def cover(rel: Release, cache: Path, fetch=fetch) -> Path | None:
    """The image release `rel`'s files are tagged with, or None when it has none. One chosen in the page is
    already a JPEG or PNG. An Art: line's file is used as it is if it's one of those, else made into one once,
    in `cache`. A link's image (the catalog's, or an Art: line's) is downloaded once into `cache` and made
    square (`download_art`). Raises LeadertapeError when it can't be had."""
    if rel.art_file:
        if not rel.art_file.is_file():
            raise LeadertapeError(f"the cover chosen for it, {rel.art_file.name}, isn't in the rip's folder any more")
        return rel.art_file
    if not rel.art_url:
        return None
    if is_link(rel.art_url):
        dest = cache / f"art-{_key(rel.art_url)}.jpg"
        return dest if dest.exists() else download_art(rel.art_url, dest, fetch)
    path = Path(rel.art_url)
    if not path.is_file():
        raise LeadertapeError(f"{path} isn't there any more")
    if image_type(path):
        return path
    st = path.stat()                      # made again only if the file changes
    stem = cache / f"art-{_key(f'{path}:{st.st_size}:{st.st_mtime_ns}')}"
    made = next((p for p in (stem.with_suffix(".jpg"), stem.with_suffix(".png")) if p.exists()), None)
    return made or as_cover(path, stem)


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def download_art(url: str, dest: Path, fetch=fetch) -> Path:
    """Save a catalog's cover as a JPEG: its middle square, brought down to 1400×1400 if it's bigger, and left
    at its size if it's smaller."""
    raw = _part(dest, ".orig")
    try:
        raw.write_bytes(fetch(url))
        image = probe(raw)
        if image is None:
            raise LeadertapeError(f"{url} isn't an image")
        side = min(image.width, image.height)
        if image_type(raw) == "image/jpeg" and image.width == image.height <= ART_SIZE:
            return raw.replace(dest)      # already right: not compressed again
        out = _part(dest, ".jpg")
        try:
            _ffmpeg("-i", str(raw), "-vf", f"crop={side}:{side},scale={min(side, ART_SIZE)}:-1:flags=lanczos",
                    "-q:v", "2", "-frames:v", "1", str(out))
            return out.replace(dest)
        finally:
            out.unlink(missing_ok=True)
    finally:
        raw.unlink(missing_ok=True)


def thumbnail(src: Path, dest: Path) -> Path:
    """The page's copy of a cover: a JPEG fitted within THUMB×THUMB, its shape kept (never scaled up)."""
    w, h = image_size(src) or (THUMB, THUMB)
    scale = min(1.0, THUMB / max(w, h))
    out = _part(dest, ".jpg")
    try:
        _ffmpeg("-i", str(src), "-vf", f"scale={max(1, round(w * scale))}:{max(1, round(h * scale))}:flags=lanczos",
                "-q:v", "3", "-frames:v", "1", str(out))
        return out.replace(dest)
    finally:
        out.unlink(missing_ok=True)
