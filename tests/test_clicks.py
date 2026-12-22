"""Declick (clicks.py) on synthetic audio: dusty stretches, how narrow a repair is, a click under a held bass note,
evenly spaced spikes, buzzy synths, and a chunked run against one in one go, at 44.1, 48 and 96 kHz. (The hats,
kick and gritty synth cases are in test_clean.py.)"""

import subprocess

import numpy as np
import pytest
from scipy.signal import butter, sosfiltfilt

from leadertape.sound import audio
from leadertape.sound.cleanup import clean, clicks

from test_crackle import synth

RATES = [44100, 48000, 96000]


def tone_and_noise(sr: int, seconds: float, seed: int = 0) -> np.ndarray:
    """(2, n): two held tones and a little noise, a little different in each channel."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    m = 0.1 * np.sin(2 * np.pi * 220 * t) + 0.05 * np.sin(2 * np.pi * 330 * t)
    return np.stack([m + rng.normal(0, 0.003, len(t)), 0.9 * m + rng.normal(0, 0.003, len(t))])


def add_click(x: np.ndarray, sr: int, at: int, channel: int, size: float = 0.3) -> slice:
    """A click as a groove wall makes it: a sharp pulse and a smaller swing back, 0.125 ms, in one channel."""
    shape = np.array([1.0, -0.8, 0.6, -0.4, 0.25, -0.1])
    wave = np.interp(np.arange(round(6 * sr / 48000)) * 48000 / sr, np.arange(6), shape)
    x[channel, at:at + len(wave)] += size * wave
    return slice(at, at + len(wave))


@pytest.mark.parametrize("sr", RATES)
def test_a_dusty_stretch_is_repaired_at_every_level(sr):
    """30 clicks a second for 4 s, each in one channel: nearly all are repaired at every level, and a stronger
    level never repairs fewer. (The burst rule this replaces repaired 6 of 118, at every level.)"""
    rng = np.random.default_rng(5)
    x = tone_and_noise(sr, 4.2)
    dirty = x.copy()
    at = np.sort(rng.choice(np.arange(int(0.1 * sr), int(4.1 * sr), int(0.004 * sr)), 120, replace=False))
    channels = rng.integers(0, 2, len(at))
    for p, ch in zip(at, channels):
        add_click(dirty, sr, p, ch, 0.2)
    fixed = {}
    for level in clicks.LEVELS:
        y, _ = clicks.repair(dirty.astype(np.float32), sr, clicks.LEVELS[level])
        fixed[level] = sum(1 for p, ch in zip(at, channels)
                           if np.abs(y[ch, p - 8:p + 16] - x[ch, p - 8:p + 16]).max()
                           < 0.3 * np.abs(dirty[ch, p - 8:p + 16] - x[ch, p - 8:p + 16]).max())
    assert fixed["gentle"] >= 0.9 * len(at), fixed
    assert fixed["gentle"] <= fixed["normal"] <= fixed["strong"], fixed


@pytest.mark.parametrize("sr", RATES)
def test_a_repair_is_as_narrow_as_the_click(sr):
    """A click in one channel changes nothing in the other, and nothing more than 1.5 ms from it."""
    x = tone_and_noise(sr, 2.0, seed=1).astype(np.float32)
    dirty = x.copy()
    p = sr
    add_click(dirty, sr, p, 0)
    y, done = clicks.repair(dirty, sr, clicks.LEVELS["normal"])
    assert [c.channels for c in done] == [(0,)]
    assert np.array_equal(y[1], dirty[1])
    moved = np.flatnonzero(y[0] != dirty[0])
    assert len(moved) and moved.min() >= p - 0.0015 * sr and moved.max() <= p + 0.0015 * sr
    assert np.abs(y[0] - x[0])[p - 50:p + 50].max() < 0.1 * np.abs(dirty[0] - x[0])[p - 50:p + 50].max()


@pytest.mark.parametrize("sr", RATES)
def test_a_click_under_a_held_bass_note_leaves_no_thump(sr):
    """Below 200 Hz, what the repair leaves is at least 15 dB under what the click put there: no bend in the
    bass where it was rebuilt."""
    t = np.arange(2 * sr) / sr
    rng = np.random.default_rng(2)
    m = 0.3 * np.sin(2 * np.pi * 80 * t) + rng.normal(0, 0.002, len(t))
    x = np.stack([m, m])
    dirty = x.copy()
    for ch in (0, 1):
        add_click(dirty, sr, sr, ch, 0.2)
    y, _ = clicks.repair(dirty.astype(np.float32), sr, clicks.LEVELS["normal"])
    low = butter(4, 200, "lowpass", fs=sr, output="sos")
    near = slice(sr - int(0.02 * sr), sr + int(0.02 * sr))
    put = np.sum(sosfiltfilt(low, dirty[0] - x[0])[near] ** 2)
    left = np.sum(sosfiltfilt(low, y[0].astype(np.float64) - x[0])[near] ** 2)
    assert 10 * np.log10(left / put) < -15


def spikes(sr: int, spacing_ms: float, size: float = 0.15) -> np.ndarray:
    """A quiet tone with spikes in both channels every `spacing_ms`, from 0.5 s to 2.5 s: a buzz."""
    t = np.arange(3 * sr) / sr
    m = 0.05 * np.sin(2 * np.pi * 300 * t) + np.random.default_rng(3).normal(0, 0.002, len(t))
    x = np.stack([m, m])
    for p in np.arange(0.5, 2.5, spacing_ms / 1000):
        for ch in (0, 1):
            add_click(x, sr, int(p * sr), ch, size)
    return x


@pytest.mark.parametrize("sr", RATES)
@pytest.mark.parametrize("spacing_ms", [1, 2, 5, 10, 25, 50])
def test_evenly_spaced_spikes_are_left_alone(sr, spacing_ms):
    x = spikes(sr, spacing_ms).astype(np.float32)
    assert clicks.detect(x, sr, clicks.LEVELS["strong"]) == []


@pytest.mark.parametrize("sr", RATES)
@pytest.mark.parametrize("spacing_ms", [5, 25, 50])
def test_a_click_among_evenly_spaced_spikes_is_repaired(sr, spacing_ms):
    """A click four times the size of the spikes around it, between two of them, is still a click."""
    x = spikes(sr, spacing_ms)
    p = int((1.5 + spacing_ms / 2000) * sr)
    add_click(x, sr, p, 0, 0.6)
    found = clicks.detect(x.astype(np.float32), sr, clicks.LEVELS["strong"])
    assert [c.channels for c in found if c.start <= p < c.end] == [(0,)]


def big_pop(sr: int, seed: int) -> np.ndarray:
    """A pop from a scratch, 1.6 ms long: big swings either way, then a noisy tail that dies away."""
    rng = np.random.default_rng(seed)
    n = int(1.6e-3 * sr)
    w = 0.03 * np.exp(-np.arange(n) / sr / 0.53e-3) * rng.normal(0, 1, n)
    head = np.repeat([-0.06, -0.24, -0.1, 0.2, 0.05, 0.07], max(1, round(sr / 48000)))
    w[:len(head)] += head
    return w


@pytest.mark.parametrize("sr", RATES)
def test_a_big_pop_is_taken_out_not_just_its_peak(sr):
    """Inside a big pop the two-sided error's level dips, so all of the pop is split out, not only its peak: what's
    left of it is at least 20 dB down. (Starting from only the samples over a quarter of its peak left as little as
    14 dB.)"""
    for seed in range(3):
        x = 0.3 * tone_and_noise(sr, 2.0, seed=2)
        dirty = x.copy()
        w = big_pop(sr, seed)
        dirty[0, sr:sr + len(w)] += w
        dirty[1, sr:sr + len(w)] += 0.8 * w
        y, _ = clicks.repair(dirty.astype(np.float32), sr, clicks.LEVELS["normal"])
        near = slice(sr - int(0.002 * sr), sr + int(0.006 * sr))
        left = np.sum((y[:, near] - x[:, near]) ** 2) / np.sum((dirty[:, near] - x[:, near]) ** 2)
        assert 10 * np.log10(left) < -20, seed


def smooth_pop(sr: int) -> np.ndarray:
    """A pop with no sharp edge: a swing down over 0.2 ms, then back over, 1.25 ms in all."""
    places = np.array([0, 6, 10, 14, 18, 22, 28, 40, 60]) * sr / 48000
    return np.interp(np.arange(int(places[-1]) + 1), places, [0, -0.03, -0.18, -0.17, -0.13, 0.1, 0.05, 0.03, 0])


@pytest.mark.parametrize("sr", RATES)
def test_a_smooth_pop_is_found_by_its_treble(sr):
    """The music's model half predicts a smooth pop, so its two-sided error stays under k; but its treble stands
    far over the treble around it, so it's a click, and at least 6 dB of it comes out."""
    x = 0.3 * tone_and_noise(sr, 2.0, seed=4)
    dirty = x.copy()
    w = smooth_pop(sr)
    dirty[0, sr:sr + len(w)] += w
    dirty[1, sr:sr + len(w)] += 0.9 * w
    y, _ = clicks.repair(dirty.astype(np.float32), sr, clicks.LEVELS["normal"])
    near = slice(sr - int(0.002 * sr), sr + int(0.006 * sr))
    left = np.sum((y[:, near] - x[:, near]) ** 2) / np.sum((dirty[:, near] - x[:, near]) ** 2)
    assert 10 * np.log10(left) < -6


def rough_synth(sr: int, seed: int, seconds: float = 4.0, hz: float = 55.0) -> np.ndarray:
    """(2, n): a rough saw bass, each cycle's edge 0 to 12 dB down at random, over a little noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    cycle = np.floor(t * hz).astype(int)
    size = 10 ** (rng.uniform(-12, 0, cycle.max() + 1) / 20)
    m = 0.3 * size[cycle] * (2 * ((t * hz) % 1) - 1) + rng.normal(0, 0.001, len(t))
    return np.stack([m, 0.95 * m]).astype(np.float32)


@pytest.mark.parametrize("sr", RATES)
def test_a_rough_synth_is_left_alone(sr):
    """A rough synth's biggest edges stand far over its others, so its row is judged on the others too: nothing is
    repaired, at any level. (Within decrackle's 6 dB and over half of k, it repaired 3 to 32 in 4 s.)"""
    for seed in range(4):
        x = rough_synth(sr, seed)
        for level in clicks.LEVELS:
            assert clicks.repair(x, sr, clicks.LEVELS[level])[1] == [], (seed, level)


@pytest.mark.parametrize("sr", RATES)
def test_a_click_on_a_rough_synth_is_repaired(sr):
    """A click in one channel, between two of the synth's edges, is still a click."""
    x = rough_synth(sr, 0)
    p = int((2.0 + 0.5 / 55) * sr)
    add_click(x, sr, p, 1, 0.3)
    found = clicks.detect(x, sr, clicks.LEVELS["normal"])
    assert [c.channels for c in found if c.start <= p < c.end] == [(1,)]


@pytest.mark.parametrize("sr", RATES)
def test_buzzy_synths_come_through_unchanged(sr):
    """Decrackle's buzzy synths (test_crackle.py): a saw bass at 55 Hz, a saw lead at 220 Hz and a square wave at
    110 Hz, at every level."""
    for wave in (synth("saw", 55, 4.0, sr), synth("saw", 220, 4.0, sr), synth("square", 110, 4.0, sr)):
        x = np.stack([wave, wave]).astype(np.float32)
        for level in clicks.LEVELS:
            y, done = clicks.repair(x, sr, clicks.LEVELS[level])
            assert done == [] and np.array_equal(y, x)


def test_a_chunked_run_equals_one_in_one_go(tmp_path):
    """The targeted pass, 20 s at a time, gives what declick gives over the whole file at once, sample for
    sample, with clicks either side of the chunks' edges."""
    sr = 48000
    rng = np.random.default_rng(7)
    x = tone_and_noise(sr, 45.0, seed=7)
    for s in (5.0, 19.97, 19.995, 20.0004, 20.02, 39.98, 40.001):
        add_click(x, sr, int(s * sr), int(rng.integers(0, 2)))
    x = x.astype(np.float32)
    src = tmp_path / "TEST clicks.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(src)], input=np.ascontiguousarray(x.T).tobytes(), check=True)
    info = audio.probe(src)
    out = tmp_path / "out.wav"
    found = clean.run_targeted_pass(src, out, clean.Stage("declick", "targeted", {"k": clicks.LEVELS["normal"]}), info)
    whole, done = clicks.repair(x, sr, clicks.LEVELS["normal"])
    assert found == len(done) == 7
    assert np.array_equal(clean.read_segment(out, None, None, info), whole)


@pytest.mark.parametrize("sr", RATES)
def test_kick_attacks_and_hats_are_left_alone(sr):
    """Decrackle's test bed (test_crackle.py): tones and groove noise with a kick (a falling sine and a beater
    click) and a hat every half second. No kick's first millisecond changes, at any level, and nothing near a hat."""
    from test_crackle import groove_music
    for seed in (0, 10, 20, 30):
        x, kicks, hats = groove_music(sr, seed)
        x = x.astype(np.float32)
        for level in clicks.LEVELS:
            y, _ = clicks.repair(x, sr, clicks.LEVELS[level])
            attack = int(0.001 * sr)
            changed = [i / sr for i in kicks if not np.array_equal(y[:, i:i + attack], x[:, i:i + attack])]
            assert not changed, f"kicks at {changed} s (stretch {seed}, {level}) had their first millisecond changed"
            hit = [j / sr for j in hats if not np.array_equal(y[:, j:j + int(0.04 * sr)], x[:, j:j + int(0.04 * sr)])]
            assert not hit, f"hats at {hit} s (stretch {seed}, {level}) were changed"


# --- a click the person marks -------------------------------------------------------------------------------

def kicks_and_tones(sr: int, seed: int) -> tuple[np.ndarray, list[int]]:
    """Decrackle's tones and groove noise (test_crackle.groove_music) with a kick every half second: a sine falling
    from 460 to 60 Hz in about 20 ms that fades out, with no beater click. And where each starts."""
    from test_crackle import groove_music
    x, _, _ = groove_music(sr, seed, drums=False)
    drums, starts = np.zeros(x.shape[1]), []
    for o in np.arange(0.5, 7.4, 0.5):
        i, k = int(o * sr), int(0.3 * sr)
        tt = np.arange(k) / sr
        envelope = np.exp(-tt / 0.08) * np.minimum(1, (0.3 - tt) / 0.05)
        drums[i:i + k] += 0.5 * np.sin(2 * np.pi * np.cumsum(60 + 400 * np.exp(-tt / 0.008)) / sr) * envelope
        starts.append(i)
    return x + drums, starts


def marked(dirty: np.ndarray, sr: int, search: tuple[int, int]) -> tuple[np.ndarray, clicks.Marked | None]:
    """dirty with the click marked in `search` (samples) found and repaired, as the cleanup does it: found in the
    stretch with CONTEXT either side, repaired from its window with CONTEXT either side."""
    ctx = int(clicks.CONTEXT * sr)
    lo = max(0, search[0] - ctx)
    found = clicks.find_marked(dirty[:, lo:search[1] + ctx], sr, lo, search)
    if found is None:
        return dirty, None
    out = dirty.copy()
    a = found.start - ctx
    out[:, found.start:found.end] = clicks.repair_marked(dirty[:, a:found.end + ctx], sr, a, found)
    return out, found


def down_db(before: np.ndarray, after: np.ndarray, clean: np.ndarray, at: slice) -> float:
    """How far what was added to `clean` at `at` came down (dB)."""
    return float(10 * np.log10(np.sum((before[:, at] - clean[:, at]) ** 2) / np.sum((after[:, at] - clean[:, at]) ** 2)))


@pytest.mark.parametrize("sr", RATES)
def test_a_big_pop_on_a_kick_is_left_by_declick_and_cleaned_by_a_mark(sr):
    """A big pop 1 to 3 ms into a kick: declick leaves it, keeping off the kick. Marked with a key press 0.25 s after
    it, it's found (within a millisecond of it) and taken down, at least 12 dB from 2 ms in and 5 dB at 1 ms, where
    the window it's split in reaches the kick's start; the kick's first millisecond changes by 25 dB under its own
    level at most."""
    for seed in (0, 10, 20, 30):
        x, kicks = kicks_and_tones(sr, seed)
        for offset_ms, least in ((1, 5), (2, 12), (3, 12)):
            k = kicks[4]
            at = k + int(offset_ms / 1000 * sr)
            pop = big_pop(sr, seed)
            dirty = x.copy()
            dirty[0, at:at + len(pop)] += pop
            dirty[1, at:at + len(pop)] += 0.8 * pop
            near = slice(at - int(0.002 * sr), at + int(0.006 * sr))
            if seed == 0:
                y, _ = clicks.repair(dirty.astype(np.float32), sr, clicks.LEVELS["normal"])
                assert down_db(dirty, y.astype(np.float64), x, near) < 0.5, f"declick took the pop {offset_ms} ms in"
            press = at + int(0.25 * sr)
            y, found = marked(dirty, sr, (press - int(0.6 * sr), press + int(0.1 * sr)))
            assert found and abs(found.peak - at) < 0.001 * sr, (seed, offset_ms)
            assert down_db(dirty, y, x, near) >= least, (seed, offset_ms)
            attack = slice(k, k + int(0.001 * sr))
            change = np.sum((y[:, attack] - x[:, attack]) ** 2) / np.sum(x[:, attack] ** 2)
            assert change == 0 or 10 * np.log10(change) <= -25, (seed, offset_ms)


@pytest.mark.parametrize("sr", RATES)
def test_a_smooth_pop_is_found_by_a_precise_mark_and_taken_down(sr):
    """A smooth pop, which declick only half takes out: a right-click within 12 ms of it finds it, and at least 9 dB of
    it comes out, as it does from a key press 0.25 s after it."""
    for seed in range(4):
        x = 0.3 * tone_and_noise(sr, 2.0, seed=seed)
        dirty = x.copy()
        w = smooth_pop(sr)
        dirty[0, sr:sr + len(w)] += w
        dirty[1, sr:sr + len(w)] += 0.9 * w
        near = slice(sr - int(0.002 * sr), sr + int(0.006 * sr))
        for search in ((sr - int(0.012 * sr), sr + int(0.012 * sr)), (sr - int(0.35 * sr), sr + int(0.35 * sr))):
            y, found = marked(dirty, sr, search)
            assert found and abs(found.peak - sr) < 0.001 * sr, (seed, search)
            assert down_db(dirty, y, x, near) >= 9, (seed, search)


@pytest.mark.parametrize("sr", RATES)
def test_a_mark_on_held_tones_with_no_click_finds_nothing(sr):
    """Held tones and a little noise, with nothing in them: a key press's whole stretch finds nothing, and the audio
    is as it was."""
    for seed in range(4):
        x = 0.3 * tone_and_noise(sr, 2.0, seed=seed)
        y, found = marked(x, sr, (int(0.65 * sr), int(1.35 * sr)))
        assert found is None and np.array_equal(y, x)


def test_a_marked_click_is_found_in_the_same_place_at_every_rate():
    """The same pop, in the same music, at 44.1, 48 and 96 kHz: found at the same moment, to a tenth of a millisecond,
    in the same channels."""
    places = []
    for sr in RATES:
        x = 0.3 * tone_and_noise(sr, 2.0, seed=7)
        w = big_pop(sr, 3)
        x[0, sr:sr + len(w)] += w
        x[1, sr:sr + len(w)] += 0.6 * w
        _, found = marked(x, sr, (int(0.65 * sr), int(1.35 * sr)))
        assert found
        places.append((found.peak / sr, found.channels))
    assert max(p for p, _ in places) - min(p for p, _ in places) < 1e-4
    assert len({c for _, c in places}) == 1
