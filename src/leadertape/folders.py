"""The two folders that are the person's, not Leadertape's own (those are in paths.py): where recordings go (the
Recordings folder) and where the files made go. Each is the one `--folder` or `--out` gives, for that run; else
the one chosen in Settings; else the default."""

import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import LeadertapeError, paths

RECORDINGS = "Recordings folder"
FILES = "Processed files folder"


def shown(path: Path) -> str:
    """A folder as a person reads it, as the page writes it (`pathText` in ui.tsx): from the home folder down, or
    from the disk's name, with " › " between the parts ("Music › Leadertape › Raw Recordings")."""
    if path.is_relative_to(Path.home()):
        parts = path.relative_to(Path.home()).parts
        return " › ".join(parts) or "Home"
    parts = path.parts[1:]
    return " › ".join(parts[1:] if parts[:1] == ("Volumes",) and len(parts) > 1 else parts) or "/"


def _writable(folder: Path, what: str) -> None:
    """Says why, if a file can't be put in `folder`. (Tried, rather than asked about: an answer about permissions
    can be wrong on a network disk.)"""
    try:
        with tempfile.TemporaryFile(dir=folder, prefix=".leadertape-"):
            pass
    except OSError as e:
        raise LeadertapeError(f"Leadertape can't write to the {what}, {shown(folder)}: {e.strerror or e}.") from e


def check(text: str, what: str) -> Path:
    """The folder typed as `text`, made if it isn't there yet (what it's in must be), or why it can't be used."""
    try:
        folder = Path(text.strip()).expanduser()
    except RuntimeError as e:                     # ~someone who isn't there
        raise LeadertapeError(f"There's no folder {text.strip()}.") from e
    if not folder.is_absolute():
        raise LeadertapeError("Give the folder's whole path, from your home folder (~/Music/…) or the top of a disk "
                            "(/Volumes/…).")
    if folder.exists() and not folder.is_dir():
        raise LeadertapeError(f"{shown(folder)} is a file, not a folder.")
    if not folder.exists():
        if not folder.parent.is_dir():
            raise LeadertapeError(f"There's no folder {shown(folder.parent)} to make “{folder.name}” in.")
        _make(folder, what)
    _writable(folder, what)
    return folder


def _make(folder: Path, what: str, parents: bool = False) -> None:
    try:
        folder.mkdir(parents=parents, exist_ok=True)
    except OSError as e:
        raise LeadertapeError(f"The {what}, {shown(folder)}, isn't there and can't be made: {e.strerror or e}.") from e


@dataclass
class Folder:
    what: str                                     # what messages call it
    default: Callable[[], Path]
    chosen: Callable[[], str | None] = lambda: None     # the one in Settings, if one is
    given: Path | None = None                     # by `leadertape serve --folder` or `--out`: for this run

    @property
    def path(self) -> Path:
        return (self.given or Path(self.chosen() or self.default())).expanduser().absolute()

    def ready(self) -> Path:
        """The folder, there and ready to be written to; or why it isn't, before anything starts."""
        folder = self.there()
        _writable(folder, self.what)
        return folder

    def there(self) -> Path:
        """The folder, or why it isn't there (its disk unplugged, say). Deleted, it's made again; but not what a
        chosen one was in, which is how a missing disk looks."""
        folder = self.path
        if not folder.is_dir():
            chosen = not self.given and self.chosen()
            if chosen and not folder.parent.is_dir():
                raise LeadertapeError(f"The {self.what}, {shown(folder)}, isn't there. If it's on another disk, connect it.")
            _make(folder, self.what, parents=not chosen)
        return folder


def in_settings(name: str) -> str | None:
    """A folder chosen in Settings (`recordings_folder`, `files_folder`), read from what the web app saved: for the
    command line."""
    try:
        value = json.loads(paths.settings_file().read_text()).get(name)
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def recordings(given: Path | None = None, chosen: Callable[[], str | None] | None = None) -> Folder:
    return Folder(RECORDINGS, paths.recordings, chosen or (lambda: in_settings("recordings_folder")), given)


def files(given: Path | None = None, chosen: Callable[[], str | None] | None = None) -> Folder:
    return Folder(FILES, paths.files, chosen or (lambda: in_settings("files_folder")), given)
