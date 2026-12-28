"""Tracks that run straight into each other: which do by themselves, and the switch that says so; the one place that's the
first's end and the next's start; and their files, which play on into each other sample for sample, however they're made
(rip/plan.py's `runs_on`, rip/encoding.py's `Together`). On synthetic TEST recordings."""

import json
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from leadertape import LeadertapeError, events, paths
from leadertape.rip import again, arranging, encoding, making, pipeline
from leadertape.rip.finished import Kept
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.rip.unreleased import Known
from leadertape.sound.wow import LAPS
from leadertape.sound.sound_types import CleanSpec, EqSpec, Fault, HumAt, LoudSpec, WowReading

from conftest import offline

SR = 48000
LIST = "TEST Artist – TEST EP\nLookup: none\nFirst 0:30\nSecond 0:32\nThird 0:31\n"
JOIN, GAP = 34.0, 66.0              # (s) First goes straight into Second, and Second ends 3 s before Third starts
SAMPLE = 1 / 2 ** 23


def record(path: Path, seed: int = 5) -> Path:
    """A side of three tracks: a groove, a tone and noise that come and go, in time with each other on both channels, with a
    click here and there, one of them on the sample where the first goes into the second."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(4 * SR + 30 * SR + 32 * SR + 3 * SR + 31 * SR + 6 * SR)) / SR
    x = rng.normal(0, 0.001, (2, len(t)))

    def music(a: float, b: float, hz: float, loud: float) -> None:
        i, j = round(a * SR), round(b * SR)
        s = t[i:j]
        beat = 0.8 + 0.2 * np.cos(2 * np.pi * 2 * s)
        tone = np.sin(2 * np.pi * hz * s) + 0.5 * np.sin(2 * np.pi * hz * 3.01 * s)
        x[0, i:j] += loud * beat * tone + rng.normal(0, loud / 8, j - i)
        x[1, i:j] += 0.8 * loud * beat * np.sin(2 * np.pi * hz * s + 0.5) + rng.normal(0, loud / 8, j - i)

    music(4.0, JOIN, 220.0, 0.2)
    music(JOIN, GAP, 331.0, 0.3)
    music(GAP + 3, GAP + 34, 262.0, 0.2)
    for at in (JOIN, *rng.uniform(5, GAP + 30, 60)):
        i = round(at * SR)
        x[:, i:i + 12] += 0.5 * np.hanning(12) * rng.choice([-1, 1])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0", "-c:a", "pcm_s24be",
                    str(path)], input=np.ascontiguousarray(x.T, np.float32).tobytes(), check=True)
    return path


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """The side, with its tracks ID'd: the plan as saved, and the cache it's opened with."""
    root = tmp_path_factory.mktemp("runs-on")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("LEADERTAPE_HOME", str(root / "home"))
        mp.setenv("LEADERTAPE_CACHE", str(root / "cache"))
        mp.setenv("LEADERTAPE_ENV", str(root / ".env"))
        rec = record(root / "TEST side.aif")
        with events.listening(lambda e: None):
            plan = pipeline.analyse(pipeline.Options(audio=rec, tracklist_text=LIST, notify=False), offline(),
                                    Known(splits=[JOIN + 0.4]))       # (which finds the change: there's no gap to)
        return json.dumps(plan.to_dict()), root / "cache"


@pytest.fixture
def plan(saved, tmp_path):
    shutil.copytree(saved[1], paths.cache(), dirs_exist_ok=True)
    return opened(saved, tmp_path / "out")


def opened(saved, out: Path) -> Plan:
    plan = Plan.from_dict(json.loads(saved[0]))
    plan.options.out_root = out
    plan.options.output = OutputSpec(formats=["flac"])
    return plan


def make(plan: Plan, kept: Kept | None = None, cancel: threading.Event | None = None, sink=lambda e: None) -> Plan:
    with events.listening(sink, cancel):
        making.render(plan, kept)
    return plan


def samples(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-c:a", "pcm_f32le", "-"], capture_output=True,
                         check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)


def end_to_end(plan: Plan, key: str = "flac") -> np.ndarray:
    return np.concatenate([samples(it.files[key]) for it in plan.items[:2]])


def as_one(plan: Plan, out: Path) -> Plan:
    """The first two as one file, which is what they should come to end to end."""
    one = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    one.options.out_root = out
    one.join(0)
    return one


# --- which do -----------------------------------------------------------------------------------------------------

def test_it_does_by_itself_only_where_theres_no_gap(plan):
    assert [plan.runs_on(i) for i in range(3)] == [True, False, False]
    assert [plan.can_run_on(i) for i in range(3)] == [True, True, False]
    one, two, three = (it.segment for it in plan.items)
    assert one.cut_end == two.cut_start == pytest.approx(JOIN, abs=0.6)
    assert two.cut_end == pytest.approx(GAP + 0.2, abs=0.05) and three.cut_start == pytest.approx(GAP + 3 - 0.2, abs=0.05)
    assert plan.stretches() == [[0, 1], [2]]
    # (where the change is, is still to check: its end, stopping as it does, isn't.)
    assert [c.kind for c in plan.to_check() if plan.place_of(c) == 0] == ["split"]


# --- its one place, and the switch --------------------------------------------------------------------------------

def test_moving_the_one_place_moves_both(plan):
    """From either track, earlier (which takes the change with it, as the page sends it) or later; and it's still one."""
    change = plan.items[0].segment.split_after.time
    plan.set_trim(1, start=change + 0.5)
    assert plan.items[0].segment.cut_end == plan.items[1].segment.cut_start == change + 0.5
    assert plan.items[0].trim_out is None
    plan.set_trim(0, end=change + 1)
    assert plan.items[0].segment.cut_end == plan.items[1].segment.cut_start == plan.items[1].trim_in == change + 1
    plan.move_split(0, change - 2)
    plan.set_trim(1, start=change - 2)
    assert plan.items[0].segment.cut_end == plan.items[1].segment.cut_start == pytest.approx(change - 2, abs=0.01)
    assert plan.runs_on(0) and not plan.runs_on(1)
    plan.set_trim(1, start=None)
    assert plan.items[0].segment.cut_end == plan.items[1].segment.cut_start == pytest.approx(change - 2, abs=0.01)


def test_turned_off_each_has_a_little_of_the_other_and_thats_to_check(plan):
    change = plan.items[0].segment.split_after.time
    plan.set_runs_on(0, False)
    one, two, _ = (it.segment for it in plan.items)
    assert not plan.runs_on(0) and plan.stretches() == [[0], [1], [2]]
    assert (one.cut_end, two.cut_start) == pytest.approx((change + 0.2, change - 0.2))
    assert encoding.fades(plan.items[0])[1] == encoding.fades(plan.items[1])[0] == pytest.approx(0.2)
    [check] = [c for c in plan.to_check() if c.kind == "overlap"]
    assert check.text == ("“First” shares 0.4 s with “Second”: there's no gap between them, so each has a little of the other, to "
                          "fade over.")
    again = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert not again.runs_on(0) and [c.id for c in again.to_check()] == [c.id for c in plan.to_check()]
    plan.set_trim(0, end=change + 0.1)                           # (one can be moved in what they share)
    assert (plan.items[0].segment.cut_end, plan.items[1].segment.cut_start) == pytest.approx((change + 0.1, change - 0.2))
    plan.set_trim(0, end=change)
    plan.set_trim(1, start=change)
    assert not [c for c in plan.to_check() if c.kind == "overlap"]
    plan.set_runs_on(0, True)
    assert plan.items[0].segment.cut_end == plan.items[1].segment.cut_start == pytest.approx(change)


def test_turned_on_over_a_gap_it_goes_on_to_where_the_next_starts(plan):
    starts = plan.items[2].segment.cut_start
    plan.set_runs_on(1, True)
    assert plan.items[1].segment.cut_end == plan.items[2].segment.cut_start == starts and plan.stretches() == [[0, 1, 2]]
    plan.set_runs_on(1, False)
    assert plan.items[1].segment.cut_end == pytest.approx(GAP + 0.2, abs=0.05) and plan.items[2].segment.cut_start == starts
    assert not [c for c in plan.to_check() if c.kind == "overlap"]
    with pytest.raises(LeadertapeError, match="no track after “Third” on its side"):
        plan.set_runs_on(2, True)
    plan.items[2].side = "B"
    assert not plan.can_run_on(1)


def test_an_end_set_by_hand_is_its_own_until_its_switched_on(plan):
    """A start and an end put in the same place, past the change, are two edges: nobody said that one runs into the other."""
    change = plan.items[0].segment.split_after.time
    plan.set_runs_on(0, False)
    plan.items[0].runs_on = None
    plan.items[0].trim_out = change - 0.3
    plan.resegment()
    assert not plan.runs_on(0) and plan.items[0].segment.cut_end == change - 0.3
    plan.set_runs_on(0, True)
    assert plan.items[0].segment.cut_end == change
    plan.set_runs_on(0, False)
    assert plan.items[0].segment.cut_end == change - 0.3


def test_a_track_split_in_the_middle_of_its_music_plays_on(plan):
    """And joined again, it's as it was; and taking either back is too."""
    was = plan.to_dict()
    before = arranging.arrangement(plan)
    plan.set_runs_on(1, True)
    plan.split(1, 50.0)
    assert [plan.runs_on(i) for i in range(4)] == [True, True, True, False]        # (the switch was for its end)
    assert plan.items[1].segment.cut_end == plan.items[2].segment.cut_start == 50.0
    plan.join(1)
    assert [plan.runs_on(i) for i in range(3)] == [True, True, False]
    plan.rearrange(before)
    assert plan.to_dict()["decided"] == was["decided"]


def test_its_kept_when_the_tracks_are_idd_again(plan, saved):
    plan.set_runs_on(0, False)
    plan.set_runs_on(1, True)
    new = opened(saved, plan.options.out_root)
    assert again.keep(plan, new) and [new.runs_on(i) for i in range(3)] == [False, True, False]


# --- their files --------------------------------------------------------------------------------------------------

def test_the_files_are_the_two_parts_of_one(plan, tmp_path):
    """The first's last sample and the second's first are neighbours in the recording, with one gain and no fade; its start
    and the second's end fade as any do."""
    one = make(as_one(plan, tmp_path / "one"))
    make(plan)
    both, whole = end_to_end(plan), samples(one.items[0].files["flac"])
    assert np.array_equal(both, whole)
    a, b = (round(plan.items[i].segment.cut_start * SR) for i in (0, 1))
    assert len(samples(plan.items[0].files["flac"])) == b - a
    rec, gain = samples(plan.recording), 10 ** (round(plan.items[0].gain, 4) / 20)
    near = slice(b - a - SR, b - a + SR)
    assert np.abs(both[near] - gain * rec[a:][near]).max() <= SAMPLE
    assert plan.items[0].gain == plan.items[1].gain != plan.items[2].gain
    assert np.abs(both[:100]).max() < 1e-4 and np.abs(both[-100:]).max() < 1e-4


def corrected(plan: Plan, what: str) -> Plan:
    """Turn on what `what` names."""
    clicks = CleanSpec(derumble=True, declick="normal", decrackle="normal") if "clean" in what else None
    plan.set_cleanup(clicks, LoudSpec(target_lufs=-8.0) if "loud" in what else None)
    if "eq" in what:
        plan.set_eq(EqSpec(low_shelf_db=6.0, bell_db=6.0, high_shelf_db=6.0))
    if "speed" in what:
        plan.options.speed = 1.0042
    if "wow" in what:
        plan.wow = [WowReading(plan.sides[0].name, "33⅓", LAPS["33⅓"], [0.004] + [0.0] * 11, (0.0, plan.info["duration"]),
                               (0.004, 0.004), 7.0, 20.0, True, trusted=True)]
        plan.set_wow(True)
    if "fixes" in what:
        hum = [HumAt(at, 50.0, [[0.0003, 0.0001], [0.0002, 0.0001]]) for at in (2.0, GAP + 1.5)]
        plan.faults = [Fault("hum", db=40.0, mains=50.0, harmonics=[50.0, 100.0], heard=hum), Fault("balance", channel=1, db=1.9)]
        plan.set_fix("hum", True)
        plan.set_fix("balance", True)
    plan.options.output = OutputSpec(formats=["mp3"] if "mp3" in what else ["flac"],
                                     level="as-recorded" if "as recorded" in what else "peak",
                                     rate="44100" if "another rate" in what else "source")
    return plan


@pytest.mark.parametrize("what", ["as recorded, eq", "clean", "speed, wow, fixes", "loud, another rate", "clean, eq, speed, wow, fixes, loud"])
def test_they_are_with_everything_on(plan, tmp_path, what):
    """Each correction, the cleanup, the EQ and the limiter carry on over the join as they do anywhere else in the music."""
    corrected(plan, what)
    one = make(as_one(plan, tmp_path / "one"))
    make(plan)
    both, whole = end_to_end(plan), samples(one.items[0].files["flac"])
    assert both.shape == whole.shape
    music = slice(SR, -SR)                     # (the fades at either end come before it's resampled, for one, and after)
    assert np.array_equal(both[music], whole[music]) and np.abs(both - whole).max() < 1e-4
    for name in ("gain", "limiter", "limiting_db", "cap_hit", "lufs_before"):
        assert getattr(plan.items[0], name) == getattr(plan.items[1], name) == getattr(one.items[0], name), name
    if "as recorded" in what:
        over = next(c.text for c in plan.result.checks if c.about == "over")
        assert over.startswith("“First” and “Second” went over 0 dBFS with the EQ (+") and ", so they were turned down " in over
    assert not [f.name for f in plan.cache.glob("render-*")]


@pytest.mark.parametrize("what", ["as recorded, eq", "clean, eq, speed, wow, loud, mp3"])
def test_one_made_after_a_stop_is_as_it_would_have_been(plan, saved, tmp_path, what):
    """The make's stopped once the first is made. Going on makes the second at the first's level, and leaves the first be;
    and the report counts what was done to each once."""
    at_once = make(corrected(opened(saved, tmp_path / "at once"), what))
    corrected(plan, what)
    kept, stop = Kept(tmp_path), threading.Event()
    with pytest.raises(events.Cancelled):
        make(plan, kept, stop, lambda e: stop.set() if e.kind == "made" else None)
    assert list(kept.tracks) == [plan.items[0].id]
    first = next(iter(plan.items[0].files.values()))
    left = first.stat().st_mtime_ns
    plan = corrected(opened(saved, tmp_path / "out"), what)
    said: list[events.Event] = []
    make(plan, kept, sink=said.append)
    assert first.stat().st_mtime_ns == left and [e.track for e in said if e.kind == "made"] == [1, 2, 3]
    for a, b in zip(plan.items, at_once.items):
        assert (a.gain, a.out_lufs, a.limiting_db) == (b.gain, b.out_lufs, b.limiting_db)
        assert np.array_equal(samples(a.file), samples(b.file))
    assert plan.result.notes == at_once.result.notes and plan.result.chain == at_once.result.chain
    assert sorted(c.id for c in plan.result.checks) == sorted(c.id for c in at_once.result.checks)


def test_mp3s_say_how_much_of_them_is_padding_so_a_player_plays_on(plan, tmp_path):
    """The encoder adds a little to each file's start and end, and writes how much: a player that reads it (ffmpeg does) plays
    exactly the track. Neither's true peak is over, and they're as loud as each other's level."""
    corrected(plan, "mp3")
    one = make(as_one(plan, tmp_path / "one"))
    make(plan)
    both, whole = end_to_end(plan, "mp3"), samples(one.items[0].files["mp3"])
    assert len(both) == len(whole)
    near = slice(round((JOIN - 4 - 0.5) * SR), round((JOIN - 4 + 1.5) * SR))
    assert np.sqrt(((both[near] - whole[near]) ** 2).mean()) < 0.1 * np.sqrt((whole[near] ** 2).mean())
    assert all(it.out_peak < encoding.MP3_PEAK for it in plan.items)


def test_one_that_runs_into_a_track_left_out_ends_there_and_fades(plan):
    plan.set_make(1, False)
    assert plan.runs_on(0) and plan.stretches() == [[0], [2]]
    make(plan)
    first = samples(plan.items[0].files["flac"])
    assert len(first) == round((plan.items[1].segment.cut_start - plan.items[0].segment.cut_start) * SR)
    assert np.abs(first[-20:]).max() < 1e-3 < np.abs(first[-SR // 4:]).max()
    plan.set_make(0, False)
    plan.set_make(1, True)
    make(plan)
    second = samples(plan.items[1].files["flac"])
    assert np.abs(second[:20]).max() < 1e-3 < np.abs(second[:SR // 4]).max()


def test_only_one_of_them_cleaned(plan, tmp_path):
    """Each half is what it would be as one file with that done to it all."""
    ways = {}
    for name, clean in (("clean", CleanSpec(declick="normal")), ("not", None)):
        one = as_one(plan, tmp_path / name)
        one.options.output.level = "as-recorded"
        one.set_cleanup(clean, None)
        ways[name] = samples(make(one).items[0].files["flac"])
    plan.options.output.level = "as-recorded"
    plan.set_cleanup(CleanSpec(declick="normal", tracks={1}), None)
    make(plan)
    first, second = (samples(plan.items[i].files["flac"]) for i in (0, 1))
    assert np.abs(first - ways["clean"][:len(first)]).max() <= SAMPLE and np.abs(second - ways["not"][len(first):]).max() <= SAMPLE
    assert plan.items[0].cleaned and not plan.items[1].cleaned


def test_how_far_a_make_has_got_only_goes_up(plan):
    """What's done to all of them before the first is made counts as work on that one, so none is said to be made that isn't."""
    corrected(plan, "clean, mp3")
    said: list[events.Event] = []
    make(plan, sink=said.append)
    made = [e.track for e in said if e.kind == "made"]
    assert made == [1, 2, 3]
    first = next(n for n, e in enumerate(said) if e.kind == "made")
    assert {e.track for e in said[:first] if e.track} == {1}
    overall = [e.overall for e in said if e.kind == "progress"]
    assert overall == sorted(overall) and overall[-1] == 1.0
    assert [e.text for e in said[:first] if e.step == "clean" and e.text] == ["Cleaning “First” and “Second”…"]
