"""The web app's macOS notifications, for when something happens and nobody's looking at the page.

Which ones go out is up to Settings › Notifications, asked each time one would (so a change needs no restart):
none with Show system notifications off, otherwise those switched on; and none at all when Leadertape was started
with --no-notify. The kinds, and what each is for:

- review: ID'ing tracks finished, the rip is ready to review.
- made: making the files finished.
- failed: ID'ing tracks or making the files stopped with an error (not when it was stopped on purpose).
- take_stopped: a recording stopped by itself because something went wrong (the interface went away, the Mac went
  to sleep, another app changed its sample rate, the disk is almost full, the recorder stopped unexpectedly): the record's still
  playing and nothing's recording it.
- take_end: a recording stopped by itself at the end of the record (Auto-stop recording when the record ends, in
  Settings).

They're shown by osascript, or, started by the Mac app (`leadertape serve --app`), handed to the app to show
(server/shell.py).
"""

import datetime as dt
from collections.abc import Callable

from .. import LeadertapeError, pipeline

KINDS = ("review", "made", "failed", "take_stopped", "take_end")
LONGEST = 200          # characters: a notification shows about two lines, and osascript wants a short string


Show = Callable[[str, str, str | None], None]       # (kind, text, rip)


class Notifier:
    def __init__(self, on: bool = True, wants: Callable[[str], bool] = lambda kind: True, show: Show | None = None) -> None:
        """`on`: false under --no-notify, when nothing is sent. `wants(kind)`: whether that kind is switched on
        (and notifications are, in Settings). `show(kind, text, rip)`: shows one; osascript unless given (the Mac
        app's shell gives its own)."""
        self.on, self.wants, self.show = on, wants, show or osascript

    def __call__(self, kind: str, text: str, rip: str | None = None) -> None:
        """Send `text`, about the rip `rip`, if notifications are on and this kind is wanted. A notification that
        can't be sent (no osascript: not a Mac) is let go; it mustn't fail what it was about."""
        assert kind in KINDS, kind
        if self.on and self.wants(kind):
            try:
                self.show(kind, text[:LONGEST], rip)
            except LeadertapeError:
                pass

    def test(self) -> str:
        """Settings' Send a test notification: sent whichever kinds are switched on, so it shows macOS lets them
        through (the caller checks notifications aren't off altogether). Returns what was sent."""
        text = "Leadertape notifications are working"
        self.show("test", text, None)
        return text


def osascript(kind: str, text: str, rip: str | None) -> None:
    send(text)


def send(text: str) -> None:
    try:
        pipeline.notify(text[:LONGEST])
    except OSError as e:
        raise LeadertapeError(f"The notification couldn't be sent: {e}") from None


def rip_name(title: str | None, created: str) -> str:
    """A rip's name, as the page gives it (`ripName` in activity.ts): "Artist – Album" once known, else when it
    was recorded (`created`: the rip's `recorded`, or when it was started for a take made here): "Recording, Today
    at 21:06", "Recording, Yesterday at 21:06", "Recording, 7 Dec at 21:06"."""
    if title:
        return title
    try:
        d = dt.datetime.fromisoformat(created)
    except ValueError:
        return "A recording"
    if d.tzinfo is not None:
        d = d.astimezone()                 # the Mac's time, as the page shows it
    days = (dt.date.today() - d.date()).days
    day = "Today" if days == 0 else "Yesterday" if days == 1 else f"{d.day} {d:%b}"
    return f"Recording, {day} at {d:%H:%M}"
