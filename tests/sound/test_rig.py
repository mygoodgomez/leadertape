"""Problems with the turntable and what recorded it: hum, the wrong speed, channel faults and dropouts."""

from types import SimpleNamespace

import numpy as np
import pytest

from leadertape.capture import rig
from leadertape.sound.track_edges import Segment

from test_levels import SR, checks, music, noise, rip, scan, write

A = rig.ANALYSIS_SR


# --- hum ---------------------------------------------------------------------------------------------------

def analysis(hum_hz=None, hum_level=1e-3, groove=3e-4, harmonics=(1, 3), bass_in_music=None):
    """An analysis copy (8 kHz mono): 2 s of lead-in, two 20 s tracks with a 4 s gap, 2 s of run-out; and the
    gaps between the music, as `rig.hum` is given them."""
    rng = np.random.default_rng(0)
    parts, t0, gaps = [], 0.0, []
    for kind, secs in (("gap", 2), ("music", 20), ("gap", 4), ("music", 20), ("gap", 2)):
        n = int(secs * A)
        t = (np.arange(n) + int(t0 * A)) / A
        x = rng.normal(0, groove, n)
        if kind == "music":
            f = bass_in_music or 220
            x += 0.4 * np.sin(2 * np.pi * f * t) + 0.1 * rng.normal(0, 1, n)
        else:
            gaps.append((t0, t0 + secs))
        if hum_hz:
            x += sum(hum_level / k * np.sin(2 * np.pi * k * hum_hz * t) for k in harmonics)
        parts.append(x)
        t0 += secs
    return np.concatenate(parts).astype(np.float32), gaps


@pytest.mark.parametrize("mains", [50, 60])
def test_hum_is_found_between_the_tracks(mains):
    x, gaps = analysis(hum_hz=mains)
    found = rig.hum(x, gaps, loudest_db=-6.0)
    assert found is not None
    hz, harmonics, under = found
    assert hz == mains and harmonics[:2] == [mains, 3 * mains]
    assert 45 < under < 60
    text = rig.hum_warning(found)
    assert text.startswith(f"There's mains hum in the recording: {mains} Hz, with {3 * mains} Hz") and "ground" in text


def test_no_hum_says_nothing():
    x, gaps = analysis()
    assert rig.hum(x, gaps, loudest_db=-6.0) is None


def test_hum_under_the_groove_noise_isnt_mentioned():
    x, gaps = analysis(hum_hz=50, hum_level=1e-4, groove=3e-3)
    assert rig.hum(x, gaps, loudest_db=-6.0) is None


def test_hum_far_under_the_music_isnt_mentioned():
    # A clean record and a hum that dominates the gaps, but 85 dB under the music.
    x, gaps = analysis(hum_hz=50, hum_level=2e-5, groove=1e-6)
    assert rig.hum(x, gaps, loudest_db=-6.0) is None


def test_a_bass_note_in_the_music_isnt_hum():
    x, gaps = analysis(bass_in_music=50)
    assert rig.hum(x, gaps, loudest_db=-6.0) is None


def test_too_little_gap_to_tell():
    x, _ = analysis(hum_hz=50)
    assert rig.hum(x, [(0.0, 1.2)], loudest_db=-6.0) is None


# --- speed -------------------------------------------------------------------------------------------------

def items(spans_refs):
    return [SimpleNamespace(segment=SimpleNamespace(music_start=0.0, music_end=s), reference=r) for s, r in spans_refs]


def test_a_45_played_at_33():
    found = rig.speed_mismatch(items([(4 * 60 * 1.35, 240), (5 * 60 * 1.34, 300)]))
    assert found is not None and found[1:] == ("45", "33⅓")
    text = rig.speed_warning(found)
    assert "about 34% longer" in text and "a 45 rpm record played at 33⅓" in text and "at 45 rpm." in text


def test_a_33_played_at_45():
    found = rig.speed_mismatch(items([(240 * 0.75, 240), (300 * 0.74, 300)]))
    assert found is not None and found[1:] == ("33⅓", "45")
    assert "26% shorter" in rig.speed_warning(found) or "25% shorter" in rig.speed_warning(found)


def test_the_right_speed_or_too_little_to_go_by():
    assert rig.speed_mismatch(items([(242, 240), (297, 300)])) is None
    assert rig.speed_mismatch(items([(240 * 1.06, 240)])) is None            # a slow turntable: that's the length note
    assert rig.speed_mismatch(items([(54, 40)])) is None                     # under a minute of the release
    assert rig.speed_mismatch(items([(540, None)])) is None


def test_wrong_speed_in_a_rip(tmp_path):
    # Typed as 1:00 and 0:45, recorded 35% long.
    x = np.concatenate([noise(1), music(81, 0.5), noise(3), music(60.75, 0.5, seed=1), noise(2)])
    plan, _ = rip(tmp_path, x, "First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n")
    found = checks(plan, "speed")
    assert len(found) == 1 and "45 rpm record played at 33⅓" in found[0][0]
    assert plan.length_note() is None          # not also "the turntable may run a little slow"


# --- channels ----------------------------------------------------------------------------------------------

def stereo(left_gain=1.0, right_gain=1.0, flip=False, secs=20, seed=0):
    """A track with its bass in the middle and its highs spread wide, as a record has them."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(secs * SR)) / SR
    bass = 0.4 * np.sin(2 * np.pi * 60 * t) * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * t)))
    l = bass + 0.08 * rng.normal(0, 1, len(t))
    r = bass + 0.08 * rng.normal(0, 1, len(t))
    if flip:
        r = -r
    return np.stack([l * left_gain + rng.normal(0, 3e-4, len(t)), r * right_gain + rng.normal(0, 3e-4, len(t))], axis=1)


def channels(tmp_path, *tracks):
    x = np.concatenate([noise(1), tracks[0], noise(2)] + ([tracks[1], noise(1)] if len(tracks) > 1 else []))
    lv = scan(write(tmp_path / "channels.aif", x))
    spans = [(1.2, 20.8)] + ([(23.2, 42.8)] if len(tracks) > 1 else [])
    return list(rig.channel_warnings(lv, spans).values()), lv, spans


def test_well_wired_channels_say_nothing(tmp_path):
    said, lv, spans = channels(tmp_path, stereo(), stereo(right_gain=0.95, seed=1))
    assert said == []
    assert rig.channel_correlation(lv, spans) > 0.8


def test_a_dead_channel(tmp_path):
    said, _, _ = channels(tmp_path, stereo(right_gain=0.0), stereo(right_gain=0.0, seed=1))
    assert len(said) == 1 and said[0].startswith("The right channel is next to silent")


def test_one_channel_quieter_on_every_track(tmp_path):
    said, _, _ = channels(tmp_path, stereo(left_gain=10 ** (-3 / 20)), stereo(left_gain=10 ** (-3 / 20), seed=1))
    assert len(said) == 1 and said[0].startswith("The left channel is 3.0 dB quieter than the right on every track")


def test_a_quieter_channel_on_one_track_is_the_mix(tmp_path):
    said, _, _ = channels(tmp_path, stereo(left_gain=10 ** (-3 / 20)), stereo(seed=1))
    assert said == []


def test_a_channel_wired_the_wrong_way_round(tmp_path):
    said, lv, spans = channels(tmp_path, stereo(flip=True), stereo(flip=True, seed=1))
    assert rig.channel_correlation(lv, spans) < -0.8
    assert len(said) == 1 and said[0].startswith("One channel is wired the wrong way round")


def test_a_mono_recording_has_no_channels_to_check(tmp_path):
    import subprocess
    path = tmp_path / "mono.wav"
    x = music(10, 0.5)[:, 0].astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_s24le", str(path)], input=x.tobytes(), check=True)
    lv = scan(path)
    assert rig.channel_warnings(lv, [(0.5, 9.5)]) == {}


# --- dropouts ----------------------------------------------------------------------------------------------

def test_a_dropout_in_the_music(tmp_path):
    x = np.concatenate([noise(1), music(20, 0.5)])
    x[int(6 * SR):int(6.012 * SR)] = 0.0              # 12 ms of digital silence, on both channels
    x[int(15 * SR):int(15.003 * SR)] = 0.0
    lv = scan(write(tmp_path / "dropout.aif", x))
    text, at = rig.dropout_warning(lv, "Gaze", 1.2, 20.8)
    assert at == pytest.approx(6.0, abs=0.001)
    assert text.startswith("“Gaze” cuts to digital silence 2 times (longest 12 ms), first at 0:06.000.")


def test_digital_silence_outside_the_music_or_on_one_channel_isnt_a_dropout(tmp_path):
    x = np.concatenate([np.zeros((SR, 2)), music(20, 0.5)])      # digital silence before the needle drop
    x[int(8 * SR):int(8.05 * SR), 1] = 0.0                       # and on one channel only
    lv = scan(write(tmp_path / "silence.aif", x))
    assert len(lv.zeros) >= 1
    assert rig.dropout_warning(lv, "Gaze", 1.2, 20.8) is None


def test_setup_checks_in_a_rip(tmp_path):
    x = np.concatenate([noise(1), music(20, 0.5), noise(3), music(20, 0.5, seed=1), noise(2)])
    x[int(30 * SR):int(30.01 * SR)] = 0.0
    plan, _ = rip(tmp_path, x)
    found = checks(plan, "dropout")
    assert len(found) == 1 and found[0][1].track == plan.items[1].id and found[0][1].at == pytest.approx(30.0, abs=0.001)
    assert not checks(plan, "hum") and not checks(plan, "channels") and not checks(plan, "speed")
