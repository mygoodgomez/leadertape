"""All the names a make will write, checked together before the first track is made."""

from collections.abc import Iterable
from pathlib import Path

from .. import LeadertapeError
from . import archive, one_file
from .plan import Plan


def would_write(plan: Plan) -> tuple[list[list[Path]], Path]:
    """The output files grouped by track, then the whole rip with its cue sheets, and separately
    the report. Include every format and any removed noise."""
    tracks = []
    clean, keep = plan.options.clean, plan.options.keep_removed and plan.stages
    for pos, (it, made) in enumerate(zip(plan.items, plan.plan_files()), 1):
        files = [*made.values()]
        if keep and clean and (not clean.tracks or pos in clean.tracks) and made:
            files.append(plan.folder_of(it) / "removed" / f"{files[0].stem} (removed).wav")
        tracks.append(files)
    if whole := one_file.files(plan):
        tracks.append([f for file in whole.values() for f in (file, one_file.cue_of(file))])
    return tracks, plan.report_file


def checked_tracks(plan: Plan, recordings: Iterable[Path] = ()) -> list[list[Path]]:
    """Refuse a clash with any recording, even if Replace was chosen. A rip can have a new side
    waiting to be ID'd as well as the recordings in the review."""
    tracks, report = would_write(plan)
    destinations = [f for files in tracks for f in files] + [report]
    if plan.options.output.archive:
        for on in plan.sources:
            if plan.tracks_on(on):
                destinations.extend(archive.names(on.path))

    # stat follows symbolic links. Device and inode also catch hard links and case-insensitive names.
    def identity(path: Path) -> tuple[int, int] | None:
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        except OSError as e:
            raise LeadertapeError(f"Couldn't check “{path}”: {e.strerror}.") from e
        return info.st_dev, info.st_ino

    originals = {r.path for r in plan.recordings}.union(recordings)
    known = {key: path for path in originals if (key := identity(path)) is not None}
    for path in destinations:
        if recording := known.get(identity(path)):
            raise LeadertapeError(f"“{path}” would replace the recording “{recording.name}”. "
                                  "Change the file name or choose another folder for the processed files.")
    return tracks
