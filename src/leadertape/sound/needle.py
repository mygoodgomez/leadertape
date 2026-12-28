"""The needle's drops while a record's recorded, and which side of it each is on: the one rule, for the files as for the
Recording page (`sideNow` in web/src/sides.ts is the same; tests/fixtures/sides.json holds the two to that).

A needle dropped is on the next side only once the side before it was over: it had reached its run-out, or it had played
for `PLAYED_S`. Lifted sooner and put back, it's on the same side still.
"""

from dataclasses import dataclass, field

PLAYED_S = 5 * 60       # (s) of music on a side, and the needle dropped again is on the next


@dataclass
class Drop:
    """The needle dropped, and what's played since, until it's dropped again (s, take time)."""
    at: float
    starts: list[float] = field(default_factory=list)      # when the music started: the first, and after each gap in it
    until: float | None = None      # when there was last music
    ended: bool = False             # the needle's in the run-out, or was when it was lifted


def sides(drops: list[Drop]) -> list[list[Drop]]:
    """The drops with music, side by side. One with none (it missed the edge, or was only tried) is on no side."""
    out: list[list[Drop]] = [[]]
    for d in drops:
        if out[-1] and over(out[-1]):
            out.append([])
        out[-1].append(d)
    heard = [[d for d in on if d.starts and d.until is not None] for on in out]
    return [on for on in heard if on]


def over(on: list[Drop]) -> bool:
    """Whether a side is, going by the drops on it."""
    return on[-1].ended or sum(d.until - d.starts[0] for d in on if d.starts and d.until is not None) >= PLAYED_S


def letter(n: int) -> str:
    """What side `n` (0 for the first) of a record is called."""
    return chr(ord("A") + n % 26)
