"""Where a split set while recording puts a track change (sound/splits.py), and what it's worth beside the tracks' lengths
(track_edges.find_segments), on made-up music."""

import numpy as np
import pytest

from leadertape.sound import splits, track_edges
from leadertape.sound.audio import ANALYSIS_SR as SR
from leadertape.sound.sound_types import Segment


def song(secs: float, seed: int, bpm: float, root: float, bright: float) -> np.ndarray:
    """Something like a record: a bass drum, a snare, hats as `bright` as asked, and four chords going round."""
    rng, t = np.random.default_rng(seed), np.arange(int(secs * SR)) / SR
    beat = 60 / bpm
    chord = (root * 2 ** (rng.choice([0, 3, 5, 7, 8, 10], 4) / 12))[(t // (4 * beat)).astype(int) % 4]
    x = sum(0.08 / h * np.sin(2 * np.pi * np.cumsum(chord * h) / SR) for h in (1, 1.5, 2, 3))
    into, noise = t % beat, rng.normal(0, 1, len(t))
    x += 0.35 * np.sin(2 * np.pi * 55 * into) * np.exp(-14 * into)
    x += 0.12 * noise * np.exp(-18 * into) * ((t // beat).astype(int) % 2)
    x += bright * np.diff(noise, prepend=0) * np.exp(-30 * (t % (beat / 2)))
    return x + rng.normal(0, 0.001, len(t))


def groove(secs: float) -> np.ndarray:
    return np.random.default_rng(1).normal(0, 0.001, int(secs * SR))


ONE, OTHER = song(80, 1, 120, 110, 0.03), song(80, 2, 92, 82, 0.2)


def levels(*parts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.concatenate(parts).astype(np.float32)
    return track_edges.sound_db(x), x


def put(sound: tuple[np.ndarray, np.ndarray], *times: float) -> list[float]:
    return [round(c.time, 1) for c in splits.changes(*sound, list(times))]


@pytest.mark.parametrize("late", [-0.8, 0.0, 1.5, 3.0])
def test_a_split_goes_to_the_gap_before_it(late):
    """Set as the track starts, a little before, or some seconds after."""
    sound = levels(groove(3), ONE, groove(2), OTHER)                    # music at 3-83, 85-165 s
    [t] = put(sound, 85 + late)
    assert 83 <= t <= 85


@pytest.mark.parametrize("late", [0.0, 1.5, 4.0])
def test_a_split_goes_to_where_the_music_changes(late):
    """One track runs into the next, with no gap: to within a beat or two of it."""
    assert put(levels(groove(3), ONE, OTHER), 83 + late) == [pytest.approx(83, abs=1)]


def test_a_split_with_nothing_near_it_puts_no_change():
    sound = levels(groove(3), ONE, OTHER)
    assert put(sound, 30.0, 47.5, 70.0, 100.0, 118.0) == []


def test_two_for_one_change_say_it_once():
    assert len(put(levels(groove(3), ONE, groove(2), OTHER), 85.2, 86.1)) == 1


def test_which_track_a_split_led_to():
    """The first track's start too; in the silence before a track, however long; and not in the middle of one, or after the
    last."""
    at = [Segment(music_start=a, music_end=b, cut_start=a, cut_end=b, reference=None) for a, b in ((7, 100), (103, 200), (230, 300))]
    assert splits.led_to([8.0, 104.5, 60.0, 215.0, 290.0, 305.0], at) == ({0: 8.0, 1: 104.5, 2: 215.0}, [60.0, 290.0, 305.0])
    assert splits.led_to([102.0, 105.0], at) == ({1: 105.0}, [])                  # (two for one: the last)


# --- beside the tracks' lengths ------------------------------------------------------------------------------------

def found(sound: tuple[np.ndarray, np.ndarray], lengths: list[float | None], *times: float) -> list[tuple[float, bool]]:
    """Each change between tracks this long, and whether there's something to check of it."""
    hints = splits.changes(*sound, list(times))
    segments = track_edges.find_segments(sound[0], lengths, hints=hints)
    return [(round(s.split_after.time, 1), any("could also be" in f for f in s.flags)) for s in segments[:-1]]


def test_with_no_gap_a_split_says_where_one_track_runs_into_the_next():
    """The lengths alone put it at the quietest spot near, a beat of either."""
    sound = levels(groove(3), ONE, OTHER, groove(3))
    [(alone, _)] = found(sound, [78, 80])
    assert abs(alone - 83) > 1
    [(at, check)] = found(sound, [78, 80], 84.5)
    assert at == pytest.approx(83, abs=1) and not check


def test_a_split_never_moves_a_clear_gap():
    """Not one set in a quiet break nearby, nor by one nowhere near a change."""
    broken = [ONE[:60 * SR], 0.02 * ONE[60 * SR:63 * SR], ONE[63 * SR:]]
    sound = levels(groove(3), *broken, groove(2), OTHER, groove(3))                 # a break at 63-66, the gap at 83-85
    alone = found(sound, [75, 80])
    assert 83 <= alone[0][0] <= 85
    assert found(sound, [75, 80], 67.0) == found(sound, [75, 80], 40.0) == alone


def test_with_no_lengths_a_split_comes_before_a_doubtful_gap_and_after_a_clear_one():
    dip = 0.05 * ONE[:2 * SR]
    sound = levels(groove(3), ONE, dip, ONE, OTHER, groove(2), ONE, groove(3))      # a dip at 83, a change at 165, a gap at 245
    assert [round(t) for t, _ in found(sound, [None] * 3)] == [84, 246]
    assert found(sound, [None] * 3, 166.0) == [(pytest.approx(165, abs=1), False), (pytest.approx(246, abs=1), False)]
    assert [round(t) for t, _ in found(sound, [None] * 2, 166.0)] == [246]
