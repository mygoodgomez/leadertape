"""The recorder's advice while it records (leadertape.capture.live): a synthetic take for each message, and for each
case where it must stay quiet."""

import re

import numpy as np
import pytest

from leadertape.capture import live
from leadertape.sound import levels, wavfile

import takes as T


def short(take: live.Take, mid: str) -> tuple[str, str]:
    """A warning's few words: what's wrong, and what to do about it."""
    m = take.messages[mid]
    assert len(m.title) <= 60 and m.level == live.RESTART
    return m.title, m.fix


def record(x: np.ndarray, chunk: int = 1024, **kw) -> tuple[live.Take, list[str], dict[str, str]]:
    """Feed a take in as the recorder does (as 24-bit samples, a block at a time): the take, the states it went
    through, and every message it said (by id, as first said)."""
    q = (wavfile.quantise(x) / wavfile.FULL).astype(np.float32)
    take = live.Take(T.SR, x.shape[1], **kw)
    states, said = [], {}
    for i in range(0, len(q), chunk):
        take.add(q[i:i + chunk])
        if not states or states[-1] != take.state:
            states.append(take.state)
        for m in take.messages.values():
            said.setdefault(m.id, m.text)
    return take, states, said


def test_a_side_is_told_apart():
    """The needle up, the lead-in, the tracks and the gap between them, the run-out, the needle up again."""
    take, states, said = record(T.take(T.up(5), *T.side(music_secs=40), T.groove(25), T.up(10)))
    assert states == ["waiting", "lead_in", "playing", "between", "playing", "between", "run_out", "needle_up"]
    assert [a for span in take.spans for a in span] == pytest.approx([9.4, 49.4, 53.4, 93.4], abs=0.3)
    assert not said                                  # groove noise alone says nothing (only a locked groove does)
    assert "run_out" not in take.messages


def drops(take: live.Take, *heard: tuple[list[float], float | None, bool]) -> bool:
    """Whether these are the needle drops the recorder made out, to within a second: when the music started after each and
    after each gap in it, when it last played (s), and whether the needle got to the run-out."""
    made = [(d["starts"], d["until"], d["ended"]) for d in take.sides()["drops"]]
    near = lambda a, b: a is b is None or abs(a - b) <= 1
    same = len(made) == len(heard) and all(
        len(m[0]) == len(h[0]) and all(map(near, m[0], h[0])) and near(m[1], h[1]) and m[2] == h[2] for m, h in zip(made, heard))
    if not same:
        print(made)
    return same


def test_two_sides_are_two_needle_drops():
    """Each with its tracks' starts, and in its run-out by the end: with no locked groove on the first, whose needle's
    lifted after 25 s of the groove, and one on the second."""
    take, _, _ = record(T.take(T.up(3), *T.side(music_secs=30), T.groove(25, seed=9), T.up(8), *T.side(music_secs=20), T.locked(14)))
    a = 3 + 4.4
    b = a + 30 + 4 + 30 + 25 + 8 + 4.4
    assert drops(take, ([a, a + 34], a + 64, True), ([b, b + 24], b + 44, True))
    assert take.sides()["locked"]


def test_a_needle_lifted_and_put_back_is_another_drop_that_didnt_end():
    """The page takes it for the same side, by how much of it had played (web/src/sides.ts). A needle dropped and lifted
    with no music is a drop with none."""
    take, _, _ = record(T.take(T.up(3), *T.side(music_secs=30, tracks=1), T.up(6), T.thump(), T.groove(5), T.up(6),
                               *T.side(music_secs=20, tracks=1)))
    again = 3 + 4.4 + 30 + 6 + 5.4 + 6 + 4.4
    assert drops(take, ([7.4], 37.4, False), ([], None, False), ([again], again + 20, False))


def test_a_quiet_passage_is_a_gap_like_any_other():
    """What the recorder hears can't tell a quiet passage from the gap between two tracks: it's another start, and the
    page uses it only when the release has a track starting about there. And one long enough to be taken for the run-out
    is taken back when the music carries on."""
    take, _, _ = record(T.take(T.up(3), T.thump(), T.groove(4), T.music(30), T.quiet(6), T.music(20)))
    assert drops(take, ([7.4, 43.4], 63.4, False))
    take, states, _ = record(T.take(T.up(3), T.thump(), T.groove(4), T.music(30), T.groove(26), T.music(20)))
    assert "run_out" in states and drops(take, ([7.4, 63.4], 83.4, False))


def test_steady_music_isnt_taken_for_the_groove():
    """The needle dropped straight into the music, so no groove noise was heard before it: a steady stretch of
    music later (a held chord, compressed dance music) mustn't be taken for the groove's noise, which made the
    rest of the track read as Between tracks and then Run-out."""
    take, states, said = record(T.take(T.up(3), T.thump(), T.music(30), T.steady(40), T.music(20, seed=8)))
    assert states == ["waiting", "lead_in", "playing"]
    assert not said
    assert take.music_seconds() == pytest.approx(90, abs=1)


def test_a_fade_doesnt_flicker_between_playing_and_between_tracks():
    """A track fading out, then the next one fading in: its first notes a moment before the rest, with a dip
    between them. Playing holds through the dip rather than going back to Between tracks."""
    _, states, _ = record(T.take(T.up(3), *T.side(music_secs=30, tracks=1), T.fade(T.music(10, seed=11)),
                                 T.groove(4), T.music(0.8, seed=12), T.groove(0.8, seed=13), T.music(20, seed=14)))
    assert states == ["waiting", "lead_in", "playing", "between", "playing"]


def test_clipping_is_said_but_not_a_needle_drop_that_clips():
    _, _, said = record(T.take(T.up(3), T.thump(level=1.5).clip(-1, 1), T.groove(4), T.music(30), T.groove(3)))
    assert not said
    take, _, said = record(T.take(T.up(3), T.thump(), T.groove(4), T.clipped_music(20), T.groove(3)))
    assert set(said) == {"clipping"} and "Turn the gain down by about 11 dB" in said["clipping"]     # 0 dBFS to −11
    title, fix = short(take, "clipping")
    assert re.fullmatch(r"Too loud: it clipped [\d,]+ times\.", title)
    assert fix == "Turn the gain down about 11 dB, then start this side again."


def test_close_to_clipping_is_fine():
    """Music peaking at −1.5 dBFS is a good recording: only clipping is worth saying."""
    _, _, said = record(T.take(T.up(3), *T.side(music_secs=15, tracks=1, peak=0.85)))
    assert not said


def test_too_quiet_after_the_first_track_change():
    take, _, said = record(T.take(T.up(3), *T.side(music_secs=50, peak=0.01)))
    assert set(said) == {"quiet"} and "peaks at −38 dBFS" in said["quiet"] and "up by about 27 dB" in said["quiet"]
    assert "so the loudest parts peak between −16 and −6 dBFS" in said["quiet"]
    assert "phono preamp" not in said["quiet"]
    assert take.messages["quiet"].at > 60            # not before the track change, 50 s of music in


def test_too_quiet_without_a_phono_preamp():
    _, _, said = record(T.take(T.up(3), *T.side(music_secs=50, peak=0.005, bass_only_low=True)))
    assert "phono preamp" in said["quiet"]


@pytest.mark.parametrize("name, parts", [
    ("30 s of the interface's noise, then music", lambda: [T.up(30), *T.side(music_secs=130, tracks=1)]),
    ("a quiet 90 s intro", lambda: [T.up(3), T.thump(), T.groove(4), T.music(90, peak=0.008, seed=1),
                                    T.music(40, peak=0.3)]),
    ("a long pause while flipping the record", lambda: [T.up(3), *T.side(music_secs=40), T.groove(5), T.up(90),
                                                        *T.side(music_secs=40)]),
    ("crackle in the run-out", lambda: [T.up(3), *T.side(music_secs=30, tracks=1), T.groove(15, crackle=8)]),
])
def test_quiet_where_nothing_is_wrong(name, parts):
    take, states, said = record(T.take(*parts()))
    assert not said, said
    assert take.music_seconds() > 25


def test_a_quiet_intro_that_goes_away_with_louder_music():
    """Too quiet comes and goes with the music: it's about the recording overall."""
    x = T.take(T.up(3), *T.side(music_secs=40, peak=0.01), T.groove(4), T.music(20, peak=0.3, seed=9))
    take, _, said = record(x)
    assert "quiet" in said and "quiet" not in take.messages


def test_the_run_out_and_the_needle_up_a_long_time():
    take, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.locked(14)))
    assert states[-1] == "run_out" and len(take.spans) == 1      # a locked groove: before 20 s of groove noise
    take, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.up(125)), stop_at_end=True)
    assert "needle_up" in said and take.should_stop
    take, _, _ = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.up(125)))
    assert not take.should_stop                       # it only stops by itself when asked to


def test_the_run_out_says_how_it_was_told():
    """After RUN_OUT_S of only groove noise it's the run-out, but nothing is said (a quiet passage can be taken for
    groove noise). A locked groove tells it sooner, and that's said, with what to do. With auto-stop on, neither
    is said: it's only waiting to stop by itself."""
    _, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(25)))
    assert states[-1] == "run_out"
    assert "run_out" not in said
    take, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.locked(14)))
    assert states[-1] == "run_out" and take.seconds - take.music_ended < live.RUN_OUT_S
    assert said["run_out"] == ("The needle's going round the locked groove at the end of the side. Flip it and the "
                               "recording carries on, or press “Stop”.")
    for end in (T.groove(25), T.locked(14)):
        _, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), end), stop_at_end=True)
        assert states[-1] == "run_out"
        assert "run_out" not in said


# Seen on a real record (issue vinylrip#112): its surface noise wavered by more than 3 dB within every second, so the
# groove's level was never learned and the run-out read as music; and quiet passages were taken for a locked groove.

WAVERING_SIDE = (3 + 0.4 + 4, 40)     # (s) when the music starts, and how long it lasts, in `wavering_side`


def wavering_side(last=None):
    """The needle up, then a side whose lead-in is groove noise that wavers, and music; `last` in place of the
    music's end, if given."""
    music = T.music(WAVERING_SIDE[1], seed=30)
    if last is not None:
        music = np.concatenate([music[:len(music) - len(last)], last])
    return [T.up(3), T.thump(), T.wavering(4), music]


@pytest.mark.parametrize("name, last", [
    ("the music stops", None),
    ("the music fades out", lambda: T.fade(T.music(10, seed=11), noise=T.wavering(10, seed=11))),
])
def test_a_run_out_whose_noise_wavers_is_the_run_out(name, last):
    """The lead-in and the run-out are surface noise that wavers by more than 3 dB within every second, as a real
    record's can: the run-out is still told from the music, 20 s after it, and auto-stop stops the time chosen
    after it."""
    side = wavering_side(last and last())
    take, states, said = record(T.take(*side, T.wavering(25, seed=9)))
    assert states == ["waiting", "lead_in", "playing", "between", "run_out"]
    assert not said
    end = sum(WAVERING_SIDE)
    assert end - 6 < take.music_ended <= end + 0.3
    take, at, _ = until_stopped(*side, T.wavering(60, seed=9), stop_at_end=True, stop_after_s=30)
    assert at is not None and 30 <= at - take.music_ended < 30.5 and len(take.spans) == 1


@pytest.mark.parametrize("rpm", ["33⅓", "45"])
def test_a_locked_groove_in_wavering_noise_is_said(rpm):
    """A locked groove's click once a turn, in surface noise that wavers and crackles: it's said before RUN_OUT_S,
    with auto-stop off."""
    run_out = T.hits(T.wavering(18, seed=9, crackle=2), live.REVOLUTIONS[rpm], first=0.3)
    take, states, said = record(T.take(*wavering_side(), run_out))
    assert states[-1] == "run_out" and "run_out" in said
    assert take.messages["run_out"].at - take.music_ended < live.RUN_OUT_S
    assert take.music_ended == pytest.approx(sum(WAVERING_SIDE), abs=0.3)


def test_a_locked_groove_that_starts_late_is_still_said():
    """The run-out groove spirals in for a while before the needle's caught in the locked groove: it's said when
    it's heard, though that's after RUN_OUT_S."""
    take, states, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(15), T.locked(16)))
    assert states[-1] == "run_out" and "run_out" in said
    assert take.messages["run_out"].at - take.music_ended > live.RUN_OUT_S


@pytest.mark.parametrize("name, passage", [
    ("two loud sounds a turn apart", lambda: T.hits(T.quiet(10), 1.8, first=3, times=2, level=0.5)),
    ("a sound once a bar, as long as a turn", lambda: T.hits(T.quiet(9), 1.8, first=0.3)),
    ("a beat, three to a turn at 45", lambda: T.hits(T.quiet(15), 0.45, first=0.3)),
])
def test_a_quiet_passage_isnt_a_locked_groove(name, passage):
    """A passage under the music's level, between louder music on the same side, with sharp sounds in it that
    repeat a turn apart: it's Between tracks, not the run-out, and nothing is said."""
    take, states, said = record(T.take(T.up(3), T.thump(), T.groove(4), T.music(30, seed=30), passage(),
                                       T.music(20, seed=31)))
    assert states == ["waiting", "lead_in", "playing", "between", "playing"]
    assert not said and len(take.spans) == 2


def test_each_side_has_its_own_groove_noise():
    """The second side's surface noise is louder than the first's, and wavers: its run-out is still told from its
    music (the first side's quieter noise, kept, would make it read as music)."""
    first = [T.up(3), T.thump(), T.groove(4, level=2.5e-4), T.music(30, seed=30), T.groove(5, level=2.5e-4), T.up(5)]
    second = [T.thump(), T.wavering(4, seed=12), T.music(30, seed=31), T.wavering(25, seed=13)]
    take, states, said = record(T.take(*first, *second))
    assert states[:5] == ["waiting", "lead_in", "playing", "between", "needle_up"]
    assert states[-2:] == ["between", "run_out"] and "needle_up" not in states[5:]
    assert len(take.spans) == 2 and take.music_ended == pytest.approx(3 + 0.4 + 4 + 30 + 5 + 5 + 0.4 + 4 + 30, abs=0.3)


def until_stopped(*parts, chunk: int = 1024, **kw) -> tuple[live.Take, float | None, list[str]]:
    """Feed a take in part by part, as the recorder does, until it says to stop: the take, when it said so (s, take
    time; None: it didn't) and the states it went through. A part can be a generator of parts, so a long run-out
    needn't be made all at once."""
    take = live.Take(T.SR, 2, **kw)
    states = []
    for part in (p for given in parts for p in ([given] if isinstance(given, np.ndarray) else given)):
        q = (wavfile.quantise(part.astype(np.float32)) / wavfile.FULL).astype(np.float32)
        for i in range(0, len(q), chunk):
            take.add(q[i:i + chunk])
            if not states or states[-1] != take.state:
                states.append(take.state)
            if take.should_stop:
                return take, take.seconds, states
    return take, None, states


def after_the_music(take: live.Take, at: float) -> float:
    """How long after the music ended `at` is (s)."""
    return at - take.spans[-1][1]


def test_auto_stop_after_the_chosen_time_in_the_run_out():
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(90),
                                     stop_at_end=True, stop_after_s=30)
    assert take.spans[-1][1] == pytest.approx(27.4, abs=0.3)
    assert 30 <= after_the_music(take, at) < 30.5
    assert states[-1] == "run_out" and len(take.spans) == 1


def test_no_auto_stop_when_its_off():
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(90), T.up(30),
                                     stop_at_end=False, stop_after_s=10)
    assert at is None and states[-1] == "needle_up"


def test_a_flip_inside_the_time_carries_on():
    """The music ends, the needle's lifted, the record flipped and the needle dropped 28 s on: inside the 30 s,
    though the next side's music only starts after it (its lead-in isn't the record ending). It stops 30 s after
    the second side's music, not the first's."""
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(8), T.up(20),
                                     *T.side(music_secs=20, tracks=1), T.groove(60), stop_at_end=True, stop_after_s=30)
    assert len(take.spans) == 2 and take.spans[0][1] + 30 < take.spans[1][0]      # music again after the 30 s
    assert states.count("lead_in") == 2 and states[-1] == "run_out"
    assert 30 <= after_the_music(take, at) < 30.5


def test_the_needle_lifted_straight_after_the_music_stops_after_the_time():
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.up(90),
                                     stop_at_end=True, stop_after_s=30)
    assert states[-1] == "needle_up" and "run_out" not in states
    assert 30 <= after_the_music(take, at) < 30.5


def test_a_locked_groove_isnt_music_starting_again():
    """A locked groove's click, once a turn, is the run-out (before 20 s of it), not music: the time still runs
    from the end of the music."""
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.locked(60),
                                     stop_at_end=True, stop_after_s=30)
    assert len(take.spans) == 1 and "run_out" in states
    assert 30 <= after_the_music(take, at) < 30.5


@pytest.mark.parametrize("seconds", [10, 300])
def test_the_shortest_and_longest_times_are_honoured(seconds):
    run_out = (T.groove(10, seed=40 + k) for k in range(seconds // 10 + 2))      # made as it's fed
    take, at, _ = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), run_out,
                                stop_at_end=True, stop_after_s=seconds)
    assert seconds <= after_the_music(take, at) < seconds + 0.5


def test_ten_seconds_stops_before_the_run_out_is_said():
    """The side's said to have finished after 20 s of groove noise (RUN_OUT_S): 10 s stops before that."""
    take, at, states = until_stopped(T.up(3), *T.side(music_secs=20, tracks=1), T.groove(40),
                                     stop_at_end=True, stop_after_s=10)
    assert 10 <= after_the_music(take, at) < live.RUN_OUT_S
    assert "run_out" not in states and not take.messages


@pytest.mark.parametrize("name, parts", [
    ("a quiet passage mid-side", lambda: [*wavering_side(), T.quiet(25), T.music(20, seed=31), T.wavering(5)]),
    ("a long quiet intro", lambda: [T.up(3), T.thump(), T.wavering(4), T.quiet(60), T.music(20, seed=31),
                                    T.wavering(5)]),
])
def test_quiet_music_doesnt_stop_the_recording(name, parts):
    """Music under the music's level in wavering surface noise, shorter than the shortest wait: auto-stop doesn't
    stop the recording."""
    take, at, _ = until_stopped(*parts(), stop_at_end=True, stop_after_s=30)
    assert at is None and take.spans[-1][1] > take.seconds - 6


def test_no_signal():
    take, _, said = record(np.zeros((T.SR * 12, 2), np.float32))
    assert set(said) == {"no_signal"} and "under System Settings › Privacy & Security › Microphone, then" in said["no_signal"]
    assert " ".join(short(take, "no_signal")) == said["no_signal"]
    take, _, said = record(np.zeros((T.SR * 8, 2), np.float32))
    assert not said                                   # not before 10 s


def test_hum_with_the_needle_up_is_said_before_the_first_note():
    take, _, said = record(T.take(T.up(8, hum=2e-3), *T.side(music_secs=10, tracks=1)))
    assert "with the needle up, so it's the setup" in said["hum"]
    assert take.messages["hum"].at < 8


def test_hum_as_loud_as_the_groove_still_lets_the_music_be_found():
    x = T.take(T.up(6, hum=3e-3), T.thump(), T.groove(4, hum=3e-3), T.clipped_music(20, over=1.3), T.groove(3))
    _, states, said = record(x)
    assert "playing" in states and {"hum", "clipping"} <= set(said)


@pytest.mark.parametrize("kw, expect", [
    ({"right": 0.003}, "dead"),
    ({"invert": True}, "polarity"),
])
def test_channel_faults(kw, expect):
    take, _, said = record(T.take(T.up(3), *T.side(music_secs=35, tracks=1, **kw)))
    assert set(said) == {expect}
    if expect == "dead":
        assert short(take, "dead") == ("The right channel is next to silent.",
                                       "Check its cable and the cartridge's leads, then start this side again.")
    else:                                             # nothing to start the side again for: only in the notes
        assert not take.messages[expect].title


def test_unbalanced_channels_take_a_few_minutes():
    take, _, said = record(T.take(T.up(3), *T.side(music_secs=95, right=0.78)))
    assert set(said) == {"balance"} and "2.2 dB quieter" in said["balance"]
    assert take.messages["balance"].at >= live.BALANCE_AFTER_S


def test_dropouts_and_dismissing():
    take = live.Take(T.SR, 2)
    take.add(T.take(T.up(1)))
    take.overflow()
    take.add(T.take(T.up(1)))
    assert short(take, "dropouts") == ("The computer missed audio once.", "Close other apps, then start this side again.")
    take.overflow()
    assert "missed audio 2 times" in take.messages["dropouts"].text
    assert short(take, "dropouts")[0] == "The computer missed audio 2 times."
    take.dismiss("dropouts")
    take.overflow()
    assert "dropouts" not in take.messages            # dismissed stays dismissed
    take.disk(20 * 60)
    assert "20 minutes" in take.messages["disk"].text


def test_check_level_says_how_to_set_the_gain():
    take, _, _ = record(T.take(T.up(1), T.music(5, peak=0.05)), check=True)
    assert take.gain_advice() == "Too quiet. Turn the interface's gain up about 15 dB."     # −26 dBFS to −11, the middle of the range
    assert not take.messages
    take, _, _ = record(T.take(T.up(1), T.music(5, peak=0.25)), check=True)
    assert take.gain_advice() == "The level's right."
    take, _, _ = record(T.take(T.up(1), T.music(5, peak=0.75)), check=True)   # loud, but not clipped: fine
    assert take.gain_advice() == "The level's right."
    take, _, _ = record(T.take(T.up(1), T.clipped_music(5)), check=True)
    assert take.gain_advice() == "It clipped: turn the input gain down by about 11 dB, and play the loudest part again."


def test_check_level_says_turn_it_up_only_under_minus_16():
    """The ideal range is −16 to −6 dBFS: the gain wants turning up only below it."""
    take, _, _ = record(T.take(T.up(1), T.music(5, peak=0.14)), check=True)       # −17 dBFS
    assert take.gain_advice() == "Too quiet. Turn the interface's gain up about 6 dB."
    take, _, _ = record(T.take(T.up(1), T.music(5, peak=0.18)), check=True)       # −15 dBFS: in the range
    assert take.gain_advice() == "The level's right."


def test_measure_again_forgets_a_clip_before_it():
    """"Measure again" counts only what comes after it: a clip before it isn't said again, with the record quiet or
    stopped since (it was, as a new peak was held within 50 ms and the whole check's clips were looked at)."""
    take = live.Take(T.SR, 2, check=True)
    take.add(T.take(T.up(1), T.clipped_music(5)))
    assert take.gain_advice().startswith("It clipped")
    take.reset_hold()
    take.add(T.take(T.up(2)))                                                     # nothing playing
    assert take.gain_advice() == "Nothing loud enough yet: play the loudest part of the record."
    take.add(T.music(3, peak=0.05))                                               # quietly
    assert take.gain_advice() == "Too quiet. Turn the interface's gain up about 15 dB."
    take.reset_hold()
    take.add(T.clipped_music(3))                                                  # a clip after it is said
    assert take.gain_advice().startswith("It clipped")


def test_the_scan_while_recording_is_the_files(tmp_path):
    """However the take comes in, its scan is the one `levels.scan` makes of the file it's written to."""
    x = T.take(T.up(2), T.thump(level=1.5).clip(-1, 1), T.groove(2), T.clipped_music(8), np.zeros((4800, 2)), T.music(5))
    q = wavfile.quantise(x)
    w = wavfile.Writer(tmp_path / "take.wav", 2, T.SR)
    scanner = levels.Scanner(T.SR, 2)
    sizes = np.random.default_rng(1).integers(1, 5000, 400)
    at = 0
    for n in sizes:
        w.write(q[at:at + n])
        scanner.add((q[at:at + n] / wavfile.FULL).astype(np.float32))
        at += n
    w.write(q[at:])
    scanner.add((q[at:] / wavfile.FULL).astype(np.float32))
    w.close()
    ours, file = scanner.result(), levels.scan(tmp_path / "take.wav", T.SR, 2)
    assert len(file.overs) and len(file.zeros)
    for name in ("frame_peak", "overs", "power", "zeros"):
        assert np.array_equal(getattr(ours, name), getattr(file, name)), name
    assert ours.ceiling_db == file.ceiling_db and ours.fps == file.fps
    assert np.allclose(ours.bass, file.bass, rtol=1e-9, atol=1e-12)


def test_the_input_going_silent_mid_take():
    """Every sample exactly 0 after there's been signal: the interface unplugged, switched off or muted."""
    take, _, said = record(T.take(T.up(3), *T.side(music_secs=20, tracks=1), np.zeros((3 * T.SR, 2)),
                                  T.music(5, seed=9)))
    assert set(said) == {"silent"} and said["silent"].startswith("The interface went silent at 0:27")
    assert short(take, "silent") == ("The interface went silent at 0:27.",
                                     "Check it's plugged in, on and not muted, then start this side again.")


@pytest.mark.parametrize("name, parts", [
    ("a digital source: digital silence, then the music", lambda: [np.zeros((6 * T.SR, 2)), T.music(60)]),
    ("an analog take that starts in the music", lambda: [T.music(60)]),
])
def test_music_first_isnt_taken_for_the_needle_up(name, parts):
    """No noise before the music to learn the needle up from: the music is still music, and its bass isn't hum
    (the music at 55 Hz, taken for the interface's own noise, read as hum "with the needle up")."""
    take, states, said = record(T.take(*parts()))
    assert states[-1] == "playing" and "needle_up" not in states
    assert not said, said
    assert take.music_seconds() > 55
