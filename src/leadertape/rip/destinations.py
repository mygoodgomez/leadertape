"""All the names a make will write, checked together before the first track is made."""

from collections.abc import Iterable
from dataclasses import dataclass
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

    protect(destinations, [*(r.path for r in plan.recordings), *recordings])
    return tracks


def protect(destinations: Iterable[Path], recordings: Iterable[Path]) -> None:
    """Refuse to write at any name for a recording, including symbolic and hard links."""
    def identity(path: Path) -> tuple[int, int] | None:
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        except OSError as e:
            raise LeadertapeError(f"Couldn't check “{path}”: {e.strerror}.") from e
        return info.st_dev, info.st_ino

    known = {key: path for path in set(recordings) if (key := identity(path)) is not None}
    for path in destinations:
        if recording := known.get(identity(path)):
            raise LeadertapeError(f"“{path}” would replace the recording “{recording.name}”. "
                                  "Change the file name or choose another folder for the processed files.")


Stamp = list[int]           # JSON, with size and mtime first as in older saved makes


def stamp(path: Path, *, strict: bool = False) -> Stamp | None:
    """A file as it is now. At approval and worker start, only a genuinely free name counts as absent."""
    try:
        s = path.stat()
    except FileNotFoundError:
        if strict and path.is_symlink():
            raise LeadertapeError(f"“{path}” is a link to a missing file. Move the link and try again.")
        return None
    except OSError as e:
        if strict:
            raise LeadertapeError(f"Couldn't check “{path}”: {e.strerror}.") from e
        return None
    return [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino, s.st_ctime_ns]


@dataclass
class Destinations:
    """One make's names, including the free ones. The report is always written anew."""
    root: Path
    folders: tuple[Path, ...]
    parents: dict[Path, Path]   # where the folders lead, including any links and per-format folders
    files: dict[Path, Stamp | None]

    @classmethod
    def read(cls, plan: Plan, recordings: Iterable[Path] = ()) -> "Destinations":
        tracks = checked_tracks(plan, recordings)
        files = {f: stamp(f, strict=True) for track in tracks for f in track}
        parents = {p: p.resolve() for p in {f.parent for f in files}}
        return cls(plan.options.out_root, tuple(plan.folders), parents, files)

    def moved(self, current: "Destinations") -> bool:
        return (self.root != current.root or self.folders != current.folders
                or any(self.parents[p] != current.parents[p] for p in self.parents.keys() & current.parents.keys()))

    def check_wait(self, current: "Destinations") -> None:
        if self.moved(current):
            raise LeadertapeError(f"The folder for processed files changed while this rip was waiting. "
                                  f"Check “{current.folders[0]}” and try again.")
        for path in dict.fromkeys([*self.files, *current.files]):
            if path not in self.files or path not in current.files or self.files[path] != current.files[path]:
                raise LeadertapeError(f"“{path}” changed while this rip was waiting. Check the files and try again.")

    def check_files(self, paths: Iterable[Path]) -> None:
        """A make can take minutes. Check the whole track again before its first rename."""
        for path in paths:
            if (path not in self.files or self.parents[path.parent] != path.parent.resolve()
                    or self.files[path] != stamp(path, strict=True)):
                raise LeadertapeError(f"“{path}” changed while the files were being made. Check the files and try again.")
