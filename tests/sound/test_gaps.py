"""Finding tracks from the gaps alone (sound/gaps.py), on made-up levels: what's a gap, what's a breakdown, which come
first when it's known how many tracks there are, and what's said to be unsure."""

import numpy as np
import pytest

from leadertape import LeadertapeError
from leadertape.sound import gaps
from leadertape.sound.gaps import Lift, Stretch
from leadertape.sound.track_edges import FPS, plays_on

UP, GROOVE, MUSIC = -85.0, -60.0, -18.0      # (dB) the needle up, the groove's noise, and music


def levels(*parts: tuple[float, float]) -> np.ndarray:
    """A recording's levels, from (seconds, dB) pieces, each wavering a little as a record's do."""
    rng = np.random.default_rng(3)
    return np.concatenate([db + rng.normal(0, 0.8, int(s * FPS)) for s, db in parts])


def at(found: list[gaps.Gap]) -> list[float]:
    return [round(g.at) for g in found]


# One side: 3 s up, 4 s of groove, then music at 7–107, 110–210, 213–303 s, and the run-out.
SIDE = levels((3, UP), (4, GROOVE), (100, MUSIC), (3, GROOVE), (100, MUSIC), (3, GROOVE), (90, MUSIC), (25, GROOVE), (3, UP))
ONE = [Stretch(3, 7, 303, run_out=True)]


def test_how_many_there_are_is_found_from_the_gaps():
    found, nearly = gaps.find(SIDE, ONE, [])
    assert at(found) == [pytest.approx(108.5, abs=2), pytest.approx(211.5, abs=2)] and nearly == []
    assert [g.doubt for g in found] == ["", ""]


def test_a_quiet_breakdown_is_no_gap():
    """However long it's quiet for, it's well over the groove's noise."""
    db = levels((3, UP), (4, GROOVE), (90, MUSIC), (12, -42), (90, MUSIC), (3, GROOVE), (90, MUSIC), (25, GROOVE))
    found, nearly = gaps.find(db, [Stretch(3, 7, 292, True)], [])
    assert at(found) == [pytest.approx(200.5, abs=2)] and nearly == []


def test_a_break_as_quiet_as_the_groove_is_told_by_how_long_it_is():
    """Half a second of nothing isn't taken for a gap, but it's said. One of 1.2 s is, to be checked. And with nothing in
    the music as quiet as the groove, the run-out says how quiet that is."""
    short, longer = ((90, MUSIC), (0.7, GROOVE), (90, MUSIC)), ((90, MUSIC), (1.2, GROOVE), (90, MUSIC))
    for parts, taken, said in ((short, [], [97]), (longer, [98], [])):
        secs = sum(s for s, _ in parts)
        found, nearly = gaps.find(levels((3, UP), (4, GROOVE), *parts, (25, GROOVE)), [Stretch(3, 7, 7 + secs, True)], [])
        assert (at(found), at(nearly)) == (pytest.approx(taken, abs=1), pytest.approx(said, abs=1))
        assert all("may be a break in one track" in g.doubt for g in found)
    dropped_in = levels((3, UP), (90, MUSIC), (8, -40), (90, MUSIC), (25, GROOVE))        # (into the music: no lead-in)
    assert gaps.find(dropped_in, [Stretch(3, 3, 191, True)], []) == ([], [])


def test_quieter_than_the_music_but_over_the_groove_is_unsure():
    db = levels((3, UP), (4, GROOVE), (90, MUSIC), (4, GROOVE + 8), (90, MUSIC), (25, GROOVE))
    found, nearly = gaps.find(db, [Stretch(3, 7, 191, True)], [])
    assert found == [] and at(nearly) == [pytest.approx(99, abs=2)]
    found, nearly = gaps.find(db, [Stretch(3, 7, 191, True)], [], 2)                       # (told there are two, it is one)
    assert at(found) == [pytest.approx(99, abs=2)] and "it may be a quiet part of one" in found[0].doubt


# Two sides of two tracks: a flip at 110–140 s, and gaps at 57–60 and 197–200 s.
TWO = levels((3, UP), (4, GROOVE), (50, MUSIC), (3, GROOVE), (50, MUSIC), (10, GROOVE), (15, UP), (5, GROOVE), (57, MUSIC),
             (3, GROOVE + 2), (60, MUSIC), (25, GROOVE))
STRETCHES = [Stretch(3, 7, 110), Stretch(135, 140, 260, True)]


def test_a_lifted_needle_is_a_change_and_comes_first():
    """It's counted before any gap; and one lifted and put back on the same side is a change to check."""
    for turned in (True, False):
        flip = [Lift(110, 140, turned)]
        found, _ = gaps.find(TWO, STRETCHES, flip)
        assert at(found) == [pytest.approx(58, abs=2), pytest.approx(127, abs=8), pytest.approx(198, abs=2)]
        assert [bool(g.doubt) for g in found] == [False, not turned, False]
        only, left = gaps.find(TWO, STRETCHES, flip, 2)
        assert at(only) == [pytest.approx(127, abs=8)]
        assert at(left) == [pytest.approx(58, abs=2), pytest.approx(198, abs=2)]          # (what's left out is said)
    assert "the needle was lifted here" in only[0].doubt


def test_the_clearest_are_taken_first():
    found, left = gaps.find(TWO, STRETCHES, [Lift(110, 140, True)], 3)
    assert at(found) == [pytest.approx(58, abs=2), pytest.approx(127, abs=8)] and at(left) == [pytest.approx(198, abs=2)]


def test_more_tracks_than_there_are_gaps_is_said():
    with pytest.raises(LeadertapeError, match="There aren't 9 tracks to be found: the recording is only quiet enough between 3"):
        gaps.find(SIDE, ONE, [], 9)
    with pytest.raises(LeadertapeError, match="never quiet between two"):
        gaps.find(levels((3, UP), (4, GROOVE), (55, MUSIC), (25, GROOVE)), [Stretch(3, 7, 62, True)], [], 2)


def test_what_the_person_says_of_a_gap_goes_first():
    """A change they made in the music is one, whatever it sounds like, and counts among those asked for; and where they
    joined two tracks there's none."""
    found, _ = gaps.find(SIDE, ONE, [], given=[60.0])
    assert at(found) == [60, pytest.approx(108.5, abs=2), pytest.approx(211.5, abs=2)]
    found, _ = gaps.find(SIDE, ONE, [], 3, given=[60.0])
    assert len(found) == 2 and at(found)[0] == 60
    found, _ = gaps.find(SIDE, ONE, [], 2, given=[60.0, 109.0])      # (fewer tracks than those they said: the clearest)
    assert at(found) == [pytest.approx(108.5, abs=2)]
    found, _ = gaps.find(SIDE, ONE, [], never=[109.0])
    assert at(found) == [pytest.approx(211.5, abs=2)]
    found, _ = gaps.find(SIDE, ONE, [], 3, given=[107.0])            # (it's about the gap that's there)
    assert at(found) == [pytest.approx(108.5, abs=2), pytest.approx(211.5, abs=2)]


# --- splits set while recording ----------------------------------------------------------------------------------

def test_a_split_says_a_doubtful_gap_is_one():
    """One that's quieter than the music but over the groove's noise is taken, with nothing to check; and one at a gap that's
    there anyway changes nothing."""
    db = levels((3, UP), (4, GROOVE), (90, MUSIC), (4, GROOVE + 8), (90, MUSIC), (3, GROOVE), (90, MUSIC), (25, GROOVE))
    side = [Stretch(3, 7, 284, True)]
    assert at(gaps.find(db, side, [])[0]) == [pytest.approx(192.5, abs=2)]
    found, nearly = gaps.find(db, side, [], marked=[99.0, 192.0])
    assert at(found) == [pytest.approx(99, abs=2), pytest.approx(192.5, abs=2)] and nearly == []
    assert [g.doubt for g in found] == ["", ""]


def test_a_split_in_the_music_is_a_change_after_every_clear_gap():
    """Where two tracks run together there's no gap to find. Asked for fewer tracks than there are, what's clear is kept."""
    found, _ = gaps.find(SIDE, ONE, [], marked=[160.0])
    assert at(found) == [pytest.approx(108.5, abs=2), 160, pytest.approx(211.5, abs=2)]
    found, _ = gaps.find(SIDE, ONE, [], 3, marked=[160.0])
    assert at(found) == [pytest.approx(108.5, abs=2), pytest.approx(211.5, abs=2)]
    found, _ = gaps.find(SIDE, ONE, [], 4, marked=[160.0])
    assert at(found)[1] == 160


def test_a_split_as_the_side_starts_or_turns_over_is_no_other_track():
    """Pressed as the first track starts, or as the needle's put down on the other side."""
    assert at(gaps.find(SIDE, ONE, [], marked=[6.0, 8.0, 301.0])[0]) == at(gaps.find(SIDE, ONE, [])[0])
    flip = [Lift(110, 140, True)]
    assert at(gaps.find(TWO, STRETCHES, flip, marked=[127.0, 139.5])[0]) == at(gaps.find(TWO, STRETCHES, flip)[0])


def test_with_a_split_at_every_sure_gap_a_break_without_one_is_none():
    """It's still said, in case one was missed; and with a sure gap that has none, not every track had a split."""
    db = levels((3, UP), (4, GROOVE), (90, MUSIC), (3, GROOVE), (60, MUSIC), (1.2, GROOVE), (60, MUSIC), (3, GROOVE), (90, MUSIC),
                (25, GROOVE))
    side, first, stop, last = [Stretch(3, 7, 314, True)], 98.5, 160.5, 222.5
    unaided, nearly = gaps.find(db, side, [])
    assert at(unaided) == [pytest.approx(t, abs=2) for t in (first, stop, last)] and nearly == []
    assert [bool(g.doubt) for g in unaided] == [False, True, False]
    found, nearly = gaps.find(db, side, [], marked=[first, last])
    assert at(found) == [pytest.approx(first, abs=2), pytest.approx(last, abs=2)] and at(nearly) == [pytest.approx(stop, abs=1)]
    found, _ = gaps.find(db, side, [], marked=[first])
    assert at(found) == at(unaided)


def test_a_split_where_the_person_joined_two_tracks_is_no_change():
    found, _ = gaps.find(SIDE, ONE, [], never=[109.0], marked=[108.5])
    assert at(found) == [pytest.approx(211.5, abs=2)]


def test_the_music_plays_on_only_where_its_nearly_as_loud_as_either_side():
    """What decides that a track runs straight into the next: (the music before the change, 1 s there, the music after)."""
    def on(before: float, there: float, after: float, noise: float = 0.3) -> bool:
        half = levels((25, before), (1, there), (25, after)) + np.random.default_rng(1).normal(0, noise, 51 * FPS)
        return plays_on(half, 25.5)

    assert on(-18, -18, -18) and on(-18, -23, -18)              # one into the next, and with a beat's rest between
    assert on(-16, -30, -30)                                    # a loud one into a quiet one
    assert not on(-18, -26, -18) and not on(-18, -60, -18)      # a breath between them, and the groove
    assert not on(-14, -40, -40)                                # a quiet one that fades in from nothing
    assert not on(-46, -47, -46)                                # as quiet as a noisy groove
