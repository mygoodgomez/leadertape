"""From one long AIFF and its tracklist (a screenshot, or text) to tagged MP3s and a report.

`analyse` finds the tracks and makes a `Plan`; `render` makes the MP3s from it. The CLI runs both;
the web app shows the plan for review in between.
"""

import copy
import json
import subprocess
import time
from pathlib import Path

import numpy as np

from . import VinylripError, audio, clean, discogs, events, inputs, matching, metadata, paths, tagging, tracklist
from .inputs import format_time
from .plan import Item, Options, Plan, Report
from .services import Services  # noqa: F401  (Options is part of this module's API)

PEAKS_PER_SECOND = 100
RESULT_FIELDS = ("file", "gain", "out_peak", "out_lufs", "cleaned", "clean_stats", "lufs_before", "limiter",
                 "limiting_db", "cap_hit")      # an Item's fields that render fills in


def log(text: str, step: str | None = None) -> None:
    events.emit("step" if step else "log", text, step=step)


def cached_json(path: Path, refresh: bool, make):
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    value = make()
    path.write_text(json.dumps(value, indent=1))
    return value


def read_text_tracklist(text: str, cache: Path, opts: Options, services: Services) -> dict:
    """A tracklist given as text: read here if it's in vinylrip's format (see `tracklist`), else by Claude."""
    log("Reading the tracklist…", step="tracklist")
    try:
        return tracklist.parse(text)
    except tracklist.Unreadable as e:
        if services.judge is None:
            raise VinylripError(f"{e} Without Claude, the tracklist has to be in vinylrip's format: "
                                "Artist: and Album: lines, then one track per line.") from None
        log(f"{e} Claude is reading it instead…")
    return cached_json(cache / f"tracklist-text-{inputs.sha256_text(text)[:16]}.json", opts.refresh,
                       lambda: services.judge.read_tracklist_text(text))


def run(opts: Options, services: Services | None = None) -> Path | None:
    """The whole job, as the CLI runs it."""
    plan = analyse(opts, services)
    if opts.dry_run:
        log("\n" + render_report(plan, dry_run=True))
        return None
    return render(plan)


def analyse(opts: Options, services: Services | None = None) -> Plan:
    """Read the tracklist, find the release, locate the tracks and decide the splits. Nothing is written
    except to the cache. `services` is who to ask (Claude, the catalogs); by default, the real ones."""
    services = services or Services.default(opts)
    report = Report()
    src = opts.audio
    info = audio.probe(src)
    date = inputs.recording_date(src)
    log(f"Recording: {src.name} ({format_time(info['duration'])}, {info['sample_rate']} Hz)")
    log("Checksumming the recording…", step="checksum")
    checksum = inputs.sha256(src)
    cache = paths.cache() / checksum[:16]
    cache.mkdir(parents=True, exist_ok=True)

    # 1. Tracklist
    if opts.tracklist_file:
        answer = read_text_tracklist(opts.tracklist_file.read_text(), cache, opts, services)
        what = "the tracklist"
    else:
        if services.judge is None:
            raise VinylripError("Reading the screenshot needs Claude; without it, give the tracklist as text.")
        log(f"Reading the tracklist from {opts.image.name} with Claude…", step="tracklist")
        image_sum = inputs.sha256(opts.image)[:16]
        answer = cached_json(cache / f"tracklist-{image_sum}.json", opts.refresh,
                             lambda: services.judge.read_tracklist(opts.image))
        what = "the screenshot"
    if not answer["tracks"]:
        raise VinylripError(f"Claude found no tracks in {what}: {answer.get('problem') or 'no reason given'}")
    rows = answer["tracks"]
    screen_app, catno = answer["source_app"], answer["catalog_number"]
    for i, r in enumerate(rows):
        if r.get("truncated"):
            report.warn(f"The screenshot cuts off text in “{r['title']}” / “{r['album']}”; check its tags.",
                        "screenshot", i)
    items = [Item(title=r["title"], artist=discogs.clean_artist(r["artist"]), album=r["album"],
                  screen_time=inputs.parse_time(r["time"]) if r["time"].strip() else None,
                  screen_app=screen_app, catno=catno)
             for r in rows]
    for it in items:
        shown = format_time(it.screen_time)[:-4] if it.screen_time else "no length shown"
        log(f"  {it.artist} – {it.title} [{it.album or 'no album name'}] {shown}")

    # 2. Releases
    releases: dict[str, metadata.Release] = {}
    groups: dict[str, list[Item]] = {}
    for it in items:
        key = f"{it.artist} — {it.album}"
        it.release_id = key
        groups.setdefault(key, []).append(it)
    for key, members in groups.items():
        rel = find_release(members, cache, opts, report, services)
        releases[key] = rel
        for it in members:
            it.track = rel.track(it.title)
            if it.track is None:
                report.warn(f"“{it.title}” isn't in the tracklist found for {rel.album}; it gets no track number.",
                            "tracklist", items.index(it))

    # 3. Analysis copy and reference clips
    log("Analysing the recording…", step="analyse")
    env_path = cache / f"analysis-{opts.start:.3f}.npy"
    if env_path.exists() and not opts.refresh:
        x = np.load(env_path)
    else:
        x = audio.decode_mono(src, start=opts.start)
        np.save(env_path, x)
    db = audio.level_db(x)
    feats = matching.features(x)
    peaks_file = cache / f"peaks-{opts.start:.3f}.npy"
    if not peaks_file.exists() or opts.refresh:
        np.save(peaks_file, waveform_peaks(x))
    del x

    log("Matching each track against its preview…", step="match")
    for i, it in enumerate(items):
        clip_url = it.track.clip_url if it.track else None
        if not clip_url:
            report.warn(f"No preview audio for “{it.title}”, so its identity and order aren't checked.", "preview", i)
            continue
        clip_file = cache / f"clip-{i:02d}{Path(clip_url.split('?')[0]).suffix or '.audio'}"
        if not clip_file.exists() or opts.refresh:
            clip_file.write_bytes(services.fetch(clip_url))
        if it.track.clip_is_full and (it.track.duration or 0) > 100:
            it.clip_offset = 60.0
            it.clip = audio.decode_mono(clip_file, start=60.0, duration=30.0)
        else:
            it.clip = audio.decode_mono(clip_file)
        it.match = matching.locate(feats, it.clip)
        it.clip = None
        ok = it.match.score >= matching.IDENTIFIED
        log(f"  {it.title}: {'found' if ok else 'NOT found'} at {format_time(opts.start + it.match.time)} "
            f"(score {it.match.score:.2f})")
        if not ok:
            report.warn(f"“{it.title}” couldn't be found in the recording by its preview (score {it.match.score:.2f}).",
                        "not_found", i)

    # 4. Recorded order
    if all(it.found_at is not None for it in items):
        by_time = sorted(items, key=lambda it: it.found_at)
        if by_time != items:
            report.notes.append("The tracks were recorded in a different order from the screenshot: "
                                + ", ".join(f"“{it.title}”" for it in by_time) + ".")
            report.renumber({i: by_time.index(it) for i, it in enumerate(items)})
            items = by_time

    # 5. Split points
    segments = audio.find_segments(db, [it.reference for it in items])
    for it, seg in zip(items, segments):
        it.segment = seg
    flagged = collect_flags(items, segments, db, opts.start)

    # 6. Judgement calls
    decisions = {"releases": [], "splits": [], "notes": []}
    if services.judge is not None:
        log("Asking Claude to review genres" + (f" and {len(flagged)} uncertain split(s)" if flagged else "") + "…",
            step="review")
        findings = build_findings(items, releases, flagged, report, opts.start)
        decisions = services.judge.review(findings)
        (cache / "review.json").write_text(json.dumps({"findings": findings, "decisions": decisions}, indent=1))
    apply_release_decisions(releases, decisions, report)
    overrides = {}
    for d in decisions["splits"]:
        f = next((f for f in flagged if f["split_id"] == d["split_id"]), None)
        if f is None:
            continue
        t = float(d["time"]) - opts.start
        moved = abs(t - f["proposed"]) > 0.05
        if moved:
            overrides[f["index"]] = t
        a, b = items[f["index"]].title, items[f["index"] + 1].title
        line = f"Split between “{a}” and “{b}” at {format_time(opts.start + t)}: {d['reason']}"
        if not d["confident"]:
            report.doubt(f["index"], line)
        elif moved:
            report.notes.append(f"Moved by review from {format_time(opts.start + f['proposed'])}. {line}")
    for f in flagged:
        if not any(d["split_id"] == f["split_id"] for d in decisions["splits"]):
            line = (f"Split between “{items[f['index']].title}” and “{items[f['index'] + 1].title}” "
                    f"at {format_time(opts.start + f['proposed'])}: " + "; ".join(f["reasons"]))
            report.doubt(f["index"], line)
    if overrides:
        segments = audio.find_segments(db, [it.reference for it in items], overrides=overrides)
    for i, (it, seg) in enumerate(zip(items, segments)):
        it.segment = seg
        warning = audio.cut_off_warning(seg)
        if warning:
            report.warn(f"“{it.title}” {warning}.", "cut_off", i)
            report.cut_off[i] = report.warnings[-1]
    report.notes += decisions["notes"]

    # 7. Unrecorded tracks
    unrecorded = []
    for key, rel in releases.items():
        recorded = {id(it.track) for it in items if it.release_id == key and it.track}
        missing = [t.title for t in rel.tracks if id(t) not in recorded]
        if missing:
            unrecorded.append(f"{rel.artist} – {rel.album}: " + ", ".join(missing))

    stages, gap, report.chain = clean.plan_chain(opts.clean, opts.loud, opts.start, segments, db, report.cleanup_notes)

    return Plan(recording=src, checksum=checksum, info=info, date=date, options=opts, items=items,
                releases=releases, report=report, unrecorded=unrecorded, stages=stages, gap=gap,
                out_dir=opts.out_root / f"Vinyl Rips {date}", cache=cache, analysis_file=env_path,
                peaks_file=peaks_file, overrides=overrides)


def waveform_peaks(x: np.ndarray, sr: int = audio.ANALYSIS_SR) -> np.ndarray:
    """(n, 2) float16 min and max per 1/PEAKS_PER_SECOND s, for drawing the waveform."""
    hop = sr // PEAKS_PER_SECOND
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    return np.stack([frames.min(axis=1), frames.max(axis=1)], axis=1).astype(np.float16)


PEAK_DB_RANGE = 96.0     # the page gets each peak as a level in dB, down to this far below full scale


def waveform_for_page(peaks: np.ndarray, gaps: list[tuple[float, float]]) -> tuple[bytes, float]:
    """The peaks as the page draws them: int8 (min, max) pairs, each a level in dB (0 is −96 dB or
    less, ±127 full scale, with the sample's sign), so a fade keeps its shape down to the noise. And the
    surface noise's peak level (dB): the median in `gaps` (s, analysed audio; the stretches between
    tracks' music), else the quietest half-second that isn't digital silence."""
    p = peaks.astype(np.float32)
    db = 20 * np.log10(np.maximum(np.abs(p), 1e-9))
    code = np.sign(p) * np.round(127 * np.clip((db + PEAK_DB_RANGE) / PEAK_DB_RANGE, 0, 1))
    level = db.max(axis=1)
    quiet = np.concatenate([level[int(a * PEAKS_PER_SECOND):int(b * PEAKS_PER_SECOND)] for a, b in gaps] or [np.empty(0)])
    quiet = quiet[quiet > -PEAK_DB_RANGE]
    if len(quiet) >= PEAKS_PER_SECOND // 2:
        noise = float(np.median(quiet))
    else:
        half = PEAKS_PER_SECOND // 2
        smooth = np.convolve(level, np.ones(half) / half, mode="valid") if len(level) >= half else level
        audible = smooth[smooth > -PEAK_DB_RANGE]
        noise = float(audible.min()) if len(audible) else -PEAK_DB_RANGE
    return code.astype(np.int8).tobytes(), round(noise, 1)


def render(plan: Plan) -> Path:
    """Clean (if asked), encode, tag and report. Returns the output folder."""
    opts, items, releases = plan.options, plan.items, plan.releases
    src, info, cache, out_dir, stages = plan.recording, plan.info, plan.cache, plan.out_dir, plan.stages
    report = copy.deepcopy(plan.report)      # so a second render doesn't repeat the first one's warnings
    for it in items:
        for name in RESULT_FIELDS:
            setattr(it, name, Item.__dataclass_fields__[name].default)

    # 8. Encode and tag
    log(f"Encoding to {out_dir}…", step="encode")
    out_dir.mkdir(parents=True, exist_ok=True)
    art_files: dict[str, Path | None] = {}
    for key, rel in releases.items():
        art_files[key] = None
        if rel.art_url:
            try:
                art_files[key] = metadata.download_art(rel.art_url, cache / f"art-{len(art_files):02d}.jpg")
            except VinylripError as e:
                report.warn(f"No cover art for {rel.album}: {e}", "art")
        else:
            report.warn(f"No cover art found for {rel.album}.", "art")
    cleaned = None
    if stages:
        log("Cleaning the recording…", step="clean")
        try:
            cleaned = clean.clean_recording(src, cache, stages, plan.gap, report.notes, log, refresh=opts.refresh)
        except VinylripError as e:
            report.warn(f"The cleanup failed ({e}), so the tracks were made from the uncleaned recording.", "cleanup")
    used_names: set[str] = set()
    for pos, it in enumerate(items, 1):
        events.checkpoint()
        rel = releases[it.release_id]
        artist, title = it.out_artist, it.out_title
        name = tagging.safe_filename(f"{artist} - {title}")
        n = 2
        base = name
        while name.lower() in used_names:
            name, n = f"{base} ({n})", n + 1
        used_names.add(name.lower())
        it.file = out_dir / f"{name}.mp3"
        seg = it.segment
        start, end = opts.start + seg.cut_start, opts.start + seg.cut_end
        source = src
        if cleaned and (not opts.clean.tracks or pos in opts.clean.tracks):
            source, it.cleaned = cleaned, True
            removed = out_dir / "removed" / f"{name} (removed).wav" if opts.keep_removed else None
            it.clean_stats = clean.track_stats(src, cleaned, start, end, info, removed,
                                               clean.reference_filter(stages, info))
            for w in clean.stat_warnings(it.clean_stats):
                report.warn(f"“{title}”: {w}.", "cleanup", pos - 1)
        encode_track(it, source, start, end, info, opts, cache / f"loud-{pos:02d}.wav", report, pos - 1)
        tagging.write_tags(
            it.file, title=title, artist=artist, album_artist=rel.artist, album=rel.album,
            number=it.track.number if it.track else 0, total=rel.total, year=rel.year, genre=rel.genre,
            art=art_files[it.release_id],
        )
        extra = f", {it.out_lufs:.1f} LUFS" if opts.loud else ""
        log(f"  {it.file.name}  ({format_time(seg.cut_end - seg.cut_start)[:-4]}, gain {it.gain:+.2f} dB{extra})")
    if cleaned:
        cleaned.unlink(missing_ok=True)   # 1–2 GB of float audio, only needed for this run

    if inputs.sha256(src) != plan.checksum:
        report.warn("The recording's checksum changed during the run. Something else modified it.")

    for text, c in report.checks.items():
        c.made = c.made or text not in plan.report.checks
    plan.result = report
    text = render_report(plan, dry_run=False, report=report)
    plan.report_file.write_text(text)
    log("\n" + text)
    log(f"Done in {time.time() - plan.started:.0f}s.")
    if opts.notify:
        notify(f"{len(items)} tracks in “{out_dir.name}”"
               + (f", {len(report.warnings) + len(report.uncertain)} to check" if report.warnings or report.uncertain else ""))
    return out_dir


def encode_track(it: Item, source: Path, start: float, end: float, info: dict, opts: Options,
                 scratch: Path, report: Report, index: int | None = None) -> None:
    """Encode one track: EQ (if set), gain (and a limiter, for --loud), then check the MP3's true peak,
    retrying quieter."""
    eq_file = None
    if opts.eq:
        # The EQ comes first, so the loudness and the limiter see the track as it will sound.
        eq_file = scratch.with_name(f"{scratch.stem}-eq.wav")
        clean.apply_eq(source, start, end, eq_file, opts.eq)
        source, start, end = eq_file, 0.0, end - start
    limited = False
    if opts.loud:
        lufs, tp = audio.loudness(source, start, end)
        it.lufs_before = lufs
        it.gain, limited, it.cap_hit = clean.plan_gain(lufs, tp, opts.loud)
        headroom = opts.loud.ceiling_dbtp - tp
        if limited:
            it.limiter = clean.limiter_choice(opts.loud)
    else:
        it.gain = audio.PEAK_TARGET_DB - audio.peak_db(source, start, end)
    ceiling = opts.loud.ceiling_dbtp if opts.loud else 0.0
    seg = it.segment
    fades = dict(fade_in=seg.music_start - seg.cut_start, fade_out=seg.cut_end - seg.music_end, duration=end - start)
    # An edge set by hand may be inside the music: fade it anyway, so the cut doesn't click.
    if it.trim_in is not None:
        fades["fade_in"] = max(fades["fade_in"], audio.PAD)
    if it.trim_out is not None:
        fades["fade_out"] = max(fades["fade_out"], audio.PAD)

    def render() -> None:
        try:
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)
        except VinylripError as e:
            if it.limiter == "alimiter":
                raise
            report.warn(f"“{it.title}”: {clean.LIMITER_NAMES[it.limiter]} failed ({e}); used ffmpeg's alimiter.",
                        "loudness", index)
            it.limiter = "alimiter"
            clean.render_loud(source, start, end, scratch, it.gain, ceiling, it.limiter)

    try:
        if limited:
            # Limiting lowers the loudness, so measure the result and make up the shortfall,
            # never past the limiting cap.
            most = headroom + opts.loud.max_gr_db
            for _ in range(3):
                render()
                got, _ = audio.loudness(scratch)
                short = opts.loud.target_lufs - got
                if short < 0.2 or it.gain >= most - 0.05:
                    break
                it.gain = min(it.gain + short, most)
            it.cap_hit = short >= 0.2 and it.gain >= most - 0.05
            it.limiting_db = it.gain - headroom
        for attempt in range(3):
            if limited:
                if attempt:
                    render()
                audio.encode_mp3(scratch, it.file, None, None, 0.0, info["sample_rate"], **fades)
            else:
                audio.encode_mp3(source, it.file, start, end, it.gain, info["sample_rate"], **fades)
            it.out_lufs, it.out_peak = audio.loudness(it.file)
            if it.out_peak < -0.1:
                break
            over = it.out_peak + 0.1 + 0.2
            if limited:
                ceiling -= over
            else:
                it.gain -= over
        else:
            report.warn(f"{it.file.name} still peaks at {it.out_peak:+.2f} dBTP.", "loudness", index)
    finally:
        scratch.unlink(missing_ok=True)
        if eq_file:
            eq_file.unlink(missing_ok=True)
    if it.cap_hit:
        report.warn(f"“{it.title}” reached the {opts.loud.max_gr_db:g} dB limiting cap, so it's quieter than the target "
                    f"({it.out_lufs:.1f} LUFS).", "limit_cap", index)


def find_release(members: list[Item], cache: Path, opts: Options, report: Report, services: Services
                 ) -> metadata.Release:
    """Each catalog in turn (Apple Music, then Discogs for vinyl-only records), then Claude on the web,
    whose pages (Discogs, Bandcamp) the catalogs read."""
    first = members[0]
    titles = [it.title for it in members]
    log(f"Looking up {first.artist} – {first.album or '(no album name)'}…", step="release")
    searched = [c for c in services.catalogs if c.searchable]
    for cat in searched:
        rel = cat.find(first.artist, first.album, titles, first.catno)
        if rel:
            if cat.name != "apple":
                log(f"  Found on {cat.label}: {rel.source_url}")
            return rel if cat.own_album else keep_screen_album(rel, first)
    if not any(c.name == "discogs" for c in services.catalogs) and not report.discogs_hint_given:
        report.discogs_hint_given = True
        report.notes.append("Some releases weren't on Apple Music, and no Discogs token is set. "
                            "A free Discogs token makes vinyl-only lookups faster and more reliable (see the README).")
    if services.judge is None:
        report.warn(f"{first.album} wasn't found; tagged from the screenshot only.", "release")
        return screenshot_release(members)
    log("  Not on " + " or ".join(c.label for c in searched) + "; asking Claude to find it on the web…")
    rows = [{"title": it.title, "time": format_time(it.screen_time)[:-4] if it.screen_time else "unknown"}
            for it in members]
    key = inputs.sha256_text(f"{first.artist}|{first.album}|{'|'.join(titles)}")
    found = cached_json(cache / f"resolve-{key}.json", opts.refresh,
                        lambda: services.judge.resolve_release(first.artist, first.album, rows))
    if not found["found"]:
        report.warn(f"Couldn't find {first.album or first.title} online ({found['notes']}); "
                    "tagged from the screenshot only.", "release")
        return screenshot_release(members)
    rel = None
    pages = {"discogs": found["discogs_url"], "bandcamp": found["bandcamp_url"]}
    for cat in services.catalogs:
        url = pages.get(cat.name)
        if rel is None and url:
            try:
                rel = cat.read(url)
            except VinylripError as e:
                report.warn(f"Couldn't read the {cat.label} page {url}: {e}", "release")
    if rel is not None and not all(rel.track(t) for t in titles):
        report.warn(f"The page Claude found ({rel.source_url}) doesn't list every recorded track, so it wasn't used.", "release")
        rel = None
    if rel is None:
        tracks = [metadata.Track(number=t["number"], title=t["title"], artist=first.artist,
                                 duration=t["duration_seconds"] or None, position=t["position"])
                  for t in found["tracks"]]
        rel = metadata.Release(artist=found["artist"] or first.artist, album=found["album"] or first.album,
                               year=found["year"], genre="", total=len(tracks), tracks=tracks,
                               art_url=found["artwork_url"] or None, source="web",
                               source_url=(found["source_urls"] or [None])[0], label=found["label"] or None)
    rel.year = rel.year or found["year"]
    rel.label = rel.label or found["label"] or None
    rel.style_hints = list(dict.fromkeys(rel.style_hints + found["style_tags"]))
    if not rel.art_url and found["artwork_url"]:
        rel.art_url = found["artwork_url"]
    if found["notes"]:
        report.notes.append(f"{found['album'] or first.album}: {found['notes']}")
    log(f"  Found ({rel.source}): {rel.source_url}")
    return keep_screen_album(rel, first)


def keep_screen_album(rel: metadata.Release, first: Item) -> metadata.Release:
    """The screenshot's album name wins when it's from Apple Music (with its ' - EP' / ' - Single') or
    Discogs (the vinyl release's own name); otherwise the source's."""
    if first.album and first.screen_app in ("apple_music", "discogs"):
        rel.album = first.album
    rel.album = rel.album or first.album
    return rel


def screenshot_release(members: list[Item]) -> metadata.Release:
    tracks = [metadata.Track(number=0, title=it.title, artist=it.artist, duration=it.screen_time) for it in members]
    return metadata.Release(artist=members[0].artist, album=members[0].album, year="", genre="", total=0,
                            tracks=tracks, art_url=None, source="screenshot")


def collect_flags(items: list[Item], segments: list[audio.Segment], db: np.ndarray, offset: float) -> list[dict]:
    """Split points the review should look at."""
    flagged = []
    for i, (it, seg) in enumerate(zip(items[:-1], segments[:-1])):
        reasons = list(seg.flags)
        nxt = items[i + 1]
        for who in (it, nxt):
            if who.found_at is not None:
                own = segments[items.index(who)]
                if not own.music_start - 5 <= who.found_at <= own.music_end + 5:
                    reasons.append(f"“{who.title}”'s preview matched at {format_time(offset + who.found_at)}, "
                                   "outside the part of the recording assigned to it")
        for who, s in ((it, seg), (nxt, segments[i + 1])):
            if abs(s.length_diff) > 6:
                reasons.append(f"“{who.title}” comes out {s.length_diff:+.1f}s off its expected length")
        if reasons:
            split = seg.split_after
            flagged.append({
                "split_id": i + 1, "index": i, "proposed": split.time, "reasons": list(dict.fromkeys(reasons)),
                "candidates": [{"time": round(offset + c.time, 2), "quietest_dbfs": round(c.level, 1)} for c in seg.candidates],
                "profile": audio.level_profile(db, split.time),
            })
    return flagged


def build_findings(items, releases, flagged, report, offset) -> dict:
    rels = []
    for key, rel in releases.items():
        recorded = [it.title for it in items if it.release_id == key]
        rels.append({
            "release_id": key, "artist": rel.artist, "album": rel.album, "source": rel.source,
            "source_url": rel.source_url, "label_or_copyright": rel.label, "year": rel.year,
            "apple_genre": rel.genre if rel.source == "apple" else None, "style_hints": rel.style_hints,
            "format": rel.format or None,
            "recorded_tracks": recorded,
            "release_tracklist": [f"{t.number}. {t.position + ' ' if t.position else ''}{t.title}"
                                  + (f" ({format_time(t.duration)[:-4]})" if t.duration else "") for t in rel.tracks],
        })
    splits = []
    for f in flagged:
        a, b = items[f["index"]], items[f["index"] + 1]
        sa = a.segment
        splits.append({
            "split_id": f["split_id"],
            "between": [a.title, b.title],
            "expected_lengths_s": [round(x.reference, 1) if x.reference else None for x in (a, b)],
            "previous_track_starts_at": None if sa is None else round(offset + sa.music_start, 2),
            "proposed_split": round(offset + f["proposed"], 2),
            "candidates": f["candidates"],
            "why_flagged": f["reasons"],
            "level_profile_around_proposed_split": " ".join(
                f"{float(t) + offset:.2f}:{v}" for t, v in (p.split(":") for p in f["profile"].split())),
        })
    return {"releases": rels, "flagged_splits": splits, "warnings": report.warnings,
            "times_are": "seconds from the start of the recording file"}


def apply_release_decisions(releases: dict, decisions: dict, report: Report) -> None:
    for d in decisions["releases"]:
        rel = releases.get(d["release_id"])
        if rel is None:
            continue
        changes = []
        if d["genre"] and d["genre"] != rel.genre:
            changes.append(f"genre {rel.genre or '(none)'} → {d['genre']}")
            rel.genre = d["genre"]
        if d["year"] and d["year"] != rel.year:
            changes.append(f"year {rel.year or '(none)'} → {d['year']}")
            rel.year = d["year"]
        if changes:
            report.notes.append(f"{rel.artist} – {rel.album}: " + ", ".join(changes)
                                + (f" ({d['note']})" if d["note"] else ""))
        elif d["note"]:
            report.notes.append(f"{rel.artist} – {rel.album}: {d['note']}")


def render_report(plan: Plan, *, dry_run: bool, report: Report | None = None) -> str:
    items, releases, opts, out_dir = plan.items, plan.releases, plan.options, plan.out_dir
    report = report or plan.report
    unrecorded = plan.unrecorded
    lines = [f"# vinylrip: {opts.audio.name}", ""]
    if dry_run:
        lines += ["Dry run: nothing was encoded. These are the planned files.", ""]
    else:
        lines += [f"Files are in `{out_dir}`.", ""]
    lines += ["| File | Release | # | Year | Genre | Starts at | Length | vs release |", "|---|---|---|---|---|---|---|---|"]
    for it in items:
        rel = releases[it.release_id]
        seg = it.segment
        artist, title = it.out_artist, it.out_title
        num = f"{it.track.number}/{rel.total}" if it.track and it.track.number else "?"
        if it.track and it.track.position:
            num += f" ({it.track.position})"
        lines.append(
            f"| {artist} - {title}.mp3 | {rel.album} | {num} | {rel.year} | {rel.genre} | "
            f"{format_time(opts.start + seg.cut_start)} | {format_time(seg.file_length)[:-4]} | "
            + (f"{seg.file_diff:+.1f}s |" if seg.reference else "unknown |"))
    lines.append("")
    if report.chain:
        lines += cleanup_section(items, report, opts)
    if opts.eq:
        lines += ["## EQ", "", f"- {opts.eq.describe()}, on every track", ""]
    sections = [("Check these", report.warnings), ("Uncertain splits", report.uncertain),
                ("Notes", report.cleanup_notes + report.notes),
                ("Tracks on these releases that weren't recorded", unrecorded)]
    for heading, entries in sections:
        if entries:
            lines += [f"## {heading}", ""] + [f"- {e}" for e in entries] + [""]
    if not report.warnings and not report.uncertain:
        lines += ["Every track was found by its preview, every split had a clear gap, and nothing looks cut off.", ""]
    if opts.start:
        lines.append(f"Started at {format_time(opts.start)}; everything before it was ignored.")
    lines.append("The original recording was not modified (checksum verified).")
    return "\n".join(lines) + "\n"


def cleanup_section(items, report, opts) -> list[str]:
    lines = ["## Cleanup and loudness", ""] + [f"- {c}" for c in report.chain] + [""]
    if not any(it.out_peak is not None for it in items):
        return lines
    cols = ["File"]
    if opts.clean and opts.clean.any:
        cols += ["Removed", "Repairs/min", "On drum hits", "8–16 kHz", "40–60 Hz"]
    if opts.loud:
        cols += ["LUFS before → after", "Gain", "Limiting"]
    cols += ["MP3 true peak"]
    lines += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for it in items:
        row = [it.file.name if it.file else it.title]
        if opts.clean and opts.clean.any:
            s = it.clean_stats
            row += ([f"{s.removed_db:.0f} dB", f"{s.repairs_per_min:.0f}", f"{s.on_hits_pct:.0f}%",
                     f"{s.hf_change_db:+.1f} dB", f"{s.lf_change_db:+.1f} dB"] if s else ["not cleaned", "", "", "", ""])
        if opts.loud:
            row += [f"{it.lufs_before:.1f} → {it.out_lufs:.1f}", f"{it.gain:+.1f} dB",
                    (f"≈{it.limiting_db:.1f} dB ({clean.LIMITER_NAMES[it.limiter]})" if it.limiter else "none")
                    + (" (cap reached)" if it.cap_hit else "")]
        row += [f"{it.out_peak:.1f} dBTP"]
        lines.append("| " + " | ".join(row) + " |")
    lines += ["", "“Removed” is the level of everything the cleanup took out, relative to the track. “Repairs” are short "
              "bursts it took out above 1 kHz (mostly clicks); many of them on drum hits suggests the declick setting "
              "is too strong. Listen with --keep-removed to be sure.", ""]
    return lines


def notify(text: str) -> None:
    script = f'display notification {json.dumps(text)} with title "vinylrip"'
    subprocess.run(["osascript", "-e", script], capture_output=True)
