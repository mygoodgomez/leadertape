"""What's worked out from a recording once and kept: its checksum, which names its cache's folder, and its samples'
(both kept in memory, for this process); and in that folder, its analysis copy, its waveform's peaks and its level scan. The checksum, and the
copy with its peaks, are made by one thread at a time (`one_at_a_time`): another that asks meanwhile waits, then finds
them made.
"""

import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .. import inputs, paths
from ..sound import audio, levels

PEAKS_PER_SECOND = 100

_checksums: dict[tuple[Path, int, int], str] = {}     # (recording, size, mtime) → its checksum, in this process
_samples: dict[str, str | None] = {}                  # a recording's checksum → its samples', in this process
_busy: dict[Path, threading.Lock] = {}                 # a recording or analysis copy being read or made → its lock
_busy_lock = threading.Lock()


@contextmanager
def one_at_a_time(key: Path) -> Iterator[None]:
    """Only one thread at a time works on `key`: the others wait, then find its result made."""
    with _busy_lock:
        lock = _busy.setdefault(key, threading.Lock())
    with lock:
        yield


def recording_checksum(src: Path) -> str:
    """The recording's sha256, which names its cache. Read once while it stays the same size and age, so asking
    for its waveform before Find tracks, and Find tracks after, don't each read the whole file."""
    src = src.resolve()
    with one_at_a_time(src):
        st = src.stat()
        key = (src, st.st_size, st.st_mtime_ns)
        if key not in _checksums:
            _checksums[key] = inputs.sha256(src)
        return _checksums[key]


def samples_checksum(src: Path) -> str | None:
    """The checksum of the recording's samples (audio.samples_checksum), read once. None: it has none to go by, or it
    couldn't be read this time (it went meanwhile), so that isn't kept."""
    file = recording_checksum(src)
    with one_at_a_time(src.resolve()):
        if file not in _samples and (samples := audio.samples_checksum(src)):
            _samples[file] = samples
        return _samples.get(file)


def save_whole(path: Path, write) -> None:
    """`write(f)` into a file that becomes `path` only once it's all written: a reader never finds half a file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as f:
        tmp = Path(f.name)
        try:
            write(f)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def save_array(path: Path, x: np.ndarray) -> None:
    """np.save, all at once (see save_whole)."""
    save_whole(path, lambda f: np.save(f, x))


def analysis_copy(src: Path, cache: Path, start: float, refresh: bool = False,
                  peaks_only: bool = False, turned: bool = False) -> tuple[np.ndarray | None, Path, Path]:
    """The recording's analysis copy (mono, ANALYSIS_SR, from `start`) and its waveform's peaks, made from it,
    kept in its `cache`: (the copy, its file, the peaks' file). Made once, one at a time, so the waveform asked
    for before Find tracks is the one Find tracks keeps, and isn't made twice. `peaks_only`: the copy isn't
    wanted (None), only the peaks' file, made if it isn't there. `turned`: with the right channel turned upside down,
    for a recording with one wired the wrong way round."""
    env_path, peaks_file = paths.analysis_files(cache, start, turned)
    with one_at_a_time(env_path):
        if peaks_only and peaks_file.exists() and not refresh:
            return None, env_path, peaks_file
        if env_path.exists() and not refresh:
            x = np.load(env_path)
        else:
            x = audio.decode_mono(src, start=start, turned=turned)
            save_array(env_path, x)
        if not peaks_file.exists() or refresh:
            save_array(peaks_file, waveform_peaks(x))
    return x, env_path, peaks_file


def recording_peaks(src: Path, start: float = 0.0) -> Path:
    """The file of the waveform's peaks of a recording whose tracks aren't found yet: the ones `analyse` keeps,
    made by it the same way and kept in the same place, so the waveform doesn't change when the tracks are found
    and Find tracks doesn't make them again. Made on the first ask, which for a long recording takes a while."""
    cache = paths.cache_folder(recording_checksum(src))
    cache.mkdir(parents=True, exist_ok=True)
    return analysis_copy(src.resolve(), cache, start, peaks_only=True)[2]


def waveform_peaks(x: np.ndarray, sr: int = audio.ANALYSIS_SR) -> np.ndarray:
    """(n, 2) float16 min and max per 1/PEAKS_PER_SECOND s, for drawing the waveform."""
    hop = sr // PEAKS_PER_SECOND
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    return np.stack([frames.min(axis=1), frames.max(axis=1)], axis=1).astype(np.float16)


def recording_scan(src: Path, info: dict, cache: Path, refresh: bool = False) -> levels.Levels:
    """The recording's level scan (`levels.scan`), kept in its `cache` (or kept there already, as the recorder
    keeps a take's)."""
    path = cache / "levels.npz"
    lv = levels.Levels.load(path) if path.exists() and not refresh else None
    if lv is None:
        lv = levels.scan(src, info["sample_rate"], info["channels"])
        lv.save(path)
    return lv
