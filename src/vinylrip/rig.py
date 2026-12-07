"""Problems with the turntable and what recorded it, found in the recording, to put right before ripping more:

- **Mains hum**, most often from a turntable's ground wire left unconnected: a 50 or 60 Hz tone and its
  harmonics, heard between the tracks. It's measured there, on the analysis copy, as narrow peaks well above
  the groove's noise either side of them, at two or more of the mains frequency's harmonics; and it's only
  said when it's a good part of what's heard in the gaps, and not far under the music.
- **The wrong speed**: a 45 played at 33⅓ comes out 35% longer than the release says, and a 33⅓ played at 45
  26% shorter. vinylrip already says when every track is a little long or short (the turntable's pitch);
  this says which mistake it is, and that the split points can't be trusted, as they're found from the
  release's lengths.
- **Channel faults**: a channel that's next to silent (a loose plug, a cartridge lead off its pin), one
  that's consistently quieter than the other (two input gains set differently, or the cartridge), and one
  wired the wrong way round, so the bass, which a record has in the middle, cancels between them.
- **Dropouts**: the music cutting to digital silence on every channel for a moment. A record can't do that
  (its noise never stops), so it's the computer or the audio interface missing audio while recording.
"""

import numpy as np
from scipy.signal import welch

from .inputs import format_time
from .levels import Levels, to_db

ANALYSIS_SR = 8000           # the analysis copy (audio.ANALYSIS_SR)

# Hum
MAINS = (50.0, 60.0)         # Hz: Europe, most of Asia, Africa and Australia; the Americas, Japan's west
HARMONICS = 8                # the mains frequency's harmonics looked at (up to 400 or 480 Hz)
HUM_BINS = 4096              # Welch segments: about 2 Hz apart at 8 kHz
HUM_NEAR = 4.0               # (Hz) a harmonic's peak is within this of it...
HUM_AROUND = (6.0, 20.0)     # ...and the groove's noise beside it is this far from it
HUM_PROMINENT_DB = 10.0      # a harmonic is there when its peak is this far above that noise...
HUM_PEAKS = 2                # ...and hum is there when this many of them are
HUM_SHARE = 0.25             # and it's said when it's at least this share of the power heard between tracks...
HUM_UNDER_MUSIC_DB = 75.0    # ...and no further than this under the music's peaks
GAP_EDGE = 0.3               # (s) left off each end of a gap, where the music fades or starts
GAP_MIN = 0.6                # (s) the shortest stretch of gap that's used

# Speed
SPEEDS = ((45 / (100 / 3), "45", "33⅓"), ((100 / 3) / 45, "33⅓", "45"))   # (length ratio, record's speed, played at)
SPEED_TOL = 0.05             # the tracks' lengths against the release's within this of a ratio is that mistake
SPEED_MIN_S = 60.0           # with at least this much of the release's length to go by

# Channels
DEAD_DB = 20.0               # one channel this much quieter than the other is next to silent
BALANCE_DB = 1.5             # every track's channels this far apart, the same way round, is the setup, not the mix
POLARITY = -0.5              # the channels' bass correlating this negatively: one is wired the wrong way round

# Dropouts
DROPOUT_LOUD_DB = 30.0       # the music either side of a dropout is no more than this under the track's peaks
DROPOUT_SIDE_S = 0.05        # (s) how far either side of it to look


# --- hum ---------------------------------------------------------------------------------------------------

def hum(x: np.ndarray, gaps: list[tuple[float, float]], loudest_db: float | None) -> tuple[float, list[float], float] | None:
    """(mains Hz, the harmonics found, its level in dB under the music's peaks) of a hum loud enough to mention,
    else None. `x` is the analysis copy, `gaps` the stretches between the tracks' music in it (s), and
    `loudest_db` how loud the music gets (dBFS)."""
    parts = []
    for a, b in gaps:
        a, b = a + GAP_EDGE, b - GAP_EDGE
        if b - a >= GAP_MIN:
            part = x[int(a * ANALYSIS_SR):int(b * ANALYSIS_SR)]
            if len(part) >= HUM_BINS:
                parts.append(part)
    if sum(len(p) for p in parts) < 2 * ANALYSIS_SR or loudest_db is None:
        return None
    psd = None
    weight = 0
    for part in parts:
        f, pxx = welch(part.astype(np.float64), ANALYSIS_SR, nperseg=HUM_BINS, scaling="density")
        psd = pxx * len(part) if psd is None else psd + pxx * len(part)
        weight += len(part)
    psd /= weight
    df = f[1] - f[0]
    heard = psd[f >= 25.0].sum() * df          # what's heard between tracks: all of it but the rumble
    best = None
    for mains in MAINS:
        power, found = 0.0, []
        for k in range(1, HARMONICS + 1):
            fk = k * mains
            near = np.abs(f - fk) <= HUM_NEAR
            around = (np.abs(f - fk) >= HUM_AROUND[0]) & (np.abs(f - fk) <= HUM_AROUND[1])
            floor = float(np.median(psd[around]))
            if psd[near].max() >= floor * 10 ** (HUM_PROMINENT_DB / 10):
                found.append(fk)
                power += max(0.0, float((psd[near] - floor).sum() * df))
        if len(found) >= HUM_PEAKS and (best is None or power > best[1]):
            best = (mains, power, found)
    if best is None or heard <= 0 or best[1] < HUM_SHARE * heard:
        return None
    mains, power, found = best
    under = loudest_db - 10 * np.log10(2 * power)      # as a tone's peak: its mean square doubled
    if under > HUM_UNDER_MUSIC_DB:
        return None
    return mains, found, float(under)


def hum_warning(found: tuple[float, list[float], float]) -> str:
    mains, harmonics, under = found
    also = [f"{h:.0f}" for h in harmonics if h != mains][:3]
    return (f"There's mains hum in the recording: {mains:.0f} Hz" + (f", with {', '.join(also)} Hz" if also else "")
            + f", about {under:.0f} dB under the music's peaks, and a good part of what's heard between the tracks. "
            "It's usually the turntable's ground wire: connect it to the ground post on the phono preamp or amp. If it "
            "is connected, look for an audio cable lying across a power lead or adapter. The cleanup doesn't take hum "
            "out, so the MP3s keep it.")


# --- speed -------------------------------------------------------------------------------------------------

def speed_mismatch(items) -> tuple[float, str, str] | None:
    """(how much longer the music is than the release says, the record's speed, the speed it was played at)
    when that's a 45 played at 33⅓ or the other way round. `items` are the plan's, with their segments."""
    pairs = [(it.segment.music_end - it.segment.music_start, it.reference) for it in items
             if it.reference and it.segment is not None]
    total = sum(r for _, r in pairs)
    if total < SPEED_MIN_S:
        return None
    ratio = sum(s for s, _ in pairs) / total
    for r, speed, played in SPEEDS:
        if abs(ratio / r - 1) <= SPEED_TOL:
            return ratio, speed, played
    return None


def speed_warning(found: tuple[float, str, str]) -> str:
    ratio, speed, played = found
    how = f"{(ratio - 1) * 100:.0f}% longer" if ratio > 1 else f"{(1 - ratio) * 100:.0f}% shorter"
    sounds = "slow and low" if ratio > 1 else "fast and high"
    return (f"The music is about {how} than the release says: it looks like a {speed} rpm record played at {played}. "
            "The track changes are found from the release's lengths, so they can't be trusted, and the MP3s would "
            f"sound {sounds}. Record it again at {speed} rpm.")


# --- channels ----------------------------------------------------------------------------------------------

def channel_warnings(lv: Levels, spans: list[tuple[float, float]]) -> list[str]:
    """What's wrong with the left and right channels, over the tracks' music (`spans`, s, recording time)."""
    if lv.power.ndim != 2 or lv.power.shape[1] < 2:
        return []
    per_track = []
    for a, b in spans:
        p = lv.power[lv.frames(a, b), :2].astype(np.float64)
        if len(p):
            per_track.append(p.mean(axis=0))
    if not per_track:
        return []
    left, right = np.mean(per_track, axis=0)
    if max(left, right) <= 0:
        return []
    diff = to_db(np.sqrt(left)) - to_db(np.sqrt(right))       # dB, left over right
    quiet, loud = ("right", "left") if diff > 0 else ("left", "right")
    if abs(diff) >= DEAD_DB:
        return [f"The {quiet} channel is next to silent: about {abs(diff):.0f} dB quieter than the {loud}. It's probably "
                f"not connected: a loose or broken cable, or one of the cartridge's leads off its pin. The MP3s would be "
                f"heard from the {loud} only."]
    out = []
    diffs = [to_db(np.sqrt(l)) - to_db(np.sqrt(r)) for l, r in per_track if l > 0 and r > 0]
    if len(diffs) >= 2 and (all(d >= BALANCE_DB for d in diffs) or all(d <= -BALANCE_DB for d in diffs)):
        out.append(f"The {quiet} channel is about {abs(diff):.1f} dB quieter than the {loud}, on every track, so it's "
                   "probably the setup rather than the mixes. Check the audio interface's two input gains are set the "
                   "same, and any balance control is in the middle; if they are, the cartridge may need aligning.")
    c = channel_correlation(lv, spans)
    if c is not None and c <= POLARITY:
        out.append("One channel is wired the wrong way round: the bass, which a record has in the middle, is in one "
                   "channel and upside down in the other, so the two cancel. It sounds hollow, with little bass, and on "
                   "a mono speaker much of it is gone. Check the four coloured leads on the cartridge's pins, each on "
                   "its own colour.")
    return out


def channel_correlation(lv: Levels, spans: list[tuple[float, float]]) -> float | None:
    """How alike the two channels' bass is over `spans`: 1 the same, −1 one upside down."""
    if not len(lv.bass):
        return None
    from .levels import BASS_BIN
    s = np.zeros(3)
    for a, b in spans:
        s += lv.bass[max(int(a / BASS_BIN), 0):max(int(b / BASS_BIN), 0)].sum(axis=0)
    ll, rr, lr = s
    if ll <= 1e-12 or rr <= 1e-12:
        return None
    return float(lr / np.sqrt(ll * rr))


# --- dropouts ----------------------------------------------------------------------------------------------

def dropout_warning(lv: Levels, title: str, start: float, end: float) -> tuple[str, float] | None:
    """A warning, and where the first is (s, recording time), when the track's music (start to end, s,
    recording time) cuts to digital silence while it's playing."""
    if not len(lv.zeros):
        return None
    peak = lv.music_peak_db(start, end)
    if peak is None:
        return None
    loud = 10 ** ((peak - DROPOUT_LOUD_DB) / 20)
    side = int(DROPOUT_SIDE_S * lv.fps) or 1
    found = []
    for a, n in lv.zeros:
        if not start <= a < end:
            continue
        i, j = int(a * lv.fps), int((a + n) * lv.fps) + 1
        before, after = lv.frame_peak[max(i - side, 0):i], lv.frame_peak[j:j + side]
        if len(before) and len(after) and before.max() >= loud and after.max() >= loud:
            found.append((a, n))
    if not found:
        return None
    longest = max(n for _, n in found) * 1000
    times = (f"once, for {longest:.0f} ms, at {format_time(found[0][0])}" if len(found) == 1 else
             f"{len(found):,} times (the longest {longest:.0f} ms), first at {format_time(found[0][0])}")
    return (f"“{title}” drops out: the music cuts to digital silence {times}. A record can't do that, so the computer "
            "or the audio interface missed some audio while recording. Record it again, with the recording software's "
            "buffer size larger and fewer other apps open."), float(found[0][0])
