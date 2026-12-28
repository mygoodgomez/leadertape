"""The sound code's settings and findings, as plain types: what's asked of the cleanup, the EQ and the loudness, and
what's found in a recording (where its tracks are, the clicks marked, each side's wow and speed), with what's said of
them. (`settings.py` is another thing: what's saved from the Settings page.)

Apart from the code that works on the sound, so that reading a rip, converting one from an older version and the
server's start load neither numpy nor scipy: importing this imports neither, nor any module that does (the two methods
that work on arrays import numpy as they're called). The modules that work on the sound take these from here and export them under the
names they always had: `clean.CleanSpec`, `clicks.LEVELS`, `wow.WowReading`, `track_edges.Segment`. For work on the
sound from code that's loaded without it, see sound_code.py.
"""

import math
import statistics
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .. import LeadertapeError

if TYPE_CHECKING:
    import numpy as np

# --- the cleanup --------------------------------------------------------------------------------------------

LEVELS = ("gentle", "normal", "strong")

# Starting points, to be checked on a genuinely dirty record by listening to the "(removed)" files.
# Declick's levels and decrackle's are how far above the music's unpredictable part a click stands (`k`: clicks.py,
# crackle.py).
CLICK_LEVELS = {"gentle": 28.0, "normal": 20.0, "strong": 14.0}
CRACKLE_LEVELS = {"gentle": 7.0, "normal": 5.5, "strong": 4.5}
DERUMBLE_HZ, DERUMBLE_ORDER = 20, 8                                # −3 dB at 20 Hz, 48 dB/octave below
MONO_BASS_HZ = (40.0, 300.0)                                       # where mono bass can start
# Dehiss: how far it can turn the hiss down (dB), and how far by default. Set by ear, blind, on dance records: where a
# difference was heard (hats in a quiet intro, two long fades), 6 dB was best and 8 next every time; 10 and 12 last,
# and alike; elsewhere all four sounded the same. On an orchestral record (4, 6, 8 and 10 dB, nine stretches) nothing
# was wrong at 4 or 6, and 8 and 10 were each too strong in four.
DEHISS_DB, DEHISS_DEFAULT = (3.0, 10.0), 6.0

PRESETS = {
    "light": {"derumble": True, "declick": "gentle"},
    "standard": {"derumble": True, "declick": "normal"},
    "heavy": {"derumble": True, "declick": "normal", "decrackle": "gentle", "dehiss": DEHISS_DEFAULT},
}


@dataclass
class CleanSpec:
    derumble: bool = False
    declick: str | None = None          # gentle | normal | strong | marked (only the clicks marked by hand)
    decrackle: str | None = None        # gentle | normal | strong
    dehiss: float | None = None         # dB of reduction, DEHISS_DB
    mono_bass: float | None = None      # Hz: below this, the side channel is removed
    tracks: set[int] | None = None      # positions in the recording (1 = first); None = all

    @property
    def any(self) -> bool:
        return bool(self.derumble or self.declick or self.decrackle or self.dehiss or self.mono_bass)


def check_mono_bass(hz: float | None) -> None:
    lo, hi = MONO_BASS_HZ
    if hz is not None and not lo <= hz <= hi:
        raise LeadertapeError(f"Mono bass takes {lo:g} to {hi:g} Hz.")


@dataclass
class Stage:
    step: str                           # declick | decrackle | derumble | mono_bass | dehiss; or one of FAULTS, to fix
    engine: str                         # targeted (declick) | crackle | fir (derumble, mono bass) | hiss (dehiss) |
                                        # ffmpeg (dehiss with no stretch of groove noise to learn from) | channels |
                                        # hum (the fixes)
    params: dict = field(default_factory=dict)

    def describe(self) -> str:
        if self.step in FAULTS:
            return f"{fix_said(self.step, self.params)} (Leadertape)"
        p = ", ".join(f"{k} {v}" for k, v in self.params.items())
        engine = "ffmpeg" if self.engine == "ffmpeg" else "Leadertape"
        return f"{self.step.replace('_', ' ')} ({engine}{': ' + p if p else ''})"


def plan_stages(spec: CleanSpec, notes: list[str]) -> list[Stage]:
    """The stages to run, in order. (`notes` is for anything about them the report should say.)"""
    stages: list[Stage] = []
    if spec.declick in CLICK_LEVELS:             # ("marked": only the clicks marked by hand, which aren't a stage)
        stages.append(Stage("declick", "targeted", {"k": CLICK_LEVELS[spec.declick]}))
    dehiss_db = float(min(max(spec.dehiss, DEHISS_DB[0]), DEHISS_DB[1])) if spec.dehiss else None
    if spec.decrackle:
        stages.append(Stage("decrackle", "crackle", {"k": CRACKLE_LEVELS[spec.decrackle]}))
    if spec.derumble:
        stages.append(Stage("derumble", "fir", {"cutoff_hz": DERUMBLE_HZ, "order": DERUMBLE_ORDER}))
    if spec.mono_bass:
        stages.append(Stage("mono_bass", "fir", {"below_hz": spec.mono_bass}))
    if dehiss_db:
        stages.append(Stage("dehiss", "hiss", {"nr": dehiss_db}))
    return stages


def without_gap(stage: Stage) -> Stage:
    """Dehiss for a recording with no stretch of plain groove noise to learn from: ffmpeg's afftdn, with its
    built-in vinyl noise profile."""
    return Stage("dehiss", "ffmpeg", {"nr": stage.params["nr"], "gs": 8}) if stage.engine == "hiss" else stage


@dataclass
class TrackCleanStats:
    removed_db: float       # level of what was taken out, relative to the track (dB)
    repairs_per_min: float  # short bursts taken out above 1 kHz: mostly clicks and crackle
    on_hits_pct: float      # share of those bursts that sit on a drum hit (rough)
    hf_change_db: float     # change in 8–16 kHz energy
    lf_change_db: float     # change in 40–60 Hz energy


# --- a fault of the setup, fixed ----------------------------------------------------------------------------

FAULTS = ("silent", "balance", "polarity", "hum")      # in the order they're fixed: the channels, then the hum
SIDES = ("left", "right")


@dataclass
class HumAt:
    """A hum as it is in one stretch between the tracks."""
    at: float                           # its middle (s, recording)
    hz: float                           # the mains frequency there: 49.98
    levels: list[list[float]]           # in each channel, each harmonic's level (its peak, full scale 1)


@dataclass
class Fault:
    """A fault of the turntable or what recorded it that's the same for the whole recording, measured so that it can be
    fixed in the files. Fixed or not, recording again is better."""
    kind: str                           # one of FAULTS
    channel: int | None = None          # which one it's in (0 the left, 1 the right). Which of two channels is upside
    #                                     down can't be told, and sounds the same: the right one's turned
    db: float = 0.0                     # how much quieter that channel is than the other; or how far the hum is under
    #                                     the music's peaks
    mains: float | None = None          # a hum's: 50 or 60 Hz...
    harmonics: list[float] = field(default_factory=list)     # ...the harmonics of it that were found (Hz)...
    heard: list[HumAt] = field(default_factory=list)         # ...and how loud each is, between the tracks
    recording: str = ""                 # the recording it's in: its checksum ("": the first, or the only one)

    @property
    def params(self) -> dict:
        """What its fix goes by."""
        if self.kind == "hum":
            return {"mains": self.mains, "harmonics": self.harmonics,
                    "heard": [[h.at, h.hz, h.levels] for h in self.heard]}
        return {"channel": self.channel, "db": self.db} if self.kind == "balance" else {"channel": self.channel}

    @property
    def fix(self) -> str:
        """Its fix, as Cleanup's row says it."""
        said = fix_said(self.kind, self.params)
        return said[0].upper() + said[1:]


def fix_said(kind: str, params: dict) -> str:
    if kind == "hum":
        return "hum"
    channel = params["channel"]
    if kind == "silent":
        return f"{SIDES[1 - channel]} channel on both sides"
    return f"{SIDES[channel]} channel " + (f"+{params['db']:.1f} dB" if kind == "balance" else "flipped")


def fix_stages(faults: list[Fault], fixes: set[str]) -> list[Stage]:
    """The stages that fix the faults in `fixes`, in order. They come before the cleanup's: mid and side mean nothing
    with a channel upside down, and the hum would be part of the noise dehiss learns."""
    on = sorted((f for f in faults if f.kind in fixes), key=lambda f: FAULTS.index(f.kind))
    stages = [Stage(f.kind, "hum" if f.kind == "hum" else "channels", f.params) for f in on]
    channels = [s for s in stages if s.engine == "channels"]
    for s in stages:
        if s.engine == "hum" and channels and len(s.params["heard"][0][2]) == 2:    # as loud as the channels make it
            s.params = {**s.params, "heard": [[at, hz, [[abs(gain) * level for level in levels[of]]
                                                        for of, gain in mixed(channels)]]
                                              for at, hz, levels in s.params["heard"]]}
    return stages


def mixed(stages: list[Stage]) -> list[tuple[int, float]]:
    """What the left and the right are made of, by the stages that fix the channels: which channel, times what."""
    made = [(0, 1.0), (1, 1.0)]
    for s in stages:
        c = s.params["channel"]
        of, gain = made[c]
        made[c] = (made[1 - c] if s.step == "silent" else
                   (of, -gain) if s.step == "polarity" else (of, gain * 10 ** (s.params["db"] / 20)))
    return made


# --- the EQ -------------------------------------------------------------------------------------------------

@dataclass
class EqSpec:
    """A tone control for every track, applied before loudness and limiting: a low shelf, a bell and a high
    shelf, each flat at 0 dB. They're ffmpeg's lowshelf and highshelf with a slope of 1 and its equalizer
    with a Q, which are the browser's lowshelf, highshelf and peaking filters (the RBJ cookbook's), so the
    page can play the EQ live."""
    low_shelf_hz: float = 100.0
    low_shelf_db: float = 0.0
    bell_hz: float = 3000.0
    bell_db: float = 0.0
    bell_q: float = 1.0
    high_shelf_hz: float = 6000.0
    high_shelf_db: float = 0.0

    def ffmpeg_filter(self) -> str:
        bands = []
        if self.low_shelf_db:
            bands.append(f"lowshelf=f={self.low_shelf_hz:.1f}:g={self.low_shelf_db:.2f}:t=s:w=1")
        if self.bell_db:
            bands.append(f"equalizer=f={self.bell_hz:.1f}:g={self.bell_db:.2f}:t=q:w={self.bell_q:.3f}")
        if self.high_shelf_db:
            bands.append(f"highshelf=f={self.high_shelf_hz:.1f}:g={self.high_shelf_db:.2f}:t=s:w=1")
        return ",".join(bands) or "anull"

    def describe(self) -> str:
        bands = []
        if self.low_shelf_db:
            bands.append(f"low shelf {self.low_shelf_db:+.1f} dB below {self.low_shelf_hz:.0f} Hz")
        if self.bell_db:
            bands.append(f"bell {self.bell_db:+.1f} dB at {hz_text(self.bell_hz)} (Q {self.bell_q:.1f})")
        if self.high_shelf_db:
            bands.append(f"high shelf {self.high_shelf_db:+.1f} dB above {self.high_shelf_hz / 1000:.1f} kHz")
        return "EQ: " + (", ".join(bands) or "flat")


def hz_text(hz: float) -> str:
    return f"{hz / 1000:.1f} kHz" if hz >= 1000 else f"{hz:.0f} Hz"


# Where each band can be, and how far it can cut or boost.
LOW_SHELF_HZ = (20.0, 500.0)
BELL_HZ = (100.0, 10000.0)
BELL_Q = (0.3, 4.0)              # wide to narrow
HIGH_SHELF_HZ = (1000.0, 16000.0)
EQ_DB = (-6.0, 4.0)


# --- loudness -----------------------------------------------------------------------------------------------

@dataclass
class LoudSpec:
    target_lufs: float = -9.5
    ceiling_dbtp: float = -1.0
    max_gr_db: float = 4.0


LIMITER_NAMES = {"leadertape": "Leadertape's true-peak limiter", "alimiter": "ffmpeg alimiter"}


def limiter_name(limiter: str) -> str:
    """A limiter's name, as a report gives it: as a plan saved it, if it's one Leadertape no longer knows."""
    return LIMITER_NAMES.get(limiter, limiter)


# --- the tracks and the groove's noise ----------------------------------------------------------------------

@dataclass
class Candidate:
    time: float            # split point, seconds from the start of the analysed audio
    level: float           # quietest 0.5 s around it, dBFS


@dataclass
class Segment:
    music_start: float     # first sound of the track (s, relative to the analysed audio)
    music_end: float       # last sound of the track
    cut_start: float       # where the file starts (music_start minus padding)
    cut_end: float         # where the file ends
    reference: float | None  # the release's track length (s), if known
    split_after: Candidate | None = None          # split point to the next track
    candidates: list[Candidate] = field(default_factory=list)  # other places the split could be
    flags: list[str] = field(default_factory=list)
    abrupt_end: bool = False
    runs_on: bool = False                         # the music plays on through the change after it: there's no gap

    def moved(self, by: float) -> "Segment":
        """The same stretch, this much later (s): among the times of a rip of several recordings, or back among its own
        recording's."""
        if not by:
            return self
        later = lambda c: Candidate(c.time + by, c.level)                                  # noqa: E731
        return replace(self, music_start=self.music_start + by, music_end=self.music_end + by, cut_start=self.cut_start + by,
                       cut_end=self.cut_end + by, split_after=self.split_after and later(self.split_after),
                       candidates=[later(c) for c in self.candidates], flags=list(self.flags))

    @property
    def length(self) -> float:
        return self.music_end - self.music_start

    @property
    def length_diff(self) -> float:
        return self.length - self.reference if self.reference else 0.0

    # What's shown: the file, from the in point to the out point (the music's length above is for checking
    # the splits; the two differ when an edge set by hand keeps a quiet tail, or leaves out some music).
    @property
    def file_length(self) -> float:
        return self.cut_end - self.cut_start

    @property
    def file_diff(self) -> float:
        return self.file_length - self.reference if self.reference else 0.0


@dataclass
class NoiseMap:
    """Where a recording's plain groove noise is (`stretches`, s in the recording, each at most GAP_MAX, the longest
    first), which dehiss learns the hiss from, and where its sides change (`sides`: the needle off the record, s),
    which it never blends across."""
    stretches: list[tuple[float, float]]
    sides: list[float] = field(default_factory=list)

    def side(self, t: "float | np.ndarray") -> "int | np.ndarray":
        """Which side (0, 1, …) a time is on."""
        import numpy as np          # (asked only while cleaning, which has it loaded)
        return np.searchsorted(np.asarray(self.sides, float), t, side="right")

    @staticmethod
    def of(d: "dict | NoiseMap | None") -> "NoiseMap | None":
        if d is None or isinstance(d, NoiseMap):
            return d
        return NoiseMap([tuple(g) for g in d.get("stretches", [])], list(d.get("sides", [])))


# --- clicks marked by hand ----------------------------------------------------------------------------------

MARK_VERSION = 1        # how a marked click is found and repaired: cleaned audio made before is made again


@dataclass
class Marked:
    """The click found where one was marked: where it's split from the music (samples of the recording), where it
    peaks, the channels it's in, and how high it stood (MARK_K is the bar)."""
    start: int
    end: int
    peak: int
    channels: tuple[int, ...]
    height: float


# --- off-centre wow -----------------------------------------------------------------------------------------

WOW_THRESHOLD = 0.0025       # ±0.25% (about ±4.3 cents) at the deepest: deep enough to correct
WOW_WARN = 0.005             # ±0.5% (about ±8.6 cents): deep enough to say to record the side again, or correct it
WOW_STEADY = 1.0             # (cents) under this, a side was steady


def cents(fraction: float) -> float:
    """A speed swing of ±`fraction` in cents."""
    return 1200 * math.log2(1 + fraction)


@dataclass
class WowReading:
    """One side's once-a-turn wow. `coef` is the fit: for each harmonic of the lap rate (1st, 2nd), its cos and sin
    terms, each a quadratic (1, u, u²) in u, the place in the side from 0 to 1 (`span`)."""
    side: str                   # "A", "B", … or "" when the recording has one side
    rpm: str                    # "33⅓" or "45": whose lap rate it fits
    lap_hz: float               # the lap rate used (found here, by the scan)
    coef: list[float]           # the fit: harmonics × (cos, sin) × (1, u, u²)
    span: tuple[float, float]   # (s, recording time) the side it's fitted over
    depth: tuple[float, float]  # ± fraction at the side's start and end, 1st harmonic
    peak_cents: float           # the deepest it gets on the side, in cents
    clear: float                # the fit at the lap rate over the scan's median: how sure
    tracks_agree: bool          # each track's own fit agrees with the side's in phase
    trusted: bool = False       # clear enough, the tracks agree, it doesn't fall towards the label, and if it's deep
    #                             enough to correct, nothing else the music does near the lap rate comes close to it
    covered: tuple[float, float] = (0.0, 1.0)    # the part of the side (u) with music to measure

    @property
    def name(self) -> str:
        return f"Side {self.side}" if self.side else "The record"

    @property
    def peak(self) -> float:
        """The deepest it gets, as a fraction."""
        return 2 ** (self.peak_cents / 1200) - 1

    @property
    def steady(self) -> bool:
        return self.peak_cents < WOW_STEADY

    @property
    def fixable(self) -> bool:
        """Deep enough to correct, and sure enough to."""
        return self.trusted and self.peak >= WOW_THRESHOLD

    def phase(self, u: float = 0.5) -> float:
        """The 1st harmonic's phase (degrees) at `u`."""
        import numpy as np          # (asked only of a side just measured, which has loaded them)

        from .wow import first
        a, b = first(np.asarray(self.coef), u)
        return float(np.degrees(np.arctan2(b, a)))


def wow_warning(r: WowReading) -> str | None:
    """Things to check, for a side deep enough to be worth recording again. One that can be corrected but isn't that
    deep is only in Notes."""
    if not r.fixable or r.peak < WOW_WARN:
        return None
    grows = r.depth[1] > 1.15 * r.depth[0]
    whose = f"{r.name}'s record" if r.side else "The record"
    return (f"{whose} is off-centre: held notes wobble ±{round(r.peak_cents)} cents once a turn"
            + (" by the end of the side" if grows else "") + ". Re-centre it and record the side again, or turn on "
            "Wow in Cleanup.")


# --- the turntable's speed ----------------------------------------------------------------------------------

SPEED_THRESHOLD = 0.001      # ±0.1% off (1.7 cents, 0.13 BPM at 128): worth correcting
SPEED_AGREE = 0.0005         # readings within this share of their median agree

# A 45 played at 33⅓, or the other way round
SPEEDS = ((45 / (100 / 3), "45", "33⅓"), ((100 / 3) / 45, "33⅓", "45"))   # (length ratio, record's speed, played at)
SPEED_TOL = 0.05             # the tracks' lengths against the release's within this of a ratio is that mistake
SPEED_MIN_S = 60.0           # with at least this much of the release's length to go by


@dataclass
class SpeedReading:
    """The turntable's speed from one stretch of locked groove."""
    side: str                   # "A", "B", … or "" for a recording of one side: the side it's after
    rpm: str                    # "33⅓" or "45": the speed the platter was set to, nearest the lap
    lap: float                  # (s) the measured lap
    speed: float                # a turn's nominal time over the measured lap: 1.004 is 0.4% fast
    pairs: int                  # the click pairs (or stretches of noise) that agreed on it
    spread: float               # how far they're spread (median absolute deviation over the lap)
    at: tuple[float, float]     # (s, recording time) the stretch of locked groove it's from
    after: str = ""             # the title of the track it's after
    span: tuple[float, float] = (0.0, 0.0)    # (s, recording time) the side it's of: its first track's in point to
    #                                            its last's out point

    @property
    def error(self) -> float:
        return self.speed - 1.0

    @property
    def fixable(self) -> bool:
        """Off by enough to correct."""
        return abs(self.error) >= SPEED_THRESHOLD


def agreed_speed(readings: list[SpeedReading]) -> float | None:
    """The speed every reading agrees on (their median, all within SPEED_AGREE of it), or None."""
    if not readings:
        return None
    speeds = [r.speed for r in readings]
    med = float(statistics.median(speeds))
    return med if all(abs(s - med) <= SPEED_AGREE * med for s in speeds) else None


def percent_off(r: SpeedReading) -> str:
    return f"{abs(r.error) * 100:.2f}%"


def signed_speed(s: float) -> str:
    """A speed as the switch says it: "+0.42%" (fast) or "−0.30%" (slow)."""
    e = (s - 1) * 100
    return f"{'+' if e >= 0 else '−'}{abs(e):.2f}%"


def turntable_warning(r: SpeedReading) -> str | None:
    """Things to check, for a reading off by enough to correct."""
    if not r.fixable:
        return None
    fast = r.error > 0
    return (f"The turntable ran {percent_off(r)} {'fast' if fast else 'slow'} at {r.rpm} rpm (measured from the locked "
            f"groove), so the tracks play {percent_off(r)} {'sharp and short' if fast else 'flat and long'}. Set the "
            "pitch control to zero, or the speed, before the next record; or turn on Turntable speed in "
            "Cleanup.")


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
