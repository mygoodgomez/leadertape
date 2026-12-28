"""A rip's files: making them, playing them, showing them in the Finder, and the report."""

import dataclasses
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

from ... import LeadertapeError, inputs
from ...rip import output, reporting
from ...rip.plan import Plan
from .. import schemas
from ..jobs import FilesThere, cover_url
from ..shared import Shared
from ..views import PLAY_ORDER, made_files
from ..written import would_write

MEDIA_TYPES = {f.ext: f.mime for f in output.FORMATS.values()}


def add(app: FastAPI, shared: Shared) -> None:
    jobs, job_or_404, out = shared.jobs, shared.job_or_404, shared.out
    show_in_finder = shared.show_in_finder

    @app.post("/api/jobs/{job_id}/render", responses={409: {"model": schemas.FilesThere}})
    def render(job_id: str, body: schemas.Make | None = None) -> schemas.Job:
        """Make the files. With tracks' files of the same names already there, it's refused (409, with their names)
        unless `replace`: the page asks first. The report is written anew without asking."""
        job_or_404(job_id)
        return make(jobs.render, job_id, body)

    def make(start: Callable, job_id: str, body: schemas.Make | None):
        """Start a make (`jobs.render`, or `jobs.retry`), or refuse it with the files it would replace."""
        try:
            return out(start(job_id, replace=bool(body and body.replace)))
        except FilesThere as e:
            return JSONResponse({"detail": str(e), "path": str(e.folder),
                                 "files": [name_in(e.folder, f) for f in e.files]}, status_code=409)

    def name_in(folder: Path, f: Path) -> str:
        """How Make files names a file it would replace: from the folder the files go in."""
        return str(f.relative_to(folder)) if f.is_relative_to(folder) else f.name

    @app.post("/api/jobs/{job_id}/seen")
    def made_seen(job_id: str) -> schemas.Job:
        """The page has shown the success screen: the rip opens to its review from now on."""
        job_or_404(job_id)
        return out(jobs.seen(job_id))

    @app.post("/api/jobs/{job_id}/retry", responses={409: {"model": schemas.FilesThere}})
    def retry(job_id: str, body: schemas.Make | None = None) -> schemas.Job:
        """Do again what failed or was stopped. A make is refused as `render` is, but not for the files it wrote
        itself before it stopped."""
        job_or_404(job_id)
        return make(jobs.retry, job_id, body)

    @app.get("/api/jobs/{job_id}/files/{name}")
    def job_file(job_id: str, name: str):
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        _, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        return FileResponse(p, media_type=MEDIA_TYPES.get(p.suffix.lower(), "application/octet-stream"))

    @app.get("/api/jobs/{job_id}/files/{name}/peaks")
    def job_file_peaks(job_id: str, name: str):
        """A made file's waveform, in the form /peaks gives the recording's, from the file's start. A track's
        formats share one, kept in the plan's cache until any of the track's files is made again."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        i, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        track = [f for f in plan.items[i].files.values() if f.exists()]
        from ...rip.sound_code import recording_cache, waveform
        peaks = waveform.made_peaks(p, track, plan.cache / f"made-peaks-{job_id}-{i:03d}.npz")
        data, noise = waveform.waveform_for_page(peaks, [])
        return Response(data, media_type="application/octet-stream", headers={
            "X-Peaks-Per-Second": str(recording_cache.PEAKS_PER_SECOND), "X-Peaks-Offset": "0",
            "X-Peaks-Range-Db": str(waveform.PEAK_DB_RANGE), "X-Peaks-Noise-Db": str(noise),
            "Cache-Control": "no-cache"})

    def levels_of(job_id: str, plan: Plan, i: int, p: Path, track: list[Path]) -> Response:
        """A made file's levels for its play button's meter (waveform.meter_levels): int8 dB, low, mid and high,
        X-Levels-Per-Second frames a second from the file's start. Kept as its peaks are, one for a track's formats."""
        from ...rip.sound_code import waveform
        levels = waveform.made_levels(p, track, plan.cache / f"made-levels-{job_id}-{i:03d}.npz")
        return Response(levels.tobytes(), media_type="application/octet-stream", headers={
            "X-Levels-Per-Second": str(waveform.METER_PER_SECOND), "Cache-Control": "no-cache"})

    @app.get("/api/jobs/{job_id}/files/{name}/levels")
    def job_file_levels(job_id: str, name: str):
        """A made file's levels (see levels_of), for a file /files/{name} plays."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "Nothing made yet.")
        i, p = made_files(plan).get(name, (None, None))
        if p is None or not p.exists():
            raise HTTPException(404, "No such file.")
        return levels_of(job_id, plan, i, p, [f for f in plan.items[i].files.values() if f.exists()])

    @app.get("/api/jobs/{job_id}/made/{index}")
    def made_now(job_id: str, index: int):
        """Track `index`'s file (the one a browser is likeliest to play), as soon as it's made, while the rest are
        being made: plan.json only gets the files once they all are."""
        job = job_or_404(job_id)
        made = job.status == "rendering" and (job.track or 0) > index + 1
        plan = jobs.plan(job_id) if made else None
        if plan is None or not 0 <= index < len(plan.items):
            raise HTTPException(404, "That track isn't made yet.")
        files = plan.plan_files()[index]
        p = next((files[key] for key in PLAY_ORDER if key in files and files[key].exists()), None)
        if p is None:
            raise HTTPException(404, "No such file.")
        return FileResponse(p, media_type=MEDIA_TYPES.get(p.suffix.lower(), "application/octet-stream"),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job_id}/made/{index}/levels")
    def made_now_levels(job_id: str, index: int):
        """The levels (see levels_of) of the file /made/{index} plays, while the rest are being made."""
        job = job_or_404(job_id)
        made = job.status == "rendering" and (job.track or 0) > index + 1
        plan = jobs.plan(job_id) if made else None
        if plan is None or not 0 <= index < len(plan.items):
            raise HTTPException(404, "That track isn't made yet.")
        files = plan.plan_files()[index]
        track = [files[key] for key in PLAY_ORDER if key in files and files[key].exists()]
        if not track:
            raise HTTPException(404, "No such file.")
        return levels_of(job_id, plan, index, track[0], track)

    @app.get("/api/jobs/{job_id}/report")
    def job_report(job_id: str):
        """The report from the last time the files were made, as a Markdown file to download: the rip's own
        copy, as the one in the output folder may since have been replaced."""
        job_or_404(job_id)
        plan = jobs.made_plan(job_id) or jobs.plan(job_id)
        p = jobs.folder(job_id) / "report.md"
        if not p.exists() and plan is not None:
            p = plan.report_file
        if not p.exists():
            raise HTTPException(404, "There's no report yet.")
        name = plan.report_file.name if plan is not None else "Leadertape report.md"
        return FileResponse(p, media_type="text/markdown; charset=utf-8", filename=name)

    @app.get("/api/jobs/{job_id}/report/data")
    def job_report_data(job_id: str) -> schemas.Report:
        """The same report as data, for the page: gathered from the plan as it was when the files were made,
        so it says what the Markdown says, whatever has changed since."""
        job_or_404(job_id)
        made = jobs.made_plan(job_id)
        if made is None or made.result is None:
            raise HTTPException(404, "There's no report yet.")
        data = dataclasses.asdict(reporting.gather(made, dry_run=False, report=made.result))
        for n, (rel, was) in enumerate(zip(data["releases"], made.releases.values())):
            rel["art_url"] = cover_url(job_id, n, was, made=True)
        return {"name": made.report_file.name, **data}

    @app.post("/api/jobs/{job_id}/reveal")
    def reveal(job_id: str, body: schemas.Reveal | None = None) -> schemas.Opened:
        """Show a made file in the Finder, selected: the one named (as the plan lists it), or the first. With
        `there`, a file that making the files would replace, before they're made (it may be from an earlier make, or
        anything else of that name). With `all`, the folder the files are in (the plan's `folder`, the one its
        releases' folders share), with all of the rip's in it selected: the releases' folders, with a folder each,
        else the files (or their formats' folders); `open -R` selects only the first."""
        job_or_404(job_id)
        there = bool(body and body.there)
        plan = jobs.plan_to_make(job_id) if there else jobs.plan(job_id)
        if plan is None or (not there and jobs.made_plan(job_id) is None):
            raise HTTPException(404, "Nothing made yet.")
        if body and body.all and not there:
            # What's in the folder on the way to each file still there (they're the person's, to move or delete).
            shown = list(dict.fromkeys(plan.folder / f.relative_to(plan.folder).parts[0]
                                       for _, f in made_files(plan).values() if f.exists() and f.is_relative_to(plan.folder)))
            if not shown:
                if not plan.folder.exists():
                    raise LeadertapeError("The files aren't there any more.")
                shown = [plan.folder]
            (show_in_finder or inputs.reveal)(*shown)
            return {"opened": str(shown[0])}
        if there:
            tracks, _ = would_write(plan)         # (not the report, which isn't asked about)
            named = {name_in(plan.folder, f): f for made in tracks for f in made}
        else:
            named = {name: f for name, (_, f) in made_files(plan).items()}
        if body and body.name is not None:
            p = named.get(body.name)
            if p is None:
                raise HTTPException(404, "No such file.")
            if not p.exists():
                raise HTTPException(404, f"“{p.name}” isn't there any more.")
        else:
            # The first file that's still there (they're the person's, to move or delete), else their folder.
            p = next((f for f in named.values() if f.exists()), plan.folder)
            if not p.exists():
                raise LeadertapeError("The files aren't there any more.")
        (show_in_finder or inputs.reveal)(p)
        return {"opened": str(p)}
