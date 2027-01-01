"""What the page's frame asks, whatever it shows: what's on this Mac, what's happening (the title bar, the sidebar and the
Mac app), and the steps' names."""

import shutil
from pathlib import Path

from fastapi import FastAPI

from ... import folders, macos
from ...catalogs import discogs
from .. import schemas
from ..job import STEPS, YOUR_TURN
from ..notices import rip_name
from ..shared import Shared
from ..shell import activity_now, busy as busy_words, progress as progress_of, quit_question

RECENT = 8                  # rips the sidebar lists under Recent


def add(app: FastAPI, shared: Shared) -> None:
    jobs, recorder = shared.jobs, shared.recorder
    recordings_folder, files_folder = shared.recordings_folder, shared.files_folder
    left_alone, out = shared.left_alone, shared.out

    def settings_places() -> dict | None:
        """System Settings' places for this Mac's macOS, in words, for the page (the app's shell has their addresses)."""
        if (version := macos.version()) is None:
            return None
        return {"version": version, **{name: {"words": p["words"], "pane": p["pane"], "opens": p["address"] is not None}
                                       for name, p in macos.places(version).items()}}

    @app.get("/api/system")
    def system() -> schemas.SystemInfo:
        def free_gb(p: Path) -> float:
            return round(folders.free_bytes(p) / 1024 ** 3, 1)
        return {
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "discogs_token": bool(discogs.token()),
            "discogs": discogs.usable(),
            "free_gb": free_gb(files_folder.path),
            "recordings_folder": str(recordings_folder.path), "files_folder": str(files_folder.path),
            "running": jobs.running,
            "macos": settings_places(),
        }

    @app.get("/api/activity")
    def activity(rip: str | None = None) -> schemas.Activity:
        """What's happening anywhere, for the title bar, and the rips for the sidebar: the recording being
        made, the rip running, how many rips there are and how many wait on you, and the newest few. Given its
        id, the rip on screen too, so its page sees a change made elsewhere (or that it's gone). And for the Mac
        app, what it keeps the Mac awake for, how far an ID or a make has got (for its Dock icon) and what it asks
        before quitting, in words ready to show (shell.py)."""
        with recorder.lock:
            take = ({"job": recorder.job, "phase": recorder.phase, "seconds": recorder.seconds}
                    if recorder.mode == "record" and recorder.busy else None)
        running = jobs.running
        rips = jobs.scan()
        every = rips.jobs
        by_id = {j.id: j for j in every}

        def job(job_id: str | None) -> dict | None:
            return out(by_id[job_id]) if job_id in by_id else None
        recent = [{k: getattr(j, k) for k in schemas.RipSummary.model_fields} for j in every[:RECENT]]
        phase, run = take and take["phase"], by_id.get(running)
        stage = run and run.stage
        return {"take": take, "running": job(running), "rips": len(every),
                "to_review": sum(j.status in YOUR_TURN for j in every), "recent": recent, "open": job(rip),
                "queue_problem": jobs.queue_problem,
                "ahead": jobs.ahead(rip) if rip else 0,
                "notices": {k: shared.notifier.on and shared.notifier.wants(k) for k in ("review", "made")},
                "busy": busy_words(phase, stage),
                "progress": run and progress_of(stage, run.step, run.fraction, run.overall),
                "quit": quit_question(phase, stage, run and rip_name(run.title, run.recorded or run.created)),
                "left_alone": left_alone() + rips.said()}

    def shell_activity() -> dict:
        """/api/activity's `busy` and `progress`, and whether a recording is being made, without listing the rips:
        looked at every half second for the Mac app (shell.py)."""
        with recorder.lock:
            phase = recorder.phase if recorder.mode == "record" and recorder.busy else None
        running = jobs.running
        run = running and jobs.get(running)
        return activity_now(phase, run and run.stage,
                            run and progress_of(run.stage, run.step, run.fraction, run.overall))
    app.state.activity = shell_activity

    @app.get("/api/steps")
    def steps() -> dict[str, str]:
        return STEPS
