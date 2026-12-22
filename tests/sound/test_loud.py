"""--loud through a whole rip: each track turned up towards the target, through the true-peak limiter when its
peaks are in the way, the limiting made up for, the cap, alimiter when Leadertape's limiter fails, and an MP3
that peaks too high made again quieter. (The limiter on its own is in test_limiter.py; plan_gain in test_clean.py.)"""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from leadertape import LeadertapeError
from leadertape.rip import pipeline
from leadertape.rip.output import OutputSpec
from leadertape.sound import audio
from leadertape.sound.cleanup import clean, limiter

from conftest import SR, offline

# The tracks, in seconds. The first split is looked for up to 20 s past where the first track should end, so
# the second and the gap before it must reach well past that, or the noise after the last track is split at.
LENGTHS = (20, 20)


def write_recording(path: Path, music) -> Path:
    """A TEST recording of two tracks, `music(seconds, rng)` each, between stretches of surface noise. Each
    channel has noise of its own, as a record has: the same samples on both would count twice at the top."""
    rng = np.random.default_rng(0)
    gap = lambda secs: rng.normal(0, 0.0005, (2, int(secs * SR)))
    x = np.concatenate([gap(1), music(LENGTHS[0], rng), gap(3), music(LENGTHS[1], rng), gap(2)], axis=1)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_s24be", str(path)], input=np.ascontiguousarray(x.T, dtype=np.float32).tobytes(),
                   check=True)
    return path


def kicks(secs, rng):
    """A quiet tone with a kick every half second: about −14 LUFS, peaking at about −3.5 dBFS. Turned up to
    −9.5 LUFS, its kicks would go about 2 dB over a −1 dBTP ceiling, so it needs the limiter, under its 4 dB cap."""
    t = np.arange(int(secs * SR)) / SR
    x = 0.2 * np.sin(2 * np.pi * 220 * t) + 0.6 * np.exp(-(t % 0.5) / 0.03) * np.sin(2 * np.pi * 90 * t)
    return x + rng.normal(0, 0.005, (2, len(t)))


def hot_highs(secs, rng):
    """A low tone under a 12 kHz one sampled 45° off its peaks (as in test_limiter): its true peak is 3 dB over
    its sample peak, so peaking at −1 dBFS it's about +1 dBTP, and so is an MP3 of it."""
    t = np.arange(int(secs * SR)) / SR
    x = 0.1 * np.sin(2 * np.pi * 220 * t) + 0.3 * np.sin(2 * np.pi * SR / 4 * t + np.pi / 4)
    return x + rng.normal(0, 0.001, (2, len(t)))


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    folder = tmp_path_factory.mktemp("loud")
    return {"kicks": write_recording(folder / "TEST kicks.aif", kicks),
            "hot_highs": write_recording(folder / "TEST hot highs.aif", hot_highs)}


@pytest.fixture
def rip(tmp_path, recordings):
    """Rip a copy of one of the recordings as MP3 and WAV: the plan, rendered."""
    def run(name: str, loud: clean.LoudSpec | None) -> pipeline.Plan:
        rec = Path(shutil.copy(recordings[name], tmp_path / recordings[name].name))
        tl = tmp_path / "tracklist.txt"
        tl.write_text("First | TEST Artist | TEST EP | 0:20\nSecond | TEST Artist | TEST EP | 0:20\n")
        opts = pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out", loud=loud,
                                output=OutputSpec(formats=["mp3", "wav"]))
        plan = pipeline.analyse(opts, offline())
        assert [it.title for it in plan.items] == ["First", "Second"]
        pipeline.render(plan)
        return plan
    return run


def report_text(plan: pipeline.Plan) -> str:
    return next(plan.out_dir.glob("* - Leadertape report.md")).read_text()


def loudness_rows(plan: pipeline.Plan) -> list[str]:
    """The report's table rows of what the loudness did, one a track."""
    return [ln for ln in report_text(plan).splitlines() if ln.startswith("| TEST Artist - ") and " → " in ln]


# --- the limiter --------------------------------------------------------------------------------------------

def test_loud_limits_each_track_up_to_the_target_under_the_ceiling(rip):
    plan = rip("kicks", clean.LoudSpec())
    for it in plan.items:
        assert it.limiter == "leadertape"
        assert 0 < it.limiting_db < 4 and not it.cap_hit
        # Limiting lowers the loudness, so the gain was raised past the plain difference to make up for it.
        assert it.gain > -9.5 - it.lufs_before + 0.3
        lufs, tp = audio.loudness(it.files["wav"])
        assert lufs == pytest.approx(-9.5, abs=0.3)
        assert tp <= -1.0
        assert it.out_lufs == pytest.approx(-9.5, abs=0.3)
        assert it.out_peak <= -0.9                  # the MP3: no peaks of its own over the ceiling to speak of
    assert not [w for w in plan.result.warnings if "limit" in w]
    rows = loudness_rows(plan)
    assert len(rows) == 2
    assert all("dB (Leadertape's true-peak limiter)" in r and "cap reached" not in r for r in rows)


def test_loud_stops_at_the_limiting_cap(rip):
    plan = rip("kicks", clean.LoudSpec(max_gr_db=1.0))
    for it in plan.items:
        assert it.cap_hit
        assert it.limiting_db == pytest.approx(1.0, abs=0.05)
        assert it.out_lufs < -9.5 - 0.5             # quieter than the target, as it couldn't be limited more
        assert audio.loudness(it.files["wav"])[1] <= -1.0
        assert any(w == f"“{it.title}” reached the 1 dB limiting cap, so it's quieter than the target "
                        f"({it.out_lufs:.1f} LUFS)." for w in plan.result.warnings)
    assert all("(cap reached)" in r for r in loudness_rows(plan))


def test_loud_with_room_under_the_ceiling_needs_no_limiter(rip):
    plan = rip("kicks", clean.LoudSpec(target_lufs=-13.0))
    for it in plan.items:
        assert not it.limiter and not it.cap_hit
        assert it.gain == pytest.approx(-13.0 - it.lufs_before, abs=0.1)
        assert audio.loudness(it.files["wav"])[0] == pytest.approx(-13.0, abs=0.2)
    rows = loudness_rows(plan)
    assert len(rows) == 2 and all(" | none | " in r for r in rows)


def test_alimiter_takes_over_when_leadertapes_limiter_fails(rip, monkeypatch):
    def fail(*a, **k):
        raise LeadertapeError("TEST failure")
    monkeypatch.setattr(limiter, "limit", fail)
    plan = rip("kicks", clean.LoudSpec())
    for it in plan.items:
        assert it.limiter == "alimiter"
        warned = [w for w in plan.result.warnings if w.startswith(f"“{it.title}”: Leadertape's true-peak limiter failed")]
        assert warned == [f"“{it.title}”: Leadertape's true-peak limiter failed (TEST failure); used ffmpeg's alimiter."]
        lufs, tp = audio.loudness(it.files["wav"])
        assert lufs == pytest.approx(-9.5, abs=0.3)
        assert tp <= -0.9                           # alimiter checks sample peaks (at 192 kHz): near enough
    assert all("(ffmpeg alimiter)" in r for r in loudness_rows(plan))


def test_a_rip_fails_when_alimiter_fails_too(rip, monkeypatch):
    def fail(*a, **k):
        raise LeadertapeError("TEST failure")
    monkeypatch.setattr(clean, "render_loud", fail)
    with pytest.raises(LeadertapeError, match="TEST failure"):
        rip("kicks", clean.LoudSpec())


# --- an MP3 that peaks too high -------------------------------------------------------------------------------

def test_an_mp3_that_peaks_too_high_is_made_again_quieter(rip):
    """Without --loud each track peaks at −1 dBFS: this one's peaks between samples are about +1 dBTP. The MP3 is
    encoded again under −0.1 dBTP; the WAV is left as rendered, as encoding it makes no new peaks."""
    plan = rip("hot_highs", None)
    for it in plan.items:
        assert audio.loudness(it.files["wav"])[1] > 0
        lufs, tp = audio.loudness(it.files["mp3"])
        assert tp < -0.1 and it.out_peak == tp
        assert lufs < audio.loudness(it.files["wav"])[0] - 1.0
    assert not [w for w in plan.result.warnings if "still peaks" in w]


def mp3_reads_hot(monkeypatch, times: int) -> None:
    """The MP3's first `times` readings of its true peak say +0.5 dBTP, whatever it is. Through the limiter a real
    MP3 hardly ever comes out 0.9 dB over the ceiling, so a test can't count on making one."""
    real, read = audio.loudness, {}

    def loudness(path, *a, **k):
        lufs, tp = real(path, *a, **k)
        path = Path(path)
        if path.suffix == ".mp3" and read.setdefault(path.name, 0) < times:
            read[path.name] += 1
            return lufs, 0.5
        return lufs, tp
    monkeypatch.setattr(audio, "loudness", loudness)


def test_through_the_limiter_an_mp3_that_peaks_too_high_is_limited_again_lower(rip, monkeypatch):
    """It's limited again to a ceiling lower by how far over it was, and 0.3 dB more; the WAV is made before
    and keeps the ceiling asked for."""
    mp3_reads_hot(monkeypatch, times=1)
    real, ceilings = clean.render_loud, []

    def render_loud(src, start, end, dest, gain_db, ceiling, which):
        ceilings.append(ceiling)
        return real(src, start, end, dest, gain_db, ceiling, which)
    monkeypatch.setattr(clean, "render_loud", render_loud)
    plan = rip("kicks", clean.LoudSpec())
    ceilings = [round(c, 3) for c in ceilings]
    assert ceilings.count(-1.8) == 2 and set(ceilings) == {-1.0, -1.8}     # once for each track's MP3
    for it in plan.items:
        assert it.limiter == "leadertape"
        assert -1.9 <= it.out_peak <= -1.7                      # read for real, the second time
        assert audio.loudness(it.files["wav"])[1] == -1.0
    assert not [w for w in plan.result.warnings if "still peaks" in w]


def test_an_mp3_still_too_hot_after_three_tries_is_reported(rip, monkeypatch):
    mp3_reads_hot(monkeypatch, times=3)
    plan = rip("kicks", clean.LoudSpec())
    for it in plan.items:
        assert it.files["mp3"].exists()
        assert f"{it.files['mp3'].name} still peaks at +0.50 dBTP." in plan.result.warnings
