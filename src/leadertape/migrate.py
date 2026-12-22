"""Upgrades for what Leadertape saves (a rip's plan.json and job.json, and settings.json), so a newer Leadertape
still opens older rips and settings, and an older one that meets a newer one's says so (`Newer`) and leaves them as
they are, rather than guessing at them. Each saved document has a `version`. To change a format: bump its version
and add a function that turns the previous version into the new one, e.g. `PLAN[1] = lambda d: {**d, "new_field":
...}`. tests/fixtures/ holds a document of each version, which the tests load (tests/test_migrate.py), with a rip
and settings of each version as an older Leadertape left them."""

import dataclasses
from collections.abc import Callable
from pathlib import Path

from . import LeadertapeError, paths

Migrations = dict[int, Callable[[dict], dict]]


class Newer(LeadertapeError):
    """Saved by a newer Leadertape: this one can't read it, and leaves it as it is."""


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


STEP_LINES = ("declick (", "decrackle (", "derumble (", "mono bass (", "dehiss (")
GAP_LINES = ("noise profile learned", "no clean gap")


def _plan_3(d: dict) -> dict:
    """3: decrackle is Leadertape's own (crackle.py), not a plugin or ffmpeg's stand-in for it, and there's no
    backend to choose. A plan set to decrackle gets its stages planned again, which can also leave its dehiss
    as asked (the stand-in was folded into it) and no gap to learn from (when the stand-in needed one alone)."""
    from . import sound_types

    options = {**d.get("options", {})}
    spec = options.get("clean")
    if spec is None:
        return d
    spec = {k: v for k, v in spec.items() if k != "backend"}
    options["clean"] = spec
    d = {**d, "options": options}
    if not spec.get("decrackle"):
        return d
    fields = {k: v for k, v in spec.items() if k in sound_types.CleanSpec.__dataclass_fields__}
    fields["tracks"] = set(fields["tracks"]) if fields.get("tracks") else None
    stages = sound_types.plan_stages(sound_types.CleanSpec(**fields), [])
    dehiss = any(s.step == "dehiss" for s in stages)
    report = {**d.get("report", {})}
    rest = [line for line in report.get("chain", []) if not line.startswith(STEP_LINES)
            and (dehiss or not line.startswith(GAP_LINES))]
    report["chain"] = [s.describe() for s in stages] + rest
    report["cleanup_notes"] = [n for n in report.get("cleanup_notes", [])
                               if "decrackler" not in n and "plugin" not in n]
    return {**d, "stages": [dataclasses.asdict(s) for s in stages], "gap": d.get("gap") if dehiss else None,
            "report": report}


DECLICK_LEVELS = {24.0: "gentle", 20.0: "normal", 16.0: "strong"}   # version 3's declick levels (dB)


def _plan_4(d: dict) -> dict:
    """4: declick finds clicks by what the music can't explain, and its levels are how far above that (`k`), not
    dB over the level around a spike (`threshold_db`). A plan set to declick keeps its level by name: its stage
    and its report's chain line follow."""
    from . import sound_types

    stages, lines = [], {}
    for st in d.get("stages", []):
        params = st.get("params", {})
        if st.get("step") == "declick" and "threshold_db" in params:
            db = float(params["threshold_db"])
            name = DECLICK_LEVELS.get(db) or min(DECLICK_LEVELS.items(), key=lambda kv: abs(kv[0] - db))[1]
            old = f"declick (Leadertape: threshold_db {params['threshold_db']})"
            st = {**st, "params": {"k": sound_types.CLICK_LEVELS[name]}}
            lines[old] = f"declick (Leadertape: k {sound_types.CLICK_LEVELS[name]})"
        stages.append(st)
    if not lines:
        return d
    report = {**d.get("report", {})}
    report["chain"] = [lines.get(line, line) for line in report.get("chain", [])]
    return {**d, "stages": stages, "report": report}


def _plan_5(d: dict) -> dict:
    """5: dehiss is Leadertape's own (hiss.py), learned from the plan's stretch of groove noise. A plan with no such
    stretch keeps ffmpeg's afftdn with its built-in profile (`sound_types.without_gap`). Its report's chain line follows."""
    from . import sound_types

    stages, lines = [], {}
    for st in d.get("stages", []):
        if st.get("step") == "dehiss":
            old = sound_types.Stage(**st)
            new = sound_types.Stage("dehiss", "hiss", {"nr": float(st.get("params", {}).get("nr", 8.0))})
            if not d.get("gap"):
                new = sound_types.without_gap(new)
            lines[old.describe()] = new.describe()
            st = dataclasses.asdict(new)
        stages.append(st)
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


PLAN_VERSION = 8
PLAN: Migrations = {1: _plan_2, 2: _plan_3, 3: _plan_4, 4: _plan_5, 5: _plan_6, 6: _plan_7,
                    7: _plan_8}                                 # version n → a function from version n to n + 1


def _job_6(d: dict) -> dict:
    """6: the recording is a whole path, wherever it is, not a name in the to-process folder (so it's that name
    there now), and the rip says whether Leadertape wrote it: in that folder it was a take, or a copy made there."""
    name = d.get("recording")
    return {**d, "recording": str(paths.to_process() / name) if name else name, "ours": True}


JOB_VERSION = 7
JOB: Migrations = {
    # 2: no more Claude, so no settings for it
    1: lambda d: {**d, "settings": {k: v for k, v in d.get("settings", {}).items() if k not in ("claude", "model")}},
    # 3: the output is chosen
    2: lambda d: {**d, "settings": {**d.get("settings", {}), "output": dict(MP3_OUTPUT)}},
    # 4: a rip starts as its take does, so it can have no recording yet (and says how its take went): nothing
    # to change in an older one
    3: lambda d: d,
    # 5: a rip whose files are made stays made whatever's edited after. Before, an edit put it back to review:
    # those (`out_dir` says their files were made) go back to done
    4: lambda d: {**d, "status": "done"} if d.get("status") == "review" and d.get("out_dir") else d,
    5: _job_6,
    # 7: the rip keeps its recording's checksum, so a moved recording can be found ("Locate…"): an older one has
    # none, and goes by its plan's once its tracks are ID'd
    6: lambda d: {**d, "checksum": None},
}

# settings.json (settings.py). Version 1 is what was kept before settings had a version, with none written.
SETTINGS_VERSION = 1
SETTINGS: Migrations = {}


def upgrade(d: dict, current: int, steps: Migrations, what: str) -> dict:
    """`d` brought up to `current`. Documents saved before versions existed count as version 1."""
    version = d.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise LeadertapeError(f"This {what} has an unknown version ({version!r}).")
    if version > current:
        raise Newer(f"This {what} was saved by a newer version of Leadertape. Update Leadertape to open it.")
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
