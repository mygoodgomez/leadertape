"""A rip and its plan: the rips there are, finding a rip's tracks, its covers, and every edit on Review."""

import asyncio
import json
import secrets
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse

from ... import LeadertapeError, inputs
from ...catalogs import metadata
from ...rip import art
from ...rip.plan import Plan
from .. import schemas
from ..job import ACTIVE, STOPPED
from ..shared import Shared
from ..views import summarise

MAX_COVER_UPLOAD = 100 * 1024 ** 2    # an image to make a cover of: a big TIFF or BMP is smaller once it's one


def add(app: FastAPI, shared: Shared) -> None:
    jobs, files_folder, stopping = shared.jobs, shared.files_folder, shared.stopping
    job_or_404, out, native_only = shared.job_or_404, shared.out, shared.native_only

    @app.get("/api/jobs")
    def list_jobs() -> list[schemas.Job]:
        return [out(j) for j in jobs.list()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> schemas.Job:
        return out(job_or_404(job_id))

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str) -> schemas.Deleted:
        job_or_404(job_id)
        jobs.delete(job_id)
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str) -> schemas.Job:
        job_or_404(job_id)
        return out(jobs.cancel(job_id))

    @app.get("/api/jobs/{job_id}/tracklist")
    def get_tracklist(job_id: str) -> schemas.RipTracklist:
        job = job_or_404(job_id)
        path = jobs.source(job, job.tracklist) if job.tracklist else None
        return {"text": path.read_text() if path and path.is_file() else None, "waiting": jobs.waiting(job_id)}

    @app.put("/api/jobs/{job_id}/tracklist")
    def set_tracklist(job_id: str, body: schemas.TracklistEdit) -> schemas.Job:
        """The tracklist or link ID tracks starts with (while recording, too). Once the tracks have been ID'd: what they'd
        be ID'd with again, which changes nothing until then; null takes that back."""
        job_or_404(job_id)
        return out(jobs.set_tracklist(job_id, body.text))

    @app.post("/api/jobs/{job_id}/find")
    def find_tracks(job_id: str) -> schemas.Job:
        """Start Find tracks on a rip that was waiting for its tracklist, or that didn't finish finding them; or again, on one
        whose tracks have been ID'd, with the release info picked since."""
        job_or_404(job_id)
        return out(jobs.find(job_id))

    @app.post("/api/jobs/{job_id}/find/revert")
    def revert_ids(job_id: str) -> schemas.Job:
        """“Revert ID changes”: the rip as it was before its tracks were ID'd again, until the next change or make."""
        job_or_404(job_id)
        return out(jobs.revert_ids(job_id))

    @app.post("/api/jobs/{job_id}/fit/keep")
    def keep_fit(job_id: str) -> schemas.Job:
        """"Keep it": the release picked stays, though it may not fit the recording; ID tracks goes on if it was
        waiting for it."""
        job_or_404(job_id)
        return out(jobs.keep_fit(job_id))

    @app.post("/api/jobs/{job_id}/again")
    def start_again(job_id: str) -> schemas.Job:
        """The take goes to the Trash; the rip (its tracklist, its settings) waits for another."""
        job_or_404(job_id)
        return out(jobs.start_again(job_id))

    @app.put("/api/jobs/{job_id}/recordings")
    def arrange_recordings(job_id: str, body: schemas.RecordingsOrder) -> schemas.Job:
        """The rip's recordings in another order, or fewer of them (at least one): the files stay where they are."""
        job_or_404(job_id)
        return out(jobs.arrange_recordings(job_id, body.recordings))

    @app.post("/api/jobs/{job_id}/locate")
    def locate(job_id: str, body: schemas.LocalRecording) -> schemas.Job:
        """One of the rip's recordings, found where it was moved ("Locate…", in the Mac app): taken if it's the same
        recording as one that's missing, by its checksum."""
        native_only()
        job_or_404(job_id)
        return out(jobs.locate(job_id, Path(body.path).expanduser()))

    def summary(plan: Plan, job_id: str) -> dict:
        job = jobs.get(job_id)
        going = job.stage == "render" and job.status in (*ACTIVE, *STOPPED)       # (a make, or one that stopped)
        return summarise(plan, job_id, files_folder.path, jobs.finished_tracks(job_id) if going else ())

    @app.get("/api/jobs/{job_id}/plan")
    def plan_summary(job_id: str) -> schemas.Plan:
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "The tracks haven't been found yet.")
        return summary(plan, job_id)

    @app.get("/api/jobs/{job_id}/art/{n}")
    def cover_image(job_id: str, n: int, size: Literal["small", "full"] = "small", made: bool = False):
        """Release `n`'s cover: as it's tagged (`full`), or a copy fitted within 400 px. A catalog's is fetched
        by the server and kept with the rip's cached files, so the page never loads images from other sites.
        The link (`cover_url`) names which image it is, so it can be kept for a day. `made`: the cover the
        files were made with, for the report."""
        job_or_404(job_id)
        plan = jobs.made_plan(job_id) if made else jobs.plan(job_id)
        rels = list(plan.releases.values()) if plan else []
        if not 0 <= n < len(rels):
            raise HTTPException(404, "No cover art.")
        try:
            plan.cache.mkdir(parents=True, exist_ok=True)
            path = art.cover(rels[n], plan.cache, fetch=lambda url: metadata.fetch(url, attempts=1))
            if path is None:
                raise HTTPException(404, "No cover art.")
            if size == "small":
                small = plan.cache / f"art-web-{inputs.sha256_text(f'{path}:{path.stat().st_mtime_ns}')}.jpg"
                path = small if small.exists() else art.thumbnail(path, small)
        except LeadertapeError:
            raise HTTPException(404, "The cover art couldn't be had.") from None
        return FileResponse(path, media_type=art.image_type(path) or "image/jpeg",
                            headers={"Cache-Control": "max-age=86400"})

    @app.post("/api/jobs/{job_id}/covers")
    async def upload_cover(job_id: str, file: UploadFile = File(...)) -> schemas.CoverKept:
        """Keep an image in the rip's folder, to choose as a release's cover with the plan edit's `covers`. A JPEG
        or PNG is tagged as it is; another image (HEIC, WebP, AVIF, GIF, TIFF, BMP) is made into one."""
        job_or_404(job_id)
        part = jobs.folder(job_id) / f".cover.{secrets.token_hex(4)}.part"
        shown = Path(file.filename or "That image").name
        size = 0
        try:
            with part.open("wb") as out:
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_COVER_UPLOAD:
                        raise LeadertapeError(f"{shown} is over 100 MB. Choose a smaller one.")
                    out.write(chunk)
            # Reading and converting the image runs ffmpeg: not on the event loop, which streams progress.
            return {"name": await run_in_threadpool(jobs.keep_cover, job_id, part, shown)}
        finally:
            part.unlink(missing_ok=True)

    @app.get("/api/jobs/{job_id}/events")
    async def stream_events(job_id: str, request: Request):
        """Server-sent events: every progress event so far, then new ones as they happen, plus the job
        whenever its status changes. The stream ends once the job stops running (or recording: Find tracks may
        start by itself at Stop; or the release picked being checked against the recording, which may start it)."""
        job_or_404(job_id)
        path = jobs.events_file(job_id)

        async def gen():
            pos, last = 0, None
            while True:
                if stopping.is_set() or await request.is_disconnected():
                    return
                if path.exists():
                    with path.open("rb") as f:
                        f.seek(pos)
                        for line in iter(f.readline, b""):
                            if not line.endswith(b"\n"):
                                break       # still being written
                            pos += len(line)
                            yield f"event: progress\ndata: {line.decode().strip()}\n\n"
                try:
                    job = jobs.get(job_id)
                except KeyError:
                    return
                snapshot = json.dumps(out(job), ensure_ascii=False)
                if snapshot != last:
                    last = snapshot
                    yield f"event: job\ndata: {snapshot}\n\n"
                checking = job.fit is not None and job.fit.state == "checking"     # (it may start ID tracks)
                if job.status not in (*ACTIVE, "recording") and not checking:
                    yield "event: end\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.3)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.patch("/api/jobs/{job_id}/plan")
    def edit_plan(job_id: str, body: schemas.PlanEdit) -> schemas.Plan:
        """Split a track in two, join it with the next, say which of the release's it is, set where tracks start and end and
        which run straight into the next, correct tags, or tick off things to check. Returns the updated plan."""
        job_or_404(job_id)

        def change(plan: Plan) -> None:
            if body.arrangement is not None:
                plan.rearrange(body.arrangement.model_dump())
            if body.split is not None:
                plan.split(body.split.track, body.split.at, start_there=not body.split.find_start)
            if body.join is not None:
                plan.join(body.join)
            if body.separate is not None:
                plan.separate(body.separate)
            for index, t in sorted(body.splits.items()):
                plan.move_split(int(index), t)
            for index, n in body.which.items():
                plan.set_which(int(index), n)
            for index, tags in body.tags.items():
                plan.set_tags(int(index), **tags)
            for index, trim in body.trims.items():
                plan.set_trim(int(index), **{k: getattr(trim, k) for k in trim.model_fields_set})
            for index, on in body.runs_on.items():
                plan.set_runs_on(int(index), on)
            for index, make in body.make.items():
                plan.set_make(int(index), make)
            for check in body.dismiss:
                plan.dismiss(check)
            if {"cleanup", "loud"} & body.model_fields_set:
                spec = body.cleanup.spec() if body.cleanup else None
                loud = body.loud.spec() if body.loud else None
                plan.set_cleanup(spec if "cleanup" in body.model_fields_set else plan.options.clean,
                                 loud if "loud" in body.model_fields_set else plan.options.loud)
            if "eq" in body.model_fields_set:
                plan.set_eq(body.eq.spec() if body.eq else None)
            if body.wow is not None:
                plan.set_wow(body.wow)
            if body.speed is not None:
                plan.set_speed(body.speed)
            for kind, on in body.fix.items():
                plan.set_fix(kind, on)
            if body.output is not None:
                plan.set_output(body.output.spec())
            for key, name in body.covers.items():
                if key not in plan.releases:
                    raise LeadertapeError("That release isn't in this rip.")
                plan.set_cover(key, jobs.cover_file(job_id, name) if name else None)
            for at in body.unmark:
                plan.unmark(at)
            if body.mark:
                joined.append(plan.mark(body.mark.at, body.mark.search).at)
        joined: list[float] = []
        out = summary(jobs.edit(job_id, change), job_id)
        if body.mark and joined and abs(joined[0] - body.mark.at) >= 5e-4:     # it found a click marked already
            out["marks"] = [{**m, "joined": True} if abs(m["at"] - joined[0]) < 5e-4 else m for m in out["marks"]]
        return out
