"""The two folders that are the person's, not Leadertape's own (those are in paths.py): where recordings go (the
Recordings folder) and where the files made go. Each is the one `--folder` or `--out` gives, for that run; else
the one chosen in Settings; else the default."""

import contextlib
import ctypes
import ctypes.util
import errno
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from . import LeadertapeError, macos, paths

RECORDINGS = "Recordings folder"
FILES = "Processed files folder"


def shown(path: Path) -> str:
    """A folder as a person reads it, as the page writes it (`pathText` in format.ts): from the home folder down, or
    from the disk's name, with " › " between the parts ("Music › Leadertape › Raw Recordings")."""
    if path.is_relative_to(Path.home()):
        parts = path.relative_to(Path.home()).parts
        return " › ".join(parts) or "Home"
    parts = path.parts[1:]
    return " › ".join(parts[1:] if parts[:1] == ("Volumes",) and len(parts) > 1 else parts) or "/"


# --- a folder Leadertape isn't allowed to use ---------------------------------------------------------------------
#
# macOS guards some folders (Desktop, Documents, Downloads, removable and network disks): the first time Leadertape
# reads or writes in one, macOS asks the person, in Leadertape's name (the app's: the engine is its child). Refused,
# everything there fails with EPERM ("Operation not permitted"), even looking whether a file is there (which Python
# 3.13's `Path.exists` and `is_file` raise rather than answer). A folder's own permissions refusing (EACCES,
# "Permission denied") is said the same way: either way, Leadertape isn't allowed to use it.

# Where another folder can be chosen, from where the sentence is read: in Settings › Files & Output itself, or
# elsewhere.
CHOOSE = {"here": "choose another folder", "settings": "choose another in Settings › Files & Output"}


def refused(e: BaseException) -> bool:
    """Whether `e` is Leadertape being refused a file or folder: by macOS, or by the folder's permissions."""
    return isinstance(e, OSError) and e.errno in (errno.EPERM, errno.EACCES)


def filled_up(e: BaseException | None) -> bool:
    """Whether `e`, or what caused it, is a disk with no room left: as Leadertape wrote to it, or as ffmpeg did, which says
    so in its message."""
    while e is not None:
        if (isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT)) or os.strerror(errno.ENOSPC) in str(e):
            return True
        e = e.__cause__
    return False


class NotAllowed(LeadertapeError):
    """Leadertape isn't allowed to use `folder`, as a sentence: with, in the Mac app (`app`), where macOS lets it (in
    System Settings' words for this Mac's macOS: macos.py; none on a computer that isn't a Mac), and where another can
    be chosen (`choose`, a key of CHOOSE), if one can be. The API's answer says `refused` too, for the page to put
    "Open System Settings" beside it in the app."""

    def __init__(self, folder: Path, app: bool = False, choose: str | None = None):
        self.folder = folder
        where = macos.place("files_and_folders") if app else None
        fix = ", or ".join(([f"allow it in {where.words}"] if where else []) + ([CHOOSE[choose]] if choose else []))
        super().__init__(f"Leadertape isn't allowed to use {shown(folder)}." + (f" {fix[0].upper()}{fix[1:]}." if fix else ""))


@contextlib.contextmanager
def allowed(folder: Path, app: bool = False, choose: str | None = None) -> Iterator[None]:
    """What's done inside, with a refusal said as `NotAllowed(folder, …)` rather than raised as an OSError."""
    try:
        yield
    except OSError as e:
        if refused(e):
            raise NotAllowed(folder, app, choose) from e
        raise


def there(path: Path) -> bool:
    """Whether there's a file or folder at `path`: one Leadertape isn't allowed to look at counts as not there (for
    what only looks, such as the files made, shown after a make)."""
    return os.path.exists(path)


def free_bytes(folder: Path) -> int:
    """The free space on the disk `folder` is on, or would be on: asked of the nearest folder there is that can be
    asked (one Leadertape isn't allowed to use can't be)."""
    p = folder
    while True:
        try:
            if os.path.exists(p):              # (False, not an error, for one that can't be looked in)
                return shutil.disk_usage(p).free
        except OSError:
            pass
        if p == p.parent:
            return 0
        p = p.parent


def _writable(folder: Path, what: str, app: bool = False, choose: str | None = None) -> None:
    """Says why, if a file can't be put in `folder`. (Tried, rather than asked about: an answer about permissions
    can be wrong on a network disk. In a folder macOS guards, it's what has macOS ask the person.)"""
    try:
        with tempfile.TemporaryFile(dir=folder, prefix=".leadertape-"):
            pass
    except OSError as e:
        if refused(e):
            raise NotAllowed(folder, app, choose) from e
        raise LeadertapeError(f"Leadertape can't write to the {what}, {shown(folder)}: {e.strerror or e}.") from e


def check(text: str, what: str, app: bool = False) -> Path:
    """The folder typed as `text`, made if it isn't there yet (what it's in must be), or why it can't be used. As
    Settings › Files & Output says it: where another can be chosen is there."""
    try:
        folder = Path(text.strip()).expanduser()
    except RuntimeError as e:                     # ~someone who isn't there
        raise LeadertapeError(f"There's no folder {text.strip()}.") from e
    if not folder.is_absolute():
        raise LeadertapeError("Give the folder's whole path, from your home folder (~/Music/…) or the top of a disk "
                            "(/Volumes/…).")
    with allowed(folder, app, "here"):
        if folder.exists() and not folder.is_dir():
            raise LeadertapeError(f"{shown(folder)} is a file, not a folder.")
        if not folder.exists():
            if not folder.parent.is_dir():
                raise LeadertapeError(f"There's no folder {shown(folder.parent)} to make “{folder.name}” in.")
            _make(folder, what, app=app, choose="here")
    _writable(folder, what, app, "here")
    return folder


# --- a folder on a disk that isn't connected --------------------------------------------------------------------
#
# Each disk but the startup disk is a folder in /Volumes while it's connected. Ejected or unplugged, that folder goes
# with it, and only macOS may make one there: so making a folder on a disk that's gone is refused (EACCES), which
# isn't Leadertape being refused anything. A folder on a disk that's gone is said as that, not made, and not refused.

VOLUMES = Path("/Volumes")


def disk_gone(path: Path) -> Path | None:
    """The disk `path` is on, if it's one in /Volumes that isn't connected now (ejected or unplugged); else None."""
    try:
        parts = Path(os.path.abspath(path)).relative_to(VOLUMES).parts
    except ValueError:
        return None
    if not parts:
        return None
    disk = VOLUMES / parts[0]
    return None if os.path.isdir(disk) else disk     # (False, not an error, for one that can't be looked at)


class NotConnected(LeadertapeError):
    """`folder` is on the disk `disk`, which isn't connected now, as a sentence: what the folder is (`what`, as
    messages call it), if it's one of the two."""

    def __init__(self, folder: Path, disk: Path, what: str | None = None):
        self.folder, self.disk = folder, disk
        gone = f"the disk “{disk.name}”, which isn't connected now. Connect it."
        if what:
            said = f"The {what} is {gone}" if folder == disk else f"The {what}, {shown(folder)}, is on {gone}"
        else:
            said = (f"The disk “{disk.name}” isn't connected now. Connect it." if folder == disk
                    else f"{shown(folder)} is on {gone}")
        super().__init__(said)


def _make(folder: Path, what: str, parents: bool = False, app: bool = False, choose: str | None = None) -> None:
    try:
        folder.mkdir(parents=parents, exist_ok=True)
    except OSError as e:
        if refused(e):
            raise NotAllowed(folder, app, choose) from e
        raise LeadertapeError(f"The {what}, {shown(folder)}, isn't there and can't be made: {e.strerror or e}.") from e


# --- a folder a cloud service syncs -------------------------------------------------------------------------------
#
# iCloud Drive (and Desktop and Documents with it, when "Desktop & Documents Folders" is on), Dropbox, Google Drive
# and the like upload what's put in their folders as it's written, and can keep a file only online ("Optimize Mac
# Storage"), downloading it again when it's read: slowly, or not at all offline. Recordings are large, so it's said
# under the folder in Settings › Files & Output (issue vinylrip#144); the folder can be used all the same.

PROVIDER = "com.apple.file-provider-domain-id"    # macOS's mark on a folder a cloud service keeps (File Provider)
SERVICES = {"com.apple.CloudDocs": "iCloud Drive", "com.getdropbox.dropbox": "Dropbox",
            "com.google.drivefs": "Google Drive", "com.microsoft.OneDrive": "OneDrive", "com.box": "Box"}
CLOUD_STORAGE = {"Dropbox": "Dropbox", "GoogleDrive": "Google Drive", "OneDrive": "OneDrive", "Box": "Box"}


def _mark(path: Path) -> str | None:
    """The File Provider domain marked on `path`, or None (none, not a Mac, or it can't be read)."""
    if sys.platform != "darwin":
        return None
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    buf = ctypes.create_string_buffer(1024)
    n = libc.getxattr(os.fsencode(path), PROVIDER.encode(), buf, len(buf), 0, 0)
    return buf.raw[:n].decode(errors="replace") if n > 0 else None


def synced_by(folder: Path) -> str | None:
    """The cloud service that syncs `folder` ("iCloud Drive", "Dropbox"…; "a cloud service" for one it doesn't know),
    or None. A folder that isn't there yet goes by the one it will be made in."""
    try:
        folder = folder.resolve()                  # (a link into one is in it)
    except (OSError, RuntimeError):
        pass
    home = Path.home()
    if folder.is_relative_to(home):
        parts = folder.relative_to(home).parts
        if parts[:2] == ("Library", "Mobile Documents"):
            return "iCloud Drive"
        if parts[:2] == ("Library", "CloudStorage") and len(parts) > 2:     # "GoogleDrive-name@example.com"
            kind = parts[2].split("-")[0]
            return CLOUD_STORAGE.get(kind, kind)
    for p in (folder, *folder.parents):            # Desktop & Documents in iCloud Drive, and any other File Provider
        mark = _mark(p)
        if mark:
            return next((name for prefix, name in SERVICES.items() if mark.startswith(prefix)), "a cloud service")
        if p == home:
            break
    return None


def _a(service: str) -> str:
    """"an iCloud Drive", "a Dropbox"; "a cloud service" as it is."""
    if service.startswith("a "):
        return service
    return ("an " if service[0].lower() in "aeiu" else "a ") + service


# What's said under each folder, if a cloud service syncs it.
SYNCED = {RECORDINGS: "This is {service}, which uploads each recording as it's made and may keep it online-only. "
                      "Recordings are large (about 700 MB a side at 96 kHz), so a folder that isn't synced is better.",
          FILES: "This is {service}, which uploads the files as they're made and may keep them online-only."}


@dataclass
class Folder:
    what: str                                     # what messages call it
    default: Callable[[], Path]
    chosen: Callable[[], str | None] = lambda: None     # the one in Settings, if one is
    given: Path | None = None                     # by `leadertape serve --folder` or `--out`: for this run
    app: bool = False                             # in the Mac app: a refusal says where macOS allows it (NotAllowed)

    @property
    def path(self) -> Path:
        return (self.given or Path(self.chosen() or self.default())).expanduser().absolute()

    def _choose(self, choose: str | None) -> str | None:
        return None if self.given else choose      # (another can't be chosen in Settings for one given for this run)

    def not_allowed(self, choose: str = "settings") -> NotAllowed:
        """Leadertape isn't allowed to use it, in a sentence read in Settings › Files & Output (`choose` "here") or
        elsewhere."""
        return NotAllowed(self.path, self.app, self._choose(choose))

    def ready(self, choose: str = "settings") -> Path:
        """The folder, there and ready to be written to; or why it isn't, before anything starts. `choose`: where the
        sentence is read, if Leadertape isn't allowed to use it (see CHOOSE)."""
        folder = self.there(choose)
        _writable(folder, self.what, self.app, self._choose(choose))
        return folder

    def there(self, choose: str = "settings") -> Path:
        """The folder, or why it isn't there (its disk unplugged, say). Deleted, it's made again; but not what a
        chosen one was in, which is how a missing disk looks."""
        folder = self.path
        if disk := disk_gone(folder):
            raise NotConnected(folder, disk, self.what)
        with allowed(folder, self.app, self._choose(choose)):
            if not folder.is_dir():
                chosen = not self.given and self.chosen()
                if chosen and not folder.parent.is_dir():
                    raise LeadertapeError(f"The {self.what}, {shown(folder)}, isn't there. If it's on another disk, connect it.")
                _make(folder, self.what, parents=not chosen, app=self.app, choose=self._choose(choose))
        return folder

    def synced(self) -> str | None:
        """What Settings › Files & Output says under it if a cloud service syncs it, or None."""
        service = synced_by(self.path)
        return SYNCED[self.what].format(service=_a(service)) if service else None

    def problem(self) -> LeadertapeError | None:
        """Why it can't be used now, as Settings › Files & Output says it, or None. Nothing is made: one that isn't
        there yet but can be made when it's needed is fine."""
        folder = self.path
        if disk := disk_gone(folder):
            return NotConnected(folder, disk, self.what)
        try:
            with allowed(folder, self.app, self._choose("here")):
                if not folder.is_dir():
                    chosen = not self.given and self.chosen()
                    if chosen and not folder.parent.is_dir():
                        raise LeadertapeError(f"The {self.what}, {shown(folder)}, isn't there. If it's on another disk, "
                                              "connect it.")
                    return None
            _writable(folder, self.what, self.app, self._choose("here"))
        except LeadertapeError as e:
            return e
        return None


_told: set[str] = set()     # what the command line has said about the settings, so it's said once


def in_settings(name: str) -> str | None:
    """A folder chosen in Settings (`recordings_folder`, `files_folder`), read from what the web app saved: for the
    command line. Settings saved by a newer Leadertape, or that can't be read, aren't used (the default folder is),
    and it says so."""
    from . import settings
    from .rip import migrate

    path = paths.settings_file()
    try:
        kept = settings.read(path) or {}
    except LeadertapeError as e:
        said = (f"Note: {e}" if isinstance(e, migrate.Newer) else
                f"Note: Leadertape can't read its settings ({shown(path)}), so it goes by the default folders.")
        if said not in _told:
            _told.add(said)
            print(said, file=sys.stderr, flush=True)
        return None
    value = kept.get(name)
    return value if isinstance(value, str) else None


def recordings(given: Path | None = None, chosen: Callable[[], str | None] | None = None, app: bool = False) -> Folder:
    return Folder(RECORDINGS, paths.recordings, chosen or (lambda: in_settings("recordings_folder")), given, app)


def files(given: Path | None = None, chosen: Callable[[], str | None] | None = None, app: bool = False) -> Folder:
    return Folder(FILES, paths.files, chosen or (lambda: in_settings("files_folder")), given, app)
