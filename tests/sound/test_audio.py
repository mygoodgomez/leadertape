import numpy as np
import pytest

from leadertape import LeadertapeError
from leadertape.sound import audio, track_edges
from leadertape.sound.track_edges import FPS, PAD


def synth_db(parts: list[tuple[float, float]]) -> np.ndarray:
    """A level curve from (seconds, dBFS) pieces, with a little ripple so music isn't flat."""
    rng = np.random.default_rng(0)
    out = []
    for secs, level in parts:
        n = int(secs * FPS)
        ripple = rng.normal(0, 3, n) if level > -40 else rng.normal(0, 1, n)
        out.append(level + ripple)
    return np.concatenate(out)


def test_splits_at_gaps_using_track_lengths():
    # 1 s lead-in, three tracks of 200/150/180 s with 3 s gaps of surface noise.
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (3, -80), (180, -10), (5, -80)])
    segs = track_edges.find_segments(db, [202, 152, 182])
    assert len(segs) == 3
    assert segs[0].music_start == pytest.approx(1, abs=0.05)
    assert segs[0].music_end == pytest.approx(201, abs=0.05)
    assert segs[1].music_start == pytest.approx(204, abs=0.05)
    assert segs[2].music_end == pytest.approx(537, abs=0.05)
    assert segs[1].cut_start == pytest.approx(204 - PAD, abs=0.05)
    assert all(not s.flags for s in segs)


def test_long_gap_such_as_a_side_change():
    db = synth_db([(2, -80), (200, -10), (45, -80), (150, -12), (5, -80)])
    segs = track_edges.find_segments(db, [203, 152])
    assert segs[1].music_start == pytest.approx(247, abs=0.05)


def test_tracks_that_run_together_are_flagged():
    db = synth_db([(1, -80), (200, -10), (1, -30), (150, -12), (5, -80)])
    segs = track_edges.find_segments(db, [201, 151])
    assert "there's no clear gap, so the tracks may run into each other" in segs[0].flags
    assert segs[1].music_start == pytest.approx(201.5, abs=1.0)


def test_unknown_lengths_use_the_clearest_gaps():
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (3, -80), (180, -10), (5, -80)])
    segs = track_edges.find_segments(db, [None, None, None])
    assert [round(s.music_start) for s in segs] == [1, 204, 357]
    assert all(s.reference is None and s.length_diff == 0 for s in segs)
    assert all(s.flags == [] for s in segs)      # clear gaps: nothing to check for want of lengths alone


def test_a_gap_almost_as_quiet_is_named_with_its_time():
    """With no lengths, a quiet breakdown nearly as quiet as a real gap could be the change: the split beside it
    is flagged, with the breakdown's time in the recording (here, ripped from a start point of 1:00)."""
    db = synth_db([(1, -80), (200, -10), (3, -80), (100, -10), (3, -76), (50, -10), (3, -78), (180, -10), (5, -80)])
    segs = track_edges.find_segments(db, [None, None, None], offset=60.0)
    assert [round(s.music_start) for s in segs] == [1, 204, 360]
    assert segs[0].flags == []
    assert segs[1].flags == ["another spot almost as quiet, at 6:05, could be the change"]


def test_override_moves_a_split():
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (5, -80)])
    segs = track_edges.find_segments(db, [202, 152], overrides={0: 120.0})
    assert segs[0].cut_end <= 120.0 + 1e-6


def test_too_short_recording_is_an_error():
    db = synth_db([(1, -80), (100, -10), (5, -80)])
    with pytest.raises(LeadertapeError):
        track_edges.find_segments(db, [100, 200, 300])


def test_cut_off_warning():
    seg = track_edges.Segment(music_start=0.2, music_end=380, cut_start=0, cut_end=380.2, reference=390, abrupt_end=True)
    assert track_edges.cut_off_warning(seg) == "stops abruptly, 10 s shorter than the release"
    seg.abrupt_end = False
    assert track_edges.cut_off_warning(seg) is None
    seg.music_end, seg.cut_end = 400, 400.2
    assert track_edges.cut_off_warning(seg) == "10 s longer than the release"
    seg.music_end, seg.cut_end = 370.8, 371
    assert track_edges.cut_off_warning(seg) == "19 s shorter than the release"
    seg.reference, seg.abrupt_end = None, True
    assert track_edges.cut_off_warning(seg) == "stops abruptly, so check it isn't cut off"


def test_a_length_difference_is_the_two_lengths_as_they_re_shown():
    """In whole seconds, from the lengths cut to the second, as a track's row has them: 6:26 against 5:14 is 72 s, though
    it's 72.8. With the turntable's speed corrected, it's from the file's length as it's made."""
    seg = track_edges.Segment(music_start=0.2, music_end=386.7, cut_start=0, cut_end=386.9, reference=314.1)
    assert track_edges.cut_off_warning(seg) == "72 s longer than the release"
    assert track_edges.cut_off_warning(seg, 386.9 * 1.004) == "74 s longer than the release"


def test_the_last_track_has_the_quiet_spots_it_could_end_at():
    """The last track has no change after it, so its own tail is looked through: a gap near where the release has it end,
    when something more is recorded after it, is one of its quiet spots."""
    db = synth_db([(1, -80), (200, -10), (3, -80), (150, -12), (2, -80), (40, -14), (5, -80)])
    segs = track_edges.find_segments(db, [202, 152])
    assert segs[1].split_after is None and segs[1].file_diff > 30
    gap = min(segs[1].candidates, key=lambda c: c.level)
    assert 354 < gap.time < 356 and gap.level < -60
    # With nothing to go by, there's nowhere to look.
    assert track_edges.find_segments(db, [None, None])[1].candidates == []


def test_cut_off_warning_measures_the_file_as_the_track_list_does():
    # 3.5 s short in music alone, but the file keeps 0.2 s either side: 3.1 s short, as the track list says.
    seg = track_edges.Segment(music_start=0.2, music_end=354.7, cut_start=0, cut_end=354.9, reference=358, abrupt_end=True)
    assert seg.file_diff == pytest.approx(-3.1)
    assert track_edges.cut_off_warning(seg) is None


def test_format_length():
    from leadertape.inputs import format_length
    assert [format_length(t) for t in (0, 59.4, 59.5, 354.5, 3725)] == ["0:00", "0:59", "1:00", "5:55", "1:02:05"]


def test_last_track_stops_before_runout_noise():
    from leadertape.sound import track_edges
    fps = track_edges.FPS
    db = np.concatenate([np.full(60 * fps, -23.0), np.full(8 * fps, -57.0)])
    db[60 * fps + 3 * fps] = -30.0                      # a click in the run-out
    db[60 * fps + 6 * fps:60 * fps + 7 * fps] = -48.0    # the needle lift
    assert abs(track_edges.last_track_end(db, 0, len(db), -70.0) - 60 * fps) <= 2


def test_last_track_keeps_fade_out():
    from leadertape.sound import track_edges
    fps = track_edges.FPS
    fade = np.linspace(-23, -70, 10 * fps)
    db = np.concatenate([np.full(60 * fps, -23.0), fade, np.full(5 * fps, -75.0)])
    end = track_edges.last_track_end(db, 0, len(db), -80.0)
    assert end > 60 * fps + 8 * fps                     # most of the fade is kept


def test_first_track_skips_lead_in_groove():
    from leadertape.sound import track_edges
    fps = track_edges.FPS
    rng = np.random.default_rng(0)
    db = np.concatenate([np.full(7 * fps, -101.0),                     # interface noise before the needle drop
                         [-51.0, -55.0, -58.0],                          # the needle drop
                         -64 + rng.normal(0, 2, fps - 3),                # one second of lead-in groove
                         np.full(60 * fps, -22.0)])
    db[7 * fps + 50] = -40.0                                             # a click in the lead-in
    segs = track_edges.find_segments(db, [None])
    assert abs(segs[0].music_start - 8.0) < 0.02


def test_quiet_intro_is_kept():
    from leadertape.sound import track_edges
    fps = track_edges.FPS
    db = np.concatenate([np.full(2 * fps, -64.0), np.full(10 * fps, -45.0), np.full(60 * fps, -22.0)])
    segs = track_edges.find_segments(db, [None])
    assert abs(segs[0].music_start - 2.0) < 0.05


def test_encode_fades_lead_and_tail(tmp_path):
    import subprocess
    from leadertape.sound import audio
    from leadertape.rip.output import FORMATS
    sr = 48000
    noise = np.random.default_rng(0).normal(0, 0.05, sr).astype(np.float32)       # 1 s of steady noise
    src = tmp_path / "TEST noise.aif"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_s24be", str(src)], input=noise.tobytes(), check=True)
    out = tmp_path / "out.mp3"
    audio.encode(src, out, FORMATS["mp3"], sample_rate=sr, start=0.0, end=1.0, fade_in=0.2, fade_out=0.2, duration=1.0)
    y = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "f32le", "-ac", "1", "-"],
                                     capture_output=True).stdout, np.float32)
    rms = lambda v: np.sqrt(np.mean(v ** 2))
    assert rms(y[:int(0.03 * sr)]) < 0.01 * rms(y[int(0.4 * sr):int(0.6 * sr)])   # near-silent start
    assert rms(y[-int(0.03 * sr):]) < 0.05 * rms(y[int(0.4 * sr):int(0.6 * sr)])  # and end
    assert abs(rms(y[int(0.3 * sr):int(0.7 * sr)]) - 0.05) < 0.01                  # the middle is untouched


# --- Crackle: the record's own noises aren't the music -----------------------------------------------------
# Synthetic analysis audio (mono, 8 kHz) with what a vinyl recording has between and around the music: the
# tonearm's low rumble, hiss, clicks and longer pops, a needle drop and the run-out groove's once-a-turn tick.

SR8 = audio.ANALYSIS_SR


def _db(level: float) -> float:
    return 10 ** (level / 20)


def groove(secs: float, rng, rumble=-46.0, hiss=-76.0, clicks_per_s=12.0, click=-22.0) -> np.ndarray:
    """Surface noise: an 11 Hz tonearm rumble (louder than the hiss, as in a real lead-in), hiss, and clicks."""
    n = int(secs * SR8)
    t = np.arange(n) / SR8
    x = _db(rumble) * np.sqrt(2) * np.sin(2 * np.pi * 11 * t) + rng.normal(0, _db(hiss), n)
    for p in rng.integers(0, n - 4, int(clicks_per_s * secs)):
        x[p:p + 2] += _db(click) * rng.choice([-1, 1]) * np.array([1.0, -0.6])
    return x


def pop(level=-25.0) -> np.ndarray:
    """A pop or the needle drop: a spike and a short low thump (about 50 ms)."""
    i = np.arange(400)
    y = 0.6 * np.sin(2 * np.pi * 70 * i / SR8) * np.exp(-i / 120)
    y[:2] += [1.0, -0.7]
    return _db(level) * y / np.abs(y).max()


def beats(secs: float, rng, bpm=124.0, hats_first=0, level=-14.0) -> np.ndarray:
    """Music: a kick on every beat and a hat between, after `hats_first` beats of hats alone (eighths)."""
    n = int(secs * SR8)
    x = np.zeros(n + SR8)
    beat = 60 / bpm
    k = np.arange(int(0.35 * SR8)) / SR8
    kick = _db(level) * np.sin(2 * np.pi * np.cumsum(50 + 80 * np.exp(-k / 0.03)) / SR8) * np.exp(-k / 0.12)
    hat_n = int(0.04 * SR8)
    for b in range(int(secs / beat)):
        p = int(b * beat * SR8)
        for q in (p, p + int(beat / 2 * SR8)):
            h = rng.normal(0, 1, hat_n) * np.exp(-np.arange(hat_n) / (hat_n / 4)) * _db(level - 14)
            x[q:q + hat_n] += np.diff(h, prepend=0)          # a little brighter
        if b >= hats_first:
            x[p:p + len(kick)] += kick
    return x[:n]


def side(rng, parts) -> tuple[np.ndarray, list[float]]:
    """Pieces end to end, with the groove's noise under everything but digital silence. A piece is music
    (an array), ("gap", secs) of groove noise alone, ("silence", secs), ("sound", array): the turntable's
    own sound, or ("pop", s, level): a pop that many seconds after the end of what's before it. Returns the
    audio and where each piece of music starts (s)."""
    out, marks, t = [], [], 0.0
    pops = []
    for part in parts:
        if isinstance(part, np.ndarray):
            marks.append(t)
            out.append(part)
            t += len(part) / SR8
        elif part[0] == "gap":
            out.append(np.zeros(int(part[1] * SR8)))
            t += part[1]
        elif part[0] == "pop":
            pops.append((t + part[1], part[2]))
        elif part[0] == "silence":
            out.append(np.full(int(part[1] * SR8), np.nan))
            t += part[1]
        elif part[0] == "sound":
            out.append(part[1])
            t += len(part[1]) / SR8
    x = np.concatenate(out)
    silent = np.isnan(x)
    x = np.where(silent, 0.0, x + groove(len(x) / SR8, rng))
    for at, level in pops:
        p = int(at * SR8)
        x[p:p + 400] += pop(level)
    return x.astype(np.float32), marks


def test_a_recording_is_measured_whatever_picture_is_in_it(tmp_path):
    """Loudness and peak are of the sound alone: a cover or a video that ffmpeg can't decode (JPEG XL here; in the app,
    whose ffmpeg has no decoders of video, a film's too) mustn't stop them."""
    from mutagen.id3 import APIC, ID3
    path = tmp_path / "TEST recording.mp3"
    x = 0.5 * np.sin(2 * np.pi * 440 * np.arange(2 * 48000) / 48000).astype(np.float32)
    audio.run_ffmpeg(["-v", "error", "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", "pipe:0", "-c:a", "libmp3lame",
                      "-b:a", "320k", str(path)], input=x.tobytes())
    plain = audio.loudness(path), audio.peak_db(path)
    tags = ID3()
    tags.add(APIC(encoding=3, mime="image/jxl", type=3, desc="Cover", data=b"\xff\x0a" + bytes(64)))
    tags.save(path, v2_version=3)
    assert (audio.loudness(path), audio.peak_db(path)) == plain
    assert plain[1] == pytest.approx(-6, abs=0.1)


def test_sound_level_leaves_out_rumble_and_clicks():
    rng = np.random.default_rng(1)
    noisy = groove(10, rng)
    hiss = groove(10, rng, rumble=-200, clicks_per_s=0)
    # The rumble and the clicks raise a plain level by 20 dB or more, and the sound level by a few dB.
    assert np.median(track_edges.level_db(noisy)) > np.median(track_edges.level_db(hiss)) + 20
    assert np.median(track_edges.sound_db(noisy)) < np.median(track_edges.sound_db(hiss)) + 5
    assert np.percentile(track_edges.sound_db(noisy), 99) < np.median(track_edges.sound_db(hiss)) + 10
    # Music measures about the same either way.
    music = beats(10, rng)
    assert abs(np.median(track_edges.sound_db(music)) - np.median(track_edges.level_db(music))) < 3


def test_first_track_starts_at_the_music_not_the_lead_in_crackle():
    rng = np.random.default_rng(2)
    x, (music,) = side(rng, [("silence", 2.0), ("pop", 0.0, -12), ("gap", 3.0), ("pop", 1.2, -30),
                             beats(40, rng)])
    segs = track_edges.find_segments(track_edges.sound_db(x), [None])
    assert abs(segs[0].music_start - music) < 0.03


def test_hat_intro_counts_from_its_first_hit():
    rng = np.random.default_rng(3)
    x, (music,) = side(rng, [("silence", 2.0), ("pop", 0.0, -12), ("gap", 3.0),
                             beats(40, rng, hats_first=8)])
    segs = track_edges.find_segments(track_edges.sound_db(x), [None])
    assert abs(segs[0].music_start - music) < 0.03


def test_crackle_and_pops_between_tracks_and_in_the_run_out_are_left_out():
    rng = np.random.default_rng(4)
    one, two = beats(60, rng), beats(50, rng)
    x, (a, b) = side(rng, [("gap", 2.0), one, ("pop", 1.2, -25), ("pop", 2.4, -30), ("gap", 3.0), two,
                           *[("pop", 0.9 + 1.8 * k, -28) for k in range(4)], ("gap", 8.0)])
    segs = track_edges.find_segments(track_edges.sound_db(x), [60.0, 50.0])
    last_kick_a = a + (int(60 / (60 / 124)) - 1) * 60 / 124
    last_kick_b = b + (int(50 / (60 / 124)) - 1) * 60 / 124
    assert abs(segs[0].music_start - a) < 0.03
    assert last_kick_a + 0.2 < segs[0].music_end < a + 60 + 0.3     # its last kick's tail, not the pops after
    assert abs(segs[1].music_start - b) < 0.03                      # not the pops before it
    assert last_kick_b + 0.2 < segs[1].music_end < b + 50 + 0.3     # nor the run-out's ticks
    assert not any("more sound" in f for f in segs[1].flags)


def rumble(secs: float, rng, hz=40.0, level=-40.0) -> np.ndarray:
    """A low, steady sound with no beat, as the arm settling or the platter coming up to speed makes."""
    t = np.arange(int(secs * SR8)) / SR8
    swell = np.sin(np.pi * t / secs) ** 0.3
    return _db(level) * np.sqrt(2) * swell * np.sin(2 * np.pi * hz * t) + rng.normal(0, _db(level - 25), len(t))


def test_side_change_leaves_out_the_run_out_needle_lift_needle_drop_and_lead_in():
    # The record turned over: the run-out groove, the needle lift, the needle off the record (digital
    # silence), the needle drop, a low rumble from the arm settling, and the lead-in groove.
    rng = np.random.default_rng(5)
    one, two = beats(60, rng), beats(50, rng)
    lift = rng.normal(0, _db(-48), int(1.5 * SR8))
    x, (a, b) = side(rng, [("gap", 2.0), one, ("gap", 6.0), ("sound", lift), ("silence", 6.0), ("pop", 0.0, -14),
                           ("gap", 1.2), ("sound", rumble(2.2, rng)), ("gap", 1.5), two, ("gap", 6.0)])
    segs = track_edges.find_segments(track_edges.sound_db(x), [60.0, 50.0])
    last_kick_a = a + (int(60 / (60 / 124)) - 1) * 60 / 124
    assert last_kick_a + 0.2 < segs[0].music_end < a + 60 + 0.3      # not the run-out or the needle lift
    assert abs(segs[1].music_start - b) < 0.03                       # not the needle drop or the rumble


def test_a_side_change_with_a_long_run_out_is_one_gap():
    # Four tracks, two a side, first with no lengths. The needle was left in side A's run-out groove for a
    # minute and a half before it was lifted: as quiet as a gap between tracks, and long enough to hold
    # several of the quietest spots. It's one gap, the side change, and the run-out isn't in side A's last
    # track.
    rng = np.random.default_rng(8)
    one, two, three, four = (beats(s, rng) for s in (100, 150, 95, 100))
    lift = rng.normal(0, _db(-48), int(1.5 * SR8))
    x, (a, b, c, d) = side(rng, [("gap", 2.0), one, ("gap", 3.0), two, ("gap", 90.0), ("sound", lift),
                                 ("silence", 6.0), ("pop", 0.0, -14), ("gap", 3.0), three, ("gap", 3.0), four,
                                 ("gap", 6.0)])
    db = track_edges.sound_db(x)
    segs = track_edges.find_segments(db, [None] * 4)
    assert [round(s.music_start, 1) for s in segs] == [round(t, 1) for t in (a, b, c, d)]
    assert segs[1].music_end < b + 150 + 0.3                         # not the run-out or the needle lift
    assert all(s.flags == [] for s in segs)
    # With the lengths, the split lands on the run-out first, then moves to the needle up after it, so both
    # the run-out and the lead-in groove are left out.
    timed = track_edges.find_segments(db, [100.0, 150.0, 95.0, 100.0])
    assert [(s.music_start, s.music_end) for s in timed[1:3]] == [(s.music_start, s.music_end) for s in segs[1:3]]
    assert b + 150 + 90 < timed[1].split_after.time < c - 3


def locked_groove(secs: float, rng, rpm=45.0, level=-28.0) -> np.ndarray:
    """The locked groove at the end of a side: a pop once a turn (on the groove's noise, from `side`)."""
    x = np.zeros(int(secs * SR8))
    for k in range(int(secs * rpm / 60)):
        p = int((0.3 + k * 60 / rpm) * SR8)
        x[p:p + 400] += pop(level)
    return x


def needle_lift(rng) -> tuple:
    return ("sound", rng.normal(0, _db(-48), int(1.5 * SR8)))


@pytest.mark.parametrize("after", [1.0, 4.0, 120.0])
def test_the_last_track_ends_at_the_music_when_the_needle_is_lifted_from_the_locked_groove(after):
    # The needle rode the locked groove for 20 s and was lifted, and the recording went on a little (or
    # a long time) after. The last track ends where the music does, as when the recording stops in the
    # groove: not at the lift, with the groove in it.
    ends = []
    for lifted in (False, True):
        rng = np.random.default_rng(8)
        one, two = beats(60, rng), beats(50, rng)
        tail = [needle_lift(rng), ("silence", after)] if lifted else []
        x, (a, b) = side(rng, [("gap", 2.0), one, ("gap", 3.0), two, ("sound", locked_groove(20, rng)), *tail])
        last_kick = b + (int(50 / (60 / 124)) - 1) * 60 / 124
        for lengths in ([None, None], [60.0, 50.0]):
            seg = track_edges.find_segments(track_edges.sound_db(x), lengths)[1]
            assert last_kick + 0.2 < seg.music_end < b + 50 + 0.3
            assert seg.flags == []                       # nor is the lift's sound more music after it
            ends.append(seg.music_end)
    assert max(ends) - min(ends) < 0.1


def test_a_fade_into_the_locked_groove_ends_as_it_does_when_the_needle_is_lifted():
    # A fade-out keeps its tail until it reaches the groove's noise, whether the recording stops in the
    # groove or goes on after the needle is lifted.
    ends = []
    for lifted in (False, True):
        rng = np.random.default_rng(9)
        music = beats(40, rng)
        music[-int(4 * SR8):] *= np.logspace(0, -3, int(4 * SR8))    # the last 4 s fade by 60 dB
        tail = [needle_lift(rng), ("silence", 5.0)] if lifted else []
        x, (a,) = side(rng, [("gap", 2.0), music, ("sound", locked_groove(15, rng, rpm=100 / 3)), *tail])
        ends.append(track_edges.find_segments(track_edges.sound_db(x), [None])[0].music_end)
    assert a + 37.5 < ends[0] < a + 40.3                              # into the fade, and no groove
    assert abs(ends[1] - ends[0]) < 0.1


def test_a_fade_into_silence_keeps_its_tail():
    # No run-out recorded: the music fades out, then the needle's off the record. The fade isn't groove noise.
    rng = np.random.default_rng(6)
    one, two = beats(60, rng), beats(50, rng)
    one[-int(4 * SR8):] *= np.logspace(0, -3, int(4 * SR8))          # the last 4 s fade by 60 dB
    x, (a, b) = side(rng, [("gap", 2.0), one, ("silence", 5.0), ("pop", 0.0, -14), ("gap", 2.0), two, ("gap", 6.0)])
    segs = track_edges.find_segments(track_edges.sound_db(x), [60.0, 50.0])
    assert segs[0].music_end > a + 58.5                               # most of the fade is kept
    assert abs(segs[1].music_start - b) < 0.03


def test_a_fade_out_ends_where_its_highs_reach_the_noise_not_its_lows():
    # The groove's noise in the gap is mostly a low rumble (above RUMBLE_HZ, so it isn't filtered out),
    # which a cymbal's fade sinks under while it's still well above the hiss. Measured on all of it, the
    # track ends early; measured above FADE_HZ, it ends where the fade reaches the hiss.
    rng = np.random.default_rng(7)
    one, two = beats(60, rng), beats(50, rng)
    fade_s = 4.0
    t = np.arange(int(fade_s * SR8)) / SR8
    cymbal = rng.normal(0, 1, len(t)) * _db(-30) * 10 ** (-16 * t / 20)   # −30 dB, falling 16 dB a second
    one = np.concatenate([one, cymbal])
    x, (a, b) = side(rng, [("gap", 2.0), one, ("gap", 6.0), two, ("gap", 6.0)])
    k = np.arange(len(x)) / SR8
    x = (x + _db(-60) * np.sqrt(2) * np.sin(2 * np.pi * 60 * k) * (1 + 0.3 * np.sin(2 * np.pi * 0.55 * k))).astype(np.float32)
    db, upper = track_edges.sound_db(x), track_edges.sound_db(x, cutoff=track_edges.FADE_HZ)
    plain = track_edges.find_segments(db, [64.0, 50.0])
    segs = track_edges.find_segments(db, [64.0, 50.0], upper=upper)
    reaches_hiss = a + 60 + (76 - 30) / 16                       # where the cymbal is down to the hiss
    assert plain[0].music_end < reaches_hiss - 1.0               # the rumble hides the last of it
    assert abs(segs[0].music_end - reaches_hiss) < 0.4
    assert abs(segs[1].music_start - b) < 0.03 and segs[1].music_end == plain[1].music_end


def test_sound_after_skips_pops_but_not_a_run_of_short_hits():
    db = np.full(1000, -75.0)
    db[600:] = -20.0                                   # the music
    db[100:105] = -30.0                                # a pop on its own
    db[540:544] = -35.0                                # a pop just before the downbeat
    assert track_edges.sound_after(db, 0, -60.0) == 600
    for f in (300, 350, 400, 450, 500, 550):          # a run of hats before it: from the first
        db[f:f + 4] = -40.0
    assert track_edges.sound_after(db, 0, -60.0) == 300


def test_sound_after_keeps_the_musics_first_hit_a_beat_before_the_rest():
    db = np.full(1000, -75.0)
    db[600:] = -20.0                                   # the music
    db[560:574] = -22.0                                # a kick, 0.4 s before the rest comes in: as loud, and longer than a pop
    assert track_edges.sound_after(db, 0, -60.0) == 560
    db[560:574] = -36.0                                # much quieter than the music: a pop's thump
    assert track_edges.sound_after(db, 0, -60.0) == 600
    db[560:574] = -4.0                                 # much louder, as the needle drop is
    assert track_edges.sound_after(db, 0, -60.0) == 600
    db[560:574] = -75.0
    db[560:566] = -22.0                                # as loud, but as short as a pop
    assert track_edges.sound_after(db, 0, -60.0) == 600


def test_sound_before_keeps_the_last_hit_and_drops_a_lone_pop():
    db = np.full(1000, -75.0)
    db[:400] = -20.0                                   # the music
    db[430:434] = -38.0                                # its last hat
    db[700:705] = -30.0                                # a pop in the gap
    assert track_edges.sound_before(db, 0, 1000, -60.0) == 433


def test_a_meters_levels_are_its_bands_as_an_analyser_has_them():
    """Each band's energy, as the page's meter sums an AnalyserNode's bins: a tone in one band is in that band
    alone; half as loud is 6 dB down; nothing at all is the floor; a frame at every 1/20 s from the start."""
    from leadertape.rip import waveform
    sr = waveform.METER_SR
    t = np.arange(3 * sr) / sr
    tone = lambda hz, a=0.5: (a * np.sin(2 * np.pi * hz * t)).astype(np.float32)      # noqa: E731
    for hz, band in ((100, 0), (1000, 1), (5000, 2)):
        levels = waveform.meter_levels(tone(hz), sr)
        assert levels.shape == (61, 3) and levels.dtype == np.int8
        others = [b for b in range(3) if b != band]
        assert (levels[10:, band] > -25).all() and (levels[10:, others] < levels[10:, [band]] - 50).all(), (hz, levels[30])
        quieter = waveform.meter_levels(tone(hz, 0.25), sr)
        assert (np.abs(levels[10:, band].astype(int) - quieter[10:, band] - 6) <= 1).all()
    assert (waveform.meter_levels(np.zeros(sr, np.float32), sr) == -127).all()
    # Frame 0 is the silence before the start; the tone's in by the frame after a whole window of it.
    levels = waveform.meter_levels(tone(1000), sr)
    assert (levels[0] == -127).all() and levels[2, 1] > -25
