"""Finding the input files and facts about them."""

import datetime as dt
import filecmp
import hashlib
import re
import subprocess
from pathlib import Path

from . import LeadertapeError

AUDIO_EXTS = {".aif", ".aiff", ".wav", ".flac", ".mp3"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".heic"}   # screenshots, which aren't read any more
TEXT_EXTS = {".txt"}


def newest(folder: Path, exts: set[str]) -> Path | None:
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts and not p.name.startswith(".")]
    return max(files, key=lambda p: p.stat().st_mtime, default=None)


def same_file(new: Path, folder: Path) -> Path | None:
    """A file in `folder` with exactly the same contents as `new`, preferring one with the same name."""
    size = new.stat().st_size
    for p in sorted(folder.iterdir(), key=lambda p: p.name != new.name):
        if (p != new and p.is_file() and not p.name.startswith(".") and p.stat().st_size == size
                and filecmp.cmp(new, p, shallow=False)):
            return p
    return None


# Finder's own "Move to Trash" (so Put Back works), without needing permission to script Finder.
_TRASH = """function run(argv) {
  ObjC.import("Foundation");
  return $.NSFileManager.defaultManager.trashItemAtURLResultingItemURLError($.NSURL.fileURLWithPath(argv[0]), null, null)
    ? "ok" : "failed";
}"""


def trash(path: Path) -> None:
    """Move a file or folder to the Trash."""
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", _TRASH, str(path.resolve())],
                       capture_output=True, text=True, check=False)
    if r.stdout.strip() != "ok":
        raise LeadertapeError(f"Couldn't move {path.name} to the Trash.")


def reveal(path: Path | str, *more: Path | str) -> None:
    """Show a file in the Finder: its folder opened, with the file selected (`open -R`). `open -R` selects one, so
    given several (in one folder), it shows the first."""
    subprocess.run(["open", "-R", str(path)], check=False)


NOTIFY = ["-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Leadertape"', "-e", "end run"]


def notify(text: str) -> None:
    """Show a macOS notification. The text goes to osascript as an argument, never into the script, so any
    character comes through as it is (AppleScript can't read the \\u escapes JSON gives an en dash or an accent).
    Raises OSError if it can't be shown: no osascript (not a Mac), or osascript failed."""
    done = subprocess.run(["osascript", *NOTIFY, "--", text], capture_output=True, text=True)
    if done.returncode:
        raise OSError(done.stderr.strip() or f"osascript stopped with {done.returncode}")


def recording_date(path: Path) -> str:
    """The date in a name like '1-Audio 0001 [2026-12-03 105035].aif', else the file's modified date."""
    m = re.search(r"\[(\d{4}-\d{2}-\d{2})[ \]]", path.name)
    if m:
        return m.group(1)
    return dt.date.fromtimestamp(path.stat().st_mtime).isoformat()


def recording_time(path: Path) -> str:
    """When the recording was made, to the second, by the Mac's clock (as an ISO time with no zone): the date and
    time in a name like '1-Audio 0001 [2026-12-03 105035].aif' (Leadertape's own takes are named so too), else the
    file's own time, the earlier of when it was created and last changed (a copy keeps one or the other)."""
    m = re.search(r"\[(\d{4}-\d{2}-\d{2}) (\d{2})(\d{2})(\d{2})\]", path.name)
    if m:
        try:
            return dt.datetime.fromisoformat(f"{m[1]}T{m[2]}:{m[3]}:{m[4]}").isoformat(timespec="seconds")
        except ValueError:                       # not a real time: the file's, then
            pass
    st = path.stat()
    made = min(st.st_mtime, getattr(st, "st_birthtime", st.st_mtime))
    return dt.datetime.fromtimestamp(made).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_time(text: str) -> float:
    """'0:09:322' (min:sec:ms, as Ableton shows it), '0:09.322', '9.322' or '1:02:03.5' -> seconds."""
    t = text.strip()
    parts = t.split(":")
    try:
        if len(parts) == 3 and len(parts[2]) == 3 and "." not in parts[2] and "." not in parts[1]:
            return int(parts[0]) * 60 + int(parts[1]) + int(parts[2]) / 1000
        secs = 0.0
        for p in parts:
            secs = secs * 60 + float(p)
        return secs
    except ValueError as e:
        raise LeadertapeError(f"Can't read the time {text!r}. Use m:ss.mmm, m:ss:mmm or seconds.") from e


def format_time(seconds: float) -> str:
    m, s = divmod(max(seconds, 0.0), 60)
    return f"{int(m)}:{s:06.3f}"


def format_length(seconds: float) -> str:
    """A track's length as m:ss (h:mm:ss from an hour), to the nearest second, as the web page writes it."""
    s = int(max(seconds, 0.0) + 0.5)                 # halves round up, as the page's Math.round does
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]
