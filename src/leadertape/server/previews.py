"""The listening slices the page plays, kept so each is made once."""

import dataclasses
import json
import os
import secrets
import threading
from collections.abc import Callable
from pathlib import Path

from .. import LeadertapeError, inputs, paths
from ..rip.plan import Plan
from ..sound import audio


class PreviewCache:
    """Listening slices, keyed by everything that shapes them, kept in the cache (paths.previews()) in a folder
    per rip. One limit holds across every rip: past `limit` bytes in all, the slices played longest ago go
    first. A slice that's played again counts as new. Deleting a rip removes its folder (JobManager.delete), and
    if the cache is emptied (macOS may empty ~/Library/Caches), a slice is made again when it's asked for.

    1 GB is a few hundred slices: a slice is 6 to 20 s of 16-bit WAV, about 1 MB for 6 s at 44.1 kHz stereo and
    7 MB for 20 s at 96 kHz. That's the slices of several rips under review at once, where the per-rip counts it
    replaced (the newest 40, and 6 of the recording before its tracks were ID'd) were kept until the rip went."""

    LIMIT = 1024 ** 3

    def __init__(self, limit: int = LIMIT):
        self.limit = limit
        self.gains: dict[tuple, tuple[float, str]] = {}
        self.lock = threading.Lock()
        self.making: dict[str, threading.Lock] = {}    # one per slice being made, so it's made once

    def get(self, job_id: str, plan: Plan, start: float, end: float, variant: str) -> Path:
        from ..rip.sound_code import clean, preview
        start, end = round(start, 3), round(end, 3)
        i = preview.track_at(plan, start)
        seg = plan.items[i].segment
        gkey = (job_id, i, round(seg.cut_start, 3), round(seg.cut_end, 3), repr(plan.options.loud), plan.options.output.level)
        with self.lock:
            gain = self.gains.get(gkey)
        if gain is None:
            gain = preview.planned_gain(plan, i)
            with self.lock:
                self.gains[gkey] = gain
        # The wow's correction, for Cleaned: made again when it's switched on or off.
        warp = preview.time_map(plan, start) if variant == "cleaned" else None
        key = inputs.sha256_text(json.dumps([start, end, variant, [dataclasses.asdict(s) for s in plan.stages],
                                             plan.gap, plan.noise and dataclasses.asdict(plan.noise), gain,
                                             clean.clicks.VERSION, clean.hiss.VERSION,
                                             [clean.clicks.MARK_VERSION, *map(dataclasses.asdict, plan.marked())]]
                                            + ([dataclasses.asdict(warp.wow)] if warp else [])))
        return self._kept(job_id, key, lambda tmp: preview.preview(plan, start, end, variant, tmp, gain=gain))

    def recording(self, job_id: str, src: Path, start: float, end: float) -> Path:
        """start..end (s) of a recording whose tracks aren't ID'd yet, as it is, as a 16-bit WAV."""
        from ..rip.sound_code import preview
        start, end = round(max(0.0, start), 3), round(end, 3)
        if not 0 < end - start <= preview.MAX_SECONDS:
            raise LeadertapeError(f"A stretch to play must be between 0 and {preview.MAX_SECONDS:g} s long.")
        stat = src.stat()
        key = inputs.sha256_text(json.dumps(["recording", src.name, stat.st_size, stat.st_mtime_ns, start, end]))
        return self._kept(job_id, key, lambda tmp: audio.run_ffmpeg(
            ["-v", "error", "-y", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(src), "-map", "0:a:0",
             "-c:a", "pcm_s16le", str(tmp)]))

    def _kept(self, job_id: str, key: str, write: Callable[[Path], object]) -> Path:
        """The slice named `key` in the rip's folder, written by `write` (to the path it's given) if it isn't
        there yet."""
        if not job_id or not all(c.isalnum() or c == "-" for c in job_id):     # as JobManager.folder checks
            raise KeyError(job_id)
        folder = paths.previews() / job_id
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{key}.wav"
        # Switching back and forth between Original, Cleaned and Removed can ask for a slice again while
        # it's still being made: the second request waits for the first instead of writing the same file.
        with self.lock:
            making = self.making.setdefault(key, threading.Lock())
        try:
            with making:
                try:
                    os.utime(dest)          # played again: it's as new as one just made
                except FileNotFoundError:
                    tmp = folder / f".{key}.{secrets.token_hex(4)}.tmp.wav"
                    try:
                        write(tmp)
                        tmp.replace(dest)
                    finally:
                        tmp.unlink(missing_ok=True)
                    self._trim(dest)
        finally:
            with self.lock:
                self.making.pop(key, None)
        return dest

    def _trim(self, new: Path) -> None:
        """Past the limit, the slices played longest ago go, across every rip, until it's met (never `new`)."""
        kept = []
        for p in paths.previews().glob("*/*.wav"):
            if p.name.startswith("."):          # one being written
                continue
            try:
                st = p.stat()
            except FileNotFoundError:           # gone meanwhile (its rip deleted, or trimmed by another request)
                continue
            kept.append((st.st_mtime_ns, st.st_size, p))
        total = sum(size for _, size, _ in kept)
        for _, size, p in sorted(kept):
            if total <= self.limit:
                break
            if p != new:
                p.unlink(missing_ok=True)
                total -= size
