"""The web app's macOS notifications, for when something happens and nobody's looking at the page.

Which ones go out is up to Settings › Notifications, asked each time one would (so a change needs no restart):
none with Show system notifications off, otherwise those switched on; and none at all when vinylrip was started
with --no-notify. The kinds, and what each is for:

- review: Find tracks finished, the rip is ready to review.
- made: Make files finished.
- failed: Find tracks or Make files stopped with an error (not when it was stopped on purpose).
- take_stopped: a take stopped by itself because something went wrong (the input went away, the disk is almost
  full, the recorder stopped unexpectedly): the record's still playing and nothing's recording it.
- take_end: a take stopped by itself at the end of the record (Stop by itself when the record ends).
"""

import datetime as dt
from collections.abc import Callable

from .. import VinylripError, pipeline

KINDS = ("review", "made", "failed", "take_stopped", "take_end")
LONGEST = 200          # characters: a notification shows about two lines, and osascript wants a short string


class Notifier:
    def __init__(self, on: bool = True, wants: Callable[[str], bool] = lambda kind: True) -> None:
        """`on`: false under --no-notify, when nothing is sent. `wants(kind)`: whether that kind is switched on
        (and notifications are, in Settings)."""
        self.on, self.wants = on, wants

    def __call__(self, kind: str, text: str) -> None:
        """Send `text`, if notifications are on and this kind is wanted. A notification that can't be sent (no
        osascript: not a Mac) is let go; it mustn't fail what it was about."""
        assert kind in KINDS, kind
        if self.on and self.wants(kind):
            try:
                send(text)
            except VinylripError:
                pass

    def test(self) -> str:
        """Settings' Send a test notification: sent whichever kinds are switched on, so it shows macOS lets them
        through (the caller checks notifications aren't off altogether). Returns what was sent."""
        text = "vinylrip notifications are working"
        send(text)
        return text


def send(text: str) -> None:
    try:
        pipeline.notify(text[:LONGEST])
    except OSError as e:
        raise VinylripError(f"The notification couldn't be sent: {e}") from None


def rip_name(title: str | None, created: str) -> str:
    """A rip's name, as the page gives it (`ripName` in activity.ts): "Artist – Album" once known, else when it
    was started."""
    if title:
        return title
    try:
        d = dt.datetime.fromisoformat(created)
    except ValueError:
        return "A rip"
    return f"Rip of {d.day} {d:%b}, {d:%H:%M}"
