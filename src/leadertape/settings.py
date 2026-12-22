"""settings.json: what the web app keeps between runs (server/schemas.Defaults: the defaults for new rips, the input to
record from, the two folders, which notifications). It has a version, as a rip does (migrate.SETTINGS), so a newer
Leadertape reads an older one's settings, and an older one that meets a newer one's goes by its own defaults, says so
and leaves them as they are. Settings that can't be read are kept as they are too, and said to be, rather than passed
over and later written over: a change in Settings starts new ones, with the old file kept beside them (`keep_aside`).
"""

import json
import os
import secrets
from pathlib import Path

from . import LeadertapeError
from .folders import shown
from .rip import migrate

# What the page says, under the title bar, while the settings aren't used; and when a change can't be saved.
NEWER = ("Settings were saved by a newer version of Leadertape, so this one goes by its defaults and leaves them as "
         "they are. Update Leadertape to use them.")
NEWER_UNCHANGED = ("Settings were saved by a newer version of Leadertape, so this one can't change them. Update "
                   "Leadertape to change them.")
ASIDE = "settings (unreadable).json"


def unreadable(path: Path) -> str:
    return (f"Leadertape can't read its settings, so it goes by its defaults, and keeps the file ({shown(path)}) as it "
            f"is. Changing a setting starts new ones, with the old file kept beside them as “{ASIDE}”.")


class Unreadable(LeadertapeError):
    """Settings that aren't settings: not JSON, not an object, or of a version that isn't one."""


def read(path: Path) -> dict | None:
    """The settings saved at `path`, brought up to this version (with `version`); None when there are none.
    Raises migrate.Newer for a newer Leadertape's, and Unreadable for a file that can't be read as settings. (Whether
    each one's value can be used is for schemas.Defaults to say.)"""
    try:
        d = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Unreadable(unreadable(path)) from e
    if not isinstance(d, dict):
        raise Unreadable(unreadable(path))
    try:
        return migrate.upgrade(d, migrate.SETTINGS_VERSION, migrate.SETTINGS, "settings")
    except migrate.Newer:
        raise migrate.Newer(NEWER) from None
    except LeadertapeError as e:
        raise Unreadable(unreadable(path)) from e


def write(path: Path, d: dict) -> None:
    """Save the settings `d`, with this version, all at once: a write cut short leaves the settings that were there.
    Each write has a temporary file of its own, so two at once can't trip over each other's. (Reading, changing and
    writing them back, as the web app does, is one at a time there: server/shared.py's `settings_lock`.)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with tmp.open("x") as f:
            f.write(json.dumps({**d, "version": migrate.SETTINGS_VERSION}, indent=1))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def keep_aside(path: Path) -> Path:
    """Settings that can't be read, kept beside where they were (ASIDE, or "settings (unreadable 2).json" and so
    on, so as not to replace one kept before), so new ones can be saved."""
    return migrate.keep_aside(path)              # (ASIDE)
