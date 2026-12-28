"""What ffmpeg does for Leadertape: reading a recording, measuring a file's peak and loudness, and encoding."""

import functools
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .. import LeadertapeError, events

if TYPE_CHECKING:
    import numpy as np

ANALYSIS_SR = 8000          # analysis copy: mono, 8 kHz
PEAK_TARGET_DB = -1.0       # loudest sample in each file, at the level "peak"
AS_RECORDED_MAX_DB = -0.1   # at the level "as recorded", a track the EQ or cleanup takes louder than this is turned down to it
SILENCE_DB = -180.0
FLOAT_WAV = ["-c:a", "pcm_f32le", "-rf64", "auto"]       # what's written on the way to a file: over 4 GB too


@dataclass(frozen=True)
class Format:
    """A kind of file `encode` makes (output.FORMATS has them all)."""
    key: str             # as the settings and --format name it
    name: str            # for people: "AIFF"
    plural: str          # "Make AIFFs"
    ext: str
    codec: str           # ffmpeg's encoder; a lossless one at {bits}
    mime: str
    lossless: bool = True


@functools.cache
def resampler() -> str:
    """aresample's engine and its settings: soxr where ffmpeg has it, else ffmpeg's own (Homebrew's ffmpeg has
    no soxr), with a filter four times its default length, for a steeper cut at the new rate's top."""
    try:
        conf = subprocess.run(["ffmpeg", "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        conf = ""
    return "resampler=soxr:precision=28" if "--enable-libsoxr" in conf else "resampler=swr:filter_size=128"


def run_ffmpeg(args: list[str], cwd: Path | None = None, input: bytes | None = None,
               length: float | None = None) -> subprocess.CompletedProcess:
    """Run ffmpeg (text output). `input` is raw bytes for `-i pipe:0`. Given the `length` (s) of what it writes,
    it says how far through that it is as it goes (events.progress), if anyone is following."""
    cmd = ["ffmpeg", "-hide_banner", *([] if input is not None else ["-nostdin"]), *args]
    tick = said = None
    if length and events.following():
        fd, name = tempfile.mkstemp(prefix="Leadertape-", suffix=".progress")
        os.close(fd)
        said = Path(name)
        cmd[2:2] = ["-progress", str(said)]       # key=value lines, every half second: out_time_us is how far

        def tick() -> None:
            times = OUT_TIME.findall(said.read_text(errors="replace"))
            if times:
                events.progress(int(times[-1]) / 1e6 / length)
    try:
        proc = events.run(cmd, cwd=cwd, input=input, text=input is None, tick=tick)
    except FileNotFoundError as e:
        raise LeadertapeError("ffmpeg isn't installed (brew install ffmpeg).") from e
    finally:
        if said:
            said.unlink(missing_ok=True)
    if input is not None:
        proc.stdout, proc.stderr = (b.decode(errors="replace") if b else "" for b in (proc.stdout, proc.stderr))
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
    return proc


OUT_TIME = re.compile(r"^out_time_us=(\d+)", re.M)


def probe(path: Path) -> dict:
    proc = subprocess.run(
        # The first audio stream: an MP3 or FLAC can also carry its cover art as a picture stream.
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample:format=duration", "-of", "default=nw=1", str(path)],
        capture_output=True, text=True,
    )
    info = dict(line.split("=", 1) for line in proc.stdout.split() if "=" in line)
    # Bit depth: FLAC gives it only as the raw one, WAV only as bits per sample; a lossy file has none.
    depths = [int(v) for v in (info.get("bits_per_raw_sample"), info.get("bits_per_sample")) if v and v.isdigit()]
    return {"sample_rate": int(info["sample_rate"]), "channels": int(info["channels"]),
            "duration": float(info["duration"]), "bits": next((d for d in depths if d > 0), None),
            "codec": info.get("codec_name", "")}


def decode_mono(path: Path, start: float = 0.0, duration: float | None = None, sr: int = ANALYSIS_SR,
                turned: bool = False) -> "np.ndarray":
    """Mono float32 at `sr` (ANALYSIS_SR unless asked), from `start` seconds on: both channels added together. `turned`:
    with the right one turned upside down, for a recording with one wired the wrong way round, whose bass would cancel."""
    import numpy as np          # (here alone: the rest of this is ffmpeg's, and is used without it)

    args = ["-v", "error", "-ss", f"{start:.3f}"]
    if duration is not None:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", str(path)]
    if turned:
        args += ["-af", "aformat=sample_fmts=flt,pan=mono|c0=0.70710678*c0-0.70710678*c1"]    # (as loud as -ac 1 has them)
    args += ["-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    try:
        proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True)
    except FileNotFoundError as e:
        raise LeadertapeError("ffmpeg isn't installed (brew install ffmpeg).") from e
    if proc.returncode != 0:
        raise LeadertapeError(f"ffmpeg couldn't decode {path.name}: {proc.stderr.decode(errors='replace')[-800:]}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def peak_db(path: Path, start: float | None = None, end: float | None = None) -> float:
    args = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    # (-vn: with nothing to write, ffmpeg would decode a video or a cover in the file too, and stop if it can't.)
    proc = run_ffmpeg([*args, "-i", str(path), "-vn", "-af",
                       "astats=measure_perchannel=none:measure_overall=Peak_level", "-f", "null", "-"])
    m = re.findall(r"Peak level dB:\s*(-?[\d.]+|-inf)", proc.stderr)
    if not m:
        raise LeadertapeError(f"Couldn't measure the level of {path.name}.")
    return float(m[-1]) if m[-1] != "-inf" else SILENCE_DB


def loudness(path: Path, start: float | None = None, end: float | None = None) -> tuple[float, float]:
    """(integrated loudness in LUFS, true peak in dBTP), by EBU R128 with 4x oversampled peaks."""
    args = ["-v", "info", "-nostats"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    proc = run_ffmpeg([*args, "-i", str(path), "-vn", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"])
    summary = proc.stderr[proc.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s*(-?[\d.]+|-inf|nan) LUFS", summary)
    tp = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+|-inf) dBFS", summary)
    if not i or not tp:
        raise LeadertapeError(f"Couldn't measure the loudness of {path.name}.")
    to_f = lambda v: SILENCE_DB if v in ("-inf", "nan") else float(v)
    return to_f(i.group(1)), to_f(tp.group(1))


def fixed_point(info: dict) -> bool:
    """Whether a file (as `probe` reads it) holds whole-number samples, as PCM, FLAC and ALAC do, which can't
    go over full scale: not floating point, and not lossy (decoded, an MP3 can)."""
    return info.get("bits") is not None and not info.get("codec", "").startswith("pcm_f")


# The checksum of a recording's samples: the MD5 of them as whole numbers of the file's own bit depth, low byte first,
# the channels side by side. It's the number a FLAC keeps of its samples in its header, so a recording converted from WAV or
# AIFF to FLAC (or ALAC), or back, has the same one, though it's another file.

def flac_checksum(path: Path) -> str | None:
    """What a FLAC's header says its samples' checksum is, or None: it isn't a FLAC, or doesn't say (one whose encoder
    was stopped)."""
    with path.open("rb") as f:
        head = f.read(42)                 # "fLaC", then its first block: 4 bytes of what it is, and 34 of it
    if len(head) < 42 or head[:4] != b"fLaC" or head[4] & 0x7F != 0 or not any(head[26:]):
        return None
    return head[26:].hex()


def decoded_checksum(path: Path, bits: int) -> str:
    """The checksum of the samples `path` decodes to, `bits` each: all of it is read."""
    said = run_ffmpeg(["-v", "error", "-i", str(path), "-map", "0:a:0", "-c:a",
                       "pcm_s16le" if bits == 16 else "pcm_s32le" if bits == 32 else "pcm_s24le", "-f", "md5", "-"]).stdout
    return said.strip().removeprefix("MD5=")


def samples_checksum(path: Path) -> str | None:
    """The checksum of a recording's samples: from its header, for a FLAC; else the whole file is read. None for one
    with no whole-number samples to go by (an MP3, or floating point), or that can't be read."""
    try:
        info = probe(path)
        if not fixed_point(info) or info["bits"] not in (16, 24, 32):
            return None
        return (flac_checksum(path) if info["codec"] == "flac" else None) or decoded_checksum(path, info["bits"])
    except (KeyError, ValueError, LeadertapeError):
        return None


MP3_RATES = (32000, 44100, 48000)   # the sample rates of an MPEG-1 Layer III file: the only ones that take 320 kbps


def mp3_rate(sample_rate: int) -> int:
    """The rate to make the MP3s at: the recording's, if an MP3 can have it; else 44.1 kHz for its multiples
    (88.2 and 176.4 kHz, and 22.05 kHz, which as an MP3 is limited to 160 kbps), and 48 kHz for the rest (96 and
    192 kHz). Going down by a whole factor keeps everything a 320 kbps MP3 can hold."""
    if sample_rate in MP3_RATES:
        return sample_rate
    return 44100 if sample_rate % 11025 == 0 else 48000


def encode(src: Path, dest: Path, fmt: Format, *, sample_rate: int, start: float | None = None,
           end: float | None = None, bits: int = 24, mp3: str = "320", gain_db: float = 0.0, fade_in: float = 0.0,
           fade_out: float = 0.0, duration: float | None = None, metadata: dict[str, str] | None = None,
           samples: tuple[int, int, int] | None = None) -> None:
    """Encode `src` (or its `start`..`end`, in seconds, or `samples`: the first, the one after the last, and the rate
    they're counted at, for a cut that's to be on a sample) to `dest` as `fmt` at `sample_rate`, turned up or down
    by `gain_db` and resampled (`resampler`) if that isn't src's rate. `fade_in` / `fade_out` fade the lead and
    tail around the music (the silence or groove noise kept before and after it) along a cubic curve, so the
    file doesn't start or stop on a jump in the noise; `duration` is the encoded stretch's length. A gain of 0
    leaves every sample between the fades as it was.
    A lossless file is `bits` deep: 16-bit is dithered (TPDF), as everything before it is floating point; 24-bit
    needs none, as the record's own noise is far above its last bit. An MP3 is 320, 256 or 192 kbps, or V0. `metadata`
    (ffmpeg's names) is written as the format's own tags, for a WAV its RIFF INFO; `tagging` writes the rest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    span = [*(["-ss", f"{start:.6f}"] if start is not None else []), *(["-to", f"{end:.6f}"] if end is not None else [])]
    filters = []
    if samples:
        span = _around(*samples)
        filters.append(_cut(*samples))
    if gain_db:
        filters.append(f"volume={gain_db:.4f}dB:precision=float")
    filters += _fades(fade_in, fade_out, duration)
    rate = f"osr={sample_rate}:{resampler()}"
    if fmt.lossless:
        sample_fmt = "s16" if bits == 16 else "s32"
        filters.append(f"aresample={rate}:osf={sample_fmt}" + (":dither_method=triangular" if bits == 16 else ""))
        codec = ["-c:a", fmt.codec.format(bits=bits), "-bits_per_raw_sample", str(bits)]
    else:
        filters.append(f"aresample={rate}")
        codec = ["-c:a", fmt.codec, *(["-q:a", "0"] if mp3 == "v0" else ["-b:a", f"{mp3}k"]), "-id3v2_version", "3"]
    tags = [arg for k, v in (metadata or {}).items() if v for arg in ("-metadata", f"{k}={v}")]
    run_ffmpeg(["-v", "error", "-y", *span, "-i", str(src), "-map_metadata", "-1", "-map", "0:a:0",
                "-af", ",".join(filters), *codec, "-fflags", "+bitexact", *tags, str(dest)], length=duration)
    if fmt.key == "wav":
        plain_wav_header(dest)


def _around(first: int, end: int, rate: int) -> list[str]:
    """Reading a file from one sample up to another: from a whole second, which ffmpeg starts on exactly, for `_cut` to cut
    it from there."""
    s = first // rate
    return ["-ss", str(s), "-t", str(-(-end // rate) - s + 1)]


def _cut(first: int, end: int, rate: int) -> str:
    """The filter that cuts what `_around` reads to the samples asked for."""
    s = first // rate
    return f"atrim=start_sample={first - s * rate}:end_sample={end - s * rate},asetpts=N/SR/TB"


def join(pieces: list[tuple[Path, int, int]], dest: Path, info: dict) -> None:
    """Stretches of files (each its path, its first sample, and the one after its last), one straight after another, as a
    32-bit float WAV, all at the rate and with the channels that `info` says. Two that are side by side in the same file are
    read as one."""
    rate, layout = info["sample_rate"], {1: "mono", 2: "stereo"}.get(info["channels"])
    whole: list[tuple[Path, int, int]] = []
    for path, a, b in pieces:
        if whole and whole[-1][0] == path and whole[-1][2] == a:
            whole[-1] = (path, whole[-1][1], b)
        else:
            whole.append((path, a, b))
    args, chains = [], []
    for n, (path, a, b) in enumerate(whole):
        args += [*_around(a, b, rate), "-i", str(path)]
        chains.append(f"[{n}:a:0]" + _cut(a, b, rate) + ",aformat=sample_fmts=flt" + (f":channel_layouts={layout}" if layout else "")
                      + f"[p{n}]")
    chains.append("".join([f"[p{n}]" for n in range(len(whole))]) + f"concat=n={len(whole)}:v=0:a=1[out]")
    run_ffmpeg(["-v", "error", "-y", *args, "-filter_complex", ";".join(chains), "-map", "[out]", *FLOAT_WAV, str(dest)],
               length=sum(b - a for _, a, b in whole) / rate)


def end_to_end(sounds: list[tuple[Path, float, float, float]], dest: Path, info: dict) -> None:
    """Whole files one after another, as a 32-bit float WAV: each its path, its length (s), and how long it fades in and out."""
    chains = []
    for n, (_, length, fade_in, fade_out) in enumerate(sounds):
        chains.append(f"[{n}:a:0]" + ",".join(["aformat=sample_fmts=flt", *_fades(fade_in, fade_out, length)]) + f"[s{n}]")
    chains.append("".join([f"[s{n}]" for n in range(len(sounds))]) + f"concat=n={len(sounds)}:v=0:a=1[out]")
    run_ffmpeg(["-v", "error", "-y", *(a for path, *_ in sounds for a in ("-i", str(path))), "-filter_complex",
                ";".join(chains), "-map", "[out]", *FLOAT_WAV, str(dest)], length=sum(s[1] for s in sounds))


def _fades(fade_in: float, fade_out: float, length: float | None) -> list[str]:
    """The filters that fade a sound `length` s long in and out, along a cubic curve."""
    fades = []
    if fade_in > 0.01:
        fades.append(f"afade=t=in:st=0:d={fade_in:.3f}:curve=cub")
    if fade_out > 0.01 and length:
        fades.append(f"afade=t=out:st={max(0.0, length - fade_out):.3f}:d={fade_out:.3f}:curve=cub")
    return fades


def resample(src: Path, dest: Path, sample_rate: int) -> None:
    """`src` at another rate, as a 32-bit float WAV."""
    run_ffmpeg(["-v", "error", "-y", "-i", str(src), "-af", f"aresample=osr={sample_rate}:{resampler()}", *FLOAT_WAV, str(dest)])


def plain_wav_header(path: Path) -> None:
    """Make a WAV's format chunk a plain PCM one. ffmpeg writes WAVE_FORMAT_EXTENSIBLE for more than 16 bits,
    which some players (older CDJs among them) won't open. The 40-byte chunk becomes a 16-byte one and a JUNK
    chunk filling the rest, which every reader skips, so nothing else in the file moves."""
    import struct
    with path.open("r+b") as f:
        head = f.read(4096)
        i = head.find(b"fmt ")
        if head[:4] != b"RIFF" or i < 12:
            return
        size = struct.unpack("<I", head[i + 4:i + 8])[0]
        tag = struct.unpack("<H", head[i + 8:i + 10])[0]
        if size != 40 or tag != 0xFFFE or head[i + 32:i + 34] != b"\x01\x00":     # extensible, and its subformat is PCM
            return
        f.seek(i)
        f.write(b"fmt " + struct.pack("<I", 16) + head[i + 8:i + 10].replace(b"\xfe\xff", b"\x01\x00")
                + head[i + 10:i + 24] + b"JUNK" + struct.pack("<I", 16) + bytes(16))
