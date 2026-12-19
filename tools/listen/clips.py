"""Render a listening session's clips: every window of it, through every variant, level-matched to the original.

    python tools/listen/clips.py SESSION.json [--out FOLDER] [--over]

The clips, 24-bit WAVs, and clips.json (what was rendered, from which commit, at what gain) go to the session's
"out" folder, which must be outside any git work tree. serve.py plays them. README.md has the session file.
"""

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from listening import (CEILING_DB, ListenError, Renderer, Session, Variant, inside_repo, load_session,  # noqa: E402
                       loudness, match_gain, peak_db, probe, write_wav)

MANIFEST = "clips.json"
METHOD = ("integrated loudness (ITU-R BS.1770, K-weighted and gated) over the window; every variant is brought to "
          "the original's, then all of a window's clips come down together if any would peak above "
          f"{CEILING_DB} dBFS")


def render(session: Session, out: Path, *, over: bool = False, log=print) -> dict:
    """Render every window of the session into `out`, and write the manifest. Returns it."""
    repo = inside_repo(out)
    if repo:
        raise ListenError(f"{out} is inside the git work tree {repo}: clips go in a folder outside any repo.")
    verdicts = out / "verdicts.json"
    if verdicts.exists() and json.loads(verdicts.read_text() or "[]") and not over:
        raise ListenError(f"{out} already has verdicts for its clips: render into a new folder, or pass --over "
                          "(the verdicts are kept, as verdicts-<time>.json).")
    out.mkdir(parents=True, exist_ok=True)
    if verdicts.exists():
        verdicts.rename(out / f"verdicts-{time.strftime('%Y%m%d-%H%M%S')}.json")
    (out / "blind.json").unlink(missing_ok=True)     # new clips, a new shuffle
    for old in out.glob("[0-9][0-9]*-*.wav"):
        old.unlink()
    removed_of = [v for v in session.variants if v.kind != "original" and (v.removed if v.removed is not None
                                                                            else session.removed)]
    windows = []
    work = Path(tempfile.mkdtemp(prefix="leadertape-listen-"))
    try:
        with Renderer(work) as renderer:
            for i, w in enumerate(session.windows, 1):
                wid = f"{i:02d}"
                info = probe(w.recording.path)
                sr = info["sample_rate"]
                s0 = round(w.start * sr)
                s1 = min(round(w.end * sr), round(info["duration"] * sr))
                if s1 <= s0:
                    raise ListenError(f"Window {wid} ({w.start}–{w.end} s) is past the end of {w.recording.path.name}.")
                log(f"{wid} {w.recording.path.name} {w.start:.2f}–{s1 / sr:.2f} s {w.label}")
                audio: dict[str, np.ndarray] = {}
                said: dict[str, dict] = {}
                for v in session.variants:
                    t = time.monotonic()
                    audio[v.name], said[v.name] = renderer.render(v, w.recording, s0, s1, info)
                    said[v.name].setdefault("seconds", round(time.monotonic() - t, 2))
                    log(f"   {v.name}: {said[v.name]['seconds']:.1f} s" +
                        (f", {said[v.name]['clicks']} clicks" if said[v.name].get("clicks") is not None else ""))
                windows.append(write_window(out, wid, w, session, audio, said, removed_of, sr))
            variants = [renderer.source(v) for v in session.variants]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    manifest = {"title": session.title, "session": str(session.path) if session.path else None,
                "rendered": time.strftime("%Y-%m-%dT%H:%M:%S"), "blind": session.blind,
                "level_match": METHOD if session.level_match else "none: as rendered",
                "variants": variants, "windows": windows}
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def level(session: Session, audio: dict[str, np.ndarray], sr: int) -> tuple[dict[str, float], dict[str, float]]:
    """(each variant's loudness, the gain that matches it to the original's)."""
    lufs = {name: loudness(x, sr) for name, x in audio.items()}
    if not session.level_match:
        return lufs, {name: 0.0 for name in audio}
    return lufs, {name: match_gain(lufs["original"], l) for name, l in lufs.items()}


def write_window(out: Path, wid: str, w, session: Session, audio: dict[str, np.ndarray], said: dict[str, dict],
                 removed_of: list[Variant], sr: int) -> dict:
    lufs, gains = level(session, audio, sr)
    tracks = []
    for v in session.variants:
        x = audio[v.name].astype(np.float64) * 10 ** (gains[v.name] / 20)
        tracks.append(({"name": v.name, "role": "variant", "lufs": round(lufs[v.name], 2),
                        "gain_db": round(gains[v.name], 4)}, x))
    original = audio["original"].astype(np.float64)
    for v in removed_of:
        # What the variant took out, at its own level: original minus variant, before any matching.
        tracks.append(({"name": f"{v.name} removed", "role": "removed", "of": v.name, "gain_db": 0.0}, original - audio[v.name]))
    trim = min(0.0, CEILING_DB - max(peak_db(x) for _, x in tracks))
    entry = {"id": wid, "recording": str(w.recording.path), "start": round(w.start, 6),
             "end": round(w.start + audio["original"].shape[1] / sr, 6), "label": w.label, "note": w.note,
             "sample_rate": sr, "trim_db": round(trim, 4), "tracks": []}
    for meta, x in tracks:
        y = x * 10 ** (trim / 20)
        meta["file"] = f"{wid}-{meta['name'].replace(' ', '-')}.wav"
        meta["peak_db"] = round(peak_db(y), 2)
        info = said.get(meta["name"], {}) if meta["role"] == "variant" else {}
        for k in ("describe", "clicks", "seconds", "length_off_by"):
            if k in info:
                meta[k] = info[k]
        write_wav(out / meta["file"], y, sr)
        entry["tracks"].append(meta)
    return entry


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("session", type=Path)
    p.add_argument("--out", type=Path, help="where the clips go (else the session's \"out\")")
    p.add_argument("--over", action="store_true", help="render over clips that already have verdicts")
    a = p.parse_args(argv)
    try:
        session = load_session(a.session)
        out = (a.out.expanduser().resolve() if a.out else session.out)
        if not out:
            raise ListenError("Say where the clips go: \"out\" in the session, or --out.")
        if not session.windows:
            raise ListenError("The session has no windows (find.py finds some).")
        manifest = render(session, out, over=a.over, log=lambda s: print(s, file=sys.stderr))
    except ListenError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    timing = {}
    for w in manifest["windows"]:
        for t in w["tracks"]:
            if "seconds" in t and "describe" in t:
                s, d = timing.get(t["name"], (0.0, 0.0))
                timing[t["name"]] = (s + t["seconds"], d + w["end"] - w["start"])
    for name, (s, d) in timing.items():
        print(f"{name}: {s:.1f} s for {d:.1f} s of audio ({s / d:.2f}× its length, with the context either side)",
              file=sys.stderr)
    print(f"{len(manifest['windows'])} windows in {out}. Listen: python {Path(__file__).parent / 'serve.py'} {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
