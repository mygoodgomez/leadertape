"""Whether an audio device is still there, asked of macOS's Core Audio directly.

PortAudio isn't told when the device it's recording from goes away (unplugged, or a virtual device switched
off), and Core Audio can carry its input on from the Mac's default input instead, as if nothing happened: a take
would go on recording the room through the Mac's microphone. So the recorder finds its device here by name (as
PortAudio names it) and keeps asking whether it's still there, and at what sample rate: a device has one at a time,
shared by every app using it, and one of them (a DAW) can change it under the take.

The monitor (`monitor_worker`) asks here too: whether an input is a microphone (`microphone`), which it never
plays, and which output the Mac plays to now (`default_output`, as Control Centre's Sound menu has it), so it
moves with it.

Elsewhere than macOS, or if Core Audio can't be reached, devices can't be found (`find` gives None), and the
recorder goes by whether audio keeps coming.
"""

import ctypes
import ctypes.util
from ctypes import byref, c_double, c_uint32, c_void_p, sizeof

SYSTEM = 1                  # kAudioObjectSystemObject
UTF8 = 0x08000100           # kCFStringEncodingUTF8


def _code(s: str) -> int:
    return int.from_bytes(s.encode(), "big")


class _Address(ctypes.Structure):     # AudioObjectPropertyAddress
    _fields_ = [("selector", c_uint32), ("scope", c_uint32), ("element", c_uint32)]


def _address(selector: str) -> _Address:
    return _Address(_code(selector), _code("glob"), 0)


def _libraries():
    ca_path, cf_path = ctypes.util.find_library("CoreAudio"), ctypes.util.find_library("CoreFoundation")
    if not ca_path or not cf_path:
        return None
    ca, cf = ctypes.CDLL(ca_path), ctypes.CDLL(cf_path)
    ca.AudioObjectGetPropertyDataSize.argtypes = [c_uint32, ctypes.POINTER(_Address), c_uint32, c_void_p,
                                                  ctypes.POINTER(c_uint32)]
    ca.AudioObjectGetPropertyData.argtypes = [c_uint32, ctypes.POINTER(_Address), c_uint32, c_void_p,
                                              ctypes.POINTER(c_uint32), c_void_p]
    cf.CFStringGetCString.argtypes = [c_void_p, ctypes.c_char_p, ctypes.c_long, c_uint32]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFRelease.argtypes = [c_void_p]
    return ca, cf


try:
    _LIBS = _libraries()
except OSError:
    _LIBS = None


def devices() -> list[int]:
    """The ids of the devices there are now."""
    if not _LIBS:
        return []
    ca, _ = _LIBS
    a, size = _address("dev#"), c_uint32()
    if ca.AudioObjectGetPropertyDataSize(SYSTEM, byref(a), 0, None, byref(size)):
        return []
    ids = (c_uint32 * (size.value // 4))()
    if ca.AudioObjectGetPropertyData(SYSTEM, byref(a), 0, None, byref(size), ids):
        return []
    return list(ids[: size.value // 4])


def name(device: int) -> str | None:
    return _string(device, "lnam")


def maker(device: int) -> str | None:
    """Who made the device, as Core Audio has it ("Apple Inc.", "Universal Audio, Inc."), or None."""
    return _string(device, "lmak") if _LIBS else None


def _string(device: int, selector: str) -> str | None:
    ca, cf = _LIBS
    ref, size = c_void_p(), c_uint32(sizeof(c_void_p))
    if ca.AudioObjectGetPropertyData(device, byref(_address(selector)), 0, None, byref(size), byref(ref)) or not ref:
        return None
    buf = ctypes.create_string_buffer(1024)
    ok = cf.CFStringGetCString(ref, buf, len(buf), UTF8)
    cf.CFRelease(ref)
    return buf.value.decode() if ok else None


def find(device_name: str) -> int | None:
    """The id of the device of that name, as PortAudio names it, if Core Audio can be asked and it's there."""
    return next((d for d in devices() if name(d) == device_name), None)


def present(device: int) -> bool:
    """Whether the device is still there and working."""
    if device not in devices():
        return False
    ca, _ = _LIBS
    alive, size = c_uint32(), c_uint32(4)
    if ca.AudioObjectGetPropertyData(device, byref(_address("livn")), 0, None, byref(size), byref(alive)):
        return False
    return bool(alive.value)


def rate(device: int) -> int | None:
    """The sample rate the device is at now (Audio MIDI Setup's Format), or None if it can't be asked."""
    if not _LIBS:
        return None
    ca, _ = _LIBS
    value, size = c_double(), c_uint32(sizeof(c_double))
    if ca.AudioObjectGetPropertyData(device, byref(_address("nsrt")), 0, None, byref(size), byref(value)):
        return None
    return round(value.value) or None


def _code_of(value: int) -> str:
    return value.to_bytes(4, "big").decode("latin-1")


def transport(device: int) -> str | None:
    """How the device is connected, as Core Audio's four letters: "bltn" (the Mac's own), "usb ", "thun"
    (Thunderbolt), "blue" (Bluetooth), "virt" (virtual) and so on. None if it can't be asked."""
    if not _LIBS:
        return None
    ca, _ = _LIBS
    value, size = c_uint32(), c_uint32(4)
    if ca.AudioObjectGetPropertyData(device, byref(_address("tran")), 0, None, byref(size), byref(value)):
        return None
    return _code_of(value.value)


# Connected so that an input is a microphone: the Mac's own, an iPhone's (Continuity, wired or not), Bluetooth.
MICROPHONE_TRANSPORTS = {"bltn", "ccwd", "ccwl", "blue", "blea"}


def microphone(device: int) -> bool:
    """Whether an input is a microphone, which the monitor never plays: the Mac's own, an iPhone's, Bluetooth
    headphones', or any other of Apple's (a Studio Display's, over USB): Apple makes no audio interface or turntable,
    so an input of its making is a microphone. An aggregate or virtual device (Audio MIDI Setup's own say they're
    Apple's) isn't. A USB webcam's microphone isn't told apart: a USB turntable's input can say it's a microphone too."""
    kind = transport(device)
    if kind in MICROPHONE_TRANSPORTS:
        return True
    return kind not in (None, "grup", "virt") and maker(device) == "Apple Inc."


def default_output() -> int | None:
    """The id of the output the Mac plays to now (kAudioHardwarePropertyDefaultOutputDevice), or None: none, or
    Core Audio can't be asked."""
    if not _LIBS:
        return None
    ca, _ = _LIBS
    value, size = c_uint32(), c_uint32(4)
    if ca.AudioObjectGetPropertyData(SYSTEM, byref(_address("dOut")), 0, None, byref(size), byref(value)):
        return None
    return value.value or None
