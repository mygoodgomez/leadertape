"""A fault of the setup fixed in the files: a channel upside down, quieter or silent, and mains hum."""

import subprocess

import numpy as np
import pytest
from scipy.signal import firwin, oaconvolve

from leadertape import LeadertapeError
from leadertape.capture import rig
from leadertape.rip import pipeline, preview
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.sound import audio
from leadertape.sound.cleanup import clean, hum
from leadertape.sound.sound_types import Fault, Stage, fix_stages

from conftest import offline
from test_levels import SR, checks, noise, rip, scan, write
from test_rig import stereo


def samples(path) -> np.ndarray:
    return clean.read_segment(path, None, None, audio.probe(path))


def same(x: np.ndarray, y: np.ndarray) -> bool:
    """Whether two made files have the same samples: every one through the music, and to the last of their 24 bits in the
    fades at the ends (worked out in whole numbers from the recording, and in floating point from what was fixed)."""
    inside = slice(SR // 2, -SR // 2)
    return (x.shape == y.shape and np.array_equal(x[..., inside], y[..., inside])
            and float(np.abs(x - y).max()) <= 1.01 / 2 ** 23)


def db(x: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(np.asarray(x, np.float64) ** 2) + 1e-20))


def record(left: float = 1.0, right: float = 1.0) -> np.ndarray:
    """Two 20 s tracks with 3 s between them, as a record has them, each channel times this."""
    x = np.concatenate([noise(2), stereo(), noise(3), stereo(seed=1), noise(2)])
    return np.round(x * [left, right] * 2 ** 23) / 2 ** 23           # (in 24 bits, so turned over it's exactly that)


def made(plan: Plan, **change) -> list[np.ndarray]:
    """The tracks as they're made: 24-bit WAVs, as recorded."""
    plan.set_output(OutputSpec(formats=["wav"], level="as-recorded", bits=24, **change))
    pipeline.render(plan)
    return [samples(it.files["wav"]) for it in plan.items]


# --- the channels ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def as_it_was(tmp_path_factory):
    """The record with nothing wrong: its plan, and its tracks as made."""
    plan, _ = rip(tmp_path_factory.mktemp("as-it-was"), record())
    return plan, made(plan)


def test_a_channel_turned_over_and_fixed_is_the_same_samples(tmp_path, as_it_was):
    """Its tracks are found where the record's are with nothing wrong, too: the copy they're found in is made with the
    channel turned back."""
    good, tracks = as_it_was
    assert good.faults == [] and not good.turned
    plan, got = rip(tmp_path, record(right=-1.0))
    assert [(f.kind, f.channel) for f in plan.faults] == [("polarity", 1)] and plan.turned
    assert any("upside down" in e.text for e in got)
    for a, b in zip(good.items, plan.items):
        assert (b.segment.cut_start, b.segment.cut_end) == (a.segment.cut_start, a.segment.cut_end)
    assert np.array_equal(plan.analysis(), good.analysis())
    [(_, check)] = checks(plan, "channels")
    assert plan.fix_for(check) == "polarity"
    as_recorded = made(plan)                              # nothing's fixed until it's asked for
    assert all(same(x, y * np.float32([[1], [-1]])) for x, y in zip(as_recorded, tracks))
    assert not any("right way up" in line for line in plan.result.chain)
    plan.set_fix("polarity", True)
    assert all(same(x, y) for x, y in zip(made(plan), tracks))
    assert plan.result.chain[0] == "The right channel turned the right way up: the two were wired against each other"
    assert plan.result.chain[0] in plan.report_file.read_text()


@pytest.mark.parametrize("channel", [0, 1])
def test_a_channel_2_db_down_comes_back(tmp_path, as_it_was, channel):
    _, tracks = as_it_was
    down = 10 ** (-2 / 20)
    plan, _ = rip(tmp_path, record(*((down, 1.0) if channel == 0 else (1.0, down))))
    [fault] = plan.faults
    side = ("Left", "Right")[channel]
    assert (fault.kind, fault.channel, fault.fix) == ("balance", channel, f"{side} channel +2.0 dB")
    plan.set_fix("balance", True)
    for x, y in zip(made(plan), tracks):
        assert db(x[channel]) == pytest.approx(db(y[channel]), abs=0.05)
        assert same(x[1 - channel], y[1 - channel])
    assert plan.result.chain[0].startswith(f"The {side.lower()} channel turned up 2.0 dB")


def test_a_silent_channel_has_the_other_in_its_place(tmp_path, as_it_was):
    _, tracks = as_it_was
    plan, _ = rip(tmp_path, record(right=0.001))
    [fault] = plan.faults
    assert (fault.kind, fault.channel, fault.fix) == ("silent", 1, "Left channel on both sides")
    plan.set_fix("silent", True)
    for x, y in zip(made(plan), tracks):
        inside = slice(SR, x.shape[1] - SR)              # (with half the groove's noise, it ends a moment earlier)
        assert np.array_equal(x[0, inside], y[0, inside]) and np.array_equal(x[1], x[0])


def test_a_quieter_channel_upside_down_has_both_fixed(tmp_path, as_it_was):
    _, tracks = as_it_was
    plan, _ = rip(tmp_path, record(left=10 ** (-3 / 20), right=-1.0))
    assert {f.kind for f in plan.faults} == {"polarity", "balance"}
    for kind in ("polarity", "balance"):
        plan.set_fix(kind, True)
    assert [s.step for s in plan.fix_stages(plan.sources[0])] == ["balance", "polarity"]
    for x, y in zip(made(plan), tracks):
        assert same(x[1], y[1]) and db(x[0]) == pytest.approx(db(y[0]), abs=0.05)


def test_a_needles_thump_doesnt_turn_a_channel_over(tmp_path):
    """A needle set down moves up and down, which the channels have against each other however they're wired."""
    x = record()
    t = np.arange(SR // 2) / SR
    thump = 0.95 * np.sin(2 * np.pi * 45 * t) * np.exp(-t * 4)
    quiet = x * 0.05
    quiet[SR // 2:SR] += np.stack([thump, -thump], axis=1)
    lv = scan(write(tmp_path / "thump.aif", quiet))
    assert not rig.upside_down(lv)
    quiet[:, 1] *= -1
    assert rig.upside_down(scan(write(tmp_path / "turned.aif", quiet)))


# --- in the plan -----------------------------------------------------------------------------------------------

def test_a_fixed_fault_leaves_the_list_and_comes_back(tmp_path):
    plan, _ = rip(tmp_path, record(right=-1.0))
    before = [c.id for c in plan.to_check()]
    assert "channels:polarity" in before
    plan.set_fix("polarity", True)
    assert [c.id for c in plan.to_check()] == [i for i in before if i != "channels:polarity"]
    plan.save(tmp_path / "plan.json")
    again = Plan.load(tmp_path / "plan.json")
    assert again.faults == plan.faults and again.options.fixes == {"polarity"} and again.turned
    assert "channels:polarity" not in [c.id for c in again.to_check()]
    again.set_fix("polarity", False)
    assert [c.id for c in again.to_check()] == before
    with pytest.raises(LeadertapeError, match="nothing to fix"):
        again.set_fix("hum", True)
    assert again.options.fixes == set()


def test_every_track_is_fixed_also_one_that_isnt_cleaned(tmp_path, as_it_was):
    """A fault is the whole recording's: a track that isn't cleaned is fixed too, and what the cleanup took out of one
    that is doesn't count what the fix changed."""
    good, _ = as_it_was
    spec = clean.CleanSpec(derumble=True, tracks={1})
    good.set_cleanup(spec, None)
    want = made(good)
    stats = good.items[0].clean_stats
    good.set_cleanup(None, None)
    plan, _ = rip(tmp_path, record(right=-1.0))
    plan.set_cleanup(spec, None)
    plan.set_fix("polarity", True)
    got = made(plan)
    assert [it.cleaned for it in plan.items] == [True, False]
    assert np.abs(got[0] - want[0]).max() < 1e-6 and same(got[1], want[1])
    assert plan.items[0].clean_stats.removed_db == pytest.approx(stats.removed_db, abs=0.1)


def test_with_no_fix_on_the_files_are_the_same_byte_for_byte(tmp_path):
    """A fault that's found and left alone changes nothing: not the audio, nor what the cleaned audio is named by."""
    x = record(left=10 ** (-3 / 20))
    plan, _ = rip(tmp_path, x)
    assert [f.kind for f in plan.faults] == ["balance"]
    plan.set_cleanup(clean.CleanSpec(derumble=True, declick="normal"), None)
    plan.set_output(OutputSpec(formats=["wav", "mp3"]))
    pipeline.render(plan)
    first = [{k: f.read_bytes() for k, f in it.files.items()} for it in plan.items]
    plan.faults = []
    pipeline.render(plan)
    assert [{k: f.read_bytes() for k, f in it.files.items()} for it in plan.items] == first
    cleaner = clean.Cleaner(plan.recording, tmp_path, plan.stages, plan.gap, [])
    assert cleaner.margin == clean.MARGIN and cleaner.key == clean.chain_key(plan.stages, plan.gap)


# --- hum -------------------------------------------------------------------------------------------------------

def hum_of(n: int, mains: float, level: float, first: float = 1.0, last: float = 1.0) -> np.ndarray:
    """A hum with two harmonics, drifting by 0.02 Hz, `level` dBFS (RMS), times `first` at its start to `last` at its
    end."""
    t = np.arange(n) / SR
    phase = 2 * np.pi * np.cumsum(mains + 0.02 * np.sin(2 * np.pi * t / 40)) / SR
    h = sum(a * np.sin(k * phase + k) for k, a in ((1, 1.0), (2, 0.5), (3, 0.35)))
    return h * 10 ** (level / 20) / np.sqrt(np.mean(h ** 2)) * np.linspace(first, last, n)


def drums(secs: float) -> np.ndarray:
    """Kicks at 128 a minute that fall to 52 Hz, a bassline at and beside the mains' frequency, and noise."""
    rng, n = np.random.default_rng(4), int(secs * SR)
    x = 0.03 * rng.normal(0, 1, n)
    t = np.arange(int(0.35 * SR)) / SR
    kick = 0.5 * np.sin(2 * np.pi * (52 * t + 3 * (1 - np.exp(-t * 30)))) * np.exp(-t * 9)
    note = np.arange(int(0.2 * SR)) / SR
    for k, b in enumerate(np.arange(0, secs - 0.4, 60 / 128 / 2)):
        i = int(b * SR)
        if k % 2 == 0:
            x[i:i + len(kick)] += kick
        x[i:i + len(note)] += 0.25 * np.sin(2 * np.pi * (49, 55, 49, 65.4)[k // 8 % 4] * note) * np.hanning(len(note))
    return x


def held_note(secs: float) -> np.ndarray:
    """A held 55 Hz note, with a pad over it."""
    t = np.arange(int(secs * SR)) / SR
    return (0.2 * np.sin(2 * np.pi * 55 * t) + 0.02 * np.sin(2 * np.pi * 330 * t)) * np.clip((secs - t) / 0.3, 0, 1)


def humming(music, mains=50.0, level=-50.0, gap=2.5, secs=20.0, **over) -> tuple[np.ndarray, np.ndarray, list]:
    """(the clean record, the hum, where there's no music) of two tracks of `music`."""
    rng = np.random.default_rng(6)
    quiet = np.zeros(int(gap * SR))
    x = np.concatenate([quiet, music(secs), quiet, music(secs), quiet])
    x += rng.normal(0, 3e-4, len(x))
    gaps = [(0.0, gap), (gap + secs, 2 * gap + secs), (2 * gap + 2 * secs, 3 * gap + 2 * secs)]
    return x, hum_of(len(x), mains, level, **over), gaps


def between(gaps, n: int) -> np.ndarray:
    out = np.zeros(n, bool)
    for a, b in gaps:
        out[int((a + 0.1) * SR):int((b - 0.1) * SR)] = True
    return out


def heard(x: np.ndarray, gaps, mains=50.0) -> list[hum.HumAt]:
    """The hum of `x` (channels, n), measured as ID'ing measures it."""
    return [hum.measure(x[:, int(a * SR):int(b * SR)], SR, mains, [mains, 2 * mains, 3 * mains], (a + b) / 2)
            for a, b in hum.stretches(gaps)]


@pytest.mark.parametrize("mains, level", [(50.0, -50.0), (60.0, -60.0), (50.0, -40.0)])
@pytest.mark.parametrize("music", [drums, held_note])
def test_hum_is_taken_out_and_the_music_isnt(music, mains, level):
    """At least 20 dB less in the gaps, and in the music never further from the clean music than with the hum left in,
    also second by second."""
    x, h, gaps = humming(music, mains, level)
    out = hum.taken_out((x + h)[None], SR, [mains, 2 * mains, 3 * mains], mains, heard((x + h)[None], gaps, mains), 0.0)[0]
    quiet, left = between(gaps, len(x)), out - x
    assert db(left[quiet]) < db(h[quiet]) - 20
    assert db(left[~quiet]) < db(h[~quiet])
    for i in range(0, len(x) - SR, SR):
        assert db(left[i:i + SR]) < db(h[i:i + SR]) + 1.0, i / SR       # (a second of it is within a dB, at the most)


def test_a_held_55_hz_note_keeps_its_level():
    x, h, gaps = humming(held_note)
    out = hum.taken_out((x + h)[None], SR, [50.0, 100.0, 150.0], 50.0, heard((x + h)[None], gaps), 0.0)[0]
    t = np.arange(len(x)) / SR
    middle = (t > 6) & (t < 18)
    level = lambda y: abs(np.mean(y[middle] * np.exp(-2j * np.pi * 55 * t[middle])))      # noqa: E731
    assert abs(20 * np.log10(level(out) / level(x))) < 0.5


def test_a_hum_that_changes_along_the_side_is_followed():
    """Twice as loud at the end as at the start: what's measured either side of a track is blended across it."""
    band = firwin(255, [300, 3000], pass_zero=False, fs=SR)
    x, h, gaps = humming(lambda secs: 0.03 * oaconvolve(np.random.default_rng(1).normal(0, 1, int(secs * SR)), band, mode="same"),
                         first=0.7, last=1.4)
    levels = heard((x + h)[None], gaps)
    assert levels[-1].levels[0][0] / levels[0].levels[0][0] == pytest.approx(1.9, abs=0.15)
    out = hum.taken_out((x + h)[None], SR, [50.0, 100.0, 150.0], 50.0, levels, 0.0)[0]
    assert db(out - x) < db(h) - 25


def test_a_stretch_comes_out_as_it_would_from_the_whole_recording(tmp_path):
    x, h, gaps = humming(drums)
    y = np.stack([x + h, x + h])
    [stage] = fix_stages([Fault("hum", None, 50.0, 50.0, [50.0, 100.0, 150.0], heard(y, gaps))], {"hum"})
    whole = clean.fixed(y, SR, [stage], 0.0)
    src = write(tmp_path / "hum.wav", y.T, "pcm_f32le")
    cleaner = clean.Cleaner(src, tmp_path, [stage], None, [])
    f, offset = cleaner.span(19.0, 26.0)
    part = clean.read_segment(f, 19.0 - offset, 26.0 - offset, audio.probe(f))
    assert np.abs(part - whole[:, 19 * SR:26 * SR]).max() < 1e-5
    assert clean.hum_turned_down(src, [stage], audio.probe(src)) > 20


def test_hum_in_a_rip_is_found_and_fixed(tmp_path):
    """From the recording to the files: only the harmonics that were found, with Fix off until it's asked for."""
    x, h, gaps = humming(drums, gap=3.0)
    y = np.stack([x + h, x + 0.5 * h], axis=1)
    plan, _ = rip(tmp_path, y)
    [fault] = [f for f in plan.faults if f.kind == "hum"]
    assert fault.mains == 50 and set(fault.harmonics) == {50.0, 100.0, 150.0} and fault.fix == "Hum"
    first = fault.heard[0]
    assert first.hz == pytest.approx(50, abs=0.03)
    assert first.levels[0][0] / first.levels[1][0] == pytest.approx(2, abs=0.1)          # each channel by itself
    [(text, check)] = checks(plan, "hum")
    assert "record again" in text and plan.fix_for(check) == "hum"
    before = made(plan)
    plan.set_fix("hum", True)
    assert not checks(plan, "hum")
    after = made(plan)
    assert plan.result.chain[0].startswith("Mains hum taken out (50, 100 and 150 Hz): ")
    assert float(plan.result.chain[0].split(": ")[1].split(" dB less")[0]) >= 20
    for it, was, now in zip(plan.items, before, after):
        a = round(it.segment.cut_start * SR)
        clean_ = x[a:a + was.shape[1]]
        assert db(now[0] - clean_[:now.shape[1]]) < db(was[0] - clean_[:was.shape[1]])


def test_a_hum_in_a_turned_recording_is_found_and_scaled_with_its_channels(tmp_path):
    """Hum that's the same in both channels cancels in the copy its tracks are found in."""
    x, h, _ = humming(drums, gap=3.0)
    down = 10 ** (-3 / 20)
    y = np.stack([down * (x + h), -x + h], axis=1)
    plan, _ = rip(tmp_path, y)
    assert {f.kind for f in plan.faults} == {"hum", "polarity", "balance"}
    for kind in ("hum", "polarity", "balance"):
        plan.set_fix(kind, True)
    stages = plan.fix_stages(plan.sources[0])
    assert [s.step for s in stages] == ["balance", "polarity", "hum"]
    raw = next(f for f in plan.faults if f.kind == "hum").heard[0].levels
    said = stages[-1].params["heard"][0][2]
    assert said[1] == raw[1] and said[0][0] == pytest.approx(raw[0][0] / down, rel=0.01)


# --- heard before it's made ------------------------------------------------------------------------------------

def test_original_cleaned_and_removed_with_only_a_fix_on(tmp_path):
    plan, _ = rip(tmp_path, record(right=-1.0))
    a = plan.items[0].segment.music_start + 3
    hear = lambda variant: samples(preview.preview(plan, a, a + 4, variant, tmp_path / f"{variant}.wav",   # noqa: E731
                                                   level_match=False))
    with pytest.raises(LeadertapeError, match="nothing is removed"):
        hear("removed")
    plan.set_fix("polarity", True)
    original, cleaned, removed = hear("original"), hear("cleaned"), hear("removed")
    step = 2 / 32768
    assert np.abs(cleaned - original * [[1], [-1]]).max() <= step
    assert np.abs(removed[0]).max() <= step and np.abs(removed[1]).max() <= 1.0
    loudest = np.abs(original[1]).max()
    assert db(removed[1]) == pytest.approx(db(original[1]) + 20 * np.log10(min(2.0, 1 / loudest)), abs=0.1)


def test_a_fix_is_said_as_a_stage_of_the_chain():
    stages = [Stage(k, "channels", {"channel": c, "db": 1.84}) for k, c in (("balance", 0), ("polarity", 1), ("silent", 0))]
    assert [s.describe() for s in stages] == [
        "left channel +1.8 dB (Leadertape)", "right channel flipped (Leadertape)",
        "right channel on both sides (Leadertape)"]


def test_a_mono_recording_that_hums_can_be_fixed(tmp_path):
    x, h, _ = humming(drums, gap=3.0)
    path = tmp_path / "TEST recording.aif"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_s24be", str(path)], input=(x + h).astype(np.float32).tobytes(), check=True)
    tracklist = "First | TEST Artist | TEST EP | 0:20\nSecond | TEST Artist | TEST EP | 0:20\n"
    plan = pipeline.analyse(pipeline.Options(audio=path, tracklist_text=tracklist, notify=False, out_root=tmp_path / "out"),
                            offline())
    [fault] = plan.faults
    assert fault.kind == "hum" and len(fault.heard[0].levels) == 1
    plan.set_fix("hum", True)
    assert all(t.shape[0] >= 1 for t in made(plan))
