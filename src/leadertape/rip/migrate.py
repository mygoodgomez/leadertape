"""Upgrades for what Leadertape saves (a rip's plan.json and job.json, and settings.json), so a newer Leadertape
still opens older rips and settings, and an older one that meets a newer one's says so (`Newer`) and leaves them as
they are, rather than guessing at them. Each saved document has a `version`. To change a format: bump its version
and add a function that turns the previous version into the new one, e.g. `PLAN[9] = lambda d: {**d, "new_field":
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


def _plan_9(d: dict) -> dict:
    """9: what's kept about a track is kept by the track's own id, and what's kept about a track change by when it is,
    not by which one in the list they are; and things to check are kept by an id, not by their words."""
    return _by_id(d)


def _by_id(d: dict) -> dict:
    items, start = d["items"], d["options"].get("start", 0.0)
    ids = _track_ids(items, d["releases"])
    n = len(items)
    changes = [seg["split_after"] and start + seg["split_after"]["time"] for seg in (it["segment"] for it in items[:-1])]

    report, result = d["report"], d.get("result")
    checks = _checks(report, ids, changes, d["releases"])
    made = result and _checks(result, ids, changes, d["releases"], checks)
    here = {c["id"] for c in checks + (made or [])}
    settled = set()
    for kind, i in report.get("settled", []):
        if not 0 <= i < n:                      # (about a track there isn't)
            continue
        if kind == "split":
            settled |= {f"split:{changes[i]:.3f}"} if i < n - 1 and changes[i] is not None else set()
        elif kind == "tracklist":
            settled |= {f"tracklist:{ids[i]}:{about}" for about in ("release", "recorded")}
        elif kind in ("cut_off", "clipping", "dropout"):       # (any other was said of one make, or isn't said now)
            settled.add(f"{kind}:{ids[i]}")

    options = {**d["options"]}
    if (clean := options.get("clean")) and clean.get("tracks") is not None:
        options["clean"] = {**clean, "tracks": [ids[i - 1] for i in sorted(clean["tracks"]) if 1 <= i <= n]}
    lines = lambda r, checks, settled: {                                        # noqa: E731
        "checks": checks, "notes": r.get("notes", []), "chain": r.get("chain", []),
        "cleanup_notes": r.get("cleanup_notes", []), "settled": settled}
    return {**d, "options": options,
            "items": [{**{k: v for k, v in it.items() if k not in ("screen_time", "screen_app")}, "id": i,
                       "listed": it.get("screen_time")} for i, it in zip(ids, items)],
            # One for a change that isn't there (a damaged plan's, or after the last track) moves nothing.
            "overrides": {ids[int(i)]: t for i, t in d.get("overrides", {}).items() if 0 <= int(i) < n - 1},
            "report": lines(report, checks, sorted(settled - here)),            # (what's listed isn't dealt with)
            "result": result and lines(result, made, [])}


def _track_ids(items: list[dict], releases: dict[str, dict]) -> list[str]:
    """Each track's id: its release and its position there, or its title for one with no position; or, for one that isn't
    on its release, the title it was given. A second of the same has a number."""
    ids = []
    for it in items:
        release, on = it["release_id"], it.get("track")
        if on:
            labels = [t.get("position", "").strip() or t["title"] for t in releases[on["release_id"]]["tracks"]]
            name, n = labels[on["index"]], labels[:on["index"] + 1].count(labels[on["index"]])
        else:
            name, n = f"{it['title']} (not on it)", 1
        name = f"{release} | {name}"
        one = name if n == 1 else f"{name} ({n})"
        while one in ids:
            n += 1
            one = f"{name} ({n})"
        ids.append(one)
    return ids


# Which of the things a kind of check could say this is, by version 8's words for it.
CHECK_ABOUT = {"release": {"No genre for ": "genre", " tagged from the tracklist alone": "lookup"},
               "art": {": the Art: line's ": "line"},
               "channels": {" is next to silent": "silent", " quieter than the ": "balance",
                            " wired the wrong way round": "polarity"},
               "tracklist": {" isn't on the release at the link ": "release",
                             " isn't in the tracklist found for ": "release",
                             " may not be on the recording. ": "recorded"}}


def _checks(report: dict, ids: list[str], changes: list[float | None], releases: dict[str, dict],
            own: list[dict] | None = None) -> list[dict]:
    """A report's uncertain track changes and warnings, each with an id. `own`: those of the plan's own report, when
    this is its make's, which has them too."""
    said, out, taken = report.get("checks", {}), [], {c["id"] for c in own or []}
    places: dict[str, list[int]] = {}            # which tracks a line is about, first to last: two can read the same
    for of in ("split_doubts", "cut_off"):
        for i, text in sorted(report.get(of, {}).items(), key=lambda x: int(x[0])):
            places.setdefault(text, []).append(int(i))
    uncertain = report.get("uncertain", [])
    for k, text in enumerate([*uncertain, *report.get("warnings", [])]):
        c = said.get(text, {})
        kind = "split" if k < len(uncertain) else c.get("kind", "other")
        i = places[text].pop(0) if places.get(text) else c.get("track")
        track = ids[i] if i is not None and 0 <= i < len(ids) else None
        about = next((a for words, a in CHECK_ABOUT.get(kind, {}).items() if words in text), "")
        release = _release_of(kind, about, text, releases)
        if kind == "speed" and not text.startswith("The turntable ran "):
            about = "wrong"
        elif kind == "wow" and text.startswith("Side ") and "'s record is off-centre" in text:
            about = text.removeprefix("Side ").split("'s record is off-centre")[0]
        same = next((o for o in own or [] if o["text"] == text and o["track"] == track), None)
        if same:
            one = same["id"]
        else:
            if kind == "split" and track and i < len(changes) and changes[i] is not None:
                name = f"split:{changes[i]:.3f}"
            else:
                name = ":".join(part for part in (kind, track or release, about) if part)
            one, n = name, 1
            while one in taken:
                n += 1
                one = f"{name} #{n}"
            taken.add(one)
        # (With nothing kept about a make's lines, those that aren't the plan's too are taken as raised by it.)
        made = own is not None and not same and (c.get("made", False) if said else True)
        out.append({"id": one, "text": text, "kind": kind, "track": track, "at": c.get("at"), "about": about,
                    "release": release, "made": made})
    return out


def _release_of(kind: str, about: str, text: str, releases: dict[str, dict]) -> str | None:
    """The release a check about a genre, a lookup or a cover is about (its key): the genre's names it as it was found,
    which is what the key is made of, and the lookup's its album; a cover's names its album as it is now. The longest
    name in it, when one's in another."""
    plain = lambda s: s.replace("—", "–")                                      # noqa: E731
    if kind == "release" and about == "lookup":
        return next((k for k in releases if text.startswith(k.rstrip(" ·").split(" — ", 1)[-1] + " wasn't ")), None)
    if kind == "release" and about == "genre":
        found = [k for k in releases if plain(text).startswith("No genre for " + plain(k.rstrip(" ·")))]
        return max(found, key=len, default=None)
    if kind == "art":
        found = [k for k, r in releases.items() if len(releases) == 1 or r["album"] in text]
        return max(found, key=lambda k: len(releases[k]["album"]), default=None)
    return None


# Each document's version now, and the oldest one read: the one 0.5.0 wrote (`Older` for one before it).
PLAN_VERSION, PLAN_OLDEST = 9, 3
PLAN: Migrations = {3: _plan_4, 4: _plan_5, 5: _plan_6, 6: _plan_7,
                    7: _plan_8, 8: _plan_9}                     # version n → a function from version n to n + 1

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
