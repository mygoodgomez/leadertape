"""What clips.py and find.py share: the session file, reading a recording, level matching, and the render helpers
that run each variant with its own worktree's Python.

Nothing here imports Leadertape. The code that cleans comes only from each variant's own Python (render.py, run
with it), so main's variant is main's code and a branch's is the branch's, whichever checkout runs these tools.
"""

import json
import math
import os
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RENDER = HERE / "render.py"


class ListenError(Exception):
    """Something wrong with a session or a variant, said plainly."""


# --- the session file ---------------------------------------------------------------------------------

@dataclass
class Variant:
    name: str
    kind: str                           # original | cleanup | custom
    python: Path | None = None          # a worktree's .venv/bin/python
    spec: dict | str | None = None      # cleanup: a CleanSpec's fields, or a preset's name
    call: str | None = None             # custom: "module:function"
    options: dict = field(default_factory=dict)
    removed: bool | None = None         # also render what it took out (None: as the session says)

    def describe(self) -> dict:
        d = {"name": self.name, "kind": self.kind}
        if self.python:
            d["python"] = str(self.python)
        if self.spec is not None:
            d["spec"] = self.spec
        if self.call:
            d["call"] = self.call
            d["options"] = self.options
        return d


@dataclass
class Recording:
    key: str
    path: Path
    gap: tuple[float, float] | None = None     # surface noise for dehiss to learn from (s), if any


@dataclass
class Window:
    recording: Recording
    start: float
    end: float
    label: str = ""
    note: str = ""


@dataclass
class Session:
    path: Path | None
    title: str
    out: Path | None
    blind: bool
    removed: bool
    level_match: bool
    recordings: dict[str, Recording]
    windows: list[Window]
    variants: list[Variant]

    def variant(self, name: str) -> Variant:
        for v in self.variants:
            if v.name == name:
                return v
        raise ListenError(f"No variant named {name!r}: the session has {', '.join(v.name for v in self.variants)}.")

    def recording(self, ref: str | None) -> Recording:
        return find_recording(self.recordings, ref, self.path.parent if self.path else Path.cwd())


SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")


def parse_variant(v, base: Path | None = None) -> Variant:
    if v == "original" or (isinstance(v, dict) and v.get("name") == "original"):
        if isinstance(v, dict) and (v.get("python") or v.get("spec") or v.get("call")):
            raise ListenError("The variant named \"original\" is the recording as it is: it takes no python, spec or call.")
        return Variant("original", "original")
    if not isinstance(v, dict):
        raise ListenError(f"A variant is \"original\" or an object with a name and a python, not {v!r}.")
    name = v.get("name")
    if not name or not isinstance(name, str) or not set(name) <= SAFE:
        raise ListenError(f"A variant needs a name of letters, digits, '-', '_' or '.': {v!r}.")
    if not v.get("python"):
        raise ListenError(f"Variant {name!r} needs \"python\": a worktree's .venv/bin/python.")
    base = base or Path.cwd()
    python = resolve(v["python"], base)
    if ("spec" in v) == ("call" in v):
        raise ListenError(f"Variant {name!r} needs either \"spec\" (a cleanup) or \"call\" (module:function), not both.")
    if "spec" in v:
        if not isinstance(v["spec"], (str, dict)):
            raise ListenError(f"Variant {name!r}: \"spec\" is a preset's name or a CleanSpec's fields.")
        return Variant(name, "cleanup", python, spec=v["spec"], removed=v.get("removed"))
    if ":" not in v["call"]:
        raise ListenError(f"Variant {name!r}: \"call\" is \"module:function\" or \"/path/to/file.py:function\".")
    call = v["call"]
    module, function = call.rsplit(":", 1)
    if module.endswith(".py"):
        call = f"{resolve(module, base)}:{function}"
    return Variant(name, "custom", python, call=call, options=dict(v.get("options") or {}), removed=v.get("removed"))


def parse_recordings(raw, base: Path) -> dict[str, Recording]:
    """`raw` is a path, a list of paths, or {key: path or {"path", "gap"}}."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        raw = [raw]
    if isinstance(raw, list):
        raw = {str(i): r for i, r in enumerate(raw, 1)}
    out = {}
    for key, r in raw.items():
        r = {"path": r} if isinstance(r, str) else r
        gap = tuple(float(t) for t in r["gap"]) if r.get("gap") else None
        out[key] = Recording(key, resolve(r["path"], base), gap)
    return out


def resolve(p: str, base: Path) -> Path:
    """p, relative to `base` unless absolute. Links aren't followed: a venv's python is a link, and must stay one."""
    path = Path(p).expanduser()
    return Path(os.path.normpath(path if path.is_absolute() else base / path))


def find_recording(recordings: dict[str, Recording], ref: str | None, base: Path) -> Recording:
    if ref is None:
        if len(recordings) == 1:
            return next(iter(recordings.values()))
        raise ListenError("Say which recording: the session has more than one.")
    if ref in recordings:
        return recordings[ref]
    path = resolve(ref, base)
    for r in recordings.values():
        if r.path == path:
            return r
    rec = Recording(path.name, path)
    recordings[path.name] = rec
    return rec


def load_session(path: Path) -> Session:
    path = Path(path).expanduser().resolve()
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise ListenError(f"Couldn't read the session {path}: {e}") from None
    return parse_session(raw, path)


def parse_session(raw: dict, path: Path | None = None) -> Session:
    base = path.parent if path else Path.cwd()
    recordings = parse_recordings(raw.get("recordings"), base)
    variants = [parse_variant(v, base) for v in raw.get("variants", [])]
    if not any(v.kind == "original" for v in variants):
        variants.insert(0, Variant("original", "original"))          # the reference everything is matched to
    names = [v.name for v in variants]
    if len(set(names)) != len(names):
        raise ListenError(f"Variant names must differ: {names}.")
    windows = []
    for w in raw.get("windows", []):
        rec = find_recording(recordings, w.get("recording"), base)
        start, end = float(w["start"]), float(w["end"])
        if not 0 <= start < end:
            raise ListenError(f"A window runs from its start to a later end: {w}.")
        windows.append(Window(rec, start, end, w.get("label", ""), w.get("note", "")))
    return Session(path=path, title=raw.get("title", path.stem if path else "Listening"),
                   out=resolve(raw["out"], base) if raw.get("out") else None,
                   blind=bool(raw.get("blind", False)), removed=bool(raw.get("removed", False)),
                   level_match=bool(raw.get("level_match", True)),
                   recordings=recordings, windows=windows, variants=variants)


# --- reading a recording ------------------------------------------------------------------------------

def probe(path: Path) -> dict:
    proc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "stream=sample_rate,channels:format=duration", "-of", "json", str(path)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise ListenError(f"ffprobe couldn't read {path}: {proc.stderr.strip()[-300:]}")
    data = json.loads(proc.stdout)
    s = data["streams"][0]
    return {"sample_rate": int(s["sample_rate"]), "channels": int(s["channels"]),
            "duration": float(data["format"]["duration"])}


def read_frames(path: Path, s0: int, s1: int, info: dict) -> np.ndarray:
    """Samples s0..s1 of a file as float32, shape (channels, s1 - s0), zeros past its end. (ffmpeg's seek to
    s0 / rate, written to the microsecond, lands on sample s0 exactly: checked at 48 kHz.)"""
    sr, ch = info["sample_rate"], info["channels"]
    n = s1 - s0
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{s0 / sr:.6f}",
                           "-t", f"{n / sr + 0.05:.6f}", "-i", str(path), "-ac", str(ch), "-ar", str(sr),
                           "-f", "f32le", "-"], capture_output=True)
    if proc.returncode != 0:
        raise ListenError(f"ffmpeg couldn't read {path.name}: {proc.stderr.decode(errors='replace')[-300:]}")
    x = np.frombuffer(proc.stdout, dtype=np.float32)
    x = x[: len(x) // ch * ch].reshape(-1, ch).T
    return fit(x, n)


def fit(x: np.ndarray, n: int) -> np.ndarray:
    """x cut or padded with silence to n frames."""
    if x.shape[1] >= n:
        return np.ascontiguousarray(x[:, :n])
    return np.concatenate([x, np.zeros((x.shape[0], n - x.shape[1]), dtype=x.dtype)], axis=1)


def write_wav(path: Path, x: np.ndarray, sr: int) -> None:
    """A 24-bit PCM WAV, which every browser's Web Audio decodes. x is (channels, n), full scale ±1."""
    import wave
    pcm = np.clip(np.round(x.T.astype(np.float64) * 8388607), -8388608, 8388607).astype("<i4")
    raw = pcm.reshape(-1, 1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[0])
        w.setsampwidth(3)
        w.setframerate(sr)
        w.writeframes(raw)


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """A WAV written by write_wav, as float64 (channels, n) and its rate."""
    import wave
    with wave.open(str(path), "rb") as w:
        ch, sr, width, n = w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()
        raw = np.frombuffer(w.readframes(n), dtype=np.uint8)
    assert width == 3
    b = raw.reshape(-1, 3).astype(np.int32)
    v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v)
    return (v.reshape(-1, ch).T / 8388607.0), sr


# --- level matching -----------------------------------------------------------------------------------
#
# Each variant of a window is turned up or down to the original's integrated loudness (ITU-R BS.1770: K-weighted,
# gated), measured over the window. K-weighting hears roughly as an ear does: a change in the deep bass (derumble,
# mono bass) or the top octave hardly moves it, so it doesn't shift the match, where plain RMS is ruled by the bass
# and would. The gates leave out the quiet moments, so a window's silence doesn't count. Windows under 0.4 s (one
# gating block) fall back to K-weighted RMS.

def k_weighting(sr: int):
    """BS.1770's two filters, a high shelf (+4 dB above about 1.7 kHz) and a high-pass (about 38 Hz), at any rate,
    as second-order sections: redesigned from the filters' own parameters by the bilinear transform, which gives the
    standard's coefficients at 48 kHz."""
    f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / sr)
    vh = 10 ** (g / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
             1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / sr)
    a0 = 1 + k / q + k * k
    highpass = [1.0, -2.0, 1.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    return np.array([shelf, highpass])


SILENT = -120.0


def loudness(x: np.ndarray, sr: int) -> float:
    """Integrated loudness (LUFS) of x, shape (channels, n): BS.1770-4, with every channel weighted 1 (as for
    left and right)."""
    from scipy.signal import sosfilt
    if x.shape[1] == 0:
        return SILENT
    z = sosfilt(k_weighting(sr), x.astype(np.float64), axis=1) ** 2
    block, hop = int(0.4 * sr), int(0.1 * sr)
    if z.shape[1] < block:
        p = float(z.mean(axis=1).sum())
        return -0.691 + 10 * math.log10(p) if p > 0 else SILENT
    c = np.concatenate([np.zeros((z.shape[0], 1)), np.cumsum(z, axis=1)], axis=1)
    starts = np.arange(0, z.shape[1] - block + 1, hop)
    power = ((c[:, starts + block] - c[:, starts]) / block).sum(axis=0)
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(power)
    kept = power[lk > -70]
    if not len(kept):
        return SILENT
    relative = -0.691 + 10 * math.log10(kept.mean()) - 10
    kept = power[(lk > -70) & (lk > relative)]
    return -0.691 + 10 * math.log10(kept.mean())


def match_gain(reference_lufs: float, lufs: float) -> float:
    """The gain (dB) that brings a variant measured at `lufs` to the reference's loudness: 0 if either is silent."""
    if reference_lufs <= SILENT or lufs <= SILENT:
        return 0.0
    return reference_lufs - lufs


def peak_db(x: np.ndarray) -> float:
    p = float(np.abs(x).max()) if x.size else 0.0
    return 20 * math.log10(p) if p > 0 else SILENT


CEILING_DB = -0.1        # the loudest sample of any clip of a window, after matching; all of them come down together


# --- the render helpers -------------------------------------------------------------------------------

def worktree_of(python: Path) -> Path | None:
    """The worktree a .venv/bin/python belongs to, if it's laid out that way."""
    p = python.absolute()
    return p.parents[2] if len(p.parents) > 2 and p.parent.name == "bin" and p.parents[1].name.startswith(".venv") else None


def git_state(folder: Path) -> str | None:
    """The commit checked out in `folder`, and "+changes" if anything's changed since."""
    head = subprocess.run(["git", "-C", str(folder), "rev-parse", "--short=10", "HEAD"], capture_output=True, text=True)
    if head.returncode != 0:
        return None
    dirty = subprocess.run(["git", "-C", str(folder), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return head.stdout.strip() + ("+changes" if dirty else "")


def inside_repo(folder: Path) -> Path | None:
    """The git work tree `folder` is in, if any (the nearest existing folder decides)."""
    f = folder.absolute()
    while not f.exists():
        f = f.parent
    proc = subprocess.run(["git", "-C", str(f), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(proc.stdout.strip()) if proc.returncode == 0 else None


class Helper:
    """render.py running with one variant's Python, kept open for all its requests: a JSON line each way."""

    def __init__(self, variant: Variant, work: Path):
        self.variant, self.work = variant, work
        if not variant.python.exists():
            raise ListenError(f"Variant {variant.name!r}: there's no {variant.python}. Make the worktree's venv first "
                              "(README, \"Setting up\").")
        self.proc = subprocess.Popen([str(variant.python), "-I", str(RENDER)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1)
        hello = self._read()
        self.leadertape = Path(hello["leadertape"])
        self.worktree = worktree_of(variant.python)
        if self.worktree and not self.leadertape.is_relative_to(self.worktree.resolve()):
            self.close()
            raise ListenError(f"Variant {variant.name!r}: {variant.python} imports Leadertape from {self.leadertape}, "
                              f"not from its own worktree {self.worktree}. Reinstall it there: "
                              f"{variant.python} -m pip install -e '{self.worktree}[dev]'.")
        self.commit = git_state(self.leadertape)

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        if not line:
            code = self.proc.wait()
            raise ListenError(f"Variant {self.variant.name!r}: its render helper stopped (exit {code}); "
                              "what it said is above.")
        return json.loads(line)

    def render(self, rec: Recording, s0: int, s1: int, info: dict) -> tuple[np.ndarray, dict]:
        """Samples s0..s1 of the recording through this variant: float32 (channels, s1 - s0), and what the
        helper said (its chain's description, clicks repaired, how long it took, and any shortfall)."""
        out = self.work / f"{uuid.uuid4().hex}.npy"
        req = {"recording": str(rec.path), "start_sample": s0, "end_sample": s1, "kind": self.variant.kind,
               "sample_rate": info["sample_rate"], "channels": info["channels"], "out": str(out)}
        if self.variant.kind == "cleanup":
            req.update(spec=self.variant.spec, gap=list(rec.gap) if rec.gap else None)
        else:
            req.update(call=self.variant.call, options=self.variant.options)
        t = time.monotonic()
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        resp = self._read()
        resp["seconds"] = round(time.monotonic() - t, 2)
        if not resp.get("ok"):
            raise ListenError(f"Variant {self.variant.name!r} couldn't render {rec.path.name} "
                              f"{s0 / info['sample_rate']:.2f}–{s1 / info['sample_rate']:.2f} s: {resp.get('error')}\n"
                              f"{resp.get('trace', '')}")
        try:
            y = np.load(out)
        finally:
            out.unlink(missing_ok=True)
        n = s1 - s0
        if y.shape[0] != info["channels"]:
            raise ListenError(f"Variant {self.variant.name!r} gave {y.shape[0]} channels, not {info['channels']}.")
        if y.shape[1] != n:
            resp["length_off_by"] = int(y.shape[1] - n)      # cut or padded to the window: said in the manifest
        return fit(y, n), resp

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Renderer:
    """Gives any variant of any stretch: the original read here, the rest by their helpers (started as needed)."""

    def __init__(self, work: Path):
        self.work = work
        self.helpers: dict[str, Helper] = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for h in self.helpers.values():
            h.close()

    def helper(self, v: Variant) -> Helper:
        if v.name not in self.helpers:
            self.helpers[v.name] = Helper(v, self.work)
        return self.helpers[v.name]

    def render(self, v: Variant, rec: Recording, s0: int, s1: int, info: dict) -> tuple[np.ndarray, dict]:
        if v.kind == "original":
            return read_frames(rec.path, s0, s1, info), {"ok": True}
        return self.helper(v).render(rec, s0, s1, info)

    def source(self, v: Variant) -> dict:
        """Where a variant's code came from, for the manifest."""
        d = v.describe()
        h = self.helpers.get(v.name)
        if h:
            d["leadertape"] = str(h.leadertape)
            d["commit"] = h.commit
        return d
