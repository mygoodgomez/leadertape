"""Finding audio devices in Core Audio by the names PortAudio gives them, and asking whether they're there."""

import json
import subprocess
import sys

import pytest

from leadertape import coreaudio

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Core Audio is macOS's")


def test_portaudio_inputs_are_found_by_name():
    r = subprocess.run([sys.executable, "-m", "leadertape.record_worker", "--devices"], capture_output=True, text=True)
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
    r = subprocess.run([sys.executable, "-m", "leadertape.record_worker", "--devices"], capture_output=True, text=True)
    inputs = json.loads(r.stdout)
    if not isinstance(inputs, list) or not inputs:
        pytest.skip("no audio inputs on this Mac")
    for d in inputs:
        assert coreaudio.rate(coreaudio.find(d["name"])) == d["default_rate"], d["name"]


def test_a_device_thats_gone_has_no_rate():
    assert coreaudio.rate(max(coreaudio.devices(), default=0) + 1000) is None


def test_how_each_device_is_connected_can_be_asked():
    """Its transport type: the monitor never plays the Mac's own microphone ("bltn"). Asked, not opened."""
    for d in coreaudio.devices():
        kind = coreaudio.transport(d)
        assert kind is None or len(kind) == 4, (coreaudio.name(d), kind)
        assert coreaudio.builtin(d) == (kind == "bltn")
    assert coreaudio.transport(max(coreaudio.devices(), default=0) + 1000) is None


def test_the_macs_current_output_is_one_of_its_devices():
    out = coreaudio.default_output()
    assert out is None or out in coreaudio.devices()
