"""Recording: the audio inputs, checking the level, a take from Record to Stop, and the monitor."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from ... import settings
from ...capture.take import FAKE_NAME
from ...sound import audio
from .. import schemas
from ..shared import Shared


def add(app: FastAPI, shared: Shared) -> None:
    recorder, fake_input, stopping = shared.recorder, shared.fake_input, shared.stopping
    defaults_file, settings_lock, saved = shared.defaults_file, shared.settings_lock, shared.saved
    job_or_404, microphone = shared.job_or_404, shared.microphone

    listed: list[dict] = []                    # the last list of interfaces, for while the recorder's busy

    @app.get("/api/record/inputs")
    def record_inputs() -> schemas.InputDevices:
        """The audio inputs there are now, asked of a recorder process of its own (see record_worker). While
        something records or checks the level, the last answer: the interface is busy, and asking again would
        start a process beside the one recording for no news (a change shows in the recording itself)."""
        if fake_input is not None:
            if not fake_input.get("file"):     # --fake-input none
                return {"devices": [], "problem": None}
            info = audio.probe(Path(fake_input["file"]))
            return {"devices": [{"name": fake_input.get("name", FAKE_NAME), "hostapi": "Test",
                                 "channels": info["channels"], "default_rate": info["sample_rate"],
                                 "default": True, "microphone": bool(fake_input.get("microphone"))}],
                    "problem": None}
        if listed and recorder.busy and recorder.mode == "record":
            return listed[-1]
        try:
            r = subprocess.run([sys.executable, "-m", "leadertape.capture.record_worker", "--devices"],
                               capture_output=True, text=True, timeout=20)
            found = json.loads(r.stdout)
        except subprocess.TimeoutExpired:
            return {"devices": [], "problem": "The audio interfaces didn't answer."}
        except ValueError:                     # it crashed before saying anything: its traceback says why
            return {"devices": [], "problem": r.stderr.strip()[-400:] or "The audio interfaces couldn't be listed."}
        if isinstance(found, dict):            # {"error": ...}: sounddevice missing, say
            return {"devices": [], "problem": found["error"]}
        listed[:] = [{"devices": [{**d, "microphone": microphone(d["name"])} for d in found], "problem": None}]
        return listed[-1]

    @app.get("/api/record")
    def record_status() -> schemas.RecordStatus:
        return recorder.status()

    @app.post("/api/record")
    def record(body: schemas.RecordStart) -> schemas.RecordStatus:
        """Check the level (nothing is saved), or record a take into the Recordings folder: a new rip's, or
        `job`'s, waiting for its take or for its next side. Record remembers the input in Settings (a check doesn't: it only
        listens); auto-stop, left out, is as Settings says, and so is what a new rip makes."""
        if body.job:
            job_or_404(body.job)
        with settings_lock:
            kept, left = saved()
            d = kept.model_dump()
            # (A check, listening, saves nothing; nor does a recording, while the settings are left alone: `saved`.)
            if body.mode == "record" and not left:
                d.update(record_device=body.device, record_hostapi=body.hostapi, record_first=body.first)
                settings.write(defaults_file, schemas.Defaults(**d).model_dump())
        stop_at_end = d["record_stop_at_end"] if body.stop_at_end is None else body.stop_at_end
        stop_after_s = d["record_stop_after_s"] if body.stop_after_s is None else body.stop_after_s
        return recorder.start(body.mode, device=body.device, hostapi=body.hostapi, first=body.first,
                              stop_at_end=stop_at_end, stop_after_s=stop_after_s, tracklist_text=body.tracklist_text,
                              job=body.job, settings=shared.rip_settings(body))

    @app.post("/api/record/stop")
    def record_stop() -> schemas.RecordStatus:
        """Stop: the take goes into the Recordings folder (and, if its rip has a tracklist, Find tracks starts)."""
        return recorder.stop()

    @app.post("/api/record/stop-check")
    def record_stop_check() -> schemas.RecordStatus:
        """Stop checking the level, as New rip does when it's left: only a check, never a take being recorded."""
        return recorder.stop_check()

    @app.post("/api/record/discard")
    def record_discard() -> schemas.RecordStatus:
        """Start again: the take goes to the Trash, and its rip waits for another."""
        return recorder.discard()

    @app.post("/api/record/side-again")
    def record_side_again(body: schemas.SideAgain) -> schemas.RecordStatus:
        """Start side B again: the sides before the one that's playing are kept as the rip's recording, and the whole take goes
        to the Trash. The rip waits for the side to be recorded again."""
        return recorder.side_again(body.at)

    @app.post("/api/record/split")
    def record_split() -> schemas.RecordStatus:
        """Set track split: a track starts about now, a hint for ID tracks."""
        return recorder.set_split()

    @app.post("/api/record/split/undo")
    def record_undo_split() -> schemas.RecordStatus:
        """Undo split: the last one is taken back."""
        return recorder.undo_split()

    @app.post("/api/record/clear")
    def record_clear() -> schemas.RecordStatus:
        """Dismiss what went wrong with the last take."""
        return recorder.clear()

    @app.post("/api/record/dismiss/{mid}")
    def record_dismiss(mid: str) -> schemas.RecordStatus:
        recorder.dismiss(mid)
        return recorder.status()

    @app.post("/api/record/hold")
    def record_hold() -> schemas.RecordStatus:
        """Check level: let go of the peak held, to measure afresh."""
        recorder.reset_hold()
        return recorder.status()

    def monitor(on: bool) -> schemas.RecordStatus:
        """The Monitor button: kept in the settings (not shown among them), for every page, the next take and the
        next launch; and the monitor started or stopped with it, now, if something's listening."""
        status = recorder.set_monitor(on)          # (refused on a microphone, before it's kept)
        with settings_lock:
            kept, left = saved()
            if not left and kept.monitor != on:   # (left alone, it holds for as long as Leadertape runs)
                settings.write(defaults_file, schemas.Defaults(**{**kept.model_dump(), "monitor": on}).model_dump())
        return status

    @app.post("/api/record/monitor/on")
    def record_monitor_on() -> schemas.RecordStatus:
        """Monitor on: the input plays through the Mac's output while a check or a take listens."""
        return monitor(True)

    @app.post("/api/record/monitor/off")
    def record_monitor_off() -> schemas.RecordStatus:
        return monitor(False)

    @app.get("/api/record/events")
    async def record_events(request: Request):
        """Server-sent events: the take as it is (`snapshot`), then what's new as it happens: `meter` (the 50 ms
        peaks), `status`, `messages`. A page that falls far behind is sent the snapshot again."""
        def sse(name: str, data: dict) -> str:
            return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        async def gen():
            with recorder.watched():             # (a check stops once no page watches: see Recorder.watched)
                snap = recorder.snapshot()
                seq = snap["seq"]
                yield sse("snapshot", snap)
                while True:
                    if stopping.is_set() or await request.is_disconnected():
                        return
                    new = recorder.since(seq)
                    if new is None:
                        snap = recorder.snapshot()
                        seq = snap["seq"]
                        yield sse("snapshot", snap)
                    else:
                        for n, name, data in new:
                            seq = n
                            yield sse(name, {k: v for k, v in data.items() if k != "t"})
                    await asyncio.sleep(0.1)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
