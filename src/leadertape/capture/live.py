"""What the recorder makes of a take while it records: the meters, what's happening at the turntable, and what
to put right, said while the part of the record it's about is playing.

A take is fed in as it's recorded (`Take.add`). It's scanned as `levels.scan` scans a file (`levels.Scanner`),
so its scan is ready when it stops, and the advice comes from the same measures and thresholds as **Things to
check** afterwards (`levels`, `rig`): the two can't disagree.

**What's happening** is told from the level of what's heard, every 100 ms: the 10 ms levels' median, above the
turntable's rumble, on a mono copy at about 8 kHz, so a click doesn't count. The take starts with the needle up,
so its first second is the audio interface's own noise (`floor`: the quietest second so far). The needle is
down while the level is well above that; the quietest steady second with it down is the groove's noise
(`groove`: hiss is steady, music mostly isn't), and music is well above that. A record's surface noise often
wavers by more than 3 dB within a second, with crackle and dips, so a second is steady when the middle half of
its 100 ms levels is within `STEADY_DB`. Each side has its own noise: after a needle drop the first steady second
is the groove's, louder or not than the last side's, which is kept until then. Some music is steady too (a held
chord, compressed dance music), so once there's been music, a steady second is only the groove's noise if it's
far under the loudest second so far (`GROOVE_UNDER_DB`). Neither noise is ever as loud as music (`FLOOR_MAX_DB`,
`GROOVE_MAX_DB`): a take that starts in the music, or with digital silence (a digital source, such as another
app's audio), has its music counted as music, and the silence as nothing playing. Hum as loud as the groove's noise makes
the needle up and the groove sound alike: then gaps read as the needle up, but music is still told apart. A sound counts as music once it's lasted `CONFIRM_S`: a needle drop's thump, the arm
settling or the needle lift (`track_edges.TURNTABLE_MAX`) is shorter. The silence before the needle drops, the lead-in
groove and the gap while the record is flipped are never music, so they never make the recording "too quiet".
**Playing** holds a moment after the music dips (`BETWEEN_HOLD_S`), so a fade doesn't flicker to Between tracks.
After the music, 20 s of nothing but the groove's noise is the **Run-out** (`RUN_OUT_S`), and so is a locked
groove, whenever it's heard (`_locked_groove`).

Advice only comes once the take so far shows the problem clearly (see `Take.check`), and is one line that's
updated in place. It stays until it's dismissed, except what's about the recording overall (too quiet, no
signal), which goes away if the take later shows otherwise, and what's only about now (the run-out, the needle
up a long time), which goes once that's over.

**What the page makes the sides from** (`drops`, `Drop`): each time the needle's dropped, when the music started after
it and after each gap since, when it last played, and whether the needle's got to the run-out. Which side that is, which
track, and how long is left need the release info, so the page works those out (web/src/sides.ts).

**Auto-stop** (`stop_at_end`): the take stops by itself once there's been no music for `stop_after_s` since the
music ended, with the needle left in the run-out groove or lifted. Music starting again (the record flipped)
carries it on; a locked groove's click isn't music, as a click doesn't count.
"""

from collections import deque
from dataclasses import asdict, dataclass

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.signal import butter, sosfilt

from .. import macos
from ..inputs import format_length
from ..sound import audio, levels, track_edges
from . import rig
from .take import STOP_AFTER_S

METER_S = 0.05              # (s) the meters' frames
BLOCK_S = 0.1               # (s) what's happening is decided this often
ANALYSIS_SR = audio.ANALYSIS_SR
UP_GAP_DB = 10.0            # the needle is down when the level is this far above the interface's own noise
FLOOR_MAX_DB = -50.0        # the interface's own noise is never louder than this: until it's heard, louder is the needle down
GROOVE_MAX_DB = -40.0       # nor the groove's
MUSIC_DB = 12.0             # music is this far above the groove's quietest second
STEADY_DB = 3.0             # a second whose 100 ms levels' middle half is within this is steady: groove noise can be,
                            # music mostly isn't (the top and bottom quarters, left out, are its crackle and dips)
GROOVE_UNDER_DB = 2 * MUSIC_DB    # once there's been music, the groove's noise is at least this under its loudest second
LEAD_IN_MAX_S = 60.0        # (s) a "lead-in" longer than this, never far under anything, was steady music taken for it
CONFIRM_S = track_edges.TURNTABLE_MAX   # (s) a sound that lasts this long is music, not the turntable
DIP_S = track_edges.DIP_LOUD      # (s) the music dipping under its threshold for less than this carries on
DOWN_S = 0.3                # (s) above the interface's noise this long: the needle's down
UP_S = 1.0                  # (s) back down to it this long: the needle's up
PLAYING_S = 0.5             # (s) music this long shows as Playing (it only counts as music once confirmed)
BETWEEN_HOLD_S = 2.0        # (s) Playing still shows this long after the music dips (a fade in or out wavers)
CHECK_S = 2.0               # (s) the advice is looked at again this often
HOLD_S = 0.5                # (s) and Check level's peak hold
HUM_EVERY_S = 6.0           # (s) and hum this often
HUM_KEEP_S = 120.0          # (s) of each kind of non-music (needle up, groove noise) kept to look for hum in
NO_SIGNAL_S = 10.0          # (s) every sample exactly 0 this long after Record: no signal
SILENT_S = 2.0              # (s) every sample exactly 0 this long after there's been signal: the input's gone silent
QUIET_AFTER_S = 120.0       # (s) of music, or the first track change, before saying it's too quiet
DEAD_AFTER_S = 10.0         # (s) of music before saying a channel is dead
POLARITY_AFTER_S = 30.0     # (s) of music with bass before saying a channel is the wrong way round
BALANCE_AFTER_S = 180.0     # (s) of music before saying the channels are unbalanced...
BALANCE_PIECE_S = 30.0      # ...one quieter than the other in every piece this long
BASS_PRESENT_DB = 40.0      # a 100 ms bin has bass when its bass is no more than this under the music's peak
AIM_DB = -11.0              # the middle of levels.TARGET, what gain advice aims the loudest parts at
LOW_DB = -16.0              # the bottom of levels.TARGET: Check level says to turn the gain up under it
TARGET_TOP_DB = -6.0        # the top of levels.TARGET: where music should peak, for hum before there's music
RUN_OUT_S = 20.0            # (s) of only groove noise after music: the side has finished
NEEDLE_UP_SAY_S = 120.0     # (s) of only the interface's noise after music: said, in case the record's done
REVOLUTIONS = {"33⅓": 60 / (100 / 3), "45": 60 / 45}   # (s) a revolution: a locked groove clicks once a turn
LOCKED_TURNS = 6            # a click at the same point of this many turns in a row is a locked groove...
LOCKED_CORRELATION = 0.5    # ...when the clicks' envelope correlates this well a turn apart
LOCKED_SPIKE = 8.0          # each turn's click is this many times the envelope's median
LOCKED_CAP = 50.0           # the envelope's taken no higher than this many times it, so one loud pop can't carry or
                            # spoil the correlation (a locked groove's clicks were 10–70 times it on the records tried)
LOCKED_JITTER_S = 0.02      # (s) and comes within this of the same point each turn
LOCKED_BEAT = 0.5           # a half, third or quarter turn apart, less than this much as well: once a turn, not a beat
LOW_DISK_S = 30 * 60        # (s) less recording time than this left on the disk is said

RESTART, FIX, INFO = "restart", "fix", "info"     # start the side again; fix before the next record; just so


def _correlation(x: np.ndarray, lag: int) -> float:
    """How alike `x` is to itself `lag` samples on (Pearson's r)."""
    a, b = x[:-lag] - x[:-lag].mean(), x[lag:] - x[lag:].mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def db(x: float, digits: int = 0) -> str:
    """A level as the page writes it, with a true minus sign."""
    t = f"{x:.{digits}f}"
    return t.replace("-", "−") if float(t) != 0 else t.lstrip("-")


def no_signal(microphone: "macos.Place | None") -> str:
    """What's said when every sample is silent. On a Mac, with where macOS lets the app that started Leadertape record
    (`microphone`: System Settings' Microphone, in its words for this Mac's macOS); elsewhere, without."""
    said = "No signal: every sample is silent. The wrong interface or inputs may be chosen, or muted"
    if microphone is None:
        return said + "."
    return (said + ", or macOS hasn't let Leadertape record audio: allow the app that started leadertape serve "
            f"(Terminal, say) under {microphone.words}, then start Leadertape again.")


@dataclass
class Message:
    id: str                 # its kind: one message of each
    level: str              # RESTART, FIX or INFO
    text: str
    at: float               # (s, take time) when it first came
    title: str = ""         # of a RESTART, what's wrong and what to do about it, short enough to read from the turntable
    fix: str = ""


@dataclass
class Drop:
    """The needle dropped, and what's played since, until it's dropped again (s, take time)."""
    at: float
    starts: list[float]     # when the music started: the first, and after each gap (Between tracks) in it
    until: float | None     # when there was last music
    ended: bool             # the needle's in the run-out, or was when it was lifted


class Take:
    def __init__(self, rate: int, channels: int, *, check: bool = False, stop_at_end: bool = False,
                 stop_after_s: float = STOP_AFTER_S) -> None:
        """`check`: checking the level before recording (nothing is said but how to set the gain).
        `stop_at_end`: stop by itself once the music's been over `stop_after_s`, the needle in the run-out groove
        or up (see `_ended`)."""
        self.rate, self.channels, self.check_only, self.stop_at_end = rate, channels, check, stop_at_end
        self.stop_after_s = stop_after_s
        self.scanner = levels.Scanner(rate, channels)
        self.samples = 0
        self.signal = False                   # any sample not exactly 0
        # Meters: each channel's peak, and whether it reached the top, per METER_S.
        self.tick = max(int(round(METER_S * rate)), 1)
        self.meter_rest = np.zeros((0, channels), np.float32)
        self.meters: list[tuple[list[float], list[bool]]] = []
        # The mono copy at about 8 kHz: an integer fraction of the rate, low-passed first.
        self.q = max(int(round(rate / ANALYSIS_SR)), 1)
        self.sr = rate / self.q
        self.alias = butter(8, 0.45 * self.sr, "lowpass", fs=rate, output="sos")
        # Each of the first two channels, not their sum: with one wired the wrong way round, the sum cancels.
        self.pair = min(channels, 2)
        self.alias_zi = np.zeros((self.alias.shape[0], 2, self.pair))
        self.phase = 0                        # where the next kept sample is in what comes
        self.block = int(self.sr * BLOCK_S)
        self.frame = self.block // 10
        self.dt = self.block / self.sr        # a block's length (s): BLOCK_S, or within a sample of it
        filters = {"hp": butter(4, track_edges.RUMBLE_HZ, "highpass", fs=self.sr, output="sos"),
                   "click": butter(4, 1000.0, "highpass", fs=self.sr, output="sos"),
                   "bass": butter(2, levels.BASS_HZ, "bandpass", fs=self.sr, output="sos"),
                   "treble": butter(4, (2000.0, min(3500.0, 0.45 * self.sr)), "bandpass", fs=self.sr, output="sos")}
        self.filters = {k: (s, np.zeros((s.shape[0], 2, self.pair))) for k, s in filters.items()}
        self.pending = np.zeros((0, self.pair), np.float32)   # the copy short of a whole block
        # What's happening, per block.
        self.blocks = 0
        self.levels: deque[float] = deque(maxlen=10)    # the last second's, dB (-inf for digital silence)
        fps = 10 / self.dt
        self.envelope: deque[float] = deque(maxlen=int(max(REVOLUTIONS.values()) * (LOCKED_TURNS + 1) * fps) + 1)
        # (the 10 ms peaks above 1 kHz, for a locked groove's clicks)
        self.floor: float | None = None
        self.groove: float | None = None
        self.loudest: float | None = None     # the loudest second with the needle down
        self.groove_doubted = False           # a groove level was steady music: from then on, it must be far under
        self.side_groove = False              # `groove` was heard since the needle last dropped: until it is, the
                                              # last side's is kept, and the first steady second replaces it
        self.needle_up = True
        self.dropped = False                  # the needle's been down
        self.down_since = 0.0
        self.run = 0                          # blocks the raw label has differed from needle_up's
        self.music_open: int | None = None    # the block the music now playing started at
        self.music_last = -1                  # the last block that was music
        self.spans: list[tuple[float, float]] = []    # confirmed music (s, take time); the last can be open
        self.open_confirmed = False
        self.side_music = False               # music since the needle last dropped
        self.drops: list[Drop] = []
        self.music_ended: float | None = None
        self.locked = False                   # a locked groove's been heard since the music ended
        self.up_since = 0.0
        self.bass_power = 0.0                 # in the music: 40–200 Hz, and 2–3.5 kHz
        self.treble_power = 0.0
        self.quiet_runs: dict[str, list[np.ndarray]] = {"up": [], "groove": []}   # for hum
        self.current_run: tuple[str, list[np.ndarray]] | None = None
        self.state = "waiting"
        # Advice.
        self.messages: dict[str, Message] = {}
        self.dismissed: set[str] = set()
        self.overflows: list[float] = []
        self.disk_left: float | None = None   # (s) recording time left on the disk
        self.next_check = CHECK_S
        self.next_hum = HUM_EVERY_S
        self.hum_found: tuple | None = None
        self.peak_hold: float | None = None   # (dBFS) the loudest click-proof peak, for Check level
        self.hold_from = 0                    # the 10 ms frame the hold was last reset at
        self.should_stop = False
        self.changed = True                   # the messages or the state changed since `take_changes`

    # --- feeding it ----------------------------------------------------------------------------------

    @property
    def seconds(self) -> float:
        return self.samples / self.rate

    def add(self, x: np.ndarray) -> None:
        """Sample frames (n, channels), float32: what's being written to the file (see wavfile.quantise)."""
        if not len(x):
            return
        self.scanner.add(x)
        self.samples += len(x)
        if not self.signal and np.any(x):
            self.signal = True
        self._meter(x)
        self._analysis(x)
        if self.seconds >= self.next_check:
            self.next_check += HOLD_S if self.check_only else CHECK_S
            self.check()

    def overflow(self) -> None:
        """The audio driver said it missed audio (its input overflow flag) just before what comes next."""
        self.overflows.append(self.seconds)
        self._dropouts()

    def disk(self, seconds_left: float) -> None:
        self.disk_left = seconds_left
        if seconds_left < LOW_DISK_S:
            self._say("disk", INFO, f"There's only about {max(seconds_left // 60, 0):.0f} minutes of recording time "
                                    "left on the disk; it stops before the disk is full, keeping what's recorded.")

    def dismiss(self, mid: str) -> None:
        if self.messages.pop(mid, None) is not None:
            self.dismissed.add(mid)
            self.changed = True

    def reset_hold(self) -> None:
        self.peak_hold = None
        self.hold_from = len(self.scanner.peaks.view())

    def take_meters(self) -> list[tuple[list[float], list[bool]]]:
        out, self.meters = self.meters, []
        return out

    def take_changes(self) -> bool:
        out, self.changed = self.changed, False
        return out

    def message_list(self) -> list[dict]:
        order = {RESTART: 0, FIX: 1, INFO: 2}
        return [asdict(m) for m in sorted(self.messages.values(), key=lambda m: (order[m.level], m.at))]

    # --- the meters --------------------------------------------------------------------------------

    def _meter(self, x: np.ndarray) -> None:
        y = np.concatenate([self.meter_rest, x]) if len(self.meter_rest) else x
        n = len(y) // self.tick
        if n:
            a = np.abs(y[: n * self.tick]).reshape(n, self.tick, self.channels).max(axis=1)
            for row in a:
                self.meters.append(([float(v) for v in row], [bool(v >= 1 - levels.TOP) for v in row]))
        self.meter_rest = y[n * self.tick:]

    # --- what's happening --------------------------------------------------------------------------

    def _analysis(self, x: np.ndarray) -> None:
        y, self.alias_zi = sosfilt(self.alias, x[:, :self.pair].astype(np.float64), axis=0, zi=self.alias_zi)
        kept = y[self.phase::self.q].astype(np.float32)
        self.phase = (self.phase - len(y)) % self.q
        buf = np.concatenate([self.pending, kept])
        n = len(buf) // self.block
        for i in range(n):
            self._block(buf[i * self.block:(i + 1) * self.block])
        self.pending = buf[n * self.block:]

    def _filter(self, name: str, x: np.ndarray) -> np.ndarray:
        sos, zi = self.filters[name]
        y, zi = sosfilt(sos, x.astype(np.float64), axis=0, zi=zi)
        self.filters[name] = (sos, zi)
        return y

    def _block(self, raw: np.ndarray) -> None:
        i = self.blocks
        self.blocks += 1
        t = i * self.dt
        hp = self._filter("hp", raw)
        frames = (hp[: self.frame * 10].reshape(10, -1) ** 2).mean(axis=1)
        p = float(np.median(frames))
        level = 10 * np.log10(p) if p > 0 else -np.inf
        self.levels.append(level)
        clicks = np.abs(self._filter("click", raw)[: self.frame * 10]).reshape(10, -1).max(axis=1)
        self.envelope.extend(float(c) for c in clicks)
        bass = self._filter("bass", raw)
        treble = self._filter("treble", raw)

        # The interface's own noise, and the groove's: the quietest second, and the quietest with the needle down.
        if i >= 9:
            window = np.array(self.levels)
            if np.all(np.isfinite(window)):
                med = float(np.median(window))
                if med < FLOOR_MAX_DB and (self.floor is None or med < self.floor):
                    self.floor = med
                down = bool(np.all(window >= self._up_threshold()))
                if down and (self.loudest is None or med > self.loudest):
                    self.loudest = med
                # Before any music it's the lead-in's; after, a steady second near the music's level is the music.
                far_under = self.loudest is not None and self.loudest - med >= GROOVE_UNDER_DB
                if down and med < GROOVE_MAX_DB and self._steady(window) and \
                        (self.groove is None or med < self.groove or not self.side_groove) and \
                        (far_under or not (self.spans or self.groove_doubted)):
                    self.groove, self.side_groove = med, True
                    if not self.open_confirmed:          # what was taken for music by the old level is judged again
                        self.music_open = None
        if self.groove is not None and not self.spans and not self.needle_up and \
                t - self.down_since > LEAD_IN_MAX_S and self.loudest - self.groove < GROOVE_UNDER_DB:
            self.groove, self.groove_doubted, self.music_open = None, True, None
        label = self._label(level)

        # The needle: up or down, with a little patience either way.
        if (label == "up") == self.needle_up:
            self.run = 0
        else:
            self.run += 1
            if self.needle_up and self.run * self.dt >= DOWN_S:
                self.needle_up, self.run = False, 0
                self.dropped, self.side_music, self.music_ended, self.locked = True, False, None, False
                self.side_groove = False          # another side (or record) has its own noise
                self.down_since = t - DOWN_S
                self.drops.append(Drop(max(self.down_since, 0.0), [], None, False))
            elif not self.needle_up and self.run * self.dt >= UP_S:
                self.needle_up, self.run = True, 0
                self.up_since = t - UP_S

        # Music: a run of music blocks, with short dips bridged, that's lasted CONFIRM_S.
        if label == "music":
            if self.music_open is None:
                self.music_open = i
            self.music_last = i
        elif self.music_open is not None and (i - self.music_last) * self.dt > DIP_S:
            self._end_music()
        if self.music_open is not None:
            length = (self.music_last + 1 - self.music_open) * self.dt
            if not self.open_confirmed and length >= CONFIRM_S:
                self.open_confirmed = True
                self.spans.append((self.music_open * self.dt, (self.music_last + 1) * self.dt))
                self.side_music = True
                self._started(self.spans[-1][0])
            elif self.open_confirmed:
                self.spans[-1] = (self.spans[-1][0], (self.music_last + 1) * self.dt)
            if self.open_confirmed and self.drops:
                self.drops[-1].until = self.spans[-1][1]
        if self.open_confirmed and label == "music":
            self.bass_power += float(np.mean(bass ** 2))
            self.treble_power += float(np.mean(treble ** 2))

        # Kept for hum: the needle up, and groove noise (lead-in, gaps), each a run of blocks of one kind.
        kind = "up" if label == "up" else "groove" if label == "groove" and self.music_open is None else None
        if self.current_run and self.current_run[0] != kind:
            self._keep_run()
        if kind:
            if not self.current_run:
                self.current_run = (kind, [])
            self.current_run[1].append(raw.mean(axis=1))     # hum is the same on both
            if len(self.current_run[1]) * self.dt >= HUM_KEEP_S / 4:
                self._keep_run()

        self._set_state(self._state(t))
        if self.stop_at_end and not self.check_only and not self.should_stop:
            ended = self._ended()
            if ended is not None and t + self.dt - ended >= self.stop_after_s:
                self.should_stop = True

    @staticmethod
    def _steady(window: np.ndarray) -> bool:
        """A second of 100 ms levels is steady (see STEADY_DB)."""
        q1, q3 = np.percentile(window, [25, 75])
        return q3 - q1 <= STEADY_DB

    def _up_threshold(self) -> float:
        if self.floor is None:
            return FLOOR_MAX_DB
        if self.groove is not None and self.groove - self.floor > 2 * UP_GAP_DB:
            return (self.floor + self.groove) / 2
        return self.floor + UP_GAP_DB

    def _label(self, level: float) -> str:
        if level < self._up_threshold():
            return "up"
        # Until there's been a steady second with the needle down (none, when hum as loud as the groove's noise
        # makes the lead-in sound like the needle up), music is as far above the needle-down threshold.
        base = self.groove if self.groove is not None else self._up_threshold()
        return "music" if level >= base + MUSIC_DB else "groove"

    def _end_music(self) -> None:
        if self.open_confirmed:
            self.music_ended = (self.music_last + 1) * self.dt
            self.locked = False
        self.music_open, self.open_confirmed = None, False

    def _started(self, at: float) -> None:
        """Music has started (or carried on, after a dip too short to be a gap)."""
        if not self.drops:                    # playing before the needle was heard to drop
            self.drops.append(Drop(at, [], None, False))
        drop = self.drops[-1]
        if drop.until is None or at - drop.until >= BETWEEN_HOLD_S:
            drop.starts.append(at)
        drop.ended = False                    # what sounded like the run-out was a quiet passage

    def _keep_run(self) -> None:
        kind, blocks = self.current_run
        self.current_run = None
        runs = self.quiet_runs[kind]
        runs.append(np.concatenate(blocks))
        while sum(len(r) for r in runs) > HUM_KEEP_S * self.sr and len(runs) > 1:
            runs.pop(0)

    def _state(self, t: float) -> str:
        if self.needle_up:
            return "needle_up" if self.dropped else "waiting"
        # Playing soon after it starts, once the groove's level is known; before that, once it's surely music.
        shown = PLAYING_S if self.groove is not None else CONFIRM_S
        if self.music_open is not None and (self.music_last + 1 - self.music_open) * self.dt >= shown:
            return "playing"
        if self.state == "playing" and t + self.dt - (self.music_last + 1) * self.dt < BETWEEN_HOLD_S:
            return "playing"
        if not self.side_music or self.music_ended is None:
            return "lead_in"
        # A locked groove tells it before RUN_OUT_S, and is listened for after it too, as it can start late.
        if not self.locked and self._locked_groove():
            self.locked = True
        if self.locked or t - self.music_ended >= RUN_OUT_S:
            if self.drops:
                self.drops[-1].ended = True
            return "run_out"
        return "between"

    def _ended(self) -> float | None:
        """When the record ended, as far as auto-stop goes (s, take time): when the music did, while the needle
        sits in the groove after it or has been lifted since. None while there's music, before any, and from a
        needle drop on (the record flipped) until music has played and ended again. A needle dropped and lifted
        again with no music in between: from the lift."""
        if not self.spans or self.state not in ("between", "run_out", "needle_up"):
            return None
        if self.music_ended is not None:
            return self.music_ended
        return self.up_since if self.state == "needle_up" else None

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.changed = True
            for mid in ("run_out", "needle_up"):          # what's only about now goes once it's over
                if mid != state:
                    self.messages.pop(mid, None)
                    self.dismissed.discard(mid)
        # Said only when there's something to do: the needle going round a locked groove, with auto-stop off. Groove
        # noise alone says nothing (a quiet passage can be taken for it), nor does anything with auto-stop on: it's
        # only waiting to stop by itself.
        if state == "run_out" and self.locked and not self.check_only and not self.stop_at_end:
            self._say("run_out", INFO, "The needle's going round the locked groove at the end of the side. Flip it "
                                       "and the recording carries on, or press “Stop”.")

    def _locked_groove(self) -> bool:
        """A click at the same point of each of the last LOCKED_TURNS turns, at either speed, in what's been heard
        since the music ended, and only once a turn. Two loud sounds that happen to fall a turn apart aren't
        enough (every turn needs its click), nor is a quiet passage's beat (it repeats within the turn too). A
        quiet passage with a sound once a bar, and a bar as long as a turn, could still be taken for one: that's
        why it takes LOCKED_TURNS turns, longer than any passage under the music's level lasted on the records
        tried."""
        fps = 1 / (self.dt / 10)
        since = int((self.blocks * self.dt - self.music_ended) * fps)
        n = min(since, len(self.envelope))
        if n < min(REVOLUTIONS.values()) * LOCKED_TURNS * fps:
            return False
        e = np.array(self.envelope)[-n:]
        med = float(np.median(e))
        if med <= 0:
            return False
        capped = np.minimum(e, LOCKED_CAP * med)
        jitter = int(round(LOCKED_JITTER_S * fps))
        for turn in REVOLUTIONS.values():
            for lag in range(int(turn * 0.98 * fps), int(turn * 1.02 * fps) + 1):
                if lag * LOCKED_TURNS > n:
                    continue
                c = _correlation(capped, lag)
                if c < LOCKED_CORRELATION:
                    continue
                turns = e[n - lag * LOCKED_TURNS:].reshape(LOCKED_TURNS, lag)
                if maximum_filter1d(turns, 2 * jitter + 1, axis=1, mode="wrap").min(axis=0).max() < LOCKED_SPIKE * med:
                    continue
                beat = max(_correlation(capped, round(lag / m) + k) for m in (2, 3, 4) for k in (-1, 0, 1))
                if beat < LOCKED_BEAT * c:
                    return True
        return False

    # --- advice --------------------------------------------------------------------------------------

    def _say(self, mid: str, level: str, text: str, *, title: str = "", fix: str = "") -> None:
        if mid in self.dismissed:
            return
        old = self.messages.get(mid)
        if old is None:
            self.messages[mid] = Message(mid, level, text, round(self.seconds, 1), title, fix)
            self.changed = True
        elif old.text != text:
            old.text, old.title, old.fix = text, title, fix
            self.changed = True

    def _unsay(self, mid: str) -> None:
        if self.messages.pop(mid, None) is not None:
            self.changed = True

    def music_seconds(self) -> float:
        return sum(b - a for a, b in self.spans)

    def check(self) -> None:
        """Look at everything again (every CHECK_S of the take)."""
        lv = self.scanner.result(final=False)
        if self.check_only:
            self._hold(lv)
            return
        t = self.seconds
        playing = self.state == "playing"
        if t >= NO_SIGNAL_S and not self.signal:
            said = no_signal(macos.place("microphone"))
            title, _, fix = said.partition(". ")
            self._say("no_signal", RESTART, said, title=title + ".", fix=fix)
        elif self.signal:
            self._unsay("no_signal")
        # Gone silent: a live input always has some noise, so a run of exact zeros is the interface unplugged,
        # switched off or muted (or, if it doesn't stop sending, the recorder stops by itself: record_worker).
        zeros = self.scanner.zeros
        if self.signal and zeros.open is not None and self.scanner.done - zeros.open >= SILENT_S * self.rate:
            at = format_length(zeros.open / self.rate)
            self._say("silent", RESTART,
                      f"The interface went silent at {at}: every sample since is 0. "
                      "Check the interface is plugged in, on and not muted, then start the side again.",
                      title=f"The interface went silent at {at}.",
                      fix="Check it's plugged in, on and not muted, then start this side again.")

        spans = self.spans
        music = self.music_seconds()
        peaks = [p for a, b in spans if (p := lv.music_peak_db(a, b)) is not None]
        loudest = max(peaks, default=None)

        # Clipping, in the music only: a needle drop that clips isn't music. Loud but not clipped is fine.
        overs = [o for o in lv.overs if any(a - BLOCK_S <= o < b + BLOCK_S for a, b in spans)]
        if overs and (playing or "clipping" in self.messages):
            down = max(round((lv.ceiling_db or 0.0) - AIM_DB), 3)
            n = len(overs)
            times = "once" if n == 1 else f"{n:,} times"
            self._say("clipping", RESTART,
                      f"Clipped {times}, first at {format_length(overs[0])}. Turn the "
                      f"gain down by about {down} dB and start the side again: clipping can't be undone.",
                      title=f"Too loud: it clipped {times}.",
                      fix=f"Turn the gain down about {down} dB, then start this side again.")

        # Too quiet: only on the music, once there's enough of it to go by.
        changes = len(spans) - 1
        depth_quiet = levels.QUIET_DB[24]
        if loudest is not None and (music >= QUIET_AFTER_S or changes >= 1):
            if loudest < depth_quiet and (playing or "quiet" in self.messages):
                up = round(AIM_DB - loudest)
                text = (f"Too quiet: so far the music peaks at {db(loudest)} dBFS. Turn the gain up by about {up} dB, "
                        f"so the loudest parts peak {levels.TARGET}.")
                if loudest < levels.VERY_QUIET_DB and self.bass_power < self.treble_power:
                    text += (" This quiet, and with so little bass against the treble, the turntable may be plugged in "
                             "without a phono preamp.")
                self._say("quiet", FIX, text)
            elif loudest >= depth_quiet:
                self._unsay("quiet")

        if self.channels >= 2 and spans:
            self._channels(lv, spans, music, loudest, playing)
        if t >= self.next_hum:
            self.next_hum += HUM_EVERY_S
            self._hum(loudest, playing)
        if self.state == "needle_up" and spans and t - self.up_since >= NEEDLE_UP_SAY_S:
            self._say("needle_up", INFO, f"The needle's been up for {format_length(t - self.up_since)} since the "
                                         "music. Press Stop if the record's done.")

    def _dropouts(self) -> None:
        n = len(self.overflows)
        times = "once" if n == 1 else f"{n:,} times"
        self._say("dropouts", RESTART,
                  f"The computer missed audio {times}, first at "
                  f"{format_length(self.overflows[0])}. Close other apps and start the side again; the recorder "
                  "already uses a large buffer.",
                  title=f"The computer missed audio {times}.", fix="Close other apps, then start this side again.")

    def _channels(self, lv: levels.Levels, spans, music: float, loudest: float | None, playing: bool) -> None:
        frames = np.concatenate([np.arange(*lv.frames(a, b).indices(len(lv.power))) for a, b in spans])
        if not len(frames):
            return
        p = lv.power[frames, :2].astype(np.float64)
        left, right = p.mean(axis=0)
        if music >= DEAD_AFTER_S and max(left, right) > 0:
            diff = levels.to_db(np.sqrt(left)) - levels.to_db(np.sqrt(right))
            quiet, loud = ("right", "left") if diff > 0 else ("left", "right")
            if abs(diff) >= rig.DEAD_DB and (playing or "dead" in self.messages):
                self._say("dead", RESTART, f"The {quiet} channel is next to silent, {abs(diff):.0f} dB under the "
                                           f"{loud}. Check its cable and the cartridge's leads, and start the side again.",
                          title=f"The {quiet} channel is next to silent.",
                          fix="Check its cable and the cartridge's leads, then start this side again.")
                return
        # The wrong way round: the channels' bass cancelling, over enough music with bass in it.
        if len(lv.bass) and loudest is not None:
            bins = np.zeros(len(lv.bass), bool)
            for a, b in spans:
                bins[max(int(a / levels.BASS_BIN), 0):int(b / levels.BASS_BIN)] = True
            per_bin = self.scanner.bass.rate * levels.BASS_BIN
            rms = np.sqrt((lv.bass[:, 0] + lv.bass[:, 1]) / 2 / per_bin)
            with_bass = bins & (20 * np.log10(np.maximum(rms, 1e-12)) >= loudest - BASS_PRESENT_DB)
            if with_bass.sum() * levels.BASS_BIN >= POLARITY_AFTER_S:
                ll, rr, lr = lv.bass[with_bass].sum(axis=0)
                c = lr / np.sqrt(ll * rr) if ll > 0 and rr > 0 else 0.0
                if c <= rig.POLARITY and (playing or "polarity" in self.messages):
                    self._say("polarity", FIX, "One channel is wired the wrong way round, so the bass cancels and it "
                                               "sounds hollow. Before the next record, put each of the cartridge's four "
                                               "leads on the pin of its own colour.")
        # Unbalanced: one channel quieter in every piece of the music, over a few minutes of it.
        if music >= BALANCE_AFTER_S:
            n = int(BALANCE_PIECE_S * lv.fps)
            diffs = []
            for k in range(len(frames) // n):
                l, r = p[k * n:(k + 1) * n].mean(axis=0)
                if l > 0 and r > 0:
                    diffs.append(10 * np.log10(l / r))
            if diffs and (all(d >= rig.BALANCE_DB for d in diffs) or all(d <= -rig.BALANCE_DB for d in diffs)) and \
                    (playing or "balance" in self.messages):
                d = float(np.mean(diffs))
                quiet, loud = ("right", "left") if d > 0 else ("left", "right")
                self._say("balance", FIX, f"The {quiet} channel is {abs(d):.1f} dB quieter than the {loud} throughout. "
                                          "Before the next record, set the interface's two input gains the same.")

    def _hum(self, loudest: float | None, playing: bool) -> None:
        if playing and "hum" not in self.messages:
            return                                    # said while what it's about is heard: between the music
        found, needle_up = None, False
        for kind in ("up", "groove"):
            runs = list(self.quiet_runs[kind])
            if self.current_run and self.current_run[0] == kind:
                runs.append(np.concatenate(self.current_run[1]))
            if not runs:
                continue
            x = np.concatenate(runs)
            edges = np.cumsum([0] + [len(r) for r in runs]) / self.sr
            found = rig.hum(x, list(zip(edges[:-1], edges[1:])), loudest if loudest is not None else TARGET_TOP_DB,
                            sr=self.sr)
            if found:
                needle_up = kind == "up"
                break
        if not found:
            return
        mains, harmonics, under = found
        where = "the music's peaks" if loudest is not None else "where the music should peak"
        text = (f"Mains hum at {mains:.0f} Hz, {under:.0f} dB under {where}. Connect the turntable's ground wire to "
                "the preamp's ground post, or move audio cables away from power leads.")
        if needle_up:
            text += " It's there with the needle up, so it's the setup, not the record."
        self._say("hum", FIX, text)

    def _hold(self, lv: levels.Levels) -> None:
        """Check level: the loudest click-proof peak since the hold was reset, and how to set the gain for it."""
        x = lv.frame_peak[self.hold_from:]
        if len(x) < levels.CLICK_FRAMES:
            return
        hold = levels.to_db(float(median_filter(x, levels.CLICK_FRAMES, mode="nearest").max()))
        if self.peak_hold is None or hold > self.peak_hold:
            self.peak_hold = hold
            self.changed = True

    def gain_advice(self) -> str | None:
        """Check level's advice for the loudest peak held: down only if it clipped (loud is fine), up if it's
        too quiet. Both since the hold was last reset ("Measure again"): a clip before it isn't counted."""
        if self.peak_hold is None:
            return None
        since = self.hold_from * self.scanner.hop / self.rate         # (s) where the hold was reset
        clipped = bool((self.scanner.overs()[0] >= since).any())
        if clipped:
            return (f"It clipped: turn the input gain down by about {round(-AIM_DB)} dB, and play the loudest part "
                    "again.")
        p = self.peak_hold
        if p < -60:
            return "Nothing loud enough yet: play the loudest part of the record."
        if p < LOW_DB:
            return f"Too quiet. Turn the interface's gain up about {max(round(AIM_DB - p), 1)} dB."
        return "The level's right."

    def sides(self) -> dict:
        """What the page makes the sides from: each needle drop, and whether the needle's going round a locked groove."""
        return {"drops": [{"at": round(d.at, 1), "starts": [round(s, 1) for s in d.starts],
                           "until": None if d.until is None else round(d.until, 1), "ended": d.ended} for d in self.drops],
                "locked": self.locked}

    def summary(self) -> dict:
        return {"state": self.state, "seconds": round(self.seconds, 2), "music_seconds": round(self.music_seconds(), 1),
                "dropouts": len(self.overflows), "peak_hold": None if self.peak_hold is None else round(self.peak_hold, 1),
                "gain_advice": self.gain_advice() if self.check_only else None}
