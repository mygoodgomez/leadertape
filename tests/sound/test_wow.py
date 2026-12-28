"""Off-centre wow (wow.py): measured from the music on synthetic sides whose wow is known (wowmusic.py), and
corrected by Leadertape's own resampler. What a rip does with it (the switch, the preview, the report) is in
test_server_cleanup.py."""

import math
import re
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from leadertape import cli, events
from leadertape.rip import checking, pipeline
from leadertape.sound import audio
from leadertape.sound import wow as W
from conftest import offline
from wowmusic import Wow, side_of_tracks, tone_3150, tone_wow, write_recording

SR = 8000


def measured(wow: Wow, tracks=((180, 126), (180, 122)), seed=3, **kw):
    """A side of `tracks` ((seconds, bpm) each) through `wow`, and its reading: (audio, length s, reading)."""
    x, spans = side_of_tracks(wow, SR, list(tracks), seed=seed, **kw)
    length = len(x) / SR
    return x, length, W.measure(x, SR, W.Side("A", (0.0, length), spans))


def turned(a: float, b: float) -> float:
    """How far apart two phases are (degrees)."""
    return abs((a - b + 180) % 360 - 180)


@pytest.mark.parametrize("wow", [
    Wow(offset=0.3, rpm="33⅓", speed=1.003, phase=40),
    Wow(offset=0.6, rpm="33⅓", speed=0.997, phase=-120),
    Wow(offset=0.3, rpm="45", speed=1.003, phase=200),
    Wow(offset=0.25, rpm="45", speed=0.996, phase=100, r0=120, r1=85),
], ids=["0.3 mm at 33, fast", "0.6 mm at 33, slow", "0.3 mm at 45, fast", "0.25 mm at 45, slow"])
def test_a_sides_wow_is_measured_and_corrected(wow):
    """Six minutes of music, two tracks at different tempos, from a record off-centre by a known amount, on a deck a
    little off speed: the speed and lap rate are found, the depth is within 15% and the phase within 15° of the
    truth along the side, and a 3150 Hz tone through the same wow has under a fifth of it left once corrected."""
    x, length, r = measured(wow)
    assert r is not None and r.trusted and r.fixable, r
    assert r.rpm == wow.rpm
    assert r.lap_hz == pytest.approx(wow.lap_hz, rel=2e-4)
    for u in (0.1, 0.5, 0.9):
        a, b = W.first(np.asarray(r.coef), u)
        assert math.hypot(a, b) == pytest.approx(wow.depth(u), rel=0.15), u
        assert turned(math.degrees(math.atan2(b, a)), wow.phase) < 15, u
    tone = tone_3150(len(x), SR, wow, length)
    before = tone_wow(tone, SR)
    after = tone_wow(W.warp(tone, SR, 0.0, W.TimeMap(wow=r)), SR)
    assert after < before / 5, (W.cents(before), W.cents(after))
    # What's left, measured again on the music as corrected, as the report says it.
    left = W.remeasure([(0.0, W.warp(x, SR, 0.0, W.TimeMap(wow=r)))], SR, r)
    assert left is not None and left < r.peak_cents / 5


def test_a_well_centred_record_reads_steady_or_not_at_all():
    """The same music with no wow: under ±0.5 cents, or no reading."""
    _, _, r = measured(Wow())
    assert r is None or r.peak_cents < 0.5, W.describe(r)
    if r is not None:
        assert not r.fixable and W.warning(r) is None and "steady" in W.note(r)


@pytest.mark.parametrize("tracks", [((180, 400 / 3), (180, 120)), ((180, 120), (180, 400 / 3)), ((360, 400 / 3),)],
                         ids=["in step, then not", "not, then in step", "one track in step"])
def test_music_in_step_with_the_turns_isnt_taken_for_wow(tracks):
    """The bar trap: at 133⅓ BPM a bar of 4/4 lasts a turn at 33⅓, so pads with a pitch LFO a bar long wobble
    once a turn with no wow at all. With another track at another tempo on the side, the tracks disagree; with one
    track alone, its beats line up with the turns. Either way it isn't trusted, so it can't be corrected."""
    _, _, r = measured(Wow(), tracks=tracks, lfo=5.0)
    assert r is None or not r.trusted, W.describe(r)
    assert r is None or not r.fixable and W.warning(r) is None


@pytest.mark.parametrize("bpm", [131.7, 135.0])
def test_tracks_at_one_tempo_in_step_with_the_turns_arent_taken_for_wow(bpm):
    """The bar trap again, with two tracks at the same tempo: they agree with each other whatever the record does, so
    neither can vouch for the other."""
    _, _, r = measured(Wow(), tracks=((180, bpm), (180, bpm)), lfo=8.0)
    assert r is None or not r.trusted, W.describe(r)


@pytest.mark.parametrize("seed", [3, 4])
def test_music_that_moves_as_much_at_other_rates_isnt_taken_for_wow(seed):
    """Pads that wobble strongly once a bar, at tempos whose bars are a little longer and shorter than a turn: some of
    it falls at the lap rate, by enough to correct, and the tracks agree. But the drift fits rates that no turntable
    turns at far better, so it's the music's."""
    x, length, r = measured(Wow(), tracks=((180, 130), (180, 137)), lfo=20.0, seed=seed)
    assert r is not None and r.peak >= W.THRESHOLD and r.clear >= W.CLEAR and r.tracks_agree, W.describe(r)
    assert not r.trusted and not r.fixable and W.warning(r) is None
    assert W.note(r).startswith("Leadertape couldn't tell whether side A wobbles once a turn")


def test_one_track_not_in_step_with_the_turns_is_measured():
    """One track on a side, at a tempo whose bars don't line up with the turns: its wow is measured all the same."""
    _, _, r = measured(Wow(offset=0.3), tracks=((360, 128),))
    assert r is not None and r.trusted and r.fixable, r


def test_drums_alone_give_no_reading():
    """Nothing held to follow: no reading, and no error. With a short bass line too, what little there is to follow
    is the wow's own."""
    _, _, r = measured(Wow(offset=0.3), pads=False, lead=False, bass=False)
    assert r is None
    _, _, r = measured(Wow(offset=0.3), pads=False, lead=False)
    assert r is None or turned(r.phase(0.5), Wow().phase) < 15


def test_each_side_has_its_own_reading():
    """Two sides, one after the other in the recording: the record turned over (another phase, another speed)
    doesn't leak from one into the other."""
    a_wow = Wow(offset=0.4, rpm="33⅓", phase=40)
    b_wow = Wow(offset=0.3, rpm="45", phase=200, r0=140, r1=110)
    a, a_spans = side_of_tracks(a_wow, SR, [(150, 126), (150, 122)], seed=4)
    b, b_spans = side_of_tracks(b_wow, SR, [(150, 124), (150, 130)], seed=5)
    gap = np.zeros(int(6 * SR), np.float32)
    x = np.concatenate([a, gap, b])
    b_at = (len(a) + len(gap)) / SR
    sides = [W.Side("A", (0.0, len(a) / SR), a_spans),
             W.Side("B", (b_at, b_at + len(b) / SR), [(s + b_at, e + b_at) for s, e in b_spans])]
    for side, truth in zip(sides, (a_wow, b_wow)):
        r = W.measure(x, SR, side)
        assert r is not None and r.trusted and r.rpm == truth.rpm, (side.name, r)
        assert turned(r.phase(0.5), truth.phase) < 15, (side.name, r.phase(0.5))
        a_, b_ = W.first(np.asarray(r.coef), 0.5)
        assert math.hypot(a_, b_) == pytest.approx(truth.depth(0.5), rel=0.15)


def reading(peak_cents: float, trusted: bool = True, side: str = "B", depth=None, clear: float = 10.0) -> W.WowReading:
    frac = 2 ** (peak_cents / 1200) - 1
    return W.WowReading(side, "33⅓", W.LAPS["33⅓"], [frac * 0.7, 0, 0, frac * 0.3, 0, 0] + [0] * 6, (0.0, 600.0),
                        depth or (frac * 0.6, frac), peak_cents, clear, trusted, trusted)


def test_what_notes_and_things_to_check_say():
    """Notes says what was measured on every side with a reading; Things to check, only at ±0.5% or deeper, and
    only when it's sure. From ±0.25% to that, Notes says it can be corrected."""
    at = W.cents(W.WARN)
    deep = reading(at + 0.01)
    assert deep.fixable
    assert W.note(deep) == "Side B wobbles once a turn (±5–9 cents, deeper towards the label): the record is off-centre."
    assert W.warning(deep) == ("Side B's record is off-centre: held notes wobble ±9 cents once a turn by the end of "
                               "the side. Re-centre it and record the side again, or turn on Wow in Cleanup.")
    at_most = reading(at - 0.01)
    assert at_most.fixable and W.warning(at_most) is None
    at = W.cents(W.THRESHOLD)
    between = reading(at + 0.01)
    assert between.fixable and W.warning(between) is None
    assert W.note(between) == ("Side B wobbles slightly once a turn (±3–4 cents, deeper towards the label): the record "
                               "is a little off-centre, which is normal. Wow in Cleanup can correct it.")
    shallow = reading(at - 0.01)
    assert not shallow.fixable and W.warning(shallow) is None
    assert W.note(shallow) == ("Side B wobbles slightly once a turn (±3–4 cents, deeper towards the label): the "
                               "record is a little off-centre, which is normal.")
    assert W.note(reading(0.6)) == "Side B was steady (under ±1 cent): the record is well centred."
    unsure = reading(8.0, trusted=False)
    assert not unsure.fixable and W.warning(unsure) is None
    assert W.note(unsure) == ("Leadertape couldn't tell whether side B wobbles once a turn: the music's own pitch "
                              "moves got in the way.")
    assert W.note(reading(8.0, trusted=False, clear=1.5)) is None        # nothing stood out: nothing to say
    one = reading(10.0, side="", depth=(0.0058, 0.0058))
    assert W.warning(one).startswith("The record is off-centre: held notes wobble ±10 cents once a turn. ")
    assert W.note(one) == "The record wobbles once a turn (±10 cents): the record is off-centre."



# --- a rip ------------------------------------------------------------------------------------------------------

def quiet(fn, *a):
    with events.listening(lambda e: None):
        return fn(*a)


def test_a_two_sided_rip_measures_each_side_and_corrects_only_the_deep_one(tmp_path, monkeypatch):
    """A recording of two sides, the needle up between them: side 1 at 33⅓ well off-centre, side 2 at 45 a little.
    Each gets its own reading, in Notes; only side 1's is in Things to check. With --fix wow, only side 1's tracks
    are resampled, and the report says how much wow was left in them, measured again."""
    sr = 16000
    a, _ = side_of_tracks(Wow(offset=0.4, phase=40), sr, [(150, 126), (150, 122)], seed=1)
    b, _ = side_of_tracks(Wow(offset=0.1, rpm="45", phase=200, r0=140, r1=110), sr, [(150, 128), (150, 124)], seed=2)
    rec = tmp_path / "TEST two sides.wav"
    a_at, b_at = write_recording(rec, [a, b], sr)
    tl = tmp_path / "tracklist.txt"
    tl.write_text("Artist: TEST Artist\nAlbum: TEST Wow\n\nOne  2:30\nTwo  2:30\nThree  2:30\nFour  2:30\n")
    args = cli.build_parser().parse_args(["--fix", "wow"])
    opts = pipeline.Options(audio=rec, tracklist_file=tl, notify=False, out_root=tmp_path / "out",
                            fix_wow="wow" in args.fix)
    opts.output.formats = ["flac"]
    plan = quiet(pipeline.analyse, opts, offline())
    one, two = plan.wow
    assert (one.side, one.rpm, two.side, two.rpm) == ("1", "33⅓", "2", "45")
    assert one.fixable and two.trusted and not two.fixable
    # (A reading's phase is from the start of its side's first track; the truth's, from the side's own start.)
    from_side = lambda r, at: r.phase(0.5) + 360 * r.lap_hz * (r.span[0] - at)
    assert turned(from_side(one, a_at), 40) < 15 and turned(from_side(two, b_at), 200) < 15
    assert one.span[1] < b_at < two.span[0]
    notes = plan.notes()
    assert any(n.startswith("Side 1 wobbles once a turn (") for n in notes)
    assert any(n.startswith("Side 2 wobbles slightly once a turn (") for n in notes)
    wow_checks = [(c.text, c.track) for c in plan.report.checks if c.kind == "wow"]
    assert len(wow_checks) == 1 and wow_checks[0][0].startswith("Side 1's record is off-centre: held notes wobble ±")
    assert [plan.time_map(i) is not None for i in range(4)] == [True, True, False, False]
    resampled, real = [], W.render
    monkeypatch.setattr(W, "render", lambda source, at, start, *rest: (resampled.append(start),
                                                                        real(source, at, start, *rest))[1])
    out = quiet(pipeline.render, plan)
    assert len(resampled) == 2 and all(t < b_at for t in resampled)
    said = [c for c in plan.result.chain if "wow" in c]
    assert len(said) == 1, plan.result.chain
    m = re.fullmatch(r"Off-centre wow corrected on side 1 \(±(\d+) cents → (under ±1 cent|±\d+ cents), measured\)",
                     said[0])
    assert m and int(m.group(1)) == round(one.peak_cents), said
    assert said[0] in plan.report_file.read_text()
    assert not any("didn't help" in w for w in plan.result.warnings)
    for it in plan.items:            # each as long as its stretch of the recording, within the wow's reach
        made = audio.probe(it.files["flac"])["duration"]
        assert made == pytest.approx(it.segment.cut_end - it.segment.cut_start, abs=0.01), it.title
    assert out == it.files["flac"].parent


def test_the_cleanup_is_the_same_with_the_wow_corrected_or_not(job, monkeypatch):
    """The correction comes after the cleanup, which is done in the recording's time as the splits are: made with
    it on and off, the chain (chain_key) is the same, each track's cleaned audio is the same, and in step with the
    recording (alignment_lag). With it on, the report says what it did; off, it says nothing of it."""
    import hashlib
    from leadertape.sound.cleanup import clean
    job.clean = clean.CleanSpec(derumble=True, declick="normal")
    plan = quiet(pipeline.analyse, job, offline())
    plan.wow = [W.WowReading("", "33⅓", W.LAPS["33⅓"], [0.01] + [0.0] * 11, (0.0, plan.info["duration"]),
                             (0.01, 0.01), 17.2, 20.0, True, True)]          # the TEST tones are steady: ±1%, said
    cleaned, real = [], clean.Cleaner.span

    def span(self, start, end, **kw):
        f, offset = real(self, start, end, **kw)
        n = audio.probe(f)["duration"]
        cleaned.append((self.key, hashlib.sha256(f.read_bytes()).hexdigest(),
                        clean.alignment_lag(self.src, f, self.info, offset, n)))
        return f, offset

    monkeypatch.setattr(clean.Cleaner, "span", span)
    made = {}
    for on in (True, False):
        plan.set_wow(on)
        quiet(pipeline.render, plan)
        made[on] = [c for c in plan.result.chain if "wow" in c]
    assert len(cleaned) == 4 and cleaned[:2] == cleaned[2:]
    assert {c[0] for c in cleaned} == {clean.chain_key(plan.stages, plan.gap)} and all(c[2] == 0 for c in cleaned)
    # (A lone tone has too few partials to measure what's left: the report says so.)
    assert made[True] == ["Off-centre wow corrected on the record (±17 cents before; too little held music to "
                          "measure it after)"]
    assert made[False] == []


def test_a_recordings_sides_are_its_positions_letters_or_where_the_music_stops():
    item = lambda pos, a, b, rel="r": SimpleNamespace(track=SimpleNamespace(position=pos) if pos is not None else None,
                                                     release_id=rel, unlisted=False, segment=SimpleNamespace(
                                                         cut_start=a - 1, cut_end=b + 1, music_start=a, music_end=b))
    by_letter = checking.sides([item("A1", 0, 100), item("A2", 102, 200), item("B1", 203, 300)], 5.0)
    assert [(s.name, s.span, len(its)) for s, its in by_letter] == [("A", (4.0, 206.0), 2), ("B", (207.0, 306.0), 1)]
    assert by_letter[0][0].tracks == [(5.0, 105.0), (107.0, 205.0)]
    by_gap = checking.sides([item("", 0, 100), item(None, 102, 200), item("", 220, 300)], 0.0)
    assert [(s.name, len(its)) for s, its in by_gap] == [("1", 2), ("2", 1)]
    assert [s.name for s, _ in checking.sides([item("", 0, 100), item("", 102, 200)], 0.0)] == [""]
    assert [checking.position_side(p) for p in ("B2", "a", "AA1", "1", "", "C 3")] == ["B", "A", "AA", "", "", ""]


# --- the time map and the resampler ---------------------------------------------------------------------------

WIDE = W.WowReading("A", "33⅓", W.LAPS["33⅓"], [0.01, 0, 0, 0, 0, 0, 0.001, 0, 0, 0, 0, 0], (0.0, 60.0),
                    (0.01, 0.01), 17.0, 10.0, True, True)     # ±1%, and a little of its 2nd harmonic


def test_the_time_map_and_the_resampler_against_the_exact_answer():
    """Sines from 100 Hz to 20 kHz at 48 kHz through a ±1% wow, against each sine at the exact times the map gives:
    the resampler's error is under −90 dB. And the map's times are exact: the record's time at each output sample
    goes by exactly a sample a sample."""
    sr = 48000
    tm = W.TimeMap(wow=WIDE)
    start, secs = 20.0, 4.0
    n = tm.length(start, start + secs, sr)
    e = tm.shifts(start, 0, n, sr)
    k = np.arange(n)
    at = start + (k + e) / sr                                   # the recording's time of each output sample
    record = lambda t: t + tm.wiggle(t)
    assert np.abs((record(at) - record(np.array([start]))[0]) * sr - k).max() < 1e-4
    assert e[0] == pytest.approx(0, abs=1e-6)                   # the track starts where it was split
    pad = 4000
    t_in = start + np.arange(-pad, int(secs * sr) + pad) / sr
    for f in (100, 1000, 5000, 10000, 15000, 18000, 20000):
        y = W.resample(np.sin(2 * np.pi * f * t_in)[None, :], pad + k + e)[0]
        exact = np.sin(2 * np.pi * f * at)
        err = (y - exact)[2000:-2000]
        assert 10 * np.log10(np.mean(err ** 2) / np.mean(exact ** 2)) < -90, f


def test_no_wow_gives_the_recording_back_exactly():
    x = np.random.default_rng(0).normal(0, 0.1, (2, 48000 * 3 + 2000)).astype(np.float32)
    y = np.concatenate([c for _, c in W.chunks(x, 1000, W.TimeMap(), 0.0, 48000 * 3, 48000)], axis=1)
    assert np.array_equal(y, x[:, 1000:1000 + 48000 * 3])


def test_each_track_starts_at_its_split_and_is_as_long_as_the_map_says(tmp_path):
    """Two tracks of a side made through its wow, from a 48 kHz recording with a click at each split: each comes out
    starting with its click (within 2.5 ms), as long as the map says, and the length of the recording's stretch
    within the wow's reach of it."""
    sr = 48000
    x = np.random.default_rng(1).normal(0, 0.01, int(60 * sr)).astype(np.float32)
    splits = (10.0, 31.3, 50.0)
    for s in splits:
        x[int(s * sr)] = 0.9
    src = tmp_path / "TEST side.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0", "-ac",
                    "2", "-c:a", "pcm_f32le", str(src)], input=x.tobytes(), check=True)
    info = audio.probe(src)
    tm = W.TimeMap(wow=WIDE)
    for a, b in zip(splits, splits[1:]):
        dest = tmp_path / f"TEST {a}.wav"
        length = W.render(src, 0.0, a, b, tm, dest, info)
        y = audio.decode_mono(dest, sr=sr)
        assert len(y) == tm.length(a, b, sr) and length == pytest.approx(len(y) / sr)
        assert abs(length - (b - a)) < 0.007          # ±1% at 33⅓ moves the record's time by under ±3 ms
        assert np.argmax(np.abs(y[:sr // 10])) < 0.0025 * sr
