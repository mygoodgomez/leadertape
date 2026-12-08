"""Keeping the whole recording, next to the files: as FLAC (lossless, about half the size of an AIFF or WAV),
with a cue sheet of where each track starts and the plan's exact in and out points as JSON (a cue sheet counts
only in 75ths of a second). With it, the original can go and the record still be split differently later.

The original recording is only read, never changed.
"""

import functools
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import audio, output, tagging
from .plan import Plan, Report, relative

CUE_FPS = 75             # a cue sheet's frames per second
LOSSY = ("mp3", "aac", "vorbis", "opus")


def names(plan: Plan) -> tuple[Path, Path, Path]:
    """The archive's FLAC, cue sheet and splits, named after the release as the report is."""
    base = plan.out_dir / f"{plan.base_name} - recording"
    return base.with_suffix(".flac"), base.with_suffix(".cue"), plan.out_dir / f"{plan.base_name} - splits.json"


def write(plan: Plan, report: Report, art: Path | None = None) -> list[Path]:
    """Write the archive (see the module) for a rendered plan, the FLAC with `art` as its cover (the first
    release's, as its tags are). Returns the files written, or none, with a note, when the recording isn't
    lossless. The FLAC isn't encoded again when it's there, of the same recording."""
    flac, cue, splits = names(plan)
    info = plan.info
    codec = info.get("codec", "")
    if info.get("bits") is None or codec in LOSSY:
        report.notes.append("The recording isn't lossless, so it isn't kept as FLAC: it's no better than the original.")
        return []
    bits = info["bits"] if info["bits"] in output.BITS else 24
    if bits != info["bits"] or codec.startswith("pcm_f"):
        report.notes.append(f"The recording is {info['bits']}-bit{' float' if codec.startswith('pcm_f') else ''}, "
                            "and the archive's FLAC is 24-bit: keep the original too if that matters.")
    old = _read(splits)
    if not (flac.exists() and old.get("checksum") == plan.checksum and old.get("bits") == bits):
        tmp = flac.with_name(f".{flac.name}.tmp.flac")
        try:
            audio.encode(plan.recording, tmp, output.FORMATS["flac"], sample_rate=info["sample_rate"], bits=bits,
                         duration=info["duration"])
            tmp.replace(flac)
        finally:
            tmp.unlink(missing_ok=True)
    rel = plan.releases[plan.items[0].release_id]
    tagging.write(flac, tagging.Tags(title=f"{rel.album} (the recording)" if rel.album else plan.recording.stem,
                                     artist=rel.artist, album_artist=rel.artist, album=rel.album, year=rel.year,
                                     genre=rel.genre, art=art))
    cue.write_text(cue_sheet(plan, flac.name))
    splits.write_text(json.dumps(splits_doc(plan, flac.name, bits), indent=1, ensure_ascii=False) + "\n")
    return [flac, cue, splits]


@functools.cache
def vinylrip_version() -> str:
    try:
        return version("vinylrip")
    except PackageNotFoundError:          # run from a checkout that isn't installed
        return "0"


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def cue_time(seconds: float) -> str:
    """mm:ss:ff, in 75ths of a second (the frame a track starts in)."""
    frames = int(seconds * CUE_FPS + 1e-6)
    return f"{frames // (60 * CUE_FPS):02d}:{frames // CUE_FPS % 60:02d}:{frames % CUE_FPS:02d}"


def _quote(text: str) -> str:
    return '"' + (text or "").replace('"', "'") + '"'


def cue_sheet(plan: Plan, audio_name: str) -> str:
    rel = plan.releases[plan.items[0].release_id]
    lines = [f"REM GENRE {_quote(rel.genre)}" if rel.genre else "", f"REM DATE {rel.year}" if rel.year else "",
             f'REM COMMENT "vinylrip {vinylrip_version()}"', f"PERFORMER {_quote(rel.artist)}", f"TITLE {_quote(rel.album)}",
             f"FILE {_quote(audio_name)} WAVE"]
    for n, it in enumerate(plan.items, 1):
        lines += [f"  TRACK {n:02d} AUDIO", f"    TITLE {_quote(it.out_title)}", f"    PERFORMER {_quote(it.out_artist)}",
                  f"    INDEX 01 {cue_time(plan.offset + it.segment.cut_start)}"]
    return "\n".join(line for line in lines if line) + "\n"


def splits_doc(plan: Plan, audio_name: str, bits: int) -> dict:
    """Where each track is in the recording (s), exactly: its file's in and out points, and its music's."""
    tracks, out_dir = [], plan.out_dir
    for n, it in enumerate(plan.items, 1):
        seg = it.segment
        rel = plan.releases[it.release_id]
        tracks.append({
            "track": n, "position": it.track.position if it.track else "", "title": it.out_title,
            "artist": it.out_artist, "album": rel.album,
            "in": round(plan.offset + seg.cut_start, 6), "out": round(plan.offset + seg.cut_end, 6),
            "music_start": round(plan.offset + seg.music_start, 6), "music_end": round(plan.offset + seg.music_end, 6),
            "files": [relative(p, out_dir) for p in it.files.values()],
        })
    return {"vinylrip": vinylrip_version(), "recording": plan.recording.name, "checksum": plan.checksum,
            "archive": audio_name, "sample_rate": plan.info["sample_rate"], "channels": plan.info["channels"],
            "bits": bits, "start": plan.offset, "tracks": tracks}

