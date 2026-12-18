"""The render helper: one variant of a stretch of a recording, run with that variant's own Python (a worktree's
.venv/bin/python -I), so it imports Leadertape from that worktree and nowhere else.

clips.py and find.py start it and talk to it a JSON line each way on stdin and stdout; anything else printed goes
to stderr. It first says where its Leadertape is. Then, for each request

    {"recording", "start_sample", "end_sample", "sample_rate", "channels", "out": a .npy path,
     "kind": "cleanup", "spec": a preset's name or a CleanSpec's fields, "gap": [start, end] or null}
    {... "kind": "custom", "call": "module:function", "options": {...}}

it writes the stretch's samples, float32 (channels, frames), to `out`, and answers {"ok": true, ...} or
{"ok": false, "error": ...}.

A cleanup is run as the make runs it: clean.Cleaner.span cleans the stretch with clean.MARGIN of the recording
either side, and the stretch is cut from that by sample, so it sounds as it would in a cleaned track.

A custom variant is a function, in a module that Python can import ("leadertape.speed:render_window") or in a
file ("/path/to/try.py:render"), called as

    function(recording: Path, start: float, end: float, out: Path, options: dict) -> None

which writes `out`, a WAV of the recording from `start` to `end` (s; whole samples: start_sample / rate) at the
recording's rate and channel count, `end - start` long and in step with the original. (Speed or wow correction,
which can't keep the length, keeps the start in step; the clip is then cut or padded to the window, and the
manifest says by how much.) It reads whatever context it needs from `recording` itself.
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import numpy as np


def main() -> None:
    answers = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)                           # what Leadertape prints goes to stderr, not into the answers
    import leadertape
    say = lambda d: answers.write(json.dumps(d) + "\n")
    say({"leadertape": str(Path(leadertape.__file__).resolve().parent), "python": sys.executable})
    work = Path(tempfile.mkdtemp(prefix="leadertape-listen-"))
    cleaners: dict[str, object] = {}
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                say(handle(json.loads(line), cleaners, work))
            except Exception as e:  # noqa: BLE001 (any failure is the answer)
                say({"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()})
    finally:
        shutil.rmtree(work, ignore_errors=True)


def handle(req: dict, cleaners: dict, work: Path) -> dict:
    rec, s0, s1, out = Path(req["recording"]), req["start_sample"], req["end_sample"], Path(req["out"])
    if req["kind"] == "cleanup":
        y, said = cleaned(rec, s0, s1, req, cleaners, work)
    elif req["kind"] == "custom":
        y, said = custom(rec, s0, s1, req, work)
    else:
        raise ValueError(f"unknown kind {req['kind']!r}")
    np.save(out, np.ascontiguousarray(y, dtype=np.float32))
    return {"ok": True, "frames": int(y.shape[1]), **said}


def cleaned(rec: Path, s0: int, s1: int, req: dict, cleaners: dict, work: Path):
    from leadertape import clean
    key = json.dumps([str(rec), req["spec"], req.get("gap")], sort_keys=True)
    if key not in cleaners:
        spec = req["spec"]
        if isinstance(spec, str):
            if spec not in clean.PRESETS:
                raise ValueError(f"this worktree has no preset {spec!r}: it has {', '.join(clean.PRESETS)}")
            spec = clean.PRESETS[spec]
        notes: list[str] = []
        stages = clean.plan(clean.CleanSpec(**spec), notes)
        if not stages:
            raise ValueError(f"the spec {req['spec']!r} has no cleanup steps")
        folder = work / f"cleaner-{len(cleaners)}"
        folder.mkdir()
        gap = tuple(req["gap"]) if req.get("gap") else None
        cleaners[key] = clean.Cleaner(rec, folder, stages, gap, notes)
    cleaner = cleaners[key]
    sr = cleaner.info["sample_rate"]
    before = cleaner.clicks
    body, offset = cleaner.span(s0 / sr, s1 / sr, refresh=True)
    try:
        a = round(offset * sr)
        x = clean.read_segment(body, None, None, cleaner.info)
    finally:
        body.unlink(missing_ok=True)                 # a stretch is asked for once: don't keep gigabytes of them
        body.with_suffix(".json").unlink(missing_ok=True)
    return x[:, s0 - a:s1 - a], {"describe": cleaner.describe(), "clicks": cleaner.clicks - before}


def custom(rec: Path, s0: int, s1: int, req: dict, work: Path):
    module, name = req["call"].rsplit(":", 1)
    if module.endswith(".py"):                       # a file of its own, for a try that isn't in Leadertape yet
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"listen_custom_{Path(module).stem}", module)
        loaded = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded)
    else:
        loaded = importlib.import_module(module)
    function = getattr(loaded, name)
    sr, ch = req["sample_rate"], req["channels"]
    wav = work / "custom.wav"
    wav.unlink(missing_ok=True)
    function(rec, s0 / sr, s1 / sr, wav, dict(req.get("options") or {}))
    if not wav.exists():
        raise ValueError(f"{req['call']} wrote no file")
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(wav), "-ac", str(ch),
                           "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    if proc.returncode != 0:
        raise ValueError(f"ffmpeg couldn't read what {req['call']} wrote: {proc.stderr.decode(errors='replace')[-300:]}")
    x = np.frombuffer(proc.stdout, dtype=np.float32)
    return x[: len(x) // ch * ch].reshape(-1, ch).T, {"describe": req["call"]}


if __name__ == "__main__":
    main()
