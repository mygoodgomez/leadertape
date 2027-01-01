"""A cue sheet beside each recording: where each track starts, for any player or editor that reads cue sheets, and
the plan's exact in and out points as JSON (a cue sheet counts only in 75ths of a second). With them, the recording
can still be split differently later.

Both are named after the recording and go in its folder. The recording itself is only read: never changed, and never
copied. The two are Leadertape's own, so making the files again replaces them without asking, and deleting the rip
takes them with the recording; a file of the same name that Leadertape didn't write is left alone.
"""

import contextlib
import functools
import json
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from ..folders import NotAllowed, refused, shown
from .plan import Item, Plan, Report, relative
from .sources import Source

FORMAT = 1               # the splits' format, for what reads them: raised when what's in them changes meaning. (Those
                         # that Leadertape 1.2 and before wrote are this one, without saying so.)
CUE_FPS = 75             # a cue sheet's frames per second
CUE_TYPES = {".aif": "AIFF", ".aiff": "AIFF", ".mp3": "MP3"}      # WAVE for the rest, FLAC among them, as is the custom
MARK = 'REM COMMENT "Leadertape '


def names(recording: Path) -> tuple[Path, Path]:
    """The cue sheet and the splits that go with `recording`."""
    return recording.with_name(f"{recording.stem}.cue"), recording.with_name(f"{recording.stem} - splits.json")


def written(recording: Path) -> list[Path]:
    """Those of them that are there and that Leadertape wrote for this recording (not for another of the same name
    but its kind: “Side A.wav” and “Side A.aif”)."""
    cue, splits = names(recording)
    out = []
    try:
        text = cue.read_text()
        if MARK in text and f"FILE {_quote(recording.name)} " in text:
            out.append(cue)
    except (OSError, ValueError):
        pass
    try:
        doc = json.loads(splits.read_text())
        if "leadertape" in doc and doc.get("recording") == recording.name:
            out.append(splits)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return out


def write(plan: Plan, report: Report) -> list[Path]:
    """Write both for a rendered plan, for each of its recordings, and return those written. One that can't be (the
    recording may be somewhere Leadertape can't write to) is a warning: the files are made either way."""
    return [path for on in plan.sources if plan.tracks_on(on) for path in write_for(plan, on, report)]


def write_for(plan: Plan, on: Source, report: Report) -> list[Path]:
    """Both, for the tracks on one of its recordings."""
    cue, splits = names(on.path)
    ours, out = written(on.path), []
    tracks = [(it, on.own(it.segment.cut_start)) for it in plan.tracks_on(on)]
    sheet = cue_sheet(plan, on.path, tracks, plan.releases[tracks[0][0].release_id].album or plan.rip_name)
    for path, text in ((cue, sheet), (splits, json.dumps(splits_doc(plan, on), indent=1, ensure_ascii=False) + "\n")):
        if path.exists() and path not in ours:
            report.notes.append(f"There's a “{path.name}” beside the recording that Leadertape didn't write for it, so it "
                                "was left as it is.")
            continue
        try:
            write_text(path, text)
        except OSError as e:
            report.warn(f"The cue sheet couldn't be written beside the recording: {NotAllowed(path.parent)}" if refused(e)
                        else f"The cue sheet couldn't be written beside the recording, in {shown(path.parent)}: "
                             f"{e.strerror or e}.", about="cue sheet")
            break
        out.append(path)
    return out


def write_text(path: Path, text: str) -> None:
    """Write a file all at once, over what's there."""
    # A predictable scratch name could itself be a link to a recording.
    f = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(text)
        tmp.replace(path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


@functools.cache
def leadertape_version() -> str:
    try:
        return version("leadertape")
    except PackageNotFoundError:          # run from a checkout that isn't installed
        return "0"


def cue_time(seconds: float) -> str:
    """mm:ss:ff, in 75ths of a second (the frame a track starts in)."""
    frames = int(seconds * CUE_FPS + 1e-6)
    return f"{frames // (60 * CUE_FPS):02d}:{frames // CUE_FPS % 60:02d}:{frames % CUE_FPS:02d}"


def _quote(text: str) -> str:
    return '"' + (text or "").replace('"', "'") + '"'


def cue_sheet(plan: Plan, file: Path, tracks: list[tuple[Item, float]], title: str) -> str:
    """A cue sheet for `file`, called `title`: the tracks it has, each with where in it that starts (s)."""
    rel = plan.releases[tracks[0][0].release_id]
    lines = [f"REM GENRE {_quote(rel.genre)}" if rel.genre else "", f"REM DATE {rel.year}" if rel.year else "",
             f'REM COMMENT "Leadertape {leadertape_version()}"', f"PERFORMER {_quote(rel.artist)}", f"TITLE {_quote(title)}",
             f"FILE {_quote(file.name)} {CUE_TYPES.get(file.suffix.lower(), 'WAVE')}"]
    for n, (it, at) in enumerate(tracks, 1):
        lines += [f"  TRACK {n:02d} AUDIO", f"    TITLE {_quote(it.out_title)}", f"    PERFORMER {_quote(plan.artist_of(it))}",
                  f"    INDEX 01 {cue_time(at)}"]
    return "\n".join(line for line in lines if line) + "\n"


def splits_doc(plan: Plan, on: Source | None = None) -> dict:
    """Where each track is in a recording (`on`: the first, unless it's given) (s), exactly: its file's in and out points, and its music's; and, when
    the turntable's speed was corrected as it was made, by how much (`speed`, 1.004 being 0.4% fast, so its file is
    0.4% longer than from its in point to its out point). One that was left out has no `files`."""
    tracks, on = [], on or plan.sources[0]
    for n, it in enumerate(plan.tracks_on(on), 1):
        seg, index = it.segment, next(i for i, x in enumerate(plan.items) if x is it)
        rel = plan.releases[it.release_id]
        tracks.append({
            "track": n, "position": it.position, "title": it.out_title,
            "artist": plan.artist_of(it), "album": rel.album,
            "in": round(on.own(seg.cut_start), 6), "out": round(on.own(seg.cut_end), 6),
            "music_start": round(on.own(seg.music_start), 6), "music_end": round(on.own(seg.music_end), 6),
            "files": [relative(p, plan.folder) for p in it.files.values()],
            **({"speed": round(fix, 6)} if it.make and (fix := plan.speed_fix(index)) else {}),
        })
    return {"format": FORMAT, "leadertape": leadertape_version(), "recording": on.path.name,
            "checksum": on.checksum, "sample_rate": on.info["sample_rate"],
            "channels": on.info["channels"], "bits": on.info["bits"], "start": on.start, "tracks": tracks}
