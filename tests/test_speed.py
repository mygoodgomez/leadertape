"""The turntable's speed, measured from the locked groove (speed.py).

The grooves here are made to behave as a real one does: the noise doesn't repeat from turn to turn, the clicks are
shaped as a cartridge gives them and placed to a fraction of a sample, and each comes round a little different
(takes.locked_groove)."""

import numpy as np
import pytest

from leadertape import speed as S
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


def test_the_needle_lift_ends_the_groove():
    sr = 48000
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
        "short. Set the pitch control to zero, or the speed, before the next record; or turn on Correct the "
        "turntable's speed in Cleanup.")
    assert S.note(reading(1.00005)) == ("The turntable's speed was right (within 0.01%), measured from the locked "
                                        "groove after “TEST Last”.")
    slow = reading(0.9995)
    assert S.note(slow).startswith("The turntable ran 0.05% slow") and S.warning(slow) is None   # under 0.1%
    assert S.signed(1.0042) == "+0.42%" and S.signed(0.997) == "−0.30%"
    assert S.corrected(1.0042) == "Speed: slowed by 0.42% (the turntable ran fast, measured from the locked groove)"
    assert S.corrected(0.997, given=True) == "Speed: sped up by 0.30% (the turntable ran slow, given by hand)"
