import argparse
import subprocess
from pathlib import Path

import numpy as np
import pytest

from vinylrip import VinylripError, audio, clean, cli


def parse(argv: list[str]):
    args = cli.build_parser().parse_args(argv)
    return args, cli.cleanup_options(args)


def test_no_cleanup_by_default():
    _, (spec, loud) = parse([])
    assert spec is None and loud is None


def test_clean_alone_is_standard():
    _, (spec, loud) = parse(["--clean"])
    assert spec.derumble and spec.declick == "normal" and not spec.dehiss and loud is None


def test_presets_and_overrides():
    _, (spec, _) = parse(["--clean", "heavy", "--declick", "strong", "--dehiss", "6"])
    assert (spec.derumble, spec.declick, spec.decrackle, spec.dehiss) == (True, "strong", "gentle", 6.0)


def test_optional_value_gives_back_a_file_name():
    args, (spec, _) = parse(["--declick", "rec.aif"])
    assert spec.declick == "normal" and Path("rec.aif") in args.files


def test_loud_negative_target():
    _, (_, loud) = parse(["--loud", "-8"])
    assert loud.target_lufs == -8 and loud.ceiling_dbtp == -1.0


@pytest.mark.parametrize("argv", [["--clean", "extreme"], ["--dehiss", "20"], ["--loud", "-2"],
                                  ["--keep-removed"], ["--clean-tracks", "2"], ["--declick", "max"]])
def test_bad_cleanup_options(argv):
    with pytest.raises(VinylripError):
        parse(argv)


def test_parse_positions():
    assert cli.parse_positions("1,3-5, 7") == {1, 3, 4, 5, 7}


def test_plan_ffmpeg_order_and_merge():
    notes = []
    spec = clean.CleanSpec(derumble=True, declick="normal", decrackle="strong", dehiss=6, mono_bass=100, backend="ffmpeg")
    stages = clean.plan(spec, notes)
    assert [s.step for s in stages] == ["declick", "derumble", "mono_bass", "dehiss"]
    assert stages[-1].params["nr"] == 8            # the decrackle stand-in merged into dehiss
    assert all(s.engine == "ffmpeg" for s in stages) and notes


def test_plan_without_plugins_falls_back(monkeypatch):
    monkeypatch.setattr(clean, "plugin_available", lambda step: False)
    notes = []
    stages = clean.plan(clean.CleanSpec(declick="gentle", backend="plugin"), notes)
    assert stages[0].engine == "ffmpeg" and stages[0].params["t"] == 6 and notes


def test_ffmpeg_filters():
    assert clean.ffmpeg_filter(clean.Stage("derumble", "ffmpeg", {"cutoff_hz": 20, "order": 10})) == \
        "asubcut=cutoff=20:order=10"
    assert clean.ffmpeg_filter(clean.Stage("declick", "ffmpeg", {"w": 55, "o": 75, "a": 2, "t": 5, "b": 4})) == \
        "adeclick=w=55:o=75:a=2:t=5:b=4"


@pytest.mark.parametrize("lufs,tp,expect", [
    (-14.0, -6.0, (4.5, False, False)),     # fits under the ceiling: plain gain
    (-14.0, -3.0, (4.5, True, False)),      # needs 2.5 dB of limiting
    (-18.0, -2.0, (5.0, True, True)),       # would need 7.5 dB: capped at 4
    (-8.0, -3.0, (0.0, False, False)),      # already louder than the target: left alone
    (-8.0, 0.5, (-1.5, False, False)),      # over the ceiling: turned down to it
])
def test_plan_gain(lufs, tp, expect):
    gain, limited, cap = clean.plan_gain(lufs, tp, clean.LoudSpec())
    assert (round(gain, 2), limited, cap) == expect


def test_find_gap_prefers_long_noisy_gap():
    db = np.full(100 * audio.FPS, -20.0)
    db[30 * audio.FPS:34 * audio.FPS] = -70.0   # surface noise
    db[60 * audio.FPS:62 * audio.FPS] = -180.0  # digital silence
    seg = lambda a, b: audio.Segment(a, b, a, b, None)
    segs = [seg(1, 30), seg(34, 60), seg(62, 99)]
    g = clean.find_gap(segs, 5.0, db)
    assert g == pytest.approx((35.15, 38.85))


def sine_file(path: Path, seconds=6.0, sr=48000):
    t = np.arange(int(seconds * sr)) / sr
    x = (0.3 * np.sin(2 * np.pi * 220 * t) + np.random.default_rng(0).normal(0, 0.01, len(t))).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_s24be", str(path)], input=x.tobytes(), check=True)


def test_ffmpeg_pass_stays_aligned(tmp_path):
    src = tmp_path / "TEST tone.aif"
    sine_file(src)
    info = audio.probe(src)
    stages = clean.plan(clean.CleanSpec(derumble=True, declick="normal", dehiss=8, backend="ffmpeg"), [])
    out = tmp_path / "out.wav"
    clean.run_ffmpeg_pass(src, out, stages, (0.5, 2.0), info)
    assert abs(audio.probe(out)["duration"] - info["duration"]) < 0.001
    assert clean.alignment_lag(src, out, info) == 0


def test_loudness_meter(tmp_path):
    src = tmp_path / "TEST tone.aif"
    sine_file(src)
    lufs, tp = audio.loudness(src)
    assert -16 < lufs < -10 and -11 < tp < -8
