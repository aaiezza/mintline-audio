"""48 kHz mono signed PCM16, with bounded queues in both directions."""

from __future__ import annotations

import asyncio
import logging
import math
import queue
from array import array

RATE = 48000
FRAMES = 960  # 20 ms
PACKET_BYTES = FRAMES * 2
log = logging.getLogger(__name__)


class CaptureFrames:
    """Convert device-rate float samples into contiguous 20 ms PCM packets."""

    def __init__(self, input_rate):
        if input_rate < 1:
            raise ValueError("The Windows microphone reported an invalid sample rate")
        self.input_rate = input_rate
        self.phase = 0
        self.previous = 0.0
        self.pending = array("h")
        self.samples = 0
        self.near_clip = 0

    def packets(self, data):
        for sample in memoryview(data).cast("f"):
            if not math.isfinite(sample):
                sample = 0.0
            self.samples += 1
            self.near_clip += abs(sample) >= 0.995
            self.phase += RATE
            while self.phase >= self.input_rate:
                self.phase -= self.input_rate
                fraction = 1 - self.phase / RATE
                value = self.previous + (sample - self.previous) * fraction
                # Leave headroom on the phone. Windows input gain still controls upstream clipping.
                self.pending.append(round(max(-1, min(1, value)) * 26214))
                if len(self.pending) == FRAMES:
                    yield self.pending.tobytes()  # The Windows host uses little-endian PCM.
                    self.pending = array("h")
            self.previous = sample


class AudioStream:
    def __init__(self, simulated=False):
        self.simulated = simulated
        self.capture = asyncio.Queue(maxsize=6)
        self.playback = queue.Queue(maxsize=6)
        self.streams = []
        self.running = False
        self.pending = b""
        self.capture_frames = None

    def start(self, input_device=None, output_device=None, *, capture=True):
        self.loop = asyncio.get_running_loop()
        self.running = True
        if self.simulated:
            self.simulated_capture = capture
            return
        import sounddevice as sd

        # Resolve defaults from WASAPI, rather than PortAudio's possibly different MME defaults.
        api = next(api for api in sd.query_hostapis() if "WASAPI" in api["name"])
        input_device = api["default_input_device"] if input_device is None else input_device
        output_device = api["default_output_device"] if output_device is None else output_device
        if output_device < 0 or (capture and input_device < 0):
            raise ValueError("The selected Windows audio device is unavailable")
        try:
            if capture:
                microphone_info = sd.query_devices(input_device)
                input_rate = round(microphone_info["default_samplerate"])
                self.capture_frames = CaptureFrames(input_rate)
                log.info("Microphone capture: %s, %s Hz", microphone_info["name"], input_rate)
                self.streams.append(
                    sd.RawInputStream(
                        samplerate=input_rate,
                        channels=1,
                        dtype="float32",
                        blocksize=0,
                        device=input_device,
                        extra_settings=sd.WasapiSettings(auto_convert=True),
                        callback=self._input,
                        finished_callback=self._finished,
                    )
                )
            speakers = sd.RawOutputStream(
                samplerate=RATE,
                channels=1,
                dtype="int16",
                blocksize=FRAMES,
                device=output_device,
                extra_settings=sd.WasapiSettings(auto_convert=True),
                callback=self._output,
                finished_callback=self._finished,
            )
            self.streams.append(speakers)
            for stream in self.streams:
                stream.start()
        except Exception:
            self.stop()
            raise

    def _enqueue_capture(self, data):
        if not self.running:
            return
        if self.capture.full():
            self.capture.get_nowait()
        self.capture.put_nowait(data)

    def _input(self, data, frames, timing, status):
        if self.running:
            for packet in self.capture_frames.packets(data):
                self.loop.call_soon_threadsafe(self._enqueue_capture, packet)

    def _finished(self):
        if self.running:
            self.loop.call_soon_threadsafe(self._enqueue_capture, None)

    def _output(self, output, frames, timing, status):
        needed = len(output)
        while len(self.pending) < needed:
            try:
                self.pending += self.playback.get_nowait()
            except queue.Empty:
                break
        output[:] = (self.pending[:needed] + bytes(needed))[:needed]
        self.pending = self.pending[needed:]

    def receive(self, packet: bytes):
        if len(packet) != PACKET_BYTES:
            raise ValueError(f"Expected {PACKET_BYTES} bytes of PCM per packet")
        if self.simulated:
            if self.simulated_capture:
                self._enqueue_capture(packet)  # Explicit demo loopback.
        else:
            if self.playback.full():
                try:
                    self.playback.get_nowait()
                except queue.Empty:
                    pass  # The audio callback may have drained it since full() was checked.
            self.playback.put_nowait(packet)

    def stop(self):
        self.running = False
        errors = []
        for stream in self.streams:
            try:
                stream.close()
            except Exception as error:
                errors.append(str(error))
        self.streams.clear()
        capture = self.capture_frames
        if capture and capture.samples and capture.near_clip / capture.samples > 0.01:
            log.warning(
                "Microphone is near clipping on %.1f%% of samples. Check Windows input gain.",
                100 * capture.near_clip / capture.samples,
            )
        self.capture_frames = None
        if errors:
            raise RuntimeError("Failed to close an audio stream: " + "; ".join(errors))
