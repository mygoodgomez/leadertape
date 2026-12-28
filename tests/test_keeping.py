"""A recording kept as a FLAC (capture/keeping.py): the same samples, the WAV gone only once that's been seen to, and what
happens when it can't be, or Leadertape stops partway. And the samples' checksum, which "Locate…" knows a converted
recording by."""

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from leadertape import LeadertapeError, events, inputs, paths, settings
from leadertape.capture import keeping, record_worker
from leadertape.capture.take import partial
from leadertape.rip import pipeline
from leadertape.rip.output import OutputSpec
from leadertape.server.app import create_app
from leadertape.server.job import Settings
from leadertape.sound import audio, wavfile

import takes as T
from conftest import offline, stop_jobs

NAME = "Leadertape [2026-12-07 184012].wav"
TOKEN = "TEST-token"
TRACKLIST = "Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:40\nA2  Second  0:40\n"


def samples(path: Path, bits: int = 24) -> np.ndarray:
    """Every sample of a file, one after another, read by ffmpeg."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s32le", "-c:a", "pcm_s32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<i4") >> (32 - bits)


def take(folder: Path, x: np.ndarray, rate: int = T.SR, name: str = NAME) -> Path:
    """`x` as a take just recorded, hidden in `folder`, long still."""
    folder.mkdir(parents=True, exist_ok=True)
    w = wavfile.Writer(partial(folder, name), x.shape[1], rate)
    w.write(wavfile.quantise(x))
    w.close()
    old = time.time() - 60
    os.utime(w.path, (old, old))
    return w.path


def noise(seconds: float, channels: int = 2, rate: int = T.SR) -> np.ndarray:
    """Something with every bit in use, over full scale here and there."""
    return np.random.default_rng(3).normal(0, 0.3, (int(seconds * rate), channels))


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


# --- the same samples --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", [44100, 48000, 96000])
@pytest.mark.parametrize("channels", [1, 2])
def test_a_flac_has_the_same_samples(tmp_path, rate, channels):
    x = noise(1.5, channels, rate)
    kept = keeping.as_flac(take(tmp_path, x, rate), NAME)
    assert names(tmp_path) == ["Leadertape [2026-12-07 184012].flac"] == [kept.name]
    info = audio.probe(kept)
    assert (info["codec"], info["bits"], info["sample_rate"], info["channels"]) == ("flac", 24, rate, channels)
    assert np.array_equal(samples(kept), wavfile.quantise(x).ravel())
    # Nothing but the sound: no tags, not even the encoder's.
    said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", str(kept)],
                          capture_output=True, text=True).stdout
    assert "TAG:" not in said


def test_a_name_thats_taken_is_left_alone(tmp_path):
    there = tmp_path / "Leadertape [2026-12-07 184012].flac"
    there.write_bytes(b"TEST the person's own")
    kept = keeping.as_flac(take(tmp_path, noise(0.5)), NAME)
    assert kept.name == "Leadertape [2026-12-07 184012] (2).flac"
    assert there.read_bytes() == b"TEST the person's own" and len(names(tmp_path)) == 2


# --- when it can't be --------------------------------------------------------------------------------------------

def failing_encoder(monkeypatch):
    def run(args, **k):
        if "flac" in args:
            Path(args[-1]).write_bytes(b"fLaC, half of it")
            raise LeadertapeError("ffmpeg failed: TEST")
        return real(args, **k)
    real = audio.run_ffmpeg
    monkeypatch.setattr(audio, "run_ffmpeg", run)


def other_samples(monkeypatch):
    """The encoder drops the last sample."""
    def run(args, **k):
        return real([*args[:-1], "-af", "atrim=end_sample=1000", args[-1]] if "flac" in args else args, **k)
    real = audio.run_ffmpeg
    monkeypatch.setattr(audio, "run_ffmpeg", run)


def no_room(monkeypatch):
    monkeypatch.setattr(keeping, "ROOM", shutil.disk_usage("/").total)      # more than there can be


CANT = [(failing_encoder, keeping.NOT_MADE), (other_samples, keeping.NOT_THE_SAME), (no_room, keeping.NO_ROOM)]


@pytest.mark.parametrize("breaks, why", CANT)
def test_the_wav_is_kept_when_a_flac_cant_be(tmp_path, monkeypatch, breaks, why):
    wav = take(tmp_path, noise(0.5))
    was = wav.read_bytes()
    breaks(monkeypatch)
    with pytest.raises(keeping.CantKeep) as e:
        keeping.as_flac(wav, NAME)
    assert str(e.value) == why and names(tmp_path) == [wav.name] and wav.read_bytes() == was


def test_a_wav_that_wont_go_is_the_recording(tmp_path, monkeypatch):
    """One recording, not two."""
    wav = take(tmp_path, noise(0.5))
    unlink = Path.unlink

    def stuck(p, **k):
        if p == wav:
            raise PermissionError(1, "Operation not permitted", str(p))
        return unlink(p, **k)
    monkeypatch.setattr(Path, "unlink", stuck)
    with pytest.raises(keeping.CantKeep):
        keeping.as_flac(wav, NAME)
    assert names(tmp_path) == [wav.name]


@pytest.mark.parametrize("breaks, why", CANT)
def test_the_recorder_says_why_its_a_wav(tmp_path, monkeypatch, breaks, why):
    """The recorder's own process, run here: its last word has the WAV, named as it was to be, and why."""
    said = recorder(tmp_path, monkeypatch, lambda leaving: breaks(monkeypatch))
    assert [m["t"] for m in said][-2:] == ["saving", "done"]
    assert (said[-1]["file"], said[-1]["note"]) == (NAME, why) and names(tmp_path / "in") == [NAME]


def recorder(tmp_path, monkeypatch, before) -> list[dict]:
    """What the recorder says, recording a short take to be kept as a FLAC, after `before(leaving)`."""
    folder, played = tmp_path / "in", tmp_path / "played.wav"
    folder.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0", "-c:a",
                    "pcm_f32le", str(played)], input=T.take(T.up(1)).astype(np.float32).tobytes(), check=True)
    said, leaving = [], threading.Event()
    monkeypatch.setattr(record_worker, "send", lambda **msg: said.append(msg))
    before(leaving)
    record_worker.run({"mode": "record", "folder": str(folder), "name": NAME, "keep_as": "flac",
                       "fake": {"file": str(played)}}, queue.Queue(), leaving)
    return said


# --- stopped partway ----------------------------------------------------------------------------------------------

@pytest.fixture
def start(tmp_path):
    """Starts Leadertape (again): its app, with what it kept from the last time."""
    started = []

    def go(**k):
        app = create_app(tmp_path / "in", tmp_path / "out", home=tmp_path / "home", notify=False, token=TOKEN,
                         services=lambda opts: offline(), fake_input={}, **k)
        started.append(app)
        return app
    yield go
    for app in started:
        app.state.recorder.close()
        stop_jobs(app.state.jobs)


def test_quitting_while_its_converted_leaves_it_for_the_next_start(tmp_path, monkeypatch, start):
    """The recorder is told Leadertape is quitting as the FLAC's being made: the half-made one goes, the take stays
    whole, and nothing says it's done. The next start makes it a FLAC and gives it to its rip, with nothing wrong with it,
    so ID tracks starts, and with the splits set while it recorded."""
    encoding, jobs = [], start().state.jobs
    rip = jobs.take_started(tmp_path / "in" / NAME, Settings(), TRACKLIST).id

    def quit_partway(leaving):
        def run(args, **k):
            if "flac" in args:
                encoding.append(args[-1])
                Path(args[-1]).write_bytes(b"fLaC, half of it")
                leaving.set()
            return real(args, **k)
        real = audio.run_ffmpeg
        monkeypatch.setattr(audio, "run_ffmpeg", run)
    said = recorder(tmp_path, monkeypatch, quit_partway)
    assert len(encoding) == 1 and said[-1]["t"] == "saving"
    assert names(tmp_path / "in") == [f".{NAME}.recording"]
    monkeypatch.undo()
    recorded = samples(tmp_path / "in" / f".{NAME}.recording")

    jobs.take_split(rip, [0.25, 0.5])
    jobs.take_saving(rip)                              # (as it's told, once the take is over)
    old = time.time() - 60
    os.utime(tmp_path / "in" / f".{NAME}.recording", (old, old))
    again = start().state
    again.recorder.wait(30)
    job = again.jobs.get(rip)
    assert job.recording == str(tmp_path / "in" / "Leadertape [2026-12-07 184012].flac")
    assert job.take_problem is None and job.recording_note is None and job.status != "recorded"     # ID'ing
    assert job.recordings[0].splits == [0.25, 0.5]
    assert names(tmp_path / "in") == ["Leadertape [2026-12-07 184012].flac"]
    assert np.array_equal(samples(Path(job.recording)), recorded)


def test_a_take_left_is_made_a_flac_by_the_next_start(tmp_path, monkeypatch, start):
    """Left by a crash as it recorded: Leadertape starts without waiting for it, says it's saving it (its rip is still
    `recording`, and nothing records or is ID'd meanwhile), then its rip has it, with what happened. So does one with no
    rip; and one that can't be made a FLAC is a WAV, its rip saying why."""
    folder, whole = tmp_path / "in", threading.Event()
    jobs = start().state.jobs
    rip = jobs.take_started(folder / NAME, Settings(), TRACKLIST).id
    jobs.take_split(rip, [0.25])
    take(folder, noise(1), name=NAME)
    take(folder, noise(0.5), name="no rip.wav")
    cant = jobs.take_started(folder / "TEST cant.wav", Settings()).id
    take(folder, noise(0.5), name="TEST cant.wav")
    real = keeping.as_flac

    def held(path, name):
        assert whole.wait(30)
        if name == "TEST cant.wav":
            raise keeping.CantKeep(keeping.NO_ROOM)
        return real(path, name)
    monkeypatch.setattr(keeping, "as_flac", held)
    app = start()
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        status = c.get("/api/record").json()
        assert (status["phase"], status["status_line"]) == ("saving", "Saving the recording")
        assert c.get("/api/activity").json()["busy"] == "Recording"
        assert c.get(f"/api/jobs/{rip}").json()["status"] == "recording"
        r = c.post("/api/record", json={})
        assert r.status_code == 400 and r.json()["detail"] == "Leadertape is already recording."
        whole.set()
        assert app.state.recorder.wait(30)["phase"] == "idle"
        job = c.get(f"/api/jobs/{rip}").json()
        assert job["status"] == "recorded" and job["recording"] == str(folder / NAME.replace(".wav", ".flac"))
        assert job["take_problem"] == "Leadertape stopped while this was recording. What was recorded is kept."
        assert app.state.jobs.get(rip).recordings[0].splits == [0.25]
        new = next(j for j in app.state.jobs.list() if j.recording == str(folder / "no rip.flac"))
        assert new.recorded_here and new.ours and new.recording_note is None
        job = c.get(f"/api/jobs/{cant}").json()
        assert (job["recording"], job["recording_note"]) == (str(folder / "TEST cant.wav"), keeping.NO_ROOM)
    assert names(folder) == ["Leadertape [2026-12-07 184012].flac", "TEST cant.wav", "no rip.flac"]


def test_quitting_as_the_next_start_converts_leaves_it_again(tmp_path, monkeypatch, start):
    folder, going = tmp_path / "in", threading.Event()
    jobs = start().state.jobs
    rip = jobs.take_started(folder / NAME, Settings()).id
    take(folder, noise(1))
    real = audio.run_ffmpeg

    def slow(args, **k):
        going.set()
        while "flac" in args:
            events.checkpoint()
            time.sleep(0.01)
        return real(args, **k)
    monkeypatch.setattr(audio, "run_ffmpeg", slow)
    first = start().state
    assert going.wait(20)
    first.recorder.close()
    assert first.jobs.get(rip).status == "recording" and names(folder) == [f".{NAME}.recording"]
    monkeypatch.undo()
    again = start().state
    again.recorder.wait(30)
    assert again.jobs.get(rip).status == "recorded" and names(folder) == [NAME.replace(".wav", ".flac")]


@pytest.mark.parametrize("wav_there", [True, False])
def test_stopped_just_as_the_flac_took_its_name(tmp_path, start, wav_there):
    """Before the WAV went, or before its rip was told: that FLAC is the recording, and there's no other."""
    folder = tmp_path / "in"
    jobs = start().state.jobs
    rip = jobs.take_started(folder / NAME, Settings()).id
    jobs.take_saving(rip)
    wav = take(folder, noise(1))
    was = wav.read_bytes()
    flac = keeping.as_flac(wav, NAME)
    if wav_there:
        wav.write_bytes(was)
        old = time.time() - 60
        os.utime(wav, (old, old))
    again = start().state
    again.recorder.wait(30)
    job = again.jobs.get(rip)
    assert (job.status, job.recording, job.take_problem) == ("recorded", str(flac), None)
    assert job.length == pytest.approx(1.0) and names(folder) == [flac.name]


# --- the setting ---------------------------------------------------------------------------------------------------

def test_a_new_install_keeps_flacs_and_one_from_before_wavs(tmp_path, start):
    """Until the person chooses. (An install from before has settings, or, if none were ever changed, rips.)"""
    def keeps(app) -> str:
        with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
            return c.get("/api/settings").json()["keep_as"]
    kept = tmp_path / "home" / "settings.json"
    app = start()
    assert keeps(app) == "flac"
    app.state.jobs.take_started(tmp_path / "in" / NAME, Settings())         # its first rip
    assert keeps(start()) == "flac"                                        # it's still a new install's
    kept.unlink()
    assert keeps(start()) == "wav"                                         # rips, and no settings: from before
    settings.write(kept, {"clean": "light"})
    app = start()
    assert keeps(app) == "wav"
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        assert c.put("/api/settings", json={"loud": True}).json()["keep_as"] == "wav"        # another choice isn't this one
        assert c.put("/api/settings", json={"keep_as": "flac"}).json()["keep_as"] == "flac"
        assert c.put("/api/settings", json={"keep_as": "mp3"}).status_code == 422
    assert keeps(start()) == "flac" and json.loads(kept.read_text())["clean"] == "light"


def test_set_to_wav_its_the_file_it_always_was(tmp_path, start):
    played, x = tmp_path / "played.wav", T.take(T.up(2)).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(T.SR), "-ac", "2", "-i", "pipe:0", "-c:a",
                    "pcm_f32le", str(played)], input=x.tobytes(), check=True)
    app = start()
    app.state.recorder.fake = {"file": str(played)}
    with TestClient(app, headers={"x-leadertape-token": TOKEN}) as c:
        c.put("/api/settings", json={"keep_as": "wav"})
        assert c.post("/api/record", json={}).status_code == 200
        result = app.state.recorder.wait(30)["result"]
    [f] = (tmp_path / "in").iterdir()
    assert f.name == result["file"] and f.suffix == ".wav"
    want = wavfile.quantise(x)
    assert f.read_bytes()[:wavfile.HEADER] == wavfile.header(2, T.SR, want.size * 3)
    assert np.array_equal(samples(f), want.ravel())


# --- a recording known by its samples ------------------------------------------------------------------------------

def test_samples_checksums(tmp_path):
    """The same for the same samples in a WAV, an AIFF, a FLAC and an ALAC, and the one a FLAC has in its header. None for
    what has no whole-number samples, or isn't a recording."""
    wav = tmp_path / "a.wav"
    take(tmp_path, noise(1)).replace(wav)
    of = audio.samples_checksum(wav)
    assert of == wavfile.samples_checksum(wav)
    for name, codec in {"a.aif": "pcm_s24be", "a.flac": "flac", "a.m4a": "alac"}.items():
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-c:a", codec, str(tmp_path / name)], check=True)
        assert audio.samples_checksum(tmp_path / name) == of, name
    assert audio.flac_checksum(tmp_path / "a.flac") == of and audio.flac_checksum(wav) is None
    # A FLAC whose header doesn't say (its encoder was stopped) is read.
    b = bytearray((tmp_path / "a.flac").read_bytes())
    b[26:42] = bytes(16)
    (tmp_path / "b.flac").write_bytes(b)
    assert audio.flac_checksum(tmp_path / "b.flac") is None and audio.samples_checksum(tmp_path / "b.flac") == of
    for name, args in {"a.mp3": [], "f.wav": ["-c:a", "pcm_f32le"]}.items():
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), *args, str(tmp_path / name)], check=True)
        assert audio.samples_checksum(tmp_path / name) is None, name
    (tmp_path / "not one.wav").write_bytes(b"TEST")
    assert audio.samples_checksum(tmp_path / "not one.wav") is None


def test_the_tracks_from_a_flac_are_those_from_the_wav(job, tmp_path):
    """Every sample of every file made, and what was measured on the way."""
    wav, flac = tmp_path / "side.wav", tmp_path / "side.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(job.audio), "-c:a", "pcm_s24le", str(wav)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-c:a", "flac", str(flac)], check=True)
    job.output = OutputSpec(formats=["aiff"])
    made = {}
    for recording in (wav, flac):
        job.audio, job.out_root = recording, tmp_path / f"from {recording.name}"
        plan = pipeline.analyse(job, offline())
        assert plan.recordings[0].samples == audio.samples_checksum(wav)
        out = pipeline.render(plan)
        made[recording] = ([(it.segment, it.gain, it.out_lufs) for it in plan.items],
                           {f.name: audio.decoded_checksum(f, 24) for f in out.glob("*.aiff")})
    assert made[wav] == made[flac] and len(made[wav][1]) == 2
