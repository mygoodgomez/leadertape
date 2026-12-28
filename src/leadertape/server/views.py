"""What the page shows about a plan, as plain functions: a plan in, what the API answers out (the shapes in schemas.py).
No server is needed to call them, so they can be tested on a saved plan (tests/test_views.py)."""

import dataclasses
from collections.abc import Collection
from pathlib import Path

from .. import folders
from ..catalogs import genres
from ..inputs import format_time
from ..rip import arranging, one_file, output
from ..rip.plan import NO_SPEED, Plan, relative
from ..sound.sound_types import CLICK_LEVELS, CRACKLE_LEVELS, PRESETS, CleanSpec
from .jobs import cover_url

PLAY_ORDER = ("mp3", "flac", "wav", "alac", "aiff")      # what a browser is likeliest to play first: only Safari plays AIFF


def first_file(plan: Plan, root: Path) -> str | None:
    """Where the first track's file (its first format's) goes if it's made now, into `root`."""
    files = [f for f in plan.plan_files() if f]
    return str(root / relative(files[0][plan.options.output.formats[0]], plan.options.out_root)) if files else None


def made_files(plan: Plan) -> dict[str, tuple[int, Path]]:
    """The files made, by what the page calls each, with its track (the whole rip as one file is after the last): its name,
    with its folder's before it if another file has that name already (the same title on two releases, each in its own
    folder)."""
    out: dict[str, tuple[int, Path]] = {}
    for i, it in enumerate([*plan.items, *([plan.one_file] if plan.one_file else [])]):
        for f in it.files.values():
            name, above = f.name, f.parent
            while name in out and above.name:
                name, above = f"{above.name} › {name}", above.parent
            out[name] = i, f
    return out


def files_of(plan: Plan, i: int) -> list[Path]:
    """The files of one of those that are still there, in each format."""
    it = plan.items[i] if i < len(plan.items) else plan.one_file
    return [f for f in it.files.values() if folders.there(f)]


def whole(plan: Plan, names: dict[Path, str]) -> dict | None:
    """What the page shows of the whole rip as one file, when it's made too. `names`: what it calls each file."""
    if not plan.options.output.one_file or not plan.making:
        return None
    _, length = one_file.starts(plan)
    made = plan.one_file.files if plan.one_file else {}
    there = [key for key, f in made.items() if folders.there(f)]
    play = next((key for key in PLAY_ORDER if key in there), None)
    return {"title": one_file.title(plan), "files": len(one_file.files(plan)), "length": length,
            "length_text": format_time(length)[:-4], "left_in": [it.out_title for it in one_file.left_in(plan)],
            "why_not": one_file.why_not(plan), "file": names[made[play]] if play else None,
            "size": made_size(made[key] for key in there), "lufs": plan.one_file.out_lufs if plan.one_file else None}


def made_size(files) -> int:
    """How big these files are together (bytes): one deleted since it was looked for counts for nothing."""
    total = 0
    for f in files:
        try:
            total += f.stat().st_size
        except OSError:
            pass
    return total


def missing_tracks(plan: Plan, key: str, rel) -> list[dict]:
    """Release `key`'s tracks that aren't on the recording, in the release's order."""
    on = {id(it.track) for it in arranging.flat(plan.items) if it.release_id == key and it.track}
    return [{"position": t.position, "number": t.number, "title": t.title, "length": t.duration}
            for t in rel.tracks if id(t) not in on]


def summarise(plan: Plan, job_id: str, files_folder: Path, kept: Collection[str] = ()) -> dict:
    """What the page shows about a plan (and, after rendering, the results). `files_folder`: where files go now. `kept`:
    the tracks, by id, a make that stopped had finished and going on with it won't make again."""
    names = {f: name for name, (_, f) in made_files(plan).items()}
    releases = []
    for n, (key, rel) in enumerate(plan.releases.items()):
        releases.append({
            "id": key, "artist": rel.artist, "album": rel.album, "year": rel.year, "genre": rel.genre,
            "label": rel.label, "art_url": cover_url(job_id, n, rel),
            "art_full_url": cover_url(job_id, n, rel, full=True),
            "cover": rel.art_file.name if rel.art_file else None, "source": rel.source, "source_url": rel.source_url,
            "total": rel.total,
            "catno": next((output.label_and_catno(rel.label, it.catno)[1] or None for it in plan.items
                           if it.release_id == key), None),
            "tracks": [{"position": t.position, "number": t.number, "title": t.title, "length": t.duration} for t in rel.tracks],
            "missing": missing_tracks(plan, key, rel),
            "genre_ideas": [] if rel.genre else genres.ideas(rel.style_hints),
        })
    checks = plan.to_check()
    place = {c.id: plan.place_of(c) for c in checks}               # (the page goes by a track's place in the list)
    tracks = []
    made = False
    for i, it in enumerate(plan.items):
        seg = it.segment
        there = [key for key, f in it.files.items() if folders.there(f)]
        play = next((key for key in PLAY_ORDER if key in there), None)
        made = made or bool(there)
        tracks.append({
            "index": i, "id": it.id, "release": it.release_id,
            "position": it.position,
            "number": it.track.number if it.track else None, "called": it.called,
            "title": it.out_title, "artist": plan.artist_of(it),
            "starts_at": plan.offset + seg.cut_start, "ends_at": plan.offset + seg.cut_end,
            "starts_at_text": format_time(plan.offset + seg.cut_start),
            "length": plan.made_length(i), "length_text": format_time(plan.made_length(i))[:-4],
            "vs_release": plan.made_diff(i) if seg.reference else None,
            "file": names[it.files[play]] if play else None, "format": play,
            "size": made_size(it.files[key] for key in there),
            "lufs": it.out_lufs, "true_peak": it.out_peak, "gain": it.gain if it.file else None,
            "cleaned": it.cleaned,
            "clean_stats": dataclasses.asdict(it.clean_stats) if it.clean_stats else None,
            "cap_hit": it.cap_hit,
            "music_start": plan.offset + seg.music_start, "music_end": plan.offset + seg.music_end,
            "split_after": split_info(plan, i),
            "cut_off": (cut := plan.report.find("cut_off", it.id)) and cut.text,
            "checks": [c.text for c in checks if place[c.id] == i and c.kind != "split"],
            "split": None if it.split is None else plan.offset + it.split,
            "start_set": it.trim_in is not None, "end_set": it.last.trim_out is not None and not plan.runs_on(i),
            "min_start": plan.offset + plan.track_bounds(i)[0], "max_end": plan.offset + plan.track_bounds(i)[1],
            "runs_on": plan.runs_on(i), "can_run_on": plan.can_run_on(i),
            "edited": sorted(it.tags), "make": it.make, "gap": plan.gap_after(i),
            "split_off": it.cut is not None, "extra": it.extra, "release_track": plan.release_track(it),
            "can_join": arranging.can_join(plan, i),
            "joined": [{"id": p.id, "position": p.position, "number": p.track.number if p.track else None,
                        "called": p.called, "title": p.out_title, "length": p.length_given} for p in it.parts],
        })
    r = plan.result or plan.report
    return {
        "recording": plan.recording.name, "duration": plan.duration, "sample_rate": max(r.info["sample_rate"] for r in plan.recordings),
        "recordings": [{"name": r.path.name, "at": r.at, "length": r.length, "checksum": r.checksum} for r in plan.recordings],
        "start": plan.offset, "releases": releases, "tracks": tracks,
        "checks": [{"id": c.id, "text": c.text, "kind": c.kind, "track": place[c.id], "at": c.at,
                    "release": c.release, "about": c.about, "fix": plan.fix_for(c)} for c in checks],
        "made": plan.result is not None and made,
        "kept": [i for i, it in enumerate(plan.items) if it.id in kept] + ([len(plan.items)] if one_file.ID in kept else []),
        "one_file": whole(plan, names),
        "files_word": plan.options.output.words,
        "making": plan.options.output.describe(),
        "first_file": first_file(plan, files_folder),
        "report": plan.report_file.name,
        "notes": plan.notes(r), "unrecorded": plan.not_recorded,
        "chain": r.chain, "cleanup": plain_cleanup(plan), "folder": str(plan.folder),
        "folders": [{"path": str(folder), "file": next(
            (names[f] for it in plan.items if plan.folder_of(it) == folder for f in it.files.values() if folders.there(f)),
            None)} for folder in plan.folders],
        "settings": {
            "clean": dataclasses.asdict(plan.options.clean) if plan.options.clean else None,
            "loud": dataclasses.asdict(plan.options.loud) if plan.options.loud else None,
            "eq": dataclasses.asdict(plan.options.eq) if plan.options.eq else None,
            "output": dataclasses.asdict(plan.options.output),
            "wow": {"on": plan.options.fix_wow, "sides": [r.side for r in plan.wow_sides()],
                    "why": plan.wow_why(), "said": plan.wow_said(),
                    "fine": not plan.wow_sides() and plan.wow_measured()},
            "speed": {"on": plan.options.fix_speed, "by": plan.speed_text(), "why": plan.speed_why(),
                      "said": plan.speed_said(), "fine": plan.speed_why() == NO_SPEED},
            "fixes": [{"kind": plan.fault_key(f), "name": plan.fix_name(f), "on": plan.fault_key(f) in plan.options.fixes}
                      for f in plan.found_faults],
            "levels": [{"level": name, **{k: getattr(CleanSpec(**preset), k) for k in ("derumble", "declick", "decrackle", "dehiss")}}
                       for name, preset in (("none", {}), *PRESETS.items())],
        },
        "marks": [plain_mark(plan, m) for m in plan.marks], "arrangement": arranging.arrangement(plan),
    }


def plain_mark(plan: Plan, m) -> dict:
    """A click marked by hand, as the page shows it."""
    found = plan.found_at(m)
    return {"at": m.at, "search": list(m.search), "found": round(found, 5) if found is not None else None,
            "track": plan.track_at(found if found is not None else m.at)}


def listening_spots(plan: Plan, span: float = 20.0) -> list[dict]:
    """Up to three places worth listening to the cleanup, in recording time."""
    from ..rip.sound_code import track_edges      # (first: it loads numpy, one thread at a time)
    import numpy as np
    db = plan.level_db()
    fps = track_edges.FPS
    out = []
    first = plan.items[0].segment
    out.append({"label": "The intro", "start": plan.offset + max(0.0, first.music_start - 1)})
    music = np.zeros(len(db), bool)
    for it in plan.items:
        a, b = int((it.segment.music_start + 5) * fps), int((it.segment.music_end - 5) * fps)
        music[max(0, a):max(0, b)] = True
    n = int(span * fps)
    if music.sum() > n:
        power = np.where(music, 10 ** (db / 10), np.nan)
        kernel = np.ones(n) / n
        valid = np.convolve(music.astype(float), kernel, mode="valid") > 0.99
        level = np.convolve(np.nan_to_num(power), kernel, mode="valid")
        if valid.any():
            quiet = int(np.argmin(np.where(valid, level, np.inf)))
            loud = int(np.argmax(np.where(valid, level, -np.inf)))
            out.append({"label": "The quietest passage", "start": plan.offset + quiet / fps})
            out.append({"label": "The loudest part", "start": plan.offset + loud / fps})
    for s in out:
        s["start"] = round(min(s["start"], plan.duration - span), 2)
        s["end"] = round(s["start"] + span, 2)
    return out


def split_info(plan: Plan, i: int) -> dict | None:
    """The split after track i: where it is, why it might be wrong, and the other places it could go. None after the last
    on a recording, which nothing goes past."""
    if i >= len(plan.items) - 1 or arranging.at_a_join(plan, i):
        return None
    seg = plan.items[i].segment
    at = seg.split_after.time if seg.split_after else (seg.cut_end + plan.items[i + 1].segment.cut_start) / 2
    about = arranging.before_change(plan.items, i)         # (None: the next track was split off here, by hand)
    doubt = plan.report.find("split", about) if about else None
    return {
        "index": i,
        "time": plan.offset + at,
        "flagged": doubt is not None,
        "doubt": doubt and plan.text_of(doubt),
        "reasons": seg.flags or reasons(plan, i, doubt),
        "candidates": sorted({round(plan.offset + c.time, 2) for c in seg.candidates} - {round(plan.offset + at, 2)}),
        "moved": about is None or about in plan.overrides,
    }


def reasons(plan: Plan, i: int, doubt) -> list[str]:
    """Why the change after track i is doubted, on a record that isn't released: what's said of the gap it was found from,
    which its edges don't say."""
    return [doubt.text.split(": ", 1)[1].rstrip(".")] if doubt and plan.items[i].unlisted else []


def plain_cleanup(plan: Plan) -> list[str]:
    """The cleanup and loudness steps in plain words, for the page."""
    out = [plan.fix_name(f) for f in plan.fixing()]
    if plan.options.clean and plan.options.clean.declick == "marked":
        out.append("Click repair (only the clicks marked by hand)")
    for s in plan.stages:
        level = next((k for k, v in CLICK_LEVELS.items() if v == s.params.get("k")), "")
        out.append({
            "declick": f"Click repair ({level or 'custom'})",
            "decrackle": f"Crackle repair ({next((k for k, v in CRACKLE_LEVELS.items() if v == s.params.get('k')), 'custom')})",
            "derumble": "Rumble filter (below 20 Hz)",
            "mono_bass": f"Mono bass (below {s.params.get('below_hz', 100):g} Hz)",
            "dehiss": f"Hiss reduction ({s.params.get('nr', 0):g} dB)",
        }.get(s.step, s.step))
    loud = plan.options.loud
    if loud:
        out.append(f"Loudness towards {loud.target_lufs:g} LUFS, at most {loud.max_gr_db:g} dB of limiting")
    if plan.options.eq:
        out.append(plan.options.eq.describe())
    if plan.options.fix_wow and (fixed := plan.wow_sides()):
        out.append("Off-centre wow corrected" + (f" on side {', '.join(r.side for r in fixed)}" if fixed[0].side else ""))
    if plan.options.fix_speed and (by := plan.speed_text()):
        out.append(f"The turntable's speed corrected ({by})")
    return out
