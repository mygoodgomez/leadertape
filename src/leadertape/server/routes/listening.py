"""Listening to a rip's recording: its waveform, stretches of it as recorded or cleaned, and where to listen."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response

from ... import LeadertapeError, inputs
from ...sound import audio
from ...rip.sources import joined, of_files
from .. import schemas
from ..job import Job
from ..shared import Shared
from ..views import listening_spots


def add(app: FastAPI, shared: Shared) -> None:
    jobs, previews, job_or_404 = shared.jobs, shared.previews, shared.job_or_404

    def recordings(job: Job, n: int | None) -> list[Path]:
        """The files of the rip's recordings, or of just the one: they're in, and can be read."""
        files = [Path(r.path) for r in job.recordings]
        if n is not None:
            files = files[n:n + 1] if n >= 0 else []
        if why := jobs.cant_read(job, files):
            raise HTTPException(404, why)
        if job.status in ("new", "recording") or not files or not all(f.is_file() for f in files):
            raise HTTPException(404, "The recording isn't in yet.")
        return files

    @app.get("/api/jobs/{job_id}/clicks")
    def find_clicks(job_id: str, start: float, end: float) -> schemas.Clicks:
        """Where declick would repair clicks between start and end (s, on the timeline), with its current setting."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        stage = next((s for s in plan.stages if s.step == "declick"), None) if plan else None
        if stage is None:
            return {"times": []}
        if not 0 < end - start <= 120:
            raise LeadertapeError("Look for clicks in at most 2 minutes at a time.")
        from ...rip.sound_code import clean
        times = []
        for on in plan.sources:
            first, last = max(start - on.at, 0.0), min(end - on.at, on.length)      # (in this recording)
            if last <= first or not on.path.is_file():      # (one that's gone: the rip says so)
                continue
            fixes = plan.fix_stages(on)
            margin = clean.clicks.CONTEXT + clean.fix_context(fixes)        # what declick needs to see either side
            lo = max(0.0, first - margin)
            sr = on.info["sample_rate"]
            x = clean.fixed(clean.read_segment(on.path, lo, last + margin, on.info), sr, fixes, lo)
            _, found = clean.clicks.repair(x, sr, stage.params["k"], round(lo * sr))
            times += [on.at + t for c in found if first <= (t := lo + c.start / sr) <= last]
        return {"times": [round(t, 4) for t in times]}

    @app.get("/api/jobs/{job_id}/spots")
    def spots(job_id: str) -> list[schemas.Spot]:
        """Good places to listen to the cleanup: where the first track starts, the quietest passage (where
        hiss shows) and the loudest part (where limiting shows)."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        if plan is None:
            raise HTTPException(404, "The tracks haven't been found yet.")
        return listening_spots(plan)

    @app.get("/api/jobs/{job_id}/recording")
    def recording_info(job_id: str, n: int = 0) -> schemas.RecordingInfo:
        """How long one of the rip's recordings is (`n`: which, 0 the first), and its sample rate and bit depth, once it's
        in."""
        job = job_or_404(job_id)
        [src] = recordings(job, n)
        try:
            info = audio.probe(src)
        except Exception as e:  # noqa: BLE001  (an unreadable file: ID tracks says why)
            raise HTTPException(404, "The recording can't be read.") from e
        return {"duration": info["duration"], "sample_rate": info["sample_rate"], "bits": info["bits"],
                "channels": info["channels"]}

    @app.get("/api/jobs/{job_id}/peaks")
    def peaks(job_id: str, n: int | None = None):
        """The waveform: int8 (min, max) pairs, each a level in dB (see waveform.waveform_for_page),
        PEAKS_PER_SECOND of them a second, from the start point; and the surface noise's peak level. Before the
        tracks are found, all of the rip's recordings', once they're in: made on the first ask
        (recording_cache.recording_peaks). After, the rip's, made again if the cache was emptied (Plan.peaks). With `n`, that
        one of its recordings', whether they've been found or not."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id) if n is None else None
        from ...rip.sound_code import recording_cache, waveform      # (first: it loads numpy, one thread at a time)
        import numpy as np
        if plan is None:
            try:
                files = recordings(job, n)
            except HTTPException as e:
                raise HTTPException(404, "No waveform yet.") from e
            offset = 0.0 if n else inputs.parse_time(job.settings.start)
            sources = of_files(files, offset)
            found = joined(sources, [np.load(recording_cache.recording_peaks(s.path, s.start)) for s in sources],
                           recording_cache.PEAKS_PER_SECOND, 0)
            gaps = []
        else:
            segs = [it.segment for it in plan.items]
            gaps = [(a.music_end, b.music_start) for a, b in zip(segs, segs[1:]) if b.music_start - a.music_end > 0.5]
            found, offset = plan.peaks(), plan.offset     # (made again if the cache was emptied)
        data, noise = waveform.waveform_for_page(found, gaps)
        return Response(data, media_type="application/octet-stream", headers={
            "X-Peaks-Per-Second": str(recording_cache.PEAKS_PER_SECOND), "X-Peaks-Offset": str(offset),
            "X-Peaks-Range-Db": str(waveform.PEAK_DB_RANGE), "X-Peaks-Noise-Db": str(noise),
            "Cache-Control": "no-cache"})

    @app.get("/api/jobs/{job_id}/audio")
    def listen(job_id: str, start: float, end: float, variant: schemas.Variant = "original", n: int | None = None):
        """A stretch of the rip as a WAV, at the gain its track's files will get. Before the tracks are ID'd, once the
        recording is in, the recording as it is; and so with `n`, a stretch of that one of its recordings."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id) if n is None else None
        if plan is None:
            files = recordings(job, n)
            if variant != "original":
                raise LeadertapeError("Until the tracks are ID'd, the recording can only be heard as it is.")
            return FileResponse(previews.recording(job_id, files, start, end), media_type="audio/wav",
                                headers={"Cache-Control": "no-store"})
        # (Of several recordings, only those it's of have to be there.)
        if why := jobs.cant_read(job, [s.path for s in plan.sources if s.at < end and s.at + s.length > start]):
            raise HTTPException(404, why)
        return FileResponse(previews.get(job_id, plan, start, end, variant), media_type="audio/wav",
                            headers={"Cache-Control": "no-store"})
