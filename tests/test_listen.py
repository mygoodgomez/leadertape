"""tools/listen: the developer tool for comparing cleanups by ear. What doesn't need ears: level matching, finding
where two variants differ, rendering clips with each variant's own Python, and the listening page's server."""

import json
import math
import subprocess
import sys
import threading
from http.client import HTTPConnection
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools" / "listen"))

import clips  # noqa: E402
import find  # noqa: E402
import listening  # noqa: E402
import serve  # noqa: E402

SR = 48000


def tone(seconds: float, hz: float, level: float, sr: int = SR) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return level * np.sin(2 * np.pi * hz * t)


def recording(path: Path, seconds: float = 12.0, clicks: bool = True) -> Path:
    """A TEST recording: two tones and a little noise in stereo, with sharp clicks for declick to find."""
    rng = np.random.default_rng(1)
    left = tone(seconds, 220, 0.25) + tone(seconds, 1760, 0.05) + rng.normal(0, 0.003, int(seconds * SR))
    right = tone(seconds, 330, 0.25) + tone(seconds, 1760, 0.05) + rng.normal(0, 0.003, int(seconds * SR))
    x = np.stack([left, right])
    if clicks:
        for at in np.arange(0.7, seconds, 0.9):
            i = int(at * SR)
            x[:, i:i + 3] += np.array([0.6, -0.5, 0.3])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f64le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_s24le", str(path)], input=np.ascontiguousarray(x.T).tobytes(), check=True)
    return path


# --- level matching -----------------------------------------------------------------------------------

@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_loudness_is_bs1770s(sr):
    """BS.1770's own check: a full-scale 997 Hz sine in one channel of two is -3.01 LUFS, at any rate."""
    x = np.stack([tone(5, 997, 1.0, sr), np.zeros(5 * sr)])
    assert listening.loudness(x, sr) == pytest.approx(-3.01, abs=0.03)


def test_level_matching_undoes_a_change_of_level_and_ignores_silence():
    music = np.stack([tone(6, 440, 0.3), tone(6, 660, 0.3)])
    quieter = music * 10 ** (-4.5 / 20)
    assert listening.match_gain(listening.loudness(music, SR), listening.loudness(quieter, SR)) == pytest.approx(4.5, abs=0.01)
    # Gating: a window half silence measures nearly as its music does (only the blocks that straddle the edge
    # count, a little quieter), not 3 dB quieter, so silence can't move the match.
    padded = np.concatenate([music, np.zeros_like(music)], axis=1)
    assert listening.loudness(padded, SR) == pytest.approx(listening.loudness(music, SR), abs=0.2)
    # Nothing to match to: no gain.
    assert listening.match_gain(listening.loudness(np.zeros((2, SR)), SR), -20.0) == 0.0


def test_k_weighting_barely_hears_the_deep_bass():
    """Taking out sub-bass (as derumble does) hardly changes the match, where plain RMS would move a lot."""
    music = np.stack([tone(4, 1000, 0.1)] * 2)
    rumble = np.stack([tone(4, 15, 0.3)] * 2)
    with_rumble = listening.loudness(music + rumble, SR)
    without = listening.loudness(music, SR)
    assert abs(with_rumble - without) < 1
    rms = lambda x: 10 * math.log10((x ** 2).mean())
    assert rms(music + rumble) - rms(music) > 8


def test_wav_round_trip_is_24_bit(tmp_path):
    x = np.stack([tone(0.5, 440, 0.9), tone(0.5, 550, -0.5)])
    path = tmp_path / "x.wav"
    listening.write_wav(path, x, SR)
    y, sr = listening.read_wav(path)
    assert sr == SR and y.shape == x.shape
    assert np.abs(y - x).max() < 2 ** -22


# --- finding windows ----------------------------------------------------------------------------------

def differing(seconds=60.0):
    """Two versions of a minute of music: b has a burst of highs added at 40–41 s, and its bass changed at
    10–12 s, a little more than the burst's level."""
    rng = np.random.default_rng(2)
    a = np.stack([tone(seconds, 110, 0.3) + rng.normal(0, 0.02, int(seconds * SR))] * 2)
    b = a.copy()
    b[:, 40 * SR:41 * SR] += np.stack([tone(1, 7000, 0.02)] * 2)
    b[:, 10 * SR:12 * SR] *= 0.9                  # mostly the 110 Hz tone: a difference of 0.03 at 110 Hz
    return a, b


def frames(a, b, sos, chunks):
    e = find.FrameEnergy(SR, 2, sos)
    edges = [0, *chunks, a.shape[1]]
    for lo, hi in zip(edges, edges[1:]):
        e.add(a[:, lo:hi], b[:, lo:hi])
    return e


def test_finder_finds_the_differences_in_their_bands():
    a, b = differing()
    count = dict(frames=round(5 / find.HOP), count=1, relative=False, per_frame=round(find.HOP * SR) * 2)
    e = frames(a, b, None, [])
    loudest = find.pick(np.array(e.diff), np.array(e.music), **count)[0]
    assert loudest.start <= 10 and loudest.end >= 12                     # all of it: the bass change is louder
    e = frames(a, b, find.band_filter(SR, 4000, None), [])
    above = find.pick(np.array(e.diff), np.array(e.music), **count)[0]
    assert above.start <= 40 and above.end >= 41
    e = frames(a, b, find.band_filter(SR, None, 300), [])
    below = find.pick(np.array(e.diff), np.array(e.music), **count)[0]
    assert below.start <= 10 and below.end >= 12
    # The burst's level: 0.02 peak in both channels over 1 s of a 5 s window is about -47 dBFS RMS.
    assert above.diff_db == pytest.approx(20 * math.log10(0.02 / math.sqrt(2)) - 10 * math.log10(5), abs=1.0)


def test_finder_gives_the_same_frames_a_chunk_at_a_time():
    """The band filter's state goes from chunk to chunk, and frames straddle chunks, so chunks change nothing."""
    a, b = differing()
    sos = find.band_filter(SR, 4000, None)
    whole = frames(a, b, sos, [])
    chunked = frames(a, b, sos, [12345, 5 * SR, 5 * SR + 7, 40 * SR + 1, 57 * SR])
    assert len(whole.diff) == len(chunked.diff) == 600
    np.testing.assert_allclose(chunked.diff, whole.diff, rtol=1e-9, atol=1e-15)
    np.testing.assert_allclose(chunked.music, whole.music, rtol=1e-9)


def test_finder_picks_windows_that_dont_overlap():
    diff = np.ones(1000) * 1e-8
    diff[100:110] = diff[130:140] = diff[600:605] = 1e-2
    found = find.pick(diff, np.ones(1000), frames=50, count=3, relative=False, per_frame=1, first=30.0)
    spans = sorted((f.start, f.end) for f in found)
    assert len(spans) == 3
    assert all(x[1] <= y[0] for x, y in zip(spans, spans[1:]))
    assert any(s <= 30 + 10.0 and e >= 30 + 14.0 for s, e in spans)       # both bursts at 10–14 s, in one window
    assert any(s <= 30 + 60.0 and e >= 30 + 60.5 for s, e in spans)


def test_relative_finder_leaves_out_quiet_stretches():
    diff = np.full(400, 1e-6)
    music = np.full(400, 1.0)
    music[:100] = 1e-9                                 # silence where the difference is largest relative to it
    diff[:100] = 1e-7
    diff[300:310] = 1e-3
    found = find.pick(diff, music, frames=20, count=1, relative=True, per_frame=1)
    assert found[0].start >= 10


# --- rendering ----------------------------------------------------------------------------------------

def session(tmp_path, variants, windows, **kw) -> listening.Session:
    raw = {"title": "Test", "recordings": {"rec": str(recording(tmp_path / "rec.wav"))}, "variants": variants,
           "windows": [{"recording": "rec", **w} for w in windows], **kw}
    path = tmp_path / "session.json"
    path.write_text(json.dumps(raw))
    return listening.load_session(path)


HALF = '''
import subprocess

def render(recording, start, end, out, options):
    """The window at half the level, `short` samples short of it."""
    n = round((end - start) * 48000) - options.get("short", 0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.6f}", "-i", str(recording),
                    "-af", f"volume=0.5,atrim=end_sample={n}", "-c:a", "pcm_f32le", str(out)], check=True)
'''


@pytest.mark.slow
def test_render_a_session_with_its_own_pythons(tmp_path):
    (tmp_path / "half.py").write_text(HALF)
    s = session(tmp_path, ["original", {"name": "light", "python": sys.executable, "spec": "light"},
                           {"name": "half", "python": sys.executable, "call": "half.py:render", "options": {"short": 100},
                            "removed": False}],
                [{"start": 2.0, "end": 5.0, "label": "first"}, {"start": 6.25, "end": 9.5}], removed=True)
    out = tmp_path / "clips"
    m = clips.render(s, out, log=lambda *_: None)
    assert json.loads((out / "clips.json").read_text()) == m
    light = next(v for v in m["variants"] if v["name"] == "light")
    assert Path(light["leadertape"]) == (ROOT / "src" / "leadertape").resolve()     # this worktree's code, no other
    original_audio = listening.read_frames(tmp_path / "rec.wav", 0, 12 * SR, listening.probe(tmp_path / "rec.wav"))
    for w in m["windows"]:
        tracks = {t["name"]: t for t in w["tracks"]}
        assert list(tracks) == ["original", "light", "half", "light removed"]
        s0, n = round(w["start"] * SR), round((w["end"] - w["start"]) * SR)
        audio = {k: listening.read_wav(out / t["file"])[0] for k, t in tracks.items()}
        assert all(x.shape == (2, n) for x in audio.values())
        trim = 10 ** (w["trim_db"] / 20)
        # The original is the recording's samples, sample for sample (only the trim, if any).
        assert np.abs(audio["original"] - original_audio[:, s0:s0 + n] * trim).max() < 1e-5
        # Declick found the clicks, and what it took out is the original minus the cleaned audio.
        assert tracks["light"]["clicks"] >= 3 and "declick" in tracks["light"]["describe"]
        gain = 10 ** (tracks["light"]["gain_db"] / 20)
        np.testing.assert_allclose(audio["light removed"], audio["original"] - audio["light"] / gain, atol=1e-5)
        assert np.abs(audio["light removed"]).max() > 0.1                    # the clicks
        # Level matching: every variant measures as the original does.
        for name in ("light", "half"):
            assert listening.loudness(audio[name], SR) == pytest.approx(listening.loudness(audio["original"], SR), abs=0.05)
        assert tracks["half"]["gain_db"] == pytest.approx(6.02, abs=0.02)
        assert tracks["half"]["length_off_by"] == -100
        assert max(t["peak_db"] for t in tracks.values()) <= listening.CEILING_DB + 0.01


@pytest.mark.slow
def test_a_variant_must_use_its_own_worktrees_code(tmp_path):
    """A venv in one worktree that imports Leadertape from another would mix them up: refused."""
    venv = tmp_path / "elsewhere" / ".venv"
    venv.parent.mkdir()
    venv.symlink_to(Path(sys.executable).parents[1])
    s = session(tmp_path, [{"name": "mixed", "python": str(venv / "bin" / "python"), "spec": "light"}],
                [{"start": 1.0, "end": 2.0}])
    with pytest.raises(listening.ListenError, match="not from its own worktree"):
        clips.render(s, tmp_path / "clips", log=lambda *_: None)


def test_clips_go_outside_any_repo(tmp_path):
    s = session(tmp_path, ["original"], [{"start": 1.0, "end": 2.0}])
    with pytest.raises(listening.ListenError, match="outside any repo"):
        clips.render(s, ROOT / "some-clips", log=lambda *_: None)
    assert not (ROOT / "some-clips").exists()


def test_session_mistakes_are_said(tmp_path):
    with pytest.raises(listening.ListenError, match="either"):
        listening.parse_variant({"name": "x", "python": "p", "spec": "light", "call": "m:f"})
    with pytest.raises(listening.ListenError, match="python"):
        listening.parse_variant({"name": "x", "spec": "light"})
    with pytest.raises(listening.ListenError, match="differ"):
        listening.parse_session({"variants": [{"name": "x", "python": "p", "spec": "light"}] * 2})


BURST = '''
import subprocess
import numpy as np

def render(recording, start, end, out, options):
    """The recording, with a burst of 6 kHz at options["at"] s (in the recording) for a second."""
    sr = 48000
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(recording),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    t = start + np.arange(len(x)) / sr
    on = (t >= options["at"]) & (t < options["at"] + 1)
    x[on] += 0.05 * np.sin(2 * np.pi * 6000 * t[on])[:, None]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(out)], input=x.tobytes(), check=True)
'''


@pytest.mark.slow
def test_find_end_to_end(tmp_path, capsys):
    """find.py on a recording, through a variant's own Python a chunk at a time: the burst is where it says."""
    (tmp_path / "burst.py").write_text(BURST)
    session(tmp_path, [{"name": "burst", "python": sys.executable, "call": "burst.py:render", "options": {"at": 7.3}}], [])
    assert find.main([str(tmp_path / "session.json"), "--b", "burst", "--length", "3", "--count", "4", "--chunk", "4",
                      "--above", "4000"]) == 0
    windows = json.loads(capsys.readouterr().out)
    # Elsewhere the variant is the recording sample for sample: nothing differs there, so nothing more is listed.
    assert len(windows) == 1
    assert windows[0]["recording"] == "rec" and windows[0]["start"] <= 7.3 and windows[0]["end"] >= 8.3
    assert "#1" in windows[0]["note"] and "above 4 kHz" in windows[0]["note"]
    assert find.main([str(tmp_path / "session.json"), "--b", "burst", "--count", "1", "--add"]) == 0
    assert len(json.loads((tmp_path / "session.json").read_text())["windows"]) == 1


# --- the listening page's server ----------------------------------------------------------------------

def rendered(folder: Path, variants=("main", "branch"), windows=2, blind=True) -> Path:
    """A clips folder as clips.py leaves it, with a clip of its own constant level for each track, so which file
    was served can be told."""
    folder.mkdir()
    ws = []
    level = 0.01
    for i in range(1, windows + 1):
        wid = f"{i:02d}"
        tracks = []
        for name, role in [("original", "variant"), *[(v, "variant") for v in variants],
                           *[(f"{v} removed", "removed") for v in variants]]:
            f = f"{wid}-{name.replace(' ', '-')}.wav"
            listening.write_wav(folder / f, np.full((2, 100), level), SR)
            level += 0.01
            t = {"name": name, "role": role, "file": f, "gain_db": 0.0}
            if role == "removed":
                t["of"] = name.removesuffix(" removed")
            tracks.append(t)
        ws.append({"id": wid, "recording": "/x/side a.wav", "start": 10.0 * i, "end": 10.0 * i + 15, "label": f"w{i}",
                   "note": "", "sample_rate": SR, "trim_db": 0.0, "tracks": tracks})
    (folder / "clips.json").write_text(json.dumps({"title": "T", "blind": blind, "variants": [], "windows": ws}))
    return folder


@pytest.fixture
def server(tmp_path):
    servers = []

    def start(folder):
        s = serve.make_server(folder, 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)
        return s.server_address[1]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def call(port, method, path, body=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=json.dumps(body) if body is not None else None,
                 headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, (json.loads(data) if r.getheader("Content-Type") == "application/json" else data)


def test_blind_page_never_names_the_variants(tmp_path, server):
    folder = rendered(tmp_path / "clips")
    port = server(folder)
    status, page = call(port, "GET", "/")
    assert status == 200 and b"AudioContext" in page
    status, s = call(port, "GET", "/api/session")
    text = json.dumps(s)
    assert "main" not in text and "branch" not in text and "01-" not in text        # nor the clips' file names
    assert [x["label"] for x in s["windows"][0]["slots"]] == ["original", "A", "B", "A removed", "B removed"]
    assert [x["compared"] for x in s["windows"][0]["slots"]] == [False, True, True, False, False]
    mapping = json.loads((folder / "blind.json").read_text())
    for k, name in enumerate(["original", *mapping["01"], *[f"{n} removed" for n in mapping["01"]]]):
        status, wav = call(port, "GET", f"/api/clip/01/{k}")
        assert status == 200 and wav == (folder / f"01-{name.replace(' ', '-')}.wav").read_bytes()
    assert call(port, "GET", "/api/clip/01/9")[0] == 404
    assert call(port, "GET", "/clips.json")[0] == 404 and call(port, "GET", "/blind.json")[0] == 404


def test_verdicts_are_saved_at_once_and_revealed_after(tmp_path, server):
    folder = rendered(tmp_path / "clips")
    port = server(folder)
    a_is = json.loads((folder / "blind.json").read_text())["01"][0]
    status, said = call(port, "POST", "/api/verdict", {"window": "01", "choice": "A", "note": "less crackle"})
    assert status == 200 and said["ranking"] == ["A", "B"]
    v = json.loads((folder / "verdicts.json").read_text())
    assert len(v) == 1
    assert v[0]["winner"] == a_is and v[0]["mapping"]["A"] == a_is and v[0]["note"] == "less crackle"
    assert v[0]["ranking_names"] == [a_is, ({"main", "branch"} - {a_is}).pop()]
    # A note alone on another clip is kept, but answers nothing and reveals nothing.
    assert call(port, "POST", "/api/verdict", {"window": "02", "choice": None, "note": "hmm"})[0] == 200
    status, r = call(port, "GET", "/api/results")
    assert r["answered"] == 1 and [w["id"] for w in r["windows"]] == ["01"]
    assert r["windows"][0]["winner"] == a_is
    assert {s["variant"]: s["first"] for s in r["variants"]} == {a_is: 1, ({"main", "branch"} - {a_is}).pop(): 0}
    # The page is told what it said (in letters), so it shows after a reload.
    _, s = call(port, "GET", "/api/session")
    assert s["windows"][0]["verdict"] == {"choice": "A", "ranking": ["A", "B"], "note": "less crackle"}
    # Changing one's mind adds a verdict; the last counts.
    call(port, "POST", "/api/verdict", {"window": "01", "choice": "same"})
    _, r = call(port, "GET", "/api/results")
    assert r["windows"][0]["choice"] == "same" and r["windows"][0]["winner"] is None
    assert len(json.loads((folder / "verdicts.json").read_text())) == 3
    assert "can't tell" in serve.summary_text(r)
    # Nonsense isn't saved.
    assert call(port, "POST", "/api/verdict", {"window": "01", "choice": "C"})[0] == 400
    assert call(port, "POST", "/api/verdict", {"window": "07", "choice": "A"})[0] == 400
    assert len(json.loads((folder / "verdicts.json").read_text())) == 3


def test_the_shuffle_is_kept_and_differs_from_clip_to_clip(tmp_path):
    folder = rendered(tmp_path / "clips", windows=40)
    first = serve.Listening(folder).shuffle
    assert serve.Listening(folder).shuffle == first                     # the same when the server starts again
    assert len({tuple(order) for order in first.values()}) == 2          # both orders turn up (all one: 2^-39)


def test_a_ranking_of_three_and_names_when_not_blind(tmp_path, server):
    folder = rendered(tmp_path / "clips", variants=("main", "branch", "other"), blind=False)
    port = server(folder)
    _, s = call(port, "GET", "/api/session")
    assert [x["label"] for x in s["windows"][0]["slots"] if x["compared"]] == ["main", "branch", "other"]
    assert call(port, "POST", "/api/verdict", {"window": "01", "ranking": ["other", "main"]})[0] == 400
    status, said = call(port, "POST", "/api/verdict", {"window": "01", "ranking": ["other", "main", "branch"]})
    assert status == 200 and said["choice"] == "other"
    _, r = call(port, "GET", "/api/results")
    ranks = {x["variant"]: x["mean_rank"] for x in r["variants"]}
    assert ranks == {"other": 1, "main": 2, "branch": 3}


def test_one_variant_is_compared_with_the_original(tmp_path, server):
    folder = rendered(tmp_path / "clips", variants=("light",))
    port = server(folder)
    _, s = call(port, "GET", "/api/session")
    assert [x["label"] for x in s["windows"][0]["slots"] if x["compared"]] == ["original", "A"]
    call(port, "POST", "/api/verdict", {"window": "01", "choice": "original"})
    assert json.loads((folder / "verdicts.json").read_text())[0]["winner"] == "original"
