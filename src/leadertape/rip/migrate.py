"""Upgrades for what Leadertape saves (a rip's plan.json and job.json, and settings.json), so a newer Leadertape
still opens older rips and settings, and an older one that meets a newer one's says so (`Newer`) and leaves them as
they are, rather than guessing at them. Each saved document has a `version`. To change a format: bump its version
and add a function that turns the previous version into the new one, e.g. `PLAN[10] = lambda d: {**d, "new_field":
...}`. tests/fixtures/ holds a document of each version, which the tests load (tests/test_migrate.py), with a rip
and settings of each version as an older Leadertape left them.

An upgrade has its own copy of every value and every word it writes, and calls nothing else in Leadertape: what
version 4 of a plan was doesn't change when the cleanup does. So this module imports nothing of the engine's (a test
holds it to that).

The oldest formats read are the ones the first release, 0.5.0, wrote. A rip from before it is refused in words
(`Older`), and left as it is too."""

import re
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
    """9: a plan is in four parts: what ID tracks measured, what the person decided, what's derived from the two, and
    what the last make of the files did. What's kept about a track is kept by the track's own id, what's kept about a
    track change by when it is, and things to check by an id, not by which one in a list they are, or by their words. A
    rip is of a list of recordings: every one from before, of one. The sides are kept, with a side's readings on it.
    What a plan had of the cache's paths is let go."""
    items, releases, was = d["items"], d["releases"], d["options"]
    ids, n = _track_ids(items, releases), len(items)
    start, segments = was.get("start", 0.0), [it["segment"] for it in items]
    report, result, recording = d["report"], d.get("result"), d["checksum"]
    sides, on = _sides(d.get("wow", []), d.get("speed_readings", []), segments, start, recording)

    changes = [seg["split_after"] and start + seg["split_after"]["time"] for seg in segments[:-1]]
    checks = _checks(report, ids, changes, releases)
    made = _checks(result, ids, changes, releases, checks) if result else []
    listed = {c["id"] for c in checks + made}

    options = {k: v for k, v in was.items() if k != "audio"}
    if (clean := options.get("clean")) and clean.get("tracks") is not None:
        options["clean"] = {**clean, "tracks": [ids[i - 1] for i in sorted(clean["tracks"]) if 1 <= i <= n]}
    info = d["info"]
    return {
        "measured": {
            "started": d.get("started", 0.0), "date": d["date"],
            "recordings": [{"path": d["recording"], "checksum": recording, "length": info["duration"],
                            "sample_rate": info["sample_rate"], "channels": info["channels"],
                            "bits": info.get("bits"), "codec": info.get("codec", ""), "at": 0.0,
                            "named": Path(was["audio"]).name}],
            # As they are now: which of it was found and which was typed since isn't told apart, but for a cover chosen.
            "releases": {k: {**r, "art_file": None} for k, r in releases.items()},
            "tracks": [{"id": i, "title": it["title"], "artist": it["artist"], "album": it["album"],
                        "listed": it.get("screen_time"), "catno": it.get("catno", ""), "release_id": it["release_id"],
                        "recording": recording, "side": side,
                        "release_track": it["track"]["index"] if it.get("track") else None}
                       for i, it, side in zip(ids, items, on)],
            "sides": sides, "unrecorded": d.get("unrecorded", []),
            "checks": [c for c in checks if c["kind"] != "cut_off"], "notes": report.get("notes", [])},
        "decided": {
            "options": options,
            # One for a change that isn't there (a damaged plan's, or after the last track) moves nothing.
            "splits": {ids[int(i)]: t for i, t in d.get("overrides", {}).items() if 0 <= int(i) < n - 1},
            "trims": {i: {"start": it.get("trim_in"), "end": it.get("trim_out")} for i, it in zip(ids, items)
                      if it.get("trim_in") is not None or it.get("trim_out") is not None},
            "tags": {i: it["tags"] for i, it in zip(ids, items) if it.get("tags")},
            "releases": {k: {"art_file": r["art_file"]} for k, r in releases.items() if r.get("art_file")},
            "settled": sorted(_settled(report, ids, changes) - listed),           # (what's listed isn't dealt with)
            "marks": d.get("marks", [])},
        "derived": {
            "segments": dict(zip(ids, segments)),
            "cut_off": [{"place": k, **c} for k, c in enumerate(checks) if c["kind"] == "cut_off"],
            "stages": d.get("stages", []), "gap": d.get("gap"), "noise": d.get("noise"),
            "chain": report.get("chain", []), "cleanup_notes": report.get("cleanup_notes", [])},
        "made": {
            "tracks": {i: {k: it[k] for k in MADE if k in it} for i, it in zip(ids, items)},
            "report": result and {"checks": made, "notes": result.get("notes", []), "chain": result.get("chain", []),
                                  "cleanup_notes": result.get("cleanup_notes", [])},
        } if result or any(it.get("files") for it in items) else None}


def _plan_10(d: dict) -> dict:
    """10: what's decided has which tracks are left out (`make`, by the track's id, false for one that is): none
    before. A check that a track is cut off or too long says by how much in whole seconds, and no longer repeats the two
    lengths beside it. A recording has its samples' checksum (`samples`): not known, for one from before. The faults of
    the setup that can be fixed in the files are kept with what was measured of them (`faults`), and which are fixed
    (`fixes`): none, for a rip from before, until its tracks are ID'd again. What's decided has each track the person
    split off another (`cuts`), which are joined to the one before them (`joined`), and which of the release's a track is
    where they said it's another than ID tracks had it as (`which`); and what's derived, the list the files are made from,
    in order, each track with those joined to it (`order`): the tracks as found, before. It has which tracks run straight
    into the next, or don't, where they said so (`runs_on`), and what's derived says of each whether the music does: not
    known, before, so not until the tracks are placed again. The checks that are derived are `checks`, not only those on a
    track that's cut off. A track has where the change after
    it was found, when it's kept there (`change`), when the split that led to its start was set while recording (`split`), and
    when it starts as a mix's tracklist says (`starts`): there were no such records, splits or lists. When the recording was made is kept with its
    time (`recorded`), not known for one from before. The whole rip can be made as one file too (the output's `one_file`), and
    has what a track has from that (`one_file`, in what's made): it wasn't. A rip can be of several recordings: a mark says
    which it's in (`recording`), and how each is cleaned is by itself (`cleaning`, in what's derived), where there was only
    the one's (`stages`, `gap`, `noise`)."""
    derived, decided = d["derived"], d["decided"]
    lengths = {}
    for t in d["measured"]["tracks"]:
        seg = derived["segments"].get(t["id"]) or {}
        lengths[t["id"]] = seg.get("reference") and int(seg["cut_end"] - seg["cut_start"]) - int(seg["reference"])
    cut_off = []
    for c in derived["cut_off"]:
        off, title = lengths.get(c["track"]), re.match(r"“.*”(?= (?:may be|is \d|stops))", c["text"])
        if title and off:
            abrupt = "stops abruptly, " if "it stops abruptly" in c["text"] else ""
            c = {**c, "text": f"{title[0]}: {abrupt}{abs(off)} s {'shorter' if off < 0 else 'longer'} than the release."}
        cut_off.append(c)
    cleaning = {name: derived[name] for name in ("stages", "gap", "noise")}
    first = d["measured"]["recordings"][0]["checksum"]
    measured = {**d["measured"], "recordings": [{**r, "samples": None} for r in d["measured"]["recordings"]],
                "faults": [], "recorded": None, "tracks": [{**t, "change": None, "split": None, "starts": None} for t in d["measured"]["tracks"]]}
    return {**d, "measured": measured, "decided": {
        **decided, "runs_on": {}, "make": {}, "cuts": [], "joined": [], "which": {},
        "marks": [{**m, "recording": first} for m in decided["marks"]],
        "options": {**decided["options"], "fixes": [], "output": {**decided["options"]["output"], "one_file": False}}},
        "made": d["made"] and {**d["made"], "one_file": None},
        "derived": {**{k: v for k, v in derived.items() if k not in ("cut_off", *cleaning)}, "checks": cut_off, "cleaning": [cleaning],
                    "segments": {i: {**seg, "runs_on": False} for i, seg in derived["segments"].items()},
                    "order": [[t["id"]] for t in d["measured"]["tracks"]]}}


# What a track had from the last make of its files, in version 8.
MADE = ("files", "gain", "out_peak", "out_lufs", "cleaned", "clean_stats", "lufs_before", "limiter", "limiting_db",
        "cap_hit")


def _sides(wow: list[dict], speeds: list[dict], segments: list[dict], start: float, recording: str
           ) -> tuple[list[dict], list[str | None]]:
    """The sides version 8 had a reading of, and which each track is on: the one whose stretch its middle is in, as
    version 8 told which reading was a track's. (It kept nothing of a side with none.)"""
    sides: list[dict] = []
    for of, r in [("wow", r) for r in wow] + [("speed", r) for r in speeds]:
        side = next((s for s in sides if s["span"] == r["span"]), None)
        if side is None:
            side = {"name": r["side"], "recording": recording, "span": r["span"], "wow": None, "speed": None}
            sides.append(side)
        side[of] = r
    sides.sort(key=lambda s: s["span"][0])
    for k, side in enumerate(sides):
        name, n = side["name"] or "1", 1
        side["id"] = name
        while any(s["id"] == side["id"] for s in sides[:k]):
            n += 1
            side["id"] = f"{name} ({n})"
    middles = [start + (seg["cut_start"] + seg["cut_end"]) / 2 for seg in segments]
    return sides, [next((s["id"] for s in sides if s["span"][0] <= mid <= s["span"][1]), None) for mid in middles]


def _settled(report: dict, ids: list[str], changes: list[float | None]) -> set[str]:
    """The ids of the checks version 8 had as dealt with, by their kind and which track (for "split", which track
    change) they were about. One about a track or a change there isn't is let go."""
    out = set()
    for kind, i in report.get("settled", []):
        if not 0 <= i < len(ids):
            continue
        if kind == "split":
            if i < len(changes) and changes[i] is not None:
                out.add(f"split:{changes[i]:.3f}")
        elif kind == "tracklist":
            out |= {f"tracklist:{ids[i]}:{about}" for about in ("release", "recorded")}
        elif kind in ("cut_off", "clipping", "dropout"):       # (any other was said of one make, or isn't said now)
            out.add(f"{kind}:{ids[i]}")
    return out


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
        release = _release_of(kind, about, text, releases, [o["release"] for o in out if o["text"] == text])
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


def _release_of(kind: str, about: str, text: str, releases: dict[str, dict], had: list[str]) -> str | None:
    """The release a check about a genre, a lookup or a cover is about (its key): the genre's names it as it was found,
    which is what the key is made of, and the lookup's its album; a cover's names its album as it is now. The longest
    name in it, when one's in another; and of two releases of a name, the one that hasn't said the same yet (`had`)."""
    plain = lambda s: s.replace("—", "–")                                      # noqa: E731
    if kind == "release" and about == "lookup":
        named = {k: k.rstrip(" ·").split(" — ", 1)[-1] for k in releases}
        found = [k for k, album in named.items() if text.startswith(f"{album} wasn't ")]
    elif kind == "release" and about == "genre":
        named = {k: plain(k.rstrip(" ·")) for k in releases}
        found = [k for k, name in named.items() if plain(text).startswith("No genre for " + name)]
    elif kind == "art":
        named = {k: r["album"] for k, r in releases.items()}
        found = [k for k, album in named.items() if len(releases) == 1 or album in text]
    else:
        return None
    longest = max((len(named[k]) for k in found), default=0)
    found = [k for k in found if len(named[k]) == longest]
    return next((k for k in found if k not in had), found[0] if found else None)


def _job_8(d: dict) -> dict:
    """8: a rip is of a list of recordings, each with its place in the rip's timeline: every one from before, of one, or
    of none yet. A screenshot of the release info, which isn't read any more, is `unread`."""
    out = {k: v for k, v in d.items() if k not in ("recording", "checksum", "length", "screenshot")}
    path = d["recording"]
    return {**out, "unread": d.get("screenshot"),
            "recordings": [{"path": path, "checksum": d.get("checksum"), "length": d.get("length"), "sample_rate": None,
                            "at": 0.0}] if path else []}


def _job_9(d: dict) -> dict:
    """9: each recording has its samples' checksum (`samples`), not known for one from before, a `note`, if there's
    something to say of the file it's kept as, each time the needle was dropped (`drops`), not known either, and each split
    set while it recorded (`splits`): none were. A rip whose tracks were ID'd again says how that went, and how it was
    before (`again`): none were. Its output says whether the whole rip is made as one file too (`one_file`): no. A rip can
    have several recordings, so each says whether Leadertape wrote it (`ours`) and recorded it (`recorded_here`), where the
    rip did of its one; and while another is recorded into it, how it was before that is kept (`before_take`): none was."""
    of = {name: d.get(name, False) for name in ("ours", "recorded_here")}
    recordings = [{**r, "samples": None, "note": None, "drops": None, "splits": [], **of} for r in d["recordings"]]
    d = {k: v for k, v in d.items() if k not in of}
    if (settings := d.get("settings")) and "output" in settings:         # (one kept without them has those there are now)
        d = {**d, "settings": {**settings, "output": {**settings["output"], "one_file": False}}}
    return {**d, "again": None, "before_take": None, "recordings": recordings}


# Each document's version now, and the oldest one read: the one 0.5.0 wrote (`Older` for one before it).
PLAN_VERSION, PLAN_OLDEST = 10, 3
PLAN: Migrations = {3: _plan_4, 4: _plan_5, 5: _plan_6, 6: _plan_7,
                    7: _plan_8, 8: _plan_9, 9: _plan_10}        # version n → a function from version n to n + 1

JOB_VERSION, JOB_OLDEST = 9, 7
JOB: Migrations = {7: _job_8, 8: _job_9}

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
