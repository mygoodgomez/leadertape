"""Covers: a chosen one is tagged as it is (JPEG or PNG, any shape), and any other image is made into one; a
catalog's is made square and never scaled up; an Art: line can name a file; the archive gets the cover too."""

import shutil
import subprocess
from pathlib import Path

import mutagen
import pytest
from mutagen.mp4 import MP4Cover

from vinylrip import VinylripError, audio, metadata, output, pipeline, tagging
from vinylrip.output import OutputSpec

from conftest import WEBP_LOSSLESS, WEBP_LOSSY, offline


def image(path: Path, w: int, h: int, colour: str = "red") -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s={w}x{h}", "-frames:v", "1",
                    str(path)], check=True)
    return path


def other_image(path: Path, w: int = 96, h: int = 64) -> Path:
    """An image in a format other than JPEG or PNG, by its suffix: GIF, TIFF and BMP (RGB, as a scan is) by
    ffmpeg; AVIF by ffmpeg's SVT-AV1 and HEIC by macOS's sips (each skipped without it); WebP (1×1) from
    WEBP_LOSSY, or WEBP_LOSSLESS for `.lossless.webp`."""
    if path.suffix == ".webp":
        path.write_bytes(WEBP_LOSSLESS if path.name.endswith(".lossless.webp") else WEBP_LOSSY)
        return path
    if path.suffix == ".heic":
        if not shutil.which("sips"):
            pytest.skip("HEIC is made with macOS's sips")
        src = image(path.with_suffix(".src.png"), w, h)
        subprocess.run(["sips", "-s", "format", "heic", str(src), "--out", str(path)], check=True, capture_output=True)
        src.unlink()
        return path
    codec = []
    if path.suffix == ".avif":
        encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        if "libsvtav1" not in encoders:
            pytest.skip("AVIF is made with ffmpeg's SVT-AV1")
        codec = ["-c:v", "libsvtav1", "-pix_fmt", "yuv420p"]
    fmt = "" if path.suffix in (".gif", ".avif") else ",format=rgb24"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}{fmt}", "-frames:v", "1",
                    *codec, str(path)], check=True, capture_output=True)
    return path


def pix_fmt(path: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=pix_fmt", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("name, made, size", [
    ("TEST photo.heic", "image/jpeg", (96, 64)), ("TEST photo.avif", "image/jpeg", (96, 64)),
    ("TEST photo.webp", "image/jpeg", (1, 1)), ("TEST art.lossless.webp", "image/png", (1, 1)),
    ("TEST art.gif", "image/png", (96, 64)), ("TEST scan.tiff", "image/png", (96, 64)),
    ("TEST scan.bmp", "image/png", (96, 64))])
def test_other_images_are_made_into_a_jpeg_or_png(tmp_path, name, made, size):
    """A photo (HEIC, AVIF, a lossy WebP) becomes a JPEG; the rest a PNG; each at its own size."""
    src = other_image(tmp_path / name)
    assert metadata.image_type(src) is None
    cover = metadata.as_cover(src, tmp_path / "TEST cover")
    assert cover.stem == "TEST cover" and metadata.image_type(cover) == made
    assert metadata.image_size(cover) == size and metadata.decodes(cover)
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith(".")) == []     # nothing half-made left


def test_a_made_cover_keeps_its_transparency(tmp_path):
    src = tmp_path / "TEST logo.tiff"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red@0.5:s=40x40,format=rgba",
                    "-frames:v", "1", str(src)], check=True)
    cover = metadata.as_cover(src, tmp_path / "TEST cover")
    assert metadata.image_type(cover) == "image/png" and "a" in pix_fmt(cover)


def test_a_made_cover_too_big_as_a_png_is_a_jpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "MAX_COVER", 200)                   # a 96×64 PNG is more than 200 bytes
    cover = metadata.as_cover(other_image(tmp_path / "TEST scan.bmp"), tmp_path / "TEST cover")
    assert metadata.image_type(cover) == "image/jpeg" and not (tmp_path / "TEST cover.png").exists()


def test_what_isnt_an_image_isnt_made_a_cover(tmp_path):
    notes = tmp_path / "TEST notes.gif"
    notes.write_text("Artist: TEST Artist")
    with pytest.raises(VinylripError):
        metadata.as_cover(notes, tmp_path / "TEST cover")
    assert [p.name for p in tmp_path.iterdir()] == ["TEST notes.gif"]


def release(**given) -> metadata.Release:
    return metadata.Release(**{"artist": "TEST Artist", "album": "TEST EP", "year": "", "genre": "", "total": 2,
                               "tracks": [], "art_url": None, "source": "tracklist", **given})


def picture(path: Path) -> tuple[bytes, str]:
    """The cover in a made file, and its type, as the format's own tags hold them."""
    m = mutagen.File(path)
    if path.suffix == ".flac":
        return m.pictures[0].data, m.pictures[0].mime
    if path.suffix == ".m4a":
        c = m["covr"][0]
        return bytes(c), "image/png" if c.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"
    apic = m.tags.getall("APIC")[0]
    return apic.data, apic.mime


@pytest.mark.parametrize("fmt", list(output.FORMATS))
def test_a_png_cover_is_tagged_as_it_is(tmp_path, fmt):
    """A PNG, and one that isn't square, goes into every format byte for byte, as a PNG."""
    src = tmp_path / "TEST rendered.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-ac", "2", str(src)], check=True)
    art = image(tmp_path / "TEST cover.png", 120, 90)
    f = output.FORMATS[fmt]
    dest = tmp_path / f"TEST{f.ext}"
    tags = tagging.Tags(title="T", artist="A", album_artist="A", album="B", art=art)
    audio.encode(src, dest, f, sample_rate=44100, bits=16, metadata=tagging.ffmpeg_metadata(tags), duration=1.0)
    tagging.write(dest, tags)
    assert picture(dest) == (art.read_bytes(), "image/png")
    if fmt == "flac":
        assert (mutagen.File(dest).pictures[0].width, mutagen.File(dest).pictures[0].height) == (120, 90)


def test_a_catalogs_cover_is_squared_and_never_scaled_up(tmp_path):
    def from_file(src):
        return lambda url: src.read_bytes()

    small = image(tmp_path / "small.png", 300, 200)
    out = metadata.download_art("https://art.test/1", tmp_path / "a.jpg", fetch=from_file(small))
    assert metadata.image_size(out) == (200, 200) and metadata.image_type(out) == "image/jpeg"
    big = image(tmp_path / "big.jpg", 2000, 1600)
    out = metadata.download_art("https://art.test/2", tmp_path / "b.jpg", fetch=from_file(big))
    assert metadata.image_size(out) == (1400, 1400)
    # A square JPEG no bigger than 1400 is right already: kept as it came, not compressed again.
    square = image(tmp_path / "square.jpg", 600, 600)
    out = metadata.download_art("https://art.test/3", tmp_path / "c.jpg", fetch=from_file(square))
    assert out.read_bytes() == square.read_bytes()
    page = tmp_path / "page.html"
    page.write_text("<html>Not found</html>")
    with pytest.raises(VinylripError, match="isn't an image"):
        metadata.download_art("https://art.test/4", tmp_path / "d.jpg", fetch=from_file(page))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.jpg", "b.jpg", "big.jpg", "c.jpg", "page.html",
                                                         "small.png", "square.jpg"]


def test_the_cover_a_release_is_tagged_with(tmp_path):
    """One chosen in the page beats the catalog's; an Art: line's file is used as it is; a link's is downloaded
    once into the cache."""
    cache = tmp_path / "cache"
    cache.mkdir()
    chosen = image(tmp_path / "cover-0123456789abcdef.png", 50, 40)
    fetched = []

    def fetch(url):
        fetched.append(url)
        return image(tmp_path / "catalog.jpg", 500, 500).read_bytes()

    assert metadata.cover(release(), cache, fetch) is None
    assert metadata.cover(release(art_url="https://art.test/x", art_file=chosen), cache, fetch) == chosen and not fetched
    linked = metadata.cover(release(art_url="https://art.test/x"), cache, fetch)
    assert metadata.image_size(linked) == (500, 500) and linked.parent == cache
    assert metadata.cover(release(art_url="https://art.test/x"), cache, fetch) == linked and len(fetched) == 1
    assert metadata.cover(release(art_url=str(chosen)), cache, fetch) == chosen
    gone = tmp_path / "cover-ffffffffffffffff.png"
    with pytest.raises(VinylripError, match="isn't in the rip's folder"):
        metadata.cover(release(art_file=gone), cache, fetch)
    with pytest.raises(VinylripError, match="isn't there any more"):
        metadata.cover(release(art_url=str(gone)), cache, fetch)


def with_art(job, art: str):
    job.tracklist_file.write_text(f"Artist: TEST Artist\nAlbum: TEST EP\nArt: {art}\n\nA1  First   1:00\nA2  Second  0:45\n")
    return job


def test_an_art_line_can_name_a_file(job, tmp_path):
    """`Art: ~/Pictures/cover.png` (a whole path) tags every file, and the archive, with that file as it is."""
    art = image(tmp_path / "TEST sleeve.png", 90, 120)
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(with_art(job, str(art)), offline())
    rel = next(iter(plan.releases.values()))
    assert rel.art_url == str(art) and not [w for w in plan.report.warnings if "Art:" in w]
    out = pipeline.render(plan)
    assert all(picture(it.file) == (art.read_bytes(), "image/png") for it in plan.items)
    assert not [w for w in plan.result.warnings if "cover" in w]
    flac = out / "TEST Artist - TEST EP - recording.flac"
    assert picture(flac) == (art.read_bytes(), "image/png")


def test_an_art_line_can_name_any_image(job, tmp_path):
    """An Art: line's GIF is made into a PNG once, in the cache, and every file is tagged with that."""
    art = other_image(tmp_path / "TEST sleeve.gif", 80, 80)
    plan = pipeline.analyse(with_art(job, str(art)), offline())
    assert not [w for w in plan.report.warnings if "Art:" in w]
    pipeline.render(plan)
    tagged = {picture(it.file) for it in plan.items}
    assert len(tagged) == 1 and next(iter(tagged))[1] == "image/png"
    made = list(plan.cache.glob("art-*.png"))
    assert len(made) == 1 and made[0].read_bytes() == next(iter(tagged))[0]
    stamp = made[0].stat().st_mtime_ns
    pipeline.render(plan)                                         # made once
    assert made[0].stat().st_mtime_ns == stamp


@pytest.mark.parametrize("given, problem", [("TEST sleeve.png", "needs its whole path"),
                                            ("/nowhere/TEST sleeve.png", "isn't an image vinylrip can read")])
def test_an_art_line_with_a_file_that_cant_be_used(job, given, problem):
    plan = pipeline.analyse(with_art(job, given), offline())
    warned = [w for w in plan.report.warnings if problem in w]
    assert warned and plan.report.check(warned[0]).kind == "art"
    assert next(iter(plan.releases.values())).art_url is None


def test_the_archive_has_no_cover_without_one(job):
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(job, offline())
    out = pipeline.render(plan)
    assert not mutagen.File(out / "TEST Artist - TEST EP - recording.flac").pictures
    assert any(w.startswith("No cover found for TEST EP") for w in plan.result.warnings)
