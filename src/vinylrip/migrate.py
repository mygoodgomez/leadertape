"""Upgrades for what vinylrip saves (a rip's plan.json and job.json), so a newer vinylrip still opens
older rips. Each saved document has a `version`. To change a format: bump its version and add a function
that turns the previous version into the new one, e.g. `PLAN[1] = lambda d: {**d, "new_field": ...}`.
tests/fixtures/ holds a document of each version, which the tests load."""

from collections.abc import Callable

from . import VinylripError

Migrations = dict[int, Callable[[dict], dict]]

# What every rip made before the output could be chosen: 320 kbps MP3s at −1 dBFS, 'Artist - Title.mp3', in
# 'Vinyl Rips <date>/'. (Written out, not taken from output.OutputSpec, so a later change of defaults doesn't
# change what an old rip makes.)
MP3_OUTPUT = {"formats": ["mp3"], "mp3": "320", "bits": 24, "rate": "source", "level": "peak",
              "name": "{artist} - {title}", "folder": "Vinyl Rips {date}", "archive": False}


def _plan_2(d: dict) -> dict:
    """2: the output is chosen (formats, level, names), and each track can have a file per format. (The rip's
    folder, out_dir, is worked out from the folder name now: for these, it's the same.)"""
    items = [{**it, "files": {"mp3": it["file"]} if it.get("file") else {}} for it in d.get("items", [])]
    return {**d, "options": {**d.get("options", {}), "output": dict(MP3_OUTPUT)}, "items": items}


PLAN_VERSION = 2
PLAN: Migrations = {1: _plan_2}       # version n → a function from version n to n + 1

JOB_VERSION = 4
JOB: Migrations = {
    # 2: no more Claude, so no settings for it
    1: lambda d: {**d, "settings": {k: v for k, v in d.get("settings", {}).items() if k not in ("claude", "model")}},
    # 3: the output is chosen
    2: lambda d: {**d, "settings": {**d.get("settings", {}), "output": dict(MP3_OUTPUT)}},
    # 4: a rip starts as its take does, so it can have no recording yet (and says how its take went): nothing
    # to change in an older one
    3: lambda d: d,
}


def upgrade(d: dict, current: int, steps: Migrations, what: str) -> dict:
    """`d` brought up to `current`. Documents saved before versions existed count as version 1."""
    version = d.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise VinylripError(f"This {what} has an unknown version ({version!r}).")
    if version > current:
        raise VinylripError(f"This {what} was saved by a newer vinylrip (format {version}; this one reads up to "
                            f"{current}). Update vinylrip to open it.")
    while version < current:
        if version not in steps:
            raise VinylripError(f"No upgrade for a {what} from format {version}.")
        d = steps[version](dict(d))
        version += 1
    return {**d, "version": current}
