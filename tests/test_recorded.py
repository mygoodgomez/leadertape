"""Which of a release's tracks are on a recording, from their lengths (synthetic levels)."""

import numpy as np

from leadertape.rip import recorded
from leadertape.rip.recorded import Candidate
from leadertape.sound import audio, track_edges

SR = audio.ANALYSIS_SR


def level(parts, seed=0):
    """Levels (dB per frame) of a TEST recording: (seconds, kind) pieces, where kind is "gap" (surface
    noise), a tone frequency, or "dip" (a quiet breakdown inside a track, well above the noise)."""
    rng = np.random.default_rng(seed)
    out = []
    for secs, kind in parts:
        t = np.arange(int(secs * SR)) / SR
        if kind == "gap":
            out.append(rng.normal(0, 0.0005, len(t)))
        elif kind == "dip":
            out.append(0.01 * np.sin(2 * np.pi * 440 * t) + rng.normal(0, 0.002, len(t)))
        else:
            out.append(0.3 * np.sin(2 * np.pi * kind * t) + rng.normal(0, 0.07, len(t)))
    return track_edges.level_db(np.concatenate(out).astype(np.float32))


LENGTHS = [300, 240, 360, 200]           # A1, A2, B1, B2


def test_the_tracks_whose_lengths_fit():
    db = level([(2, "gap"), (301, 220), (3, "gap"), (358, 330), (2, "gap")])
    got = recorded.choose([Candidate(n) for n in LENGTHS], db)
    assert (got.keep, got.unsure, got.evidence) == ([0, 2], [], True)


def test_every_track_when_every_one_fits():
    db = level([(2, "gap"), (300, 220), (3, "gap"), (241, 330), (20, "gap"), (361, 220), (3, "gap"), (199, 330), (2, "gap")])
    assert recorded.choose([Candidate(n) for n in LENGTHS], db).keep == [0, 1, 2, 3]


def test_a_breakdown_isnt_a_gap():
    """A quiet passage inside a track doesn't make two tracks of it."""
    db = level([(2, "gap"), (150, 220), (8, "dip"), (142, 220), (3, "gap"), (241, 330), (2, "gap")])
    lengths = [150, 142, 300, 240]
    assert recorded.choose([Candidate(n) for n in lengths], db).keep == [2, 3]


def test_close_calls_are_unsure():
    """Two tracks of nearly the same length: either could be the one recorded."""
    db = level([(2, "gap"), (300, 220), (2, "gap")])
    got = recorded.choose([Candidate(300), Candidate(302)], db)
    assert len(got.keep) == 1 and sorted(got.unsure) == [0, 1]


def test_nothing_to_go_by():
    db = level([(2, "gap"), (100, 220), (3, "gap"), (100, 330), (2, "gap")])
    got = recorded.choose([Candidate(None), Candidate(None), Candidate(None)], db)
    assert (got.keep, got.evidence) == ([0, 1, 2], False)


def test_a_typed_list_isnt_narrowed():
    """With a high cost for leaving a track out, a track whose length is far off is still kept."""
    db = level([(2, "gap"), (301, 220), (3, "gap"), (358, 330), (2, "gap")])
    got = recorded.choose([Candidate(300, skip_cost=1e3), Candidate(420, skip_cost=1e3)], db)
    assert got.keep == [0, 1]


# --- whether a release picked fits the recording (fit) ---------------------------------------------------------------

SIDE = [(2, "gap"), (300, 220), (3, "gap"), (240, 330), (3, "gap"), (362, 260), (3, "gap"), (281, 400), (2, "gap")]


def test_a_release_fits_when_each_track_fits_its_music():
    db = level(SIDE)
    assert recorded.fit([300, 240, 362, 281], db).fits is True
    assert recorded.fit([305, 235, 360, 285], db).fits is True                    # lengths rounded
    assert recorded.fit([300, 240, 362, 281, 410, 300, 330], db).fits is True     # the whole LP: side A recorded


def test_another_pressings_tracklist_doesnt_fit():
    db = level(SIDE)
    assert recorded.fit([300, 240, 643], db).fits is False              # a test pressing: two tracks listed as one
    assert recorded.fit([300, 240, 362], db).fits is False              # a track fewer
    assert recorded.fit([300, 270, 362, 281], db).fits is False         # a track 30 s longer
    assert recorded.fit([410, 300, 330, 290], db).fits is False         # the other side
    assert recorded.fit([None, None], db).fits is None                  # no lengths: nothing to tell by


def test_tracks_that_run_into_each_other_cant_be_told_apart():
    """A side with no gaps: a release whose lengths add up to its music can't be told, rather than not fitting; one
    whose lengths can't add up to it still doesn't fit."""
    # (Music as steady as a tone, with the gap's noise before and after: no quiet point to tell its tracks apart by.)
    rng = np.random.default_rng(0)
    db = np.concatenate([-75 + rng.normal(0, 1, 2 * recorded.FPS), np.full(1183 * recorded.FPS, -12.0),
                         -75 + rng.normal(0, 1, 2 * recorded.FPS)])
    got = recorded.fit([300, 240, 362, 281], db)
    assert (got.fits, got.adds_up) == (None, True)
    assert recorded.fit([300, 240, 362], db).fits is False
    # Where the music does change between them, they're told apart, and it fits.
    db = level([(2, "gap"), (300, 220), (240, 330), (362, 260), (281, 400), (2, "gap")])
    assert recorded.fit([300, 240, 362, 281], db).fits is True
    assert recorded.adds_up([300, 240, 362, 281], [540, 643]) and not recorded.adds_up([300, 240, 362, 281], [540, 560])


def test_a_side_recorded_at_the_wrong_speed_is_spotted():
    """A side that fits only at another speed (a 45 played at 33⅓ runs 1.35 times as long, a 33⅓ at 45, 0.74 times):
    which side, at what speed. Only with the tracks' sides, and only the sides it takes."""
    slow = 45 / (100 / 3)
    db = level([(2, "gap"), (300, 220), (3, "gap"), (240, 330), (20, "gap"),
                (362 * slow, 260), (3, "gap"), (281 * slow, 400), (2, "gap")])
    got = recorded.fit([300, 240, 362, 281], db, ["A", "A", "B", "B"])
    assert got.fits is False and got.speeds == {"B": slow}
    assert got.runs == [(0, 1), (1, 2), (2, 3), (3, 4)] and len(got.music) == 4
    assert recorded.fit([300, 240, 362, 281], db).speeds == {}                     # no sides: not tried
    db = level([(2, "gap"), (300 / slow, 220), (3, "gap"), (240 / slow, 330), (2, "gap")])
    assert recorded.fit([300, 240, 362, 281], db, ["A", "A", "B", "B"]).speeds == {"A": 1 / slow}


def test_another_pressing_isnt_taken_for_the_wrong_speed():
    db = level(SIDE)
    for lengths in ([300, 240, 643], [300, 240, 362], [300, 270, 362, 281], [410, 300, 330, 290]):
        got = recorded.fit(lengths, db, ["A"] * len(lengths))
        assert got.fits is False and got.speeds == {}, lengths
    assert recorded.wrong_speed([300, 240], ["A", "A"], [300, 240]) is None       # it fits as it is


def test_another_record_with_more_tracks_isnt_taken_for_the_wrong_speed():
    """A side is taken at the wrong speed only whole, every track of it in turn. A release of many tracks has two that,
    played at 33⅓, would each be as long as one of the two on the recording: only by chance, leaving the rest of the
    side out, so it's another record, not this one at the wrong speed. A side not recorded at all may still be left
    out."""
    slow = 45 / (100 / 3)
    music = [400.0, 330.0]
    many = [200, 400 / slow, 150, 330 / slow, 100, 90]
    assert recorded.runs([x * slow for x in many], music) is not None              # it adds up, leaving tracks out
    assert recorded.wrong_speed(many, ["A"] * 6, music) is None
    assert recorded.wrong_speed(many, ["A", "A", "B", "B", "C", "C"], music) is None
    # Side B whole, at 33⅓, with sides A and C not recorded: that's still the wrong speed.
    assert recorded.wrong_speed([200, 210, 400 / slow, 330 / slow, 100, 90], ["A", "A", "B", "B", "C", "C"],
                                music) == ({"B": slow}, [(2, 3), (3, 4)])


def test_another_record_with_more_tracks_doesnt_add_up():
    """Its lengths add up to the music (so it can't be told, rather than not fitting) only with each side it goes by
    whole: two of a side's many tracks as long as the recording's two stretches of music, the rest left out, is
    another record. Without sides, as before; a side not recorded at all may still be left out."""
    music = [400.0, 330.0]
    many = [200, 400, 150, 330, 100, 90]
    assert recorded.adds_up(many, music)
    assert not recorded.adds_up(many, music, ["A"] * 6)
    assert not recorded.adds_up(many, music, ["A", "A", "B", "B", "C", "C"])
    assert recorded.adds_up([200, 210, 250, 150, 330, 100, 90], music, ["A", "A", "B", "B", "B", "C", "C"])
    # Through fit: a side with no gaps (music as steady as a tone), 1183 s long. Four tracks that add up to it can't
    # be told; six whose middle four add up to it, the first and last left out, are another record.
    rng = np.random.default_rng(0)
    db = np.concatenate([-75 + rng.normal(0, 1, 2 * recorded.FPS), np.full(1183 * recorded.FPS, -12.0),
                         -75 + rng.normal(0, 1, 2 * recorded.FPS)])
    assert recorded.fit([300, 240, 362, 281], db, ["A"] * 4).adds_up
    assert recorded.fit([200, 300, 240, 362, 281, 90], db).adds_up                 # (without sides, as before)
    got = recorded.fit([200, 300, 240, 362, 281, 90], db, ["A"] * 6)
    assert (got.fits, got.adds_up) == (False, False)


def test_a_release_with_sides_fits_only_by_whole_sides():
    """Track by track, a release whose tracks have sides fits only with every track of each side it goes by: two of
    a side's four tracks as long as the recording's two is another record. A release with no sides (a download
    numbered 1, 2…) may still leave tracks out, as one with a bonus track does; a track under 15 s may be left out of
    a side. With no sides, no other speed is tried: it isn't known to be a record."""
    db = level([(2, "gap"), (300, 220), (3, "gap"), (240, 330), (2, "gap")])
    assert recorded.fit([300, 240], db, ["A", "A"]).fits is True
    assert recorded.fit([300, 240, 200, 150], db, ["A", "A", "A", "A"]).fits is False
    assert recorded.fit([300, 240, 200, 150], db, ["A", "A", "B", "B"]).fits is True      # side B not recorded
    assert recorded.fit([300, 240, 200, 150], db, ["", "", "", ""]).fits is True          # bonus tracks
    assert recorded.fit([300, 240, 8], db, ["A", "A", "A"]).fits is True                  # a locked groove's few s
    slow = 45 / (100 / 3)
    assert recorded.fit([300 / slow, 240 / slow], db, ["A", "A"]).speeds == {"A": slow}
    assert recorded.fit([300 / slow, 240 / slow], db, ["", ""]).speeds == {}


def test_a_split_set_while_recording_tells_which_of_two_there_are():
    """Two tracks that run together, 9 minutes in all: a release with one of 4 minutes between two of 5 fits them two ways,
    and the first is taken. A split where the change is says which. One in the middle of a track changes nothing."""
    cands = [Candidate(n) for n in (300, 240, 300)]
    for first, second, keep in ((300, 240, [0, 1]), (240, 300, [1, 2])):
        db = level([(2, "gap"), (first, 220), (second, 330), (2, "gap")])
        assert recorded.choose(cands, db).keep == [0, 1]
        assert recorded.choose(cands, db, [first + 2.0]).keep == keep
    db = level([(2, "gap"), (301, 220), (3, "gap"), (358, 330), (2, "gap")])
    cands = [Candidate(n) for n in LENGTHS]
    assert recorded.choose(cands, db, [150.0]).keep == recorded.choose(cands, db).keep == [0, 2]
