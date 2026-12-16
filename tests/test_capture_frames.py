import math
import struct
from array import array

import pytest

from audio_bridge.audio import FRAMES, PACKET_BYTES, CaptureFrames


@pytest.mark.parametrize("rate", [16000, 44100, 48000, 96000])
def test_device_rate_and_irregular_callbacks_preserve_tone(rate):
    capture = CaptureFrames(rate)
    samples = [0.5 * math.sin(2 * math.pi * 440 * i / rate) for i in range(rate)]
    packets = []
    for i in range(0, rate, 257):
        packets.extend(capture.packets(array("f", samples[i : i + 257]).tobytes()))
    assert len(packets) == 50
    assert all(len(packet) == PACKET_BYTES for packet in packets)
    output = struct.unpack("<48000h", b"".join(packets))
    assert 438 <= sum(a <= 0 < b for a, b in zip(output[:-1], output[1:], strict=True)) <= 441
    assert 12800 <= max(output) <= 13110


def test_capture_retains_headroom_and_handles_invalid_samples():
    capture = CaptureFrames(48000)
    data = array("f", [float("nan"), float("inf"), 1.0, -2.0] * (FRAMES // 4))
    (packet,) = capture.packets(data.tobytes())
    assert struct.unpack_from("<4h", packet) == (0, 0, 26214, -26214)
    assert capture.near_clip == FRAMES // 2
