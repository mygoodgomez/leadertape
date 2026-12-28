"""The listening slices the page plays, kept so each is made once."""

import dataclasses
import json
import os
import secrets
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from .. import LeadertapeError, inputs, paths
from ..rip.plan import Plan
from ..rip.sources import of_files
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
        # (Which recordings it's of, too: with another one in front, the same times are of something else.)
        of = [[s.checksum, s.at] for s in plan.sources if s.at < end and s.at + s.length > start] if len(plan.recordings) > 1 else []
        gkey = (job_id, i, round(seg.cut_start, 3), round(seg.cut_end, 3), repr(plan.options.loud), plan.options.output.level, repr(of))
        with self.lock:
            gain = self.gains.get(gkey)
        if gain is None:
            gain = preview.planned_gain(plan, i)
            with self.lock:
                self.gains[gkey] = gain
        # The wow's correction, for Cleaned: made again when it's switched on or off.
        warp = preview.time_map(plan, start) if variant == "cleaned" else None
        cleaned = [[clean.asked(plan.fix_stages(s), by.stages), by.gap, by.noise and dataclasses.asdict(by.noise)]
                   for s in plan.sources for by in [plan.cleaning_of(s)]]
        key = inputs.sha256_text(json.dumps([start, end, variant, cleaned, gain, clean.clicks.VERSION, clean.hiss.VERSION,
                                             [clean.clicks.MARK_VERSION, *map(dataclasses.asdict, plan.marked())], of]
                                            + ([dataclasses.asdict(warp.wow)] if warp else [])))
        return self._kept(job_id, key, lambda tmp: preview.preview(plan, start, end, variant, tmp, gain=gain))

    def recording(self, job_id: str, files: list[Path], start: float, end: float) -> Path:
        """start..end (s) of a recording as it is, as a 16-bit WAV: one whose tracks aren't ID'd yet, or that isn't on the
        review's timeline. Or of several, one after another, as they will be on it."""
        from ..rip.sound_code import preview
        start, end = round(max(0.0, start), 3), round(end, 3)
        if not 0 < end - start <= preview.MAX_SECONDS:
            raise LeadertapeError(f"A stretch to play must be between 0 and {preview.MAX_SECONDS:g} s long.")
        of = [[f.name, stat.st_size, stat.st_mtime_ns] for f in files for stat in [f.stat()]]
        key = inputs.sha256_text(json.dumps(["recording", *of, start, end]))

        def cut(src: Path, a: float, b: float, to: Path) -> None:
            audio.run_ffmpeg(["-v", "error", "-y", "-ss", f"{a:.6f}", "-to", f"{b:.6f}", "-i", str(src), "-map", "0:a:0",
                              "-c:a", "pcm_s16le", str(to)])

        def make(tmp: Path) -> None:
            if len(files) == 1:
                return cut(files[0], start, end, tmp)
            with tempfile.TemporaryDirectory(prefix="leadertape-preview-") as folder:
                preview.over_the_join(of_files(files), start, end, Path(folder), tmp,
                                      lambda s, a, b, part: cut(s.path, a - s.at, b - s.at, part))
        return self._kept(job_id, key, make)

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
