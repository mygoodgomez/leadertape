"""New rip: a recording brought in, its release info read or searched for, and its rip made."""

import dataclasses
import secrets
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ... import LeadertapeError, folders, inputs
from ...catalogs import links, musicbrainz, search, tracklist
from ...rip import release_info
from ...sound import audio
from .. import schemas
from ..shared import Shared

MAX_UPLOAD = 8 * 1024 ** 3            # 8 GB: a long session at 96 kHz/24-bit is a few GB


def add(app: FastAPI, shared: Shared) -> None:
    jobs, recordings_folder, native = shared.jobs, shared.recordings_folder, shared.native
    rip_settings, rip_services = shared.rip_settings, shared.rip_services
    out, native_only = shared.out, shared.native_only
    searches = search.Searches(lambda: rip_services(None).catalogs)
    search_covers = search.Covers()
    uploaded: set[Path] = set()      # the files saved by `upload`, whose rips are then told Leadertape wrote them

    def recording_name(name: str) -> str:
        """`name`, if a recording in the Recordings folder can be called that."""
        if not name or Path(name).name != name or name.startswith(".") or Path(name).suffix.lower() not in inputs.AUDIO_EXTS:
            raise LeadertapeError(f"{name!r} isn't a file Leadertape can use.")
        return name

    @app.post("/api/inbox")
    async def upload(files: list[UploadFile] = File(...)) -> schemas.Saved:
        """Copy recordings into the Recordings folder. One that's already there (the same contents) isn't copied
        again: its existing name is returned. Another file with a taken name gets ' (2)' etc. The page then makes
        its rip."""
        inbox = recordings_folder.ready()
        saved, already = [], []
        with folders.allowed(inbox, native, "settings"):
            return await save_uploads(inbox, files, saved, already)

    async def save_uploads(inbox: Path, files: list[UploadFile], saved: list[str], already: list[str]) -> dict:
        for f in files:
            name = Path(f.filename or "").name
            if Path(name).suffix.lower() in inputs.IMAGE_EXTS:
                raise LeadertapeError(f"{name}: screenshots aren't read any more. Paste a link to the release on "
                                    f"{links.sources()}, or its tracklist.")
            recording_name(name)
            part = inbox / f".{name}.{secrets.token_hex(4)}.part"
            size = 0
            try:
                with part.open("wb") as out:
                    while chunk := await f.read(1 << 22):
                        size += len(chunk)
                        if size > MAX_UPLOAD:
                            raise LeadertapeError(f"{name} is too large.")
                        out.write(chunk)
                same = inputs.same_file(part, inbox)
                if same is not None:
                    saved.append(same.name)
                    already.append(same.name)
                    continue
                dest, n = inbox / name, 2
                while dest.exists():
                    dest = inbox / f"{Path(name).stem} ({n}){Path(name).suffix}"
                    n += 1
                part.replace(dest)
                uploaded.add(dest)
            finally:
                part.unlink(missing_ok=True)
            saved.append(dest.name)
        return {"saved": saved, "already": already}

    def on_this_mac(path: str) -> Path:
        """A recording by its whole path, which only the Mac app hands over: it's there, and can be read."""
        native_only()
        recording = Path(path).expanduser()
        if not recording.is_absolute():
            raise LeadertapeError("A recording's whole path is needed.")
        if Path(recording.name).suffix.lower() not in inputs.AUDIO_EXTS:
            raise LeadertapeError(f"“{recording.name}” isn't a recording Leadertape can use (WAV, AIFF, FLAC or MP3).")
        with folders.allowed(recording.parent, native):
            if not recording.is_file():
                raise LeadertapeError(f"There's no recording “{recording.name}” in {folders.shown(recording.parent)}.")
        try:
            audio.probe(recording)
        except Exception as e:  # noqa: BLE001
            raise LeadertapeError(f"“{recording.name}” can't be read as a recording.") from e
        return recording

    @app.post("/api/jobs/{job_id}/recordings")
    def add_recording(job_id: str, body: schemas.AddedRecording) -> schemas.Job:
        """The next side of a rip: a recording added after those it has, to be ID'd with them. By its name in the Recordings
        folder (as `upload` gives it), or, in the Mac app, any on this Mac by its whole path, read where it is."""
        shared.job_or_404(job_id)
        if Path(body.recording).expanduser().is_absolute():
            return out(jobs.add_recording(job_id, on_this_mac(body.recording)))
        recording = recordings_folder.path / recording_name(body.recording)
        job = jobs.add_recording(job_id, recording, ours=recording in uploaded or jobs.wrote(recording))
        uploaded.discard(recording)
        return out(job)

    @app.post("/api/inbox/local")
    def rip_where_it_is(body: schemas.LocalRecording) -> schemas.Job:
        """A rip of a recording on this Mac, read where it is: not copied, and never put in the Trash with the rip
        (`ours` false). Only in the Mac app (and `--fake-host`), which hands over the path of a file chosen in its
        panel or dropped on it. The release info and what it makes, if given, as `new_job`'s. With `open_its_rip`, a file that's a rip
        already answers with that rip."""
        recording = on_this_mac(body.path)
        if rip := next((j for j in jobs.list() if jobs.uses(j, recording)), None):
            if body.open_its_rip:
                return out(rip)
            raise LeadertapeError(f"“{recording.name}” is a rip already: “{jobs.name(rip.id)}”.")
        job = jobs.create(recording, rip_settings(body), body.tracklist_text, ours=False)
        return out(job)

    def tracks_listed(t: tracklist.Tracklist) -> list[dict]:
        return [{"position": r.position, "title": r.title, "artist": r.artist, "time": r.time, "starts": r.starts}
                for b in t.blocks for r in b.rows]

    @app.post("/api/tracklist/check")
    def check_tracklist(body: schemas.TracklistText) -> schemas.TracklistCheck:
        """What Leadertape makes of a tracklist (see leadertape.catalogs.tracklist), or what it needs to be added. When
        an answer would settle it, the question, each answer that gets past it as the text it makes (and where to type
        what's then missing), and the tracks as read so far."""
        try:
            t = tracklist.parse(body.text)
        except tracklist.Unreadable as e:
            question, tracks = None, []
            if q := e.question:
                answers = []
                for a in q.answers:
                    text = tracklist.answered(body.text, a)
                    if a.type_after:
                        answers.append({"label": a.label, "text": text, "caret": tracklist.caret(body.text, a)})
                        continue
                    try:
                        read = tracklist.parse(text)
                    except tracklist.Unreadable as then:
                        # Offered only if it settles this question: what it leads to is another question, at most.
                        if then.question and then.question.ask != q.ask:
                            answers.append({"label": a.label, "text": text})
                        continue
                    answers.append({"label": a.label, "text": text})
                    tracks = tracks or tracks_listed(read)
                if answers:
                    question = {"ask": q.ask, "why": q.why, "answers": answers}
            return {"readable": False, "tracks": 0, "releases": [], "read": [], "notes": [], "problem": str(e),
                    "question": question, "listed": tracks, "lookup": True}
        read = [{"artist": b.artist, "album": b.album, "label": b.label, "catno": b.catno, "year": b.year,
                 "read": tracklist.from_gaps(t) if t.not_released else
                         tracklist.what(b) if b.link and not b.rows else f"read as {tracklist.what(b)}"}
                for b in t.blocks]
        return {"readable": True, "tracks": t.tracks(), "releases": tracklist.describe(t), "read": read,
                "notes": t.notes, "problem": "", "question": None, "listed": tracks_listed(t), "lookup": t.lookup}

    # --- searching the catalogs from the release info box (search.py) -----------------------------

    def pressing(row: search.Row) -> dict:
        h = row.shown
        return {"link": h.link, "discogs": row.discogs.link if row.discogs else "",
                "musicbrainz": row.musicbrainz.link if row.musicbrainz else "", "artist": h.artist, "title": h.title,
                "year": h.year or (row.musicbrainz.year if row.musicbrainz else ""), "country": h.country,
                "label": h.label, "catno": h.catno, "formats": h.formats, "vinyl": row.vinyl, "tracks": row.tracks,
                "cover": h.cover or (row.musicbrainz.cover if row.musicbrainz else None)}

    def album_found(a: search.Album) -> dict:
        return {"artist": a.artist, "title": a.title, "pressings": [pressing(r) for r in a.rows], "albums": a.albums}

    @app.post("/api/search")
    def search_catalogs(body: schemas.SearchLine) -> schemas.SearchAnswer:
        """The pressings a line typed in the release info box finds, grouped by album: once every catalog has
        answered, or 1.5 s after the line was first asked for. `again`: what the catalogs still to answer then add
        (waited for, 10 s at most). The same line asked again within half an hour isn't asked of the catalogs again."""
        got = searches.ask(body.line, again=body.again)
        return {"line": got.line, "albums": [album_found(a) for a in got.albums], "waiting": got.waiting,
                "failed": got.failed, "asked": got.asked}

    @app.post("/api/search/pressings")
    def album_pressings(body: schemas.AlbumAsked) -> schemas.AlbumFound:
        """Every pressing of an album found (its `albums` at the catalogs): for "N more pressings"."""
        found = searches.pressings(body.albums, body.artist, body.title)
        if not found:
            raise LeadertapeError("Its other pressings couldn't be had just now.")
        return album_found(found[0])

    @app.post("/api/search/length")
    def release_length(body: schemas.PickedLink) -> schemas.ReleaseLength:
        """How many tracks the release picked lists, and how long they are together: read at its catalog, as ID tracks
        will read it (a search's answer doesn't say)."""
        rel = release_info.read_link(body.link, rip_services(None))
        lengths = [t.duration for t in rel.tracks]
        listed = [{"position": t.position, "title": t.title, "artist": "" if t.artist == rel.artist else t.artist,
                   "time": inputs.format_length(t.duration) if t.duration else "", "starts": ""} for t in rel.tracks]
        return {"tracks": len(lengths), "seconds": sum(lengths) if all(lengths) else None, "listed": listed,
                "found": release_found(rel)}

    @app.get("/api/search/cover")
    def search_cover(of: str):
        """A pressing's small picture (search.cover_path): a Discogs picture, or the Cover Art Archive's for a
        MusicBrainz release ("mb:<release>:<release group>", the release group's when the release has none). Fetched
        by the engine, so the page loads nothing from other sites, and kept a while (Discogs's: 6 hours at most)."""
        path = search_covers.get(of)
        if path is None:
            raise HTTPException(404, "No picture.")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})

    @app.post("/api/tracklist/lookup")
    def lookup_release(body: schemas.TracklistText) -> schemas.Lookup:
        """For a typed list, the release ID tracks will look up, as it will find it (and then use, without asking
        again: `lookups`), and what to search for the others."""
        try:
            rel, line = release_info.lookup(body.text, rip_services(None))
        except LeadertapeError as e:
            return {"found": None, "line": "", "problem": str(e)}
        if rel is None:
            return {"found": None, "line": line, "problem": ""}
        return {"found": release_found(rel), "line": line, "problem": ""}

    def release_found(rel) -> dict:
        """A release read, as a pressing found."""
        link = rel.source_url or ""
        kind = links.kind(link)
        catno = next((c for _, c in rel.catnos if c), "")
        label = next((name for name, _ in rel.catnos if name), "") or (rel.label or "").partition(" – ")[0]
        cover = None
        if kind == "musicbrainz" and (rid := musicbrainz.release_id_from_url(link)):
            cover = search.cover_path(f"mb:{rid}:")
        elif rel.art_url and search.Covers.discogs(rel.art_url):
            cover = search.cover_path(rel.art_url)
        formats = [f for f in rel.format.split(", ")] if rel.format else []
        return {"link": link, "discogs": link if kind == "discogs" else "",
                "musicbrainz": link if kind == "musicbrainz" else "", "artist": rel.artist, "title": rel.album,
                "year": rel.year or "", "country": "", "label": label, "catno": catno, "formats": formats,
                "vinyl": "vinyl" in rel.format.lower() or "\"" in rel.format, "tracks": len(rel.tracks) or None,
                "cover": cover}

    @app.post("/api/jobs")
    def new_job(body: schemas.NewJob) -> schemas.Job:
        """A rip of a recording: the one of this name in the Recordings folder (as `upload` gives it), or any on this
        Mac by its whole path, read where it is. The cleanup, level and output not given are Settings'."""
        recording = Path(body.recording)
        if recording.is_absolute():
            recording_name(recording.name)
        else:
            recording = recordings_folder.path / recording_name(body.recording)
        settings = dataclasses.replace(rip_settings(body), start=body.start or "0")
        # Leadertape's own if it wrote it: an upload's copy, or a recording another of its rips has. Not one that was
        # in the folder already, put there by hand: that's the person's.
        ours = recording in uploaded or jobs.wrote(recording)
        job = jobs.create(recording, settings, body.tracklist_text, ours=ours)
        uploaded.discard(recording)           # its rip says so now
        return out(job)
