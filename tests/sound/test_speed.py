"""The turntable's speed, measured from the locked groove (speed.py), and corrected as the files are made.

The grooves here are made to behave as a real one does: the noise doesn't repeat from turn to turn, the clicks are
shaped as a cartridge gives them and placed to a fraction of a sample, and each comes round a little different
(takes.locked_groove)."""

import json
import subprocess

import numpy as np
import pytest

from leadertape import LeadertapeError, cli, events
from leadertape.rip import archive, pipeline
from leadertape.rip.plan import NO_SPEED, NO_SPEED_READING, WRONG_SPEED, Side
from leadertape.sound import audio
from leadertape.sound import speed as S
from leadertape.sound.wow import TimeMap
from conftest import offline
import takes as T


def lap_of(rpm: str, off: float) -> float:
    """The lap a platter set to `rpm` turns in, `off` fast (0.004) or slow (−0.003)."""
    return S.TURNS[rpm] / (1 + off)


# --- measuring -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rpm, off, sr", [("33⅓", 0.004, 44100), ("33⅓", -0.003, 96000),
                                          ("45", 0.004, 96000), ("45", -0.003, 44100)])
def test_the_speed_is_read_from_the_clicks(rpm, off, sr):
    """At either speed and either rate, a little fast or slow, through an off-centre record's 0.8% wow and 0.05%
    flutter, with dust besides: within 0.01%."""
    x = T.locked_groove(12, lap_of(rpm, off), sr, wow=0.008, flutter=0.0005, dust=2)
    r = S.measure(x, sr, 100.0, side="B", after="TEST Last")
    assert r is not None and r.rpm == rpm
    assert r.speed == pytest.approx(1 + off, abs=0.0001)
    assert r.pairs >= S.PAIRS and r.spread < 0.0001
    assert r.at == pytest.approx((100.0, 112.0)) and r.fixable


def test_hum_doesnt_move_it():
    """Mains hum 10 dB over the groove's noise (50 and 60 Hz fit a turn exactly) is under the high-pass."""
    lap = lap_of("33⅓", 0.004)
    without = S.measure(T.locked_groove(12, lap, 48000, wow=0.008, flutter=0.0005), 48000, 0.0)
    with_hum = S.measure(T.locked_groove(12, lap, 48000, wow=0.008, flutter=0.0005, hum=10 ** 0.5), 48000, 0.0)
    assert without and with_hum and abs(with_hum.speed - without.speed) < 0.0001


def test_noise_that_repeats_is_read_without_clicks():
    """A groove whose noise does repeat, with no clicks at all, is read from 50 ms stretches of it."""
    sr, lap = 48000, lap_of("45", -0.003)
    one = T.rng(1).normal(0, T.GROOVE, int(lap * sr) + 2)
    x = np.interp((np.arange(12 * sr) / sr % lap) * sr, np.arange(len(one)), one)
    r = S.measure(x, sr, 0.0)
    assert r is not None and r.rpm == "45" and r.speed == pytest.approx(0.997, abs=0.0001)


def bar_hits(secs=16.0, sr=48000, bar=1.8):
    """A quiet passage: a soft pad, and a sampled drum hit once a bar, a bar lasting as long as a turn at 33⅓
    (133⅓ BPM): it repeats exactly, a turn apart."""
    r = T.rng(5)
    n = int(secs * sr)
    x = r.normal(0, T.GROOVE, n) + 0.02 * np.sin(2 * np.pi * 220 * np.arange(n) / sr)
    m = int(0.3 * sr)
    hit = 0.1 * r.normal(0, 1, m) * np.exp(-np.arange(m) / sr / 0.04)
    for k in range(int(secs / bar)):
        a = int(round((0.2 + k * bar) * sr))
        x[a:a + m] += hit[:n - a]
    return x


@pytest.mark.parametrize("what", ["noise", "dust", "bar", "short"])
def test_no_locked_groove_gives_no_reading(what):
    """Groove noise that doesn't repeat; clicks of the same shape at random times (each matches others well, but
    they don't agree on a lap); a drum hit once a bar as long as a turn; and a locked groove under 8 s: no reading,
    rather than a wrong one."""
    sr = 48000
    x = {"noise": lambda: T.locked_groove(12, 1.8, sr, places=()),
         "dust": lambda: T.locked_groove(12, 1.8, sr, places=(), dust=4),
         "bar": lambda: bar_hits(),
         "short": lambda: T.locked_groove(7.9, 1.8, sr)}[what]()
    assert S.measure(x, sr, 0.0) is None


def test_a_45_played_at_33_reads_as_a_right_33():
    """The lap is the platter's: a 45's locked groove played at 33⅓ turns in 1.8 s, as any record's would. That it's
    a 45 is for rig.speed_mismatch, from the tracks' lengths."""
    r = S.measure(T.locked_groove(12, 1.8, 48000, wow=0.008), 48000, 0.0)
    assert r is not None and r.rpm == "33⅓" and abs(r.error) < S.RIGHT and not r.fixable


@pytest.mark.parametrize("sr", [44100, 48000, 88200, 96000])
def test_the_needle_lift_ends_the_groove(sr):
    """At every rate a recording can be: at 44.1 kHz, 50 ms isn't a whole number of times 5 ms."""
    x = np.concatenate([T.locked_groove(10, 1.8, sr), T.rng(2).normal(0, T.FLOOR, 3 * sr)])
    assert S.groove_end(x, sr) == pytest.approx(10 * sr, abs=0.06 * sr)
    assert S.groove_end(x[:10 * sr], sr) == 10 * sr


def test_the_run_out_is_found_from_the_levels():
    """After a track's music: the groove from half a second after the music ends to the needle lift, whether or not
    the track was found to end at the lift; or to the end, when the needle wasn't lifted; and nothing when the
    groove is too short."""
    sr = 8000
    music = lambda secs: 0.3 * np.sin(2 * np.pi * 440 * np.arange(int(secs * sr)) / sr)
    groove = lambda secs: T.locked_groove(secs, 1.8, sr)
    up = lambda secs: T.rng(1).normal(0, T.FLOOR, int(secs * sr))
    found = S.run_out(np.concatenate([music(30), groove(20), up(5)]), sr, (0.0, 30.0))
    assert found == pytest.approx((30.5, 50.0), abs=0.1)
    found = S.run_out(np.concatenate([music(30), groove(20), up(5)]), sr, (0.0, 50.0))     # found to end at the lift
    assert found == pytest.approx((30.5, 50.0), abs=0.1)
    assert S.run_out(np.concatenate([music(30), groove(12)]), sr, (0.0, 30.0)) == pytest.approx((30.5, 42.0), abs=0.1)
    lifted_at_once = np.concatenate([music(30), up(20)])
    a, b = S.run_out(lifted_at_once, sr, (0.0, 30.0))      # (nothing to time in it)
    assert S.measure(lifted_at_once[int(a * sr):int(b * sr)], sr, a) is None
    assert S.run_out(np.concatenate([music(30), groove(6), up(5)]), sr, (0.0, 30.0)) is None


def reading(speed: float, side: str = "B", after: str = "TEST Last", span=(0.0, 100.0)) -> S.SpeedReading:
    return S.SpeedReading(side, "45", S.TURNS["45"] / speed, speed, 12, 0.00001, (span[1] + 1, span[1] + 13), after,
                          span)


def test_what_notes_and_things_to_check_say():
    fast = reading(1.0042)
    assert S.note(fast) == "The turntable ran 0.42% fast at 45 rpm, measured from the locked groove after “TEST Last”."
    assert S.warning(fast) == (
        "The turntable ran 0.42% fast at 45 rpm (measured from the locked groove), so the tracks play 0.42% sharp and "
        "short. Set the pitch control to zero, or the speed, before the next record; or turn on Turntable "
        "speed in Cleanup.")
    assert S.note(reading(1.00005)) == ("The turntable's speed was right (within 0.01%), measured from the locked "
                                        "groove after “TEST Last”.")
    slow = reading(0.9995)
    assert S.note(slow).startswith("The turntable ran 0.05% slow") and S.warning(slow) is None   # under 0.1%
    assert S.signed(1.0042) == "+0.42%" and S.signed(0.997) == "−0.30%"
    assert S.corrected(1.0042) == "Speed: slowed by 0.42% (the turntable ran fast, measured from the locked groove)"
    assert S.corrected(0.997, given=True) == "Speed: sped up by 0.30% (the turntable ran slow, given by hand)"


# --- which reading for which track -------------------------------------------------------------------------------

def quiet(fn, *a):
    with events.listening(lambda e: None):
        return fn(*a)


def test_readings_that_agree_are_one_speed_for_every_track(job):
    """Two sides' readings within 0.05% of each other: their median, for every track, including a side that had no
    locked groove; readings that disagree (the pitch moved between sides): each side its own, and a track of a side
    with none isn't corrected."""
    plan = quiet(pipeline.analyse, job, offline())
    first, second = plan.items[0].segment, plan.items[1].segment
    a = (first.cut_start, first.cut_end)
    b = (second.cut_start, second.cut_end)
    plan.sides = [Side("A", "A", plan.checksum, a), Side("B", "B", plan.checksum, b)]
    plan.items[0].side, plan.items[1].side = "A", "B"
    plan.speed_readings = [reading(1.0040, "A", span=a), reading(1.0044, "B", span=b)]
    assert [plan.speed_of(i) for i in range(2)] == [pytest.approx(1.0042)] * 2
    assert plan.speed_text() == "+0.42%" and plan.time_map(0) is None      # (off until it's turned on)
    plan.set_speed(True)
    assert plan.time_map(0) == TimeMap(speed=pytest.approx(1.0042)) and plan.made_length(1) == pytest.approx(
        second.file_length * 1.0042)
    plan.speed_readings = [reading(1.0040, "A", span=a), reading(1.0100, "B", span=b)]
    assert [plan.speed_of(i) for i in range(2)] == [1.0040, 1.0100]
    assert plan.speed_text() == "+0.40% on side A, +1.00% on side B"
    plan.sides.append(Side("C", "C", plan.checksum, (500.0, 600.0)))
    plan.speed_readings = [reading(1.0040, "A", span=a), reading(0.9970, "C", span=(500.0, 600.0))]
    assert [plan.speed_fix(i) for i in range(2)] == [1.0040, None]


def test_the_switch_can_only_be_turned_on_when_its_needed(job):
    plan = quiet(pipeline.analyse, job, offline())
    assert plan.speed_readings == [] and plan.speed_why() == NO_SPEED_READING
    with pytest.raises(LeadertapeError, match="No locked groove"):
        plan.set_speed(True)
    plan.speed_readings = [reading(1.0005, "")]
    assert plan.speed_why() == NO_SPEED and plan.speed_text() is None
    with pytest.raises(LeadertapeError):
        plan.set_speed(True)
    plan.speed_readings = [reading(1.0042, "")]
    plan.set_speed(True)
    assert plan.options.fix_speed and plan.speed_fix(0) == 1.0042


# --- a rip -------------------------------------------------------------------------------------------------------

SR = 48000
FAST = 0.004


def tone(secs, hz, level=0.3, seed=0):
    t = np.arange(int(secs * SR)) / SR
    return level * np.sin(2 * np.pi * hz * t) + T.rng(seed).normal(0, 3e-4, len(t))


def fast_side(off=FAST, locked=14.0, lap=None, lengths=(35.0, 20.0), lifted=True):
    """A side recorded `off` fast (0.4%): its 1 kHz and 1.5 kHz tones, `lengths` long on the record, come out that
    much sharp and short; then the locked groove, at the platter's lap, and the needle up (unless the recording
    stopped first: not `lifted`). Mono, at SR."""
    quiet = lambda secs: T.rng(3).normal(0, T.GROOVE, int(secs * SR))         # the groove between tracks
    s = 1 + off
    return np.concatenate([quiet(1.0), tone(lengths[0] / s, 1000 * s), quiet(3.0),
                           tone(lengths[1] / s, 1500 * s, seed=1)]
                          + ([T.locked_groove(locked, lap or lap_of("33⅓", off), SR, wow=0.008, flutter=0.0005)]
                             if locked else [])
                          + ([T.rng(4).normal(0, T.FLOOR, 3 * SR)] if lifted else []))


def write(path, x):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-ac", "2", "-c:a", "pcm_s24le", str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return path


def rip(tmp_path, x, tracklist="First | TEST Artist | TEST EP | 0:35\nSecond | TEST Artist | TEST EP | 0:20\n",
        fix=()):
    rec = write(tmp_path / "TEST fast.wav", x)
    tl = tmp_path / "tracklist.txt"
    tl.write_text(tracklist)
    args = cli.build_parser().parse_args([a for f in fix for a in ("--fix", f)])
    opts = pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out",
                            fix_speed="speed" in args.fix)
    opts.output.formats = ["flac"]
    return quiet(pipeline.analyse, opts, offline())


def pitch(path, at: float, secs: float = 8.0) -> float:
    """The tone's frequency (Hz) in `secs` from `at` s into a file: the FFT's peak, to a fraction of a bin."""
    info = audio.probe(path)
    x = audio.decode_mono(path, at, secs, sr=info["sample_rate"]).astype(np.float64)
    n = len(x)
    spec = np.abs(np.fft.rfft(x * np.hanning(n), 8 * n))
    i = int(np.argmax(spec))
    a, b, c = np.log(spec[i - 1:i + 2])
    return (i + 0.5 * (a - c) / (a - 2 * b + c)) * info["sample_rate"] / (8 * n)


def test_a_rip_reads_the_speed_and_corrects_it(tmp_path, monkeypatch):
    """A side recorded 0.4% fast, played into the locked groove: Notes says so, and the warning is made, but with
    --fix speed it isn't a thing to check, there or in the files' report: the correction deals with it. Each file is
    slowed by the reading as it's made: its tones come out at 1000.0 and 1500.0 Hz, 0.4% longer than from its start
    to its end, faded where its music starts and ends; and the report, the made lengths and splits.json say so."""
    plan = rip(tmp_path, fast_side(), fix=("speed",))
    (r,) = plan.speed_readings
    assert r.rpm == "33⅓" and r.speed == pytest.approx(1 + FAST, abs=0.0001) and r.after == "Second"
    assert "The turntable ran 0.40% fast at 33⅓ rpm, measured from the locked groove after “Second”." in plan.notes()
    (warned,) = [c.text for c in plan.report.checks if c.kind == "speed"]
    assert warned.startswith("The turntable ran 0.40% fast at 33⅓ rpm (measured from the locked groove)")
    assert not [c for c in plan.to_check() if c.kind == "speed"]            # corrected: not a thing to check
    assert plan.options.fix_speed and plan.speed_text() == "+0.40%"
    fades, real = [], audio.encode
    monkeypatch.setattr(audio, "encode", lambda **kw: (fades.append(kw), real(**kw))[1])
    quiet(pipeline.render, plan)
    for i, (it, hz) in enumerate(zip(plan.items, (1000.0, 1500.0))):
        seg, f = it.segment, it.files["flac"]
        length = audio.probe(f)["duration"]
        assert length == pytest.approx((seg.cut_end - seg.cut_start) * r.speed, abs=0.002)
        assert length == pytest.approx(plan.made_length(i), abs=0.002)
        assert pitch(f, (seg.music_start - seg.cut_start) * r.speed + 2) == pytest.approx(hz, abs=0.05)
        assert fades[i]["fade_in"] == pytest.approx((seg.music_start - seg.cut_start) * r.speed)
        assert fades[i]["fade_out"] == pytest.approx((seg.cut_end - seg.music_end) * r.speed)
        assert fades[i]["duration"] == pytest.approx(length, abs=0.001)
    line = "Speed: slowed by 0.40% (the turntable ran fast, measured from the locked groove)"
    assert line in plan.result.chain and line in plan.report_file.read_text()
    assert warned not in plan.report_file.read_text() and warned not in plan.result.warnings
    assert not [c for c in plan.to_check() if c.kind == "speed"]
    doc = archive.splits_doc(plan)
    assert [t["speed"] for t in doc["tracks"]] == [pytest.approx(r.speed, abs=1e-6)] * 2
    assert json.dumps(doc)


def test_with_the_fix_off_the_files_are_as_they_were(job):
    """A reading, even one off by enough to correct, changes nothing in the files until the correction's on: made
    with it and without, every file's audio is the same, sample for sample."""
    job.output.formats = ["flac"]
    plan = quiet(pipeline.analyse, job, offline())
    assert plan.speed_readings == []

    def made():
        quiet(pipeline.render, plan)
        return [audio.decode_mono(it.files["flac"], sr=audio.probe(it.files["flac"])["sample_rate"]).tobytes()
                for it in plan.items]

    before = made()
    plan.speed_readings = [reading(1.0042, "", span=(0.0, plan.info["duration"]))]
    assert plan.time_map(0) is None and made() == before
    assert not any(c.startswith("Speed") for c in plan.result.chain)
    plan.set_speed(True)
    assert made() != before


def test_the_wrong_speed_altogether_isnt_corrected(tmp_path):
    """A 45 played at 33⅓: its locked groove reads as a right-speed 33⅓, and the tracks are 35% long. That's the
    wrong speed check's, to record again: the reading says nothing, and the switch can't be turned on."""
    # (Recorded until the needle's still in the locked groove: with the needle up after it, the last track is found
    # to end at the lift, so its length isn't the music's.)
    plan = rip(tmp_path, fast_side(off=100 / 3 / 45 - 1, lap=1.8, lengths=(60.0, 45.0), lifted=False),
               "First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45\n", fix=("speed",))
    (r,) = plan.speed_readings
    assert r.rpm == "33⅓" and abs(r.error) < 0.0001
    assert [c.kind for c in plan.to_check()].count("speed") == 1
    assert "45 rpm record played at 33⅓" in next(c.text for c in plan.to_check() if c.kind == "speed")
    assert not any("turntable" in n.lower() for n in plan.notes())
    assert plan.speed_why() == WRONG_SPEED and plan.time_map(0) is None


def test_with_no_locked_groove_the_length_note_says_to_record_one(tmp_path):
    """Recorded fast with the needle lifted at the end of the music: no reading, and the length note (every track
    shorter than the release) says how to get one. With a right-speed reading, it blames the release's times."""
    plan = rip(tmp_path, fast_side(locked=0.0, lengths=(45.0, 40.0)),
               "First | TEST Artist | TEST EP | 0:50\nSecond | TEST Artist | TEST EP | 0:45\n")
    assert plan.speed_readings == []
    note = plan.length_note()
    assert note.startswith("Every track is ") and note.endswith(
        "Let the needle ride the locked groove for 15 seconds at the end of a side, and Leadertape measures the "
        "speed itself.")
    plan.speed_readings = [reading(1.00002, "", span=(0.0, plan.info["duration"]))]
    assert plan.length_note().endswith("The turntable's speed was right (measured from the locked groove), so the "
                                       "release's times are off.")


def test_a_speed_given_by_hand_is_corrected_without_a_reading(tmp_path):
    """--speed 1.004: for every track, with no locked groove; the report says it was given."""
    args = cli.build_parser().parse_args(["--speed", "1.004"])
    assert args.speed == 1.004
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--speed", "1.5"])
    plan = rip(tmp_path, fast_side(locked=0.0))
    plan.options.speed = args.speed
    assert plan.speed_why() is None and [plan.speed_fix(i) for i in range(2)] == [1.004, 1.004]
    quiet(pipeline.render, plan)
    assert "Speed: slowed by 0.40% (the turntable ran fast, given by hand)" in plan.result.chain
    assert pitch(plan.items[0].files["flac"], 10) == pytest.approx(1000.0, abs=0.05)
