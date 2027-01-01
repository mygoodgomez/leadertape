"""The tracks a make has finished, kept as it goes, so one that's stopped (or fails, or is quit) can be gone on with
without making them again: each track's figures and what was said of it, which the report needs, and which files they
are, as they were left (the server's `written.json`, server/written.py). Thrown away once the make is done.

A finished track is used again only while nothing its files are made from has changed (`Plan.fingerprint`) and all of
its files are as the make left them."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from . import as_json
from .plan import MADE, Check, Item

if TYPE_CHECKING:
    import numpy as np
    from .destinations import Destinations

HEARD = "heard-*.npy"       # the audio kept with them, in the rip's folder


@dataclass
class Finished:
    """One track, as a make finished it."""
    made: dict = field(default_factory=dict)         # what it has from the make (plan.MADE), as a plan saves it
    checks: list[Check] = field(default_factory=list)        # what was raised while it was made
    clicks: int | None = None                        # repaired in it, as the page shows them
    counts: dict | None = None                       # what the cleaner counted in it (Cleaner.counted)
    at: float | None = None                          # where it starts in the recording (s), when its audio was kept...
    heard: str | None = None                         # ...in this file: as made, to measure what's left of its side's wow

    @classmethod
    def of(cls, it: Item, checks: list[Check], clicks: int | None, counts: dict | None) -> Finished:
        return cls({name: as_json.dump(getattr(it, name)) for name in MADE}, [replace(c) for c in checks], clicks, counts)

    def to(self, it: Item) -> None:
        """Give the track what it had from the make."""
        was = as_json.load(Item, {"title": it.title, "artist": it.artist, "album": it.album, "listed": it.listed, **self.made})
        for name in MADE:
            setattr(it, name, getattr(was, name))

    def to_dict(self) -> dict:
        return as_json.dump(self)

    @classmethod
    def from_dict(cls, d: dict) -> Finished:
        return as_json.load(cls, d)


class Kept:
    """The finished tracks of one make, by id: those it goes on from, and those it adds. `folder`: where their audio
    goes."""

    def __init__(self, folder: Path, tracks: dict[str, Finished] | None = None, destinations: Destinations | None = None):
        self.folder, self.tracks = folder, dict(tracks or {})
        self.destinations = destinations

    def add(self, it: Item, pos: int, one: Finished, heard: tuple[float, np.ndarray] | None = None) -> None:
        if heard is not None:
            import numpy as np
            one.at, one.heard = heard[0], HEARD.replace("*", f"{pos:02d}")
            np.save(self.folder / one.heard, heard[1])
        self.tracks[it.id] = one

    def heard(self, one: Finished) -> tuple[float, np.ndarray] | None:
        if one.heard is None:
            return None
        import numpy as np
        return one.at, np.load(self.folder / one.heard)

    def whole(self, one: Finished) -> bool:
        """Whether everything kept of it is still there."""
        return one.heard is None or (self.folder / one.heard).is_file()


def forget(folder: Path) -> None:
    """Remove the audio kept."""
    for f in folder.glob(HEARD):
        f.unlink(missing_ok=True)
