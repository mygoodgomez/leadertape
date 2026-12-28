"""Listening to a rip's recording: its waveform, stretches of it as recorded or cleaned, and where to listen."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response

from ... import LeadertapeError, inputs
from ...sound import audio
from .. import schemas
from ..shared import Shared
from ..views import listening_spots


def add(app: FastAPI, shared: Shared) -> None:
    jobs, previews, job_or_404 = shared.jobs, shared.previews, shared.job_or_404

    @app.get("/api/jobs/{job_id}/clicks")
    def find_clicks(job_id: str, start: float, end: float) -> schemas.Clicks:
        """Where declick would repair clicks between start and end (s, recording), with its current setting."""
        job_or_404(job_id)
        plan = jobs.plan(job_id)
        stage = next((s for s in plan.stages if s.step == "declick"), None) if plan else None
        if stage is None or not plan.recording.is_file():      # (a recording that's gone: the rip says so)
            return {"times": []}
        if not 0 < end - start <= 120:
            raise LeadertapeError("Look for clicks in at most 2 minutes at a time.")
        from ...rip.sound_code import clean
        fixes = plan.fix_stages
        margin = clean.clicks.CONTEXT + clean.fix_context(fixes)        # what declick needs to see either side
        lo = max(0.0, start - margin)
        sr = plan.info["sample_rate"]
        x = clean.fixed(clean.read_segment(plan.recording, lo, end + margin, plan.info), sr, fixes, lo)
        _, found = clean.clicks.repair(x, sr, stage.params["k"], round(lo * sr))
        times = [lo + c.start / sr for c in found]
        return {"times": [round(t, 4) for t in times if start <= t <= end]}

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
    def recording_info(job_id: str) -> schemas.RecordingInfo:
        """How long the rip's recording is, and its sample rate and bit depth, once it's in."""
        job = job_or_404(job_id)
        src = Path(job.recording) if job.recording else None
        if why := jobs.cant_read(job):
            raise HTTPException(404, why)
        if job.status in ("new", "recording") or src is None or not src.is_file():
            raise HTTPException(404, "The recording isn't in yet.")
        try:
            info = audio.probe(src)
        except Exception as e:  # noqa: BLE001  (an unreadable file: ID tracks says why)
            raise HTTPException(404, "The recording can't be read.") from e
        return {"duration": info["duration"], "sample_rate": info["sample_rate"], "bits": info["bits"],
                "channels": info["channels"]}

    @app.get("/api/jobs/{job_id}/peaks")
    def peaks(job_id: str):
        """The waveform: int8 (min, max) pairs, each a level in dB (see waveform.waveform_for_page),
        PEAKS_PER_SECOND of them a second, from the start point; and the surface noise's peak level. Before the
        tracks are found, the whole recording's, once it's in: made on the first ask (recording_cache.recording_peaks).
        After, the rip's, made again if the cache was emptied (Plan.peaks)."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id)
        from ...rip.sound_code import recording_cache, waveform      # (first: it loads numpy, one thread at a time)
        import numpy as np
        if plan is None:
            src = Path(job.recording) if job.recording else None
            if job.status in ("new", "recording") or src is None or jobs.cant_read(job) or not src.is_file():
                raise HTTPException(404, "No waveform yet.")
            offset = inputs.parse_time(job.settings.start)
            peaks_file, gaps = recording_cache.recording_peaks(src, offset), []
        else:
            segs = [it.segment for it in plan.items]
            gaps = [(a.music_end, b.music_start) for a, b in zip(segs, segs[1:]) if b.music_start - a.music_end > 0.5]
            peaks_file, offset = plan.peaks(), plan.offset     # (made again if the cache was emptied)
        data, noise = waveform.waveform_for_page(np.load(peaks_file), gaps)
        return Response(data, media_type="application/octet-stream", headers={
            "X-Peaks-Per-Second": str(recording_cache.PEAKS_PER_SECOND), "X-Peaks-Offset": str(offset),
            "X-Peaks-Range-Db": str(waveform.PEAK_DB_RANGE), "X-Peaks-Noise-Db": str(noise),
            "Cache-Control": "no-cache"})

    @app.get("/api/jobs/{job_id}/audio")
    def listen(job_id: str, start: float, end: float, variant: schemas.Variant = "original"):
        """A stretch of the recording as a WAV, at the gain its track's files will get. Before the tracks are
        ID'd, once the recording is in, the recording as it is."""
        job = job_or_404(job_id)
        plan = jobs.plan(job_id)
        if why := jobs.cant_read(job):
            raise HTTPException(404, why)
        if plan is None:
            src = Path(job.recording) if job.recording else None
            if job.status in ("new", "recording") or src is None or not src.is_file():
                raise HTTPException(404, "The recording isn't in yet.")
            if variant != "original":
                raise LeadertapeError("Until the tracks are ID'd, the recording can only be heard as it is.")
            return FileResponse(previews.recording(job_id, src, start, end), media_type="audio/wav",
                                headers={"Cache-Control": "no-store"})
        return FileResponse(previews.get(job_id, plan, start, end, variant), media_type="audio/wav",
                            headers={"Cache-Control": "no-store"})
