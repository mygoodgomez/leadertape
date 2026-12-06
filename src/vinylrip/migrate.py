"""Upgrades for what vinylrip saves (a rip's plan.json and job.json), so a newer vinylrip still opens
older rips. Each saved document has a `version`. To change a format: bump its version and add a function
that turns the previous version into the new one, e.g. `PLAN[1] = lambda d: {**d, "new_field": ...}`.
tests/fixtures/ holds a document of each version, which the tests load."""

from collections.abc import Callable

from . import VinylripError

Migrations = dict[int, Callable[[dict], dict]]

PLAN_VERSION = 1
PLAN: Migrations = {}       # version n → a function from version n to n + 1

JOB_VERSION = 2
JOB: Migrations = {
    # 2: no more Claude, so no settings for it
    1: lambda d: {**d, "settings": {k: v for k, v in d.get("settings", {}).items() if k not in ("claude", "model")}},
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
