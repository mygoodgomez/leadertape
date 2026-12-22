"""Finding audio devices in Core Audio by the names PortAudio gives them, and asking whether they're there."""

import json
import subprocess
import sys

import pytest

from leadertape.capture import coreaudio

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Core Audio is macOS's")


def test_portaudio_inputs_are_found_by_name():
    r = subprocess.run([sys.executable, "-m", "leadertape.capture.record_worker", "--devices"], capture_output=True,
                       text=True)
    inputs = json.loads(r.stdout)
    if not isinstance(inputs, list) or not inputs:
        pytest.skip("no audio inputs on this Mac")
    for d in inputs:
        found = coreaudio.find(d["name"])
        assert found is not None, d["name"]
        assert coreaudio.present(found)


def test_a_device_thats_gone_isnt_present():
    assert coreaudio.find("TEST no such device") is None
    gone = max(coreaudio.devices(), default=0) + 1000
    assert not coreaudio.present(gone)


def test_an_inputs_rate_is_one_it_can_record_at():
    r = subprocess.run([sys.executable, "-m", "leadertape.capture.record_worker", "--devices"], capture_output=True,
                       text=True)
    inputs = json.loads(r.stdout)
    if not isinstance(inputs, list) or not inputs:
        pytest.skip("no audio inputs on this Mac")
    for d in inputs:
        assert coreaudio.rate(coreaudio.find(d["name"])) == d["default_rate"], d["name"]


def test_a_device_thats_gone_has_no_rate():
    assert coreaudio.rate(max(coreaudio.devices(), default=0) + 1000) is None


def test_how_each_device_is_connected_can_be_asked():
    """Its transport type and who made it, which say whether it's a microphone the monitor never plays (the Mac's own
    is "bltn"). Asked, not opened."""
    for d in coreaudio.devices():
        kind = coreaudio.transport(d)
        assert kind is None or len(kind) == 4, (coreaudio.name(d), kind)
        if kind == "bltn":
            assert coreaudio.microphone(d)
    assert coreaudio.transport(max(coreaudio.devices(), default=0) + 1000) is None


def test_a_microphone_is_told_by_how_its_connected_and_who_made_it(monkeypatch):
    """The Mac's own, an iPhone's, Bluetooth headphones', and any other of Apple's (a Studio Display's, over USB) are
    microphones; an interface isn't, and nor is an aggregate or virtual device, though Audio MIDI Setup's say Apple."""
    devices = {1: ("bltn", "Apple Inc."), 2: ("usb ", "Apple Inc."), 3: ("ccwd", "Apple Inc."), 4: ("blue", "Sony"),
               5: ("pci ", "Universal Audio, Inc."), 6: ("usb ", "Burr-Brown from TI"), 7: ("grup", "Apple Inc."),
               8: ("virt", "Apple Inc."), 9: (None, None)}
    monkeypatch.setattr(coreaudio, "transport", lambda d: devices[d][0])
    monkeypatch.setattr(coreaudio, "maker", lambda d: devices[d][1])
    assert [d for d in devices if coreaudio.microphone(d)] == [1, 2, 3, 4]


def test_the_macs_current_output_is_one_of_its_devices():
    out = coreaudio.default_output()
    assert out is None or out in coreaudio.devices()
