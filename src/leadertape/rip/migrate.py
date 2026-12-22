"""Upgrades for what Leadertape saves (a rip's plan.json and job.json, and settings.json), so a newer Leadertape
still opens older rips and settings, and an older one that meets a newer one's says so (`Newer`) and leaves them as
they are, rather than guessing at them. Each saved document has a `version`. To change a format: bump its version
and add a function that turns the previous version into the new one, e.g. `PLAN[8] = lambda d: {**d, "new_field":
...}`. tests/fixtures/ holds a document of each version, which the tests load (tests/test_migrate.py), with a rip
and settings of each version as an older Leadertape left them.

An upgrade has its own copy of every value and every word it writes, and calls nothing else in Leadertape: what
version 4 of a plan was doesn't change when the cleanup does. So this module imports nothing of the engine's (a test
holds it to that).

The oldest formats read are the ones the first release, 0.5.0, wrote. A rip from before it is refused in words
(`Older`), and left as it is too."""

from collections.abc import Callable
from pathlib import Path

from .. import LeadertapeError

Migrations = dict[int, Callable[[dict], dict]]


class OtherVersion(LeadertapeError):
    """Saved by a Leadertape too new, or too old, for this one to read it: it leaves it as it is."""


class Newer(OtherVersion):
    """Saved by a newer Leadertape than this one."""


class Older(OtherVersion):
    """Saved before the first release: the upgrades for it are gone (1.2.0 was the last to have them)."""


# Version 3's declick levels (threshold_db, in dB) → version 4's (k), by name: gentle, normal, strong. Version 4's
# as they were when it came in, whatever clicks.LEVELS says now.
DECLICK_K = {24.0: 28.0, 20.0: 20.0, 16.0: 14.0}


def _plan_4(d: dict) -> dict:
    """4: declick finds clicks by what the music can't explain, and its levels are how far above that (`k`), not
    dB over the level around a spike (`threshold_db`). A plan set to declick keeps its level by name (the nearest,
    for one that's none of them): its stage and its report's chain line follow."""
    stages, lines = [], {}
    for st in d.get("stages", []):
        params = st.get("params", {})
        if st.get("step") == "declick" and "threshold_db" in params:
            db = float(params["threshold_db"])
            k = DECLICK_K[min(DECLICK_K, key=lambda level: abs(level - db))]
            st = {**st, "params": {"k": k}}
            lines[f"declick (Leadertape: threshold_db {params['threshold_db']})"] = f"declick (Leadertape: k {k})"
        stages.append(st)
    return _with_stages(d, stages, lines)


def _dehiss_line(engine: str, params: dict) -> str:
    """A dehiss stage as the report's chain said it in versions 3 to 5, whatever clean.Stage.describe says now."""
    said = ", ".join(f"{k} {v}" for k, v in params.items())
    return f"dehiss ({'ffmpeg' if engine == 'ffmpeg' else 'Leadertape'}{': ' + said if said else ''})"


def _plan_5(d: dict) -> dict:
    """5: dehiss is Leadertape's own (hiss.py), learned from the plan's stretch of groove noise. A plan with no such
    stretch keeps ffmpeg's afftdn, with its built-in profile (`gs` 8, as version 5 had it). Its report's chain line
    follows."""
    stages, lines = [], {}
    for st in d.get("stages", []):
        if st.get("step") == "dehiss":
            was = st.get("params", {})
            nr = float(was.get("nr", 8.0))
            engine, params = ("hiss", {"nr": nr}) if d.get("gap") else ("ffmpeg", {"nr": nr, "gs": 8})
            lines[_dehiss_line(st["engine"], was)] = _dehiss_line(engine, params)
            st = {"step": "dehiss", "engine": engine, "params": params}
        stages.append(st)
    return _with_stages(d, stages, lines)


def _with_stages(d: dict, stages: list, lines: dict[str, str]) -> dict:
    """The plan with these `stages`, and its report's chain with each of `lines` changed for its new one."""
    if not lines:
        return d
    report = {**d.get("report", {})}
    report["chain"] = [lines.get(line, line) for line in report.get("chain", [])]
    return {**d, "stages": stages, "report": report}


def _plan_6(d: dict) -> dict:
    """6: a rip keeps the clicks marked by hand on Review (`marks`): none before."""
    return {**d, "marks": []}


def _plan_7(d: dict) -> dict:
    """7: each side's once-a-turn wow is measured (wow.py), and can be corrected. A plan from before has no readings,
    and the correction off."""
    return {**d, "wow": [], "options": {**d.get("options", {}), "fix_wow": False}}


def _plan_8(d: dict) -> dict:
    """8: the turntable's speed is measured from the locked groove (speed.py), and can be corrected. A plan from
    before has no readings, and the correction off."""
    return {**d, "speed_readings": [], "options": {**d.get("options", {}), "fix_speed": False, "speed": None}}


# Each document's version now, and the oldest one read: the one 0.5.0 wrote (`Older` for one before it).
PLAN_VERSION, PLAN_OLDEST = 8, 3
PLAN: Migrations = {3: _plan_4, 4: _plan_5, 5: _plan_6, 6: _plan_7,
                    7: _plan_8}                                 # version n → a function from version n to n + 1

JOB_VERSION, JOB_OLDEST = 7, 7
JOB: Migrations = {}

# settings.json (settings.py). Version 1 is what was kept before settings had a version, with none written.
SETTINGS_VERSION = 1
SETTINGS: Migrations = {}


def upgrade(d: dict, current: int, steps: Migrations, what: str, oldest: int = 1) -> dict:
    """`d` brought up to `current`; `Newer` or `Older` for one later than that, or from before `oldest`. Documents
    saved before versions existed count as version 1."""
    version = d.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise LeadertapeError(f"This {what} has an unknown version ({version!r}).")
    if version > current:
        raise Newer(f"This {what} was saved by a newer version of Leadertape. Update Leadertape to open it.")
    if version < oldest:
        raise Older(f"This {what} was saved before Leadertape 0.5.0, the first release, so this version can't open "
                    "it. Leadertape 1.2.0 still can.")
    while version < current:
        if version not in steps:
            raise LeadertapeError(f"No upgrade for a {what} from format {version}.")
        d = steps[version](dict(d))
        version += 1
    return {**d, "version": current}


def keep_aside(path: Path) -> Path:
    """A saved file that can't be read, kept beside where it was as “<name> (unreadable).json” (or “(unreadable 2)”
    and so on, so as not to replace one kept before), before a new one is written in its place. Never deleted."""
    n = 1
    while (aside := path.with_name(f"{path.stem} (unreadable{f' {n}' if n > 1 else ''}){path.suffix}")).exists():
        n += 1
    path.rename(aside)
    return aside
