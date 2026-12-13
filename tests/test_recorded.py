"""Which of a release's tracks are on a recording, from previews and track lengths (synthetic levels)."""

import numpy as np

from leadertape import audio, recorded
from leadertape.recorded import Candidate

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
    return audio.level_db(np.concatenate(out).astype(np.float32))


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


def test_previews_decide_and_reorder():
    """A track found by its preview is on the recording, where it was found, even out of the release's order."""
    db = level([(2, "gap"), (361, 220), (3, "gap"), (301, 330), (2, "gap")])
    cands = [Candidate(300, found_at=330, has_clip=True), Candidate(240, has_clip=True),
             Candidate(360, found_at=30, has_clip=True), Candidate(200, has_clip=True)]
    assert recorded.choose(cands, db).keep == [2, 0]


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
