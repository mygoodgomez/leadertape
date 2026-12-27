import subprocess
from pathlib import Path

import numpy as np
import pytest

from leadertape import LeadertapeError, cli
from leadertape.sound import audio, track_edges
from leadertape.sound.cleanup import clean, crackle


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
    _, (spec, _) = parse(["--clean", "heavy", "--declick", "strong", "--dehiss", "8"])
    assert (spec.derumble, spec.declick, spec.decrackle, spec.dehiss) == (True, "strong", "gentle", 8.0)


def test_dehiss_is_6_db_unless_asked_for_more_or_less():
    """Set by ear: on records where more could be heard to cost anything, 6 dB was best and 8 next, every time; 10
    and 12 last, and alike. So 6 is the default, and 10 the most."""
    assert parse(["--clean", "heavy"])[1][0].dehiss == 6.0
    assert parse(["--dehiss"])[1][0].dehiss == 6.0
    assert parse(["--dehiss", "10"])[1][0].dehiss == 10.0
    with pytest.raises(LeadertapeError, match="3 to 10 dB; more than 6 can dull hats"):
        parse(["--dehiss", "12"])


def test_optional_value_gives_back_a_file_name():
    args, (spec, _) = parse(["--declick", "rec.aif"])
    assert spec.declick == "normal" and "rec.aif" in args.files


def test_loud_negative_target():
    _, (_, loud) = parse(["--loud", "-8"])
    assert loud.target_lufs == -8 and loud.ceiling_dbtp == -1.0


@pytest.mark.parametrize("argv", [["--clean", "extreme"], ["--dehiss", "20"], ["--loud", "-2"],
                                  ["--keep-removed"], ["--clean-tracks", "2"], ["--declick", "max"]])
def test_bad_cleanup_options(argv):
    with pytest.raises(LeadertapeError):
        parse(argv)


def test_parse_positions():
    assert cli.parse_positions("1,3-5, 7") == {1, 3, 4, 5, 7}


def test_plan_order():
    notes = []
    spec = clean.CleanSpec(derumble=True, declick="normal", decrackle="strong", dehiss=6, mono_bass=100)
    stages = clean.plan(spec, notes)
    assert [s.step for s in stages] == ["declick", "decrackle", "derumble", "mono_bass", "dehiss"]
    assert [s.engine for s in stages] == ["targeted", "crackle", "fir", "fir", "hiss"] and not notes
    assert stages[1].params == {"k": crackle.LEVELS["strong"]} and stages[-1].params["nr"] == 6
    assert [[s.step for s in p] for p in clean.passes_of(stages)] == [      # declick and decrackle are passes of
        ["declick"], ["decrackle"], ["derumble", "mono_bass"], ["dehiss"]]   # their own; derumble, mono bass one


def test_decrackle_repairs_crackle_and_leaves_the_rest(tmp_path):
    """Crackle on a quiet tone with surface noise is rebuilt, a chunk at a time, and the result stays in step and
    the same length."""
    sr = 48000
    t = np.arange(45 * sr) / sr                                   # longer than a chunk, so it's cut in three
    rng = np.random.default_rng(1)
    hiss = rng.normal(0, 3e-4, (2, len(t)))                       # a record's surface noise, about −70 dBFS
    x = (np.stack([0.05 * np.sin(2 * np.pi * 220 * t), 0.05 * np.sin(2 * np.pi * 330 * t)]) + hiss).astype(np.float32)
    at = rng.choice(np.arange(sr, len(t) - sr), 60, replace=False)
    dirty = x.copy()
    ch = rng.integers(0, 2, len(at))
    dirty[ch, at] += rng.choice([-1, 1], len(at)) * 0.2
    src, out = tmp_path / "in.wav", tmp_path / "out.wav"
    audio.run_ffmpeg(["-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                      "-c:a", "pcm_f32le", str(src)], input=np.ascontiguousarray(dirty.T).tobytes())
    info = audio.probe(src)
    stage = clean.plan(clean.CleanSpec(decrackle="normal"), [])[0]
    clean.run_crackle_pass(src, out, stage, info)
    y = clean.read_segment(out, None, None, audio.probe(out))
    assert y.shape == x.shape
    assert np.abs(y - x)[ch, at].max() < 0.02                     # every tick rebuilt
    near = np.zeros(x.shape, bool)
    for c, a in zip(ch, at):
        near[c, a - 48:a + 48] = True
    assert np.abs(y - dirty)[~near].max() < 0.005                 # elsewhere, at most a peak of the hiss
    assert clean.alignment_lag(src, out, info) == 0


def test_cleaned_audio_is_made_again_when_the_crackle_detector_changes(monkeypatch):
    stages = clean.plan(clean.CleanSpec(decrackle="normal"), [])
    before = clean.chain_key(stages, None)
    monkeypatch.setattr(crackle, "VERSION", crackle.VERSION + 1)
    assert clean.chain_key(stages, None) != before


@pytest.mark.parametrize("sr", [44100, 96000])
def test_derumble_filter_is_as_sharp_at_any_rate(sr):
    h = clean.derumble_fir(sr, clean.DERUMBLE_HZ, clean.DERUMBLE_ORDER)
    assert np.allclose(h, h[::-1])                                   # symmetric: no phase shift
    f = np.fft.rfftfreq(8 * len(h), 1 / sr)
    db = 20 * np.log10(np.abs(np.fft.rfft(h, 8 * len(h))) + 1e-12)
    at = lambda hz: db[np.argmin(np.abs(f - hz))]
    assert at(10) < -40 and at(20) == pytest.approx(-3, abs=0.5) and at(25) > -0.2
    assert all(abs(at(hz)) < 0.01 for hz in (40, 100, 1000, 10000))


def test_derumble_removes_rumble_and_leaves_the_kick(tmp_path):
    """On a recording longer than a chunk: rumble out, the kick's waveform and peaks as they were, in step."""
    from scipy.signal import butter, oaconvolve, sosfiltfilt
    sr, n = 44100, 44100 * 45
    t = np.arange(n) / sr
    music = np.zeros(n)
    for s in range(sr // 4, n - sr, sr // 2):                      # kicks: a 55 Hz body and a click
        k = np.arange(int(0.3 * sr))
        music[s:s + len(k)] += 0.6 * np.sin(2 * np.pi * 55 * k / sr) * np.exp(-k / (0.07 * sr))
        music[s:s + 20] += 0.2
    music += 0.05 * np.sin(2 * np.pi * 1000 * t)
    rumble = 0.05 * np.sin(2 * np.pi * 8 * t)
    x = np.stack([music + rumble, music - rumble]).astype(np.float32)    # warp rumble is mostly vertical
    src, out = tmp_path / "TEST rumble.aif", tmp_path / "out.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_s24be", str(src)], input=x.T.tobytes(), check=True)
    info = audio.probe(src)
    clean.run_fir_pass(src, out, clean.plan(clean.CleanSpec(derumble=True), []), info)
    y = clean.read_segment(out, None, None, info).astype(np.float64)
    x = clean.read_segment(src, None, None, info).astype(np.float64)
    assert y.shape == x.shape
    h = clean.derumble_fir(sr, clean.DERUMBLE_HZ, clean.DERUMBLE_ORDER)
    whole = oaconvolve(x, h[None, :], mode="full", axes=1)[:, len(h) // 2:len(h) // 2 + n]
    assert np.abs(y - whole).max() < 1e-4                         # chunked: the same as in one go
    level = lambda z, band: 10 * np.log10((sosfiltfilt(butter(4, band, "bandpass", fs=sr, output="sos"), z, axis=1)[:, sr:-sr] ** 2).mean())
    assert level(y, [5, 12]) < level(x, [5, 12]) - 30
    kick = lambda z: sosfiltfilt(butter(4, [30, 150], "bandpass", fs=sr, output="sos"), z, axis=1)[:, sr:-sr]
    assert 10 * np.log10(((kick(y) - kick(x)) ** 2).sum() / (kick(x) ** 2).sum()) < -40
    assert np.abs(y).max() <= np.abs(x).max()
    assert clean.alignment_lag(src, out, info) == 0


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
@pytest.mark.parametrize("hz", [40, 100, 300])
def test_mono_bass_filter_has_the_old_magnitude_and_no_phase(sr, hz):
    """The side's filter: a 2nd-order Butterworth's magnitude squared, as the two 2-pole high-passes it was made
    of, at any rate and any cutoff the setting allows, but symmetric: no phase shift."""
    h = clean.zero_phase_fir(sr, clean.mono_bass_highpasses(hz))
    assert len(h) == sr | 1 and np.allclose(h, h[::-1])
    f = np.fft.rfftfreq(8 * len(h), 1 / sr)
    db = 20 * np.log10(np.abs(np.fft.rfft(h, 8 * len(h))) + 1e-12)
    at = lambda k: db[np.argmin(np.abs(f - k * hz))]
    assert at(1) == pytest.approx(-6.02, abs=0.05)
    assert at(0.5) == pytest.approx(-24.6, abs=0.2)
    assert at(2) == pytest.approx(-0.53, abs=0.02) and at(4) == pytest.approx(-0.03, abs=0.01)
    assert abs(at(20)) < 0.001


def stereo_file(path: Path, left: np.ndarray, right: np.ndarray, sr: int) -> Path:
    """A stereo 32-bit float WAV, so the samples are kept exactly."""
    x = np.stack([left, right]).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(path)], input=np.ascontiguousarray(x.T).tobytes(), check=True)
    return path


def tone_at(z: np.ndarray, hz: float, sr: int) -> tuple[float, float]:
    """(amplitude, phase in degrees) of the sine at `hz` in z, by least squares."""
    t = np.arange(len(z)) / sr
    (a, b), *_ = np.linalg.lstsq(np.stack([np.sin(2 * np.pi * hz * t), np.cos(2 * np.pi * hz * t)], axis=1), z,
                                 rcond=None)
    return float(np.hypot(a, b)), float(np.degrees(np.arctan2(b, a)))


def cleaned_whole(src: Path, workdir: Path, spec: "clean.CleanSpec") -> tuple[np.ndarray, np.ndarray]:
    """The whole of src cleaned as a rip cleans it (a Cleaner's span), and the original, both float64."""
    info = audio.probe(src)
    out, offset = clean.Cleaner(src, workdir, clean.plan(spec, []), None, []).span(0.0, info["duration"])
    assert offset == 0.0
    return clean.read_segment(src, None, None, info).astype(np.float64), \
        clean.read_segment(out, None, None, audio.probe(out)).astype(np.float64)


def kicks(n: int, sr: int) -> np.ndarray:
    """Kicks, a 55 Hz body and a click, twice a second, and a 1 kHz tone: the mid's music."""
    music = 0.05 * np.sin(2 * np.pi * 1000 * np.arange(n) / sr)
    for s in range(sr // 4, n - sr, sr // 2):
        k = np.arange(int(0.3 * sr))
        music[s:s + len(k)] += 0.5 * np.sin(2 * np.pi * 55 * k / sr) * np.exp(-k / (0.07 * sr))
        music[s:s + 20] += 0.2
    return music


@pytest.mark.parametrize("hz", [100, 300])
def test_mono_bass_leaves_the_mid_and_keeps_the_side_in_step(tmp_path, hz):
    """Over a recording longer than a chunk: the mid comes through as it was, sample for sample; the side keeps
    its level and timing above the cutoff and loses what's below it. The span checks alignment_lag, but that
    only sees the mid, so the side's timing is checked here: under 1° at twice the cutoff (one sample is 1.5° at
    200 Hz)."""
    from scipy.signal import oaconvolve
    sr = 48000
    n = sr * 45
    t = np.arange(n) / sr
    rng = np.random.default_rng(2)
    mid = kicks(n, sr) + rng.normal(0, 0.01, n)
    side = 0.2 * np.sin(2 * np.pi * 2 * hz * t) + 0.2 * np.sin(2 * np.pi * hz / 2 * t) + rng.normal(0, 0.001, n)
    src = stereo_file(tmp_path / "TEST wide.wav", mid + side, mid - side, sr)
    x, y = cleaned_whole(src, tmp_path, clean.CleanSpec(mono_bass=hz))
    assert y.shape == x.shape                                          # the same length
    assert np.abs((y[0] + y[1]) / 2 - (x[0] + x[1]) / 2).max() < 1e-6  # the mid, to float precision
    s_in, s_out = ((z[0] - z[1]) / 2 for z in (x, y))
    h = clean.zero_phase_fir(sr, clean.mono_bass_highpasses(hz))
    whole = oaconvolve(s_in, h)[len(h) // 2:len(h) // 2 + n]
    assert np.abs(s_out - whole).max() < 1e-5                          # chunked: the same as in one go
    inner = slice(sr, n - sr)                                          # away from the ends
    a_in, p_in = tone_at(s_in[inner], 2 * hz, sr)
    a_out, p_out = tone_at(s_out[inner], 2 * hz, sr)
    assert 20 * np.log10(a_out / a_in) == pytest.approx(-0.53, abs=0.05)
    assert abs((p_out - p_in + 180) % 360 - 180) < 1.0                 # in step with the mid
    below = 20 * np.log10(tone_at(s_out[inner], hz / 2, sr)[0] / tone_at(s_in[inner], hz / 2, sr)[0])
    assert below == pytest.approx(-24.6, abs=0.5)                      # below the cutoff: gone


def test_mono_bass_does_nothing_to_a_mono_recording(tmp_path):
    src = tmp_path / "TEST tone.wav"
    sr = 48000
    x = (0.3 * np.sin(2 * np.pi * 50 * np.arange(5 * sr) / sr)).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(src)], input=x.tobytes(), check=True)
    a, b = cleaned_whole(src, tmp_path, clean.CleanSpec(mono_bass=100))
    assert np.array_equal(a, b)


def test_derumble_and_mono_bass_are_both_applied(tmp_path):
    """Both are fir stages, next to each other, so they run as one pass: neither may be left out of it."""
    from scipy.signal import oaconvolve
    sr = 48000
    n = sr * 25
    t = np.arange(n) / sr
    rumble = 0.05 * np.sin(2 * np.pi * 8 * t)
    mid = kicks(n, sr) + rumble
    side = rumble + 0.2 * np.sin(2 * np.pi * 50 * t) + 0.2 * np.sin(2 * np.pi * 400 * t)
    src = stereo_file(tmp_path / "TEST wide rumble.wav", mid + side, mid - side, sr)
    spec = clean.CleanSpec(derumble=True, mono_bass=100)
    assert [[s.step for s in p] for p in clean.passes_of(clean.plan(spec, []))] == [["derumble", "mono_bass"]]
    x, y = cleaned_whole(src, tmp_path, spec)
    inner = slice(sr, n - sr)
    m_in, m_out, s_in, s_out = (((z[0] + c * z[1]) / 2)[inner] for c in (1, -1) for z in (x, y))
    change = lambda hz, a, b: 20 * np.log10(tone_at(b, hz, sr)[0] / tone_at(a, hz, sr)[0])
    assert change(8, m_in, m_out) < -40 and change(8, s_in, s_out) < -40        # derumble, on both
    assert change(50, s_in, s_out) == pytest.approx(-24.6, abs=0.5)             # mono bass, on the side
    assert abs(change(400, s_in, s_out)) < 0.05 and abs(change(1000, m_in, m_out)) < 0.01
    h = clean.derumble_fir(sr, clean.DERUMBLE_HZ, clean.DERUMBLE_ORDER)
    assert np.abs(m_out - oaconvolve(x.mean(axis=0), h)[len(h) // 2:len(h) // 2 + n][inner]).max() < 1e-5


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
    db = np.full(100 * track_edges.FPS, -20.0)
    db[30 * track_edges.FPS:34 * track_edges.FPS] = -70.0   # surface noise
    db[60 * track_edges.FPS:62 * track_edges.FPS] = -180.0  # digital silence
    seg = lambda a, b: track_edges.Segment(a, b, a, b, None)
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
    stages = [clean.without_gap(s) for s in clean.plan(clean.CleanSpec(dehiss=8), [])]   # (afftdn: no gap)
    out = tmp_path / "out.wav"
    clean.run_ffmpeg_pass(src, out, stages, info)
    assert abs(audio.probe(out)["duration"] - info["duration"]) < 0.001
    assert clean.alignment_lag(src, out, info) == 0


def float_file(path: Path, x: np.ndarray, sr: int) -> None:
    """(channels, n) as a 32-bit float WAV, so a level far below 24 bits' floor survives."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(len(x)), "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(path)], input=x.T.astype(np.float32).tobytes(), check=True)


def dehissed(tmp_path: Path, x: np.ndarray, sr: int = 48000) -> np.ndarray:
    """x through dehiss at 8 dB, the noise learned from 1–4 s of it, as (channels, n)."""
    src, out = tmp_path / "in.wav", tmp_path / "out.wav"
    float_file(src, x, sr)
    info = audio.probe(src)
    clean.run_hiss_pass(src, out, clean.plan(clean.CleanSpec(dehiss=8), [])[0], info,
                        clean.Learned([(src, (1.0, 4.0), (1.0, 4.0))], []))
    return clean.read_segment(out, None, None, info).astype(np.float64)


@pytest.mark.parametrize("hiss_dbfs", [-30, -50, -70])
def test_dehiss_takes_the_db_asked_for_however_loud_the_hiss(tmp_path, hiss_dbfs):
    """Plain hiss comes out 8 dB quieter (within 0.5 dB) at any level."""
    sr = 48000
    x = np.random.default_rng(2).normal(0, 10 ** (hiss_dbfs / 20), (2, 10 * sr))
    y = dehissed(tmp_path, x, sr)
    a, b = 5 * sr, 9 * sr
    assert 10 * np.log10(np.mean(x[:, a:b] ** 2) / np.mean(y[:, a:b] ** 2)) == pytest.approx(8.0, abs=0.5)


def test_dehiss_is_alike_at_any_recording_level(tmp_path):
    """The same hiss and quiet sound recorded 20 dB lower come out the same, 20 dB lower: a quiet rip is treated
    as a loud one is."""
    sr = 48000
    rng = np.random.default_rng(4)
    x = rng.normal(0, 10 ** (-60 / 20), (2, 8 * sr))
    t = np.arange(8 * sr) / sr
    x[:, 5 * sr:] += 10 ** (-40 / 20) * np.sin(2 * np.pi * 3000 * t[5 * sr:])
    full = dehissed(tmp_path, x, sr)
    quiet = dehissed(tmp_path, x / 10, sr) * 10
    assert 10 * np.log10(np.sum((quiet - full) ** 2) / np.sum(full ** 2)) < -40


def test_dehiss_keeps_a_quiet_sound_over_the_hiss(tmp_path):
    """A quiet sound (band noise at 2.6–3.4 kHz) over hiss at −70 dBFS keeps its level within 1 dB when it's 20 dB
    over the hiss in its band, and loses under 3 dB when it's only 10 dB over."""
    from scipy.signal import butter, sosfiltfilt

    sr, n = 48000, 12 * 48000
    band = butter(4, [2600, 3400], "bandpass", fs=sr, output="sos")
    power = lambda y: np.mean(sosfiltfilt(band, y) ** 2)
    for over, at_least in ((20, -1.0), (10, -3.0)):
        rng = np.random.default_rng(3)
        hiss = rng.normal(0, 10 ** (-70 / 20), (2, n))
        sound = sosfiltfilt(band, rng.normal(0, 1, n))
        sound[:6 * sr] = 0
        sound *= np.sqrt(power(hiss[0]) * 10 ** (over / 10) / power(sound[6 * sr:]))
        y = dehissed(tmp_path, hiss + sound, sr).mean(axis=0)[7 * sr:11 * sr]
        s = sound[7 * sr:11 * sr]
        assert 20 * np.log10(np.dot(y, s) / np.dot(s, s)) > at_least, over


def test_dehiss_version_cleans_again(monkeypatch):
    stages = clean.plan(clean.CleanSpec(dehiss=8), [])
    before = clean.chain_key(stages, (1.0, 4.0))
    monkeypatch.setattr(clean.hiss, "VERSION", clean.hiss.VERSION + 1)
    assert clean.chain_key(stages, (1.0, 4.0)) != before
    fallback = [clean.without_gap(s) for s in stages]                   # afftdn's, with no gap, has its own
    before = clean.chain_key(fallback, None)
    monkeypatch.setattr(clean, "AFFTDN_VERSION", clean.AFFTDN_VERSION + 1)
    assert clean.chain_key(fallback, None) != before


def test_loudness_meter(tmp_path):
    src = tmp_path / "TEST tone.aif"
    sine_file(src)
    lufs, tp = audio.loudness(src)
    assert -16 < lufs < -10 and -11 < tp < -8


def test_targeted_declick_fixes_clicks_and_leaves_drums(tmp_path):
    from leadertape.sound.cleanup import clicks
    sr = 48000
    rng = np.random.default_rng(1)
    n = sr * 4
    t = np.arange(n) / sr
    music = 0.2 * np.sin(2 * np.pi * 110 * t) + rng.normal(0, 0.003, n)
    for s in range(0, n - sr // 10, sr // 4):              # "hats": 40 ms noise bursts, 16 a second
        k = int(0.04 * sr)
        music[s:s + k] += rng.normal(0, 0.15, k) * np.exp(-np.arange(k) / (0.01 * sr))
    x = np.stack([music, music]).astype(np.float32)
    dirty = x.copy()
    spots = [int(sr * v) for v in (0.37, 1.13, 2.61, 3.3)]  # between the hats
    for p in spots:
        dirty[0, p:p + 6] += np.array([0.6, -0.5, 0.4, -0.3, 0.2, -0.1])
    assert len(clicks.detect(x, sr, clicks.LEVELS["normal"])) == 0        # the hats aren't clicks
    found = clicks.detect(dirty, sr, clicks.LEVELS["normal"])
    assert len(found) == len(spots)
    y, done = clicks.repair(dirty, sr, clicks.LEVELS["normal"])
    for p in spots:
        assert np.abs(y - x)[:, p - 24:p + 30].max() < 0.3 * np.abs(dirty - x)[:, p - 24:p + 30].max()
    untouched = np.ones((2, n), bool)
    for c in done:
        untouched[list(c.channels), c.start:c.end] = False
    assert np.array_equal(y[untouched], dirty[untouched])                 # nothing else changes


def test_targeted_pass_keeps_length_and_alignment(tmp_path):
    src = tmp_path / "TEST tone.aif"
    sine_file(src, seconds=45)                               # crosses a 20 s chunk boundary
    info = audio.probe(src)
    out = tmp_path / "out.wav"
    clean.run_targeted_pass(src, out, clean.Stage("declick", "targeted", {"k": 14.0}), info)
    assert abs(audio.probe(out)["duration"] - info["duration"]) < 1e-4
    assert clean.alignment_lag(src, out, info) == 0


def test_kick_attack_is_not_a_click():
    from leadertape.sound.cleanup import clicks
    sr = 48000
    n = sr * 2
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.002, (2, n))
    for s in range(sr // 4, n - sr // 4, sr // 2):     # kicks: a 0.5 ms beater click, then a 60 Hz body
        k = np.arange(int(0.3 * sr))
        body = 0.5 * np.sin(2 * np.pi * 60 * k / sr) * np.exp(-k / (0.08 * sr))
        x[:, s:s + len(k)] += body
        x[:, s:s + 24] += 0.4 * np.hanning(24) * np.where(np.arange(24) % 2, 1, -1)
    assert clicks.detect(x.astype(np.float32), sr, clicks.LEVELS["strong"]) == []


def gritty_synth(sr: int, seconds: float, at: tuple[float, float], rng) -> np.ndarray:
    """A pad, with a gritty synth from at[0] to at[1] s: a spike every 23 ms, each a sharp edge the detector
    would take for a click on its own, at an even level (so nothing starts a sound)."""
    n = int(sr * seconds)
    t = np.arange(n) / sr
    x = 0.1 * np.sin(2 * np.pi * 220 * t) + rng.normal(0, 0.003, n)
    for s in np.arange(at[0], at[1], 0.023):
        p = int(s * sr)
        x[p:p + 6] += np.array([0.5, -0.4, 0.3, -0.2, 0.1, -0.05])
    return np.stack([x, x])


def click(x: np.ndarray, sr: int, s: float) -> None:
    p = int(s * sr)
    x[:, p:p + 6] += np.array([0.6, -0.5, 0.4, -0.3, 0.2, -0.1])


@pytest.mark.parametrize("level", ["gentle", "normal", "strong"])
def test_a_gritty_synth_is_not_clicks(level, monkeypatch):
    """Spikes that come evenly spaced, as a synth's do, are the music; a click on its own (even 1.5 s from the
    synth) is still a click. Without that test the synth is nearly a hundred clicks."""
    from leadertape.sound.cleanup import clicks
    sr = 48000
    x = gritty_synth(sr, 8, (3.0, 5.0), np.random.default_rng(4))
    for s in (0.7, 1.5, 6.5, 7.4):
        click(x, sr, s)
    found = [c.start / sr for c in clicks.detect(x.astype(np.float32), sr, clicks.LEVELS[level])]
    assert found == pytest.approx([0.7, 1.5, 6.5, 7.4], abs=0.002)
    monkeypatch.setattr(clicks.crackle, "evenly_spaced", lambda e, line, at, sr, *rest: np.zeros(len(at), bool))
    assert len(clicks.detect(x.astype(np.float32), sr, clicks.LEVELS[level])) > 80


def test_clicks_close_together_are_still_clicks():
    """A double click, or a few on a dusty stretch, are all clicks: five within 100 ms too, which the old burst
    rule took for the music."""
    from leadertape.sound.cleanup import clicks
    sr = 48000
    x = gritty_synth(sr, 4, (0.0, 0.0), np.random.default_rng(5))
    at = (1.0, 1.04, 2.0, 2.017, 2.043, 2.06, 2.09, 3.5)
    for s in at:
        click(x, sr, s)
    found = [c.start / sr for c in clicks.detect(x.astype(np.float32), sr, clicks.LEVELS["gentle"])]
    assert found == pytest.approx(at, abs=0.002)


def test_cleaned_audio_is_made_again_when_the_click_detector_changes(monkeypatch):
    from leadertape.sound.cleanup import clicks
    stages = clean.plan(clean.CleanSpec(declick="normal"), [])
    before = clean.chain_key(stages, None)
    monkeypatch.setattr(clicks, "VERSION", clicks.VERSION + 1)
    assert clean.chain_key(stages, None) != before


def rbj(kind: str, hz: float, db: float, q: float, sr: int):
    """The RBJ cookbook biquad, as the Web Audio lowshelf, highshelf (slope 1) and peaking filters define it."""
    A, w0 = 10 ** (db / 40), 2 * np.pi * hz / sr
    cw, sw = np.cos(w0), np.sin(w0)
    if kind == "peaking":
        alpha = sw / (2 * q)
        return [1 + alpha * A, -2 * cw, 1 - alpha * A], [1 + alpha / A, -2 * cw, 1 - alpha / A]
    alpha = sw / 2 * np.sqrt(2)
    r = 2 * np.sqrt(A) * alpha
    if kind == "highshelf":
        return ([A * ((A + 1) + (A - 1) * cw + r), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - r)],
                [(A + 1) - (A - 1) * cw + r, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - r])
    return ([A * ((A + 1) - (A - 1) * cw + r), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - r)],
            [(A + 1) + (A - 1) * cw + r, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - r])


def test_eq_is_the_browsers_filters():
    """The page previews the EQ with Web Audio's lowshelf, peaking and highshelf filters; ffmpeg's must match."""
    from scipy.signal import freqz
    sr = 48000
    eq = clean.EqSpec(low_shelf_hz=60, low_shelf_db=-1.5, bell_hz=4000, bell_db=2, bell_q=1.4,
                      high_shelf_hz=6000, high_shelf_db=-3)
    x = np.zeros(sr, np.float32)
    x[0] = 1.0
    y = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                        "-af", eq.ffmpeg_filter(), "-f", "f32le", "-"], input=x.tobytes(), capture_output=True).stdout
    H = np.abs(np.fft.rfft(np.frombuffer(y, np.float32).astype(np.float64)))
    bands = [rbj("lowshelf", 60, -1.5, 0, sr), rbj("peaking", 4000, 2, 1.4, sr), rbj("highshelf", 6000, -3, 0, sr)]
    for f in (30, 60, 200, 1000, 3000, 4000, 6000, 10000, 16000):
        want = sum(20 * np.log10(abs(freqz(b, a, worN=[2 * np.pi * f / sr])[1][0])) for b, a in bands)
        assert 20 * np.log10(H[f]) == pytest.approx(want, abs=0.05)


def test_eq_leaves_flat_bands_out():
    assert clean.EqSpec().ffmpeg_filter() == "anull"
    assert clean.EqSpec().describe() == "EQ: flat"
    eq = clean.EqSpec(high_shelf_hz=11000, high_shelf_db=-6)
    assert eq.ffmpeg_filter().startswith("highshelf") and "," not in eq.ffmpeg_filter()
    assert clean.EqSpec(low_shelf_hz=50, low_shelf_db=-1.3, bell_hz=4300, bell_db=0.8, bell_q=1.4).describe() == \
        "EQ: low shelf -1.3 dB below 50 Hz, bell +0.8 dB at 4.3 kHz (Q 1.4)"


def test_an_eq_boost_on_a_24_bit_recording_goes_over_full_scale_rather_than_clip(tmp_path):
    """ffmpeg filters a 24-bit file as integers, which clip at 0 dBFS: the EQ runs in float, so a boost on a hot
    recording keeps its peaks, to be turned down after, instead of having them cut off."""
    src, out = tmp_path / "TEST hot.aif", tmp_path / "TEST eq.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1:sample_rate=48000",
                    "-af", "volume=7", "-c:a", "pcm_s24be", str(src)], check=True)       # about −1 dBFS
    clean.apply_eq(src, 0.0, 1.0, out, clean.EqSpec(low_shelf_hz=500, low_shelf_db=4.0))
    assert audio.peak_db(out) > 2.0


def test_alimiter_holds_the_ceiling_and_length(tmp_path):
    src = tmp_path / "TEST tone.aif"
    sine_file(src)
    out = tmp_path / "loud.wav"
    clean.render_loud(src, 1.0, 5.0, out, 12.0, -1.0, "alimiter")
    assert abs(audio.probe(out)["duration"] - 4.0) < 1e-3
    assert audio.loudness(out)[1] <= -0.9


def test_loudness_uses_leadertapes_limiter(tmp_path):
    """The limiter a rip uses: the right length, in step with the original, under the ceiling by ffmpeg's
    meter, and a steady tone turned down, not reshaped."""
    src = tmp_path / "TEST tone.aif"
    sine_file(src)
    out = tmp_path / "loud.wav"
    clean.render_loud(src, 1.0, 5.0, out, 14.0, -1.0, clean.LIMITER)
    assert abs(audio.probe(out)["duration"] - 4.0) < 1e-3
    assert audio.loudness(out)[1] <= -1.0
    info = audio.probe(src)
    a = clean.read_segment(src, 1.0, 5.0, info)[0].astype(np.float64)
    b = clean.read_segment(out, None, None, audio.probe(out))[0].astype(np.float64)
    n = min(len(a), len(b))
    a, b = a[4800:n - 4800], b[4800:n - 4800]                # past the first peak, and the end

    def residual_db(x, gain):
        return 20 * np.log10(np.sqrt(np.mean((b - gain * x) ** 2) / np.mean(b ** 2)))

    g = np.sum(a * b) / np.sum(a ** 2)
    # The tone peaks near −9.4 dBFS (0.3 plus noise), so 14 dB of gain puts it about 5.5 dB over the
    # −1 dBTP ceiling: the limiter should leave roughly 8.5 dB of it, not pass it all or crush it.
    assert 8 < 20 * np.log10(g) < 9.5
    # In step: a sample either way nulls far worse (at 220 Hz, one sample is about −23 dB).
    assert residual_db(a, g) < min(residual_db(np.roll(a, s), g) for s in (-1, 1)) - 10
    # Turned down, not reshaped: the gain rides the noise peaks by a fraction of a dB, so a fixed gain
    # doesn't null it deeply, but a gain that moves over 20 ms leaves almost nothing.
    w = 960
    k = np.ones(w) / w
    moving = np.convolve(a * b, k, "same") / np.convolve(a * a, k, "same")
    r = (b - moving * a)[w:-w]
    assert 20 * np.log10(np.sqrt(np.mean(r ** 2) / np.mean(b[w:-w] ** 2))) < -45


def test_the_report_names_the_limiter():
    _, _, _, chain = clean.plan_chain(None, clean.LoudSpec(), 0.0, [], np.zeros(10), [])
    assert "Leadertape's true-peak limiter" in chain[-1]


def test_a_marked_click_is_repaired_in_the_stretches_it_is_in(tmp_path):
    """A click marked by hand, with no other cleanup: the stretch it's in has it repaired, in its window and nowhere
    else, and is named for it, so it's made again (and only it) when the marks change; a stretch without it is
    the recording as it is. The report says how many were cleaned."""
    from leadertape.sound.cleanup import clicks
    from takes import big_pop
    from test_clicks import tone_and_noise
    sr = 48000
    x = 0.3 * tone_and_noise(sr, 12.0, seed=2)
    pop = big_pop(sr, 2)
    x[0, 3 * sr:3 * sr + len(pop)] += pop
    x[1, 3 * sr:3 * sr + len(pop)] += 0.7 * pop
    src = stereo_file(tmp_path / "rec.wav", x[0], x[1], sr)
    lo = 3 * sr - sr
    found = clicks.find_marked(x[:, lo:4 * sr], sr, lo, (int(2.9 * sr), int(3.1 * sr)))
    assert found and abs(found.peak - 3 * sr) < 0.001 * sr
    notes: list[str] = []
    work = tmp_path / "work"
    work.mkdir()
    cleaner = clean.Cleaner(src, work, [], None, notes, marks=[found])
    out, offset = cleaner.span(2.5, 3.5)
    y = clean.read_segment(out, None, None, audio.probe(out)).astype(np.float64)
    a = round(offset * sr)
    was = x[:, a:a + y.shape[1]].astype(np.float32).astype(np.float64)
    changed = np.flatnonzero(np.any(y != was, axis=0)) + a
    assert changed.size and changed.min() >= found.start and changed.max() < found.end
    near = slice(3 * sr - int(0.002 * sr) - a, 3 * sr + int(0.006 * sr) - a)
    clean_x = (0.3 * tone_and_noise(sr, 12.0, seed=2))[:, a:a + y.shape[1]]
    assert np.sum((was[:, near] - clean_x[:, near]) ** 2) / np.sum((y[:, near] - clean_x[:, near]) ** 2) > 10 ** 0.9
    # Without the mark, the same stretch is another file, the recording as it is; and a stretch away from it, too.
    plain = clean.Cleaner(src, work, [], None, [])
    other, _ = plain.span(2.5, 3.5)
    assert other != out and np.array_equal(clean.read_segment(other, None, None, audio.probe(other)), was.astype(np.float32))
    assert cleaner.span(8.0, 9.0)[0] == plain.span(8.0, 9.0)[0]
    cleaner.note_clicks()
    assert cleaner.marked == 1 and notes == ["1 click marked by hand was cleaned."]


def test_every_stretch_of_groove_noise_is_found_and_a_side_change_splits_its_gap():
    """The lead-in, each gap, the run-out; a gap where the needle was off the record gives the run-out before the
    lift and the lead-in after the drop, and says where the side changes. The longest stretch comes first (the gap
    `find_gap` gives), and none is longer than GAP_MAX."""
    fps = track_edges.FPS
    db = np.full(200 * fps, -20.0)                       # music
    db[0:5 * fps] = -62.0                                # lead-in of side A
    db[60 * fps:64 * fps] = -62.0                        # a gap between two tracks
    db[110 * fps:116 * fps] = -62.0                      # side A's run-out...
    db[116 * fps:121 * fps] = -100.0                     # ...the needle off the record...
    db[121 * fps:124 * fps] = -60.0                      # ...and side B's lead-in
    db[185 * fps:200 * fps] = -60.0                      # side B's run-out, 15 s
    seg = lambda a, b: track_edges.Segment(a, b, a, b, None)
    found = clean.noise_map([seg(5, 60), seg(64, 110), seg(124, 185)], 2.0, db)
    assert found.sides == [118.0]                                # (in the needle-up stretch, 116-121 s + 2)
    # Starting 2 s into the recording: the lead-in from 0.3 s after the needle drop, each gap 0.15 s off the music,
    # the run-out before the lift and the lead-in after the drop 0.3 s off them, the last run-out cut to 10 s.
    assert found.stretches == [(187.3, 197.3), (2.3, 6.84), (62.15, 65.85), (112.15, 117.69), (123.3, 125.85)]
    assert list(found.side(np.array([g[0] for g in found.stretches]))) == [1, 0, 0, 0, 1]
    assert clean.find_gap([seg(5, 60), seg(64, 110), seg(124, 185)], 2.0, db) == found.stretches[0]


def test_dehiss_says_how_far_it_went_and_warns_when_it_took_more_than_the_hiss(tmp_path):
    """The dehiss pass measures how far it turned the groove noise down (8 dB asked for, within 0.5), and what it took
    out of the stretch it cleaned against the most it takes out of plain groove noise. Hiss like what was learned
    gives no warning; broadband sound 3 dB over it, partly taken for hiss, does (as an ambient pad would)."""
    sr = 48000
    rng = np.random.default_rng(20)
    learned = rng.normal(0, 10 ** (-60 / 20), (2, 4 * sr))
    stage = clean.plan(clean.CleanSpec(dehiss=8), [])[0]
    checks = {}
    for over_db in (0, 3):
        x = np.concatenate([learned, rng.normal(0, 10 ** ((-60 + over_db) / 20), (2, 20 * sr))], axis=1)
        src, out = tmp_path / f"in-{over_db}.wav", tmp_path / f"out-{over_db}.wav"
        float_file(src, x, sr)
        info = audio.probe(src)
        checks[over_db] = clean.run_hiss_pass(src, out, stage, info, clean.Learned([(src, (0.5, 3.5), (0.5, 3.5))], []))
        assert checks[over_db].reached_db == pytest.approx(8.0, abs=0.5)
    assert clean.hiss_warning(checks[0]) is None and clean.hiss_warning(None) is None
    said = clean.hiss_warning(checks[3])
    assert said and said.startswith("dehiss took out 2.1 dB more") and "it may be taking some music" in said


def test_a_stretch_with_a_click_is_learned_from_and_one_with_a_tail_of_music_isnt(tmp_path):
    """A stretch of groove noise with a click in it is learned from (the click is left out of what's learned), and
    comes down the dB asked for; one where a note is still dying away isn't learned from, as it doesn't come down as
    plain hiss does. The first, the longest, always is."""
    sr = 48000
    rng = np.random.default_rng(21)
    x = rng.normal(0, 10 ** (-60 / 20), (2, 16 * sr))
    x[:, 6 * sr:6 * sr + 30] += 0.2                                  # a click in the second stretch
    t = np.arange(4 * sr) / sr
    x[:, 10 * sr:14 * sr] += 10 ** (-40 / 20) * np.exp(-t / 0.8) * np.sin(2 * np.pi * 3000 * t)  # a tail, in the third
    src, out = tmp_path / "in.wav", tmp_path / "out.wav"
    float_file(src, x, sr)
    info = audio.probe(src)
    stage = clean.plan(clean.CleanSpec(dehiss=8), [])[0]
    stretches = [(src, g, g) for g in ((0.5, 4.5), (5.0, 8.0), (10.5, 13.5))]
    check = clean.run_hiss_pass(src, out, stage, info, clean.Learned(stretches[:2], []))
    assert check.reached_db == pytest.approx(8.0, abs=0.7)             # the click's stretch learned from, and down 8
    assert clean.run_hiss_pass(src, out, stage, info, clean.Learned(stretches, [])).reached_db == check.reached_db
    learned = clean.Learned(stretches[2:], [])
    clean.run_hiss_pass(src, out, stage, info, learned)
    p, _, _, hisslike = next(iter(learned.memo.values()))
    assert not hisslike and clean.hiss.peak_db(p, sr) > clean.hiss.SMOOTH_DB      # the ringing note stands out
