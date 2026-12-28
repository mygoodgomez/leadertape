"""A day and a time in words, written the way the Mac's region writes them, as the page does (`when` in format.ts): "Today,
6:40 PM" in the United States, "Today, 18:40" in Germany. A notification names a rip by when it was recorded, and it's the
name the page gives it, so the two have to be written the same.

macOS writes them, from the region alone. A Mac set to 24-hour time against its region's way still gets its region's: a web
page isn't told of that setting, and so the page writes it so."""

import ctypes
import ctypes.util
import datetime as dt
import functools
from ctypes import c_bool, c_char_p, c_double, c_long, c_uint32, c_ulong, c_void_p

UTF8 = 0x08000100
SINCE_2001 = 978_307_200            # Core Foundation counts seconds from 2001, in UTC
TIME, DAY, DAY_AND_YEAR = "jmm", "MMMd", "yMMMd"     # what to write, not in what order: the region says that

_CALLS = {
    "CFRelease": (None, c_void_p),
    "CFStringCreateWithCString": (c_void_p, c_void_p, c_char_p, c_uint32),
    "CFStringGetCString": (c_bool, c_void_p, c_char_p, c_long, c_uint32),
    "CFLocaleCopyCurrent": (c_void_p,),
    "CFLocaleGetIdentifier": (c_void_p, c_void_p),
    "CFLocaleCreate": (c_void_p, c_void_p, c_void_p),
    "CFDateFormatterCreate": (c_void_p, c_void_p, c_void_p, c_long, c_long),
    "CFDateFormatterSetFormat": (None, c_void_p, c_void_p),
    "CFDateFormatterCreateDateFormatFromTemplate": (c_void_p, c_void_p, c_void_p, c_ulong, c_void_p),
    "CFDateFormatterCreateStringWithAbsoluteTime": (c_void_p, c_void_p, c_void_p, c_double),
}


@functools.cache
def _core_foundation() -> ctypes.CDLL | None:
    path = ctypes.util.find_library("CoreFoundation")
    if not path:
        return None                                  # not a Mac
    cf = ctypes.CDLL(path)
    for name, (result, *takes) in _CALLS.items():
        call = getattr(cf, name)
        call.restype, call.argtypes = result, takes
    return cf


def _text(cf: ctypes.CDLL, string: int) -> str:
    buffer = ctypes.create_string_buffer(400)
    return buffer.value.decode() if cf.CFStringGetCString(string, buffer, len(buffer), UTF8) else ""


def region() -> str | None:
    """The Mac's region, as macOS names it: "en_US". None on a computer that isn't a Mac."""
    cf = _core_foundation()
    if not cf:
        return None
    locale = cf.CFLocaleCopyCurrent()
    try:
        return _text(cf, cf.CFLocaleGetIdentifier(locale))
    finally:
        cf.CFRelease(locale)


def written(d: dt.datetime, template: str) -> str | None:
    """`d` as the Mac's region writes a TIME, a DAY or a DAY_AND_YEAR. None where macOS can't say."""
    cf, name = _core_foundation(), region()
    if not cf or not name:
        return None
    made: list[int] = []

    def keep(ref: int | None) -> int:                # each is this function's to let go of
        if not ref:
            raise LookupError
        made.append(ref)
        return ref
    try:
        locale = keep(cf.CFLocaleCreate(None, keep(cf.CFStringCreateWithCString(None, name.encode(), UTF8))))
        want = keep(cf.CFStringCreateWithCString(None, template.encode(), UTF8))
        writer = keep(cf.CFDateFormatterCreate(None, locale, 0, 0))
        cf.CFDateFormatterSetFormat(writer, keep(cf.CFDateFormatterCreateDateFormatFromTemplate(None, want, 0, locale)))
        text = _text(cf, keep(cf.CFDateFormatterCreateStringWithAbsoluteTime(None, writer, d.timestamp() - SINCE_2001)))
        # (macOS puts a narrow no-break space before "PM", and a web page an ordinary one.)
        return text.replace("\u202f", " ") or None
    except LookupError:
        return None
    finally:
        for ref in reversed(made):
            cf.CFRelease(ref)


def when(d: dt.datetime) -> str:
    """When `d` was, with its time, as the page's `when(iso, true)`: "Today, 6:40 PM", "Yesterday, 6:40 PM", "Dec 7,
    6:40 PM", and with the year if it isn't this one."""
    time = written(d, TIME) or f"{d:%H:%M}"
    today = dt.date.today()
    days = (today - d.date()).days
    if days in (0, 1):
        return f"{'Yesterday' if days else 'Today'}, {time}"
    if d.year == today.year:
        return f"{written(d, DAY) or f'{d.day} {d:%b}'}, {time}"
    return f"{written(d, DAY_AND_YEAR) or f'{d.day} {d:%b %Y}'}, {time}"
