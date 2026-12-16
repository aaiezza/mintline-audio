from __future__ import annotations

from typing import Protocol


class Mixer(Protocol):
    """Stable control IDs let transports and future hubs stay independent of COM."""

    def controls(self) -> list[dict]: ...

    def set_control(self, control_id: str, volume: float, muted: bool) -> None: ...

    def audio_devices(self) -> list[dict]: ...


class SimulatedMixer:
    def __init__(self):
        self.values = {
            "output:demo": dict(
                id="output:demo", name="Demo speakers", kind="output", volume=0.65, muted=False
            ),
            "input:demo": dict(
                id="input:demo", name="Demo microphone", kind="input", volume=0.8, muted=False
            ),
            "output:headphones": dict(
                id="output:headphones",
                name="Demo headphones",
                kind="output",
                volume=0.5,
                muted=False,
            ),
            "app:demo": dict(
                id="app:demo",
                name="Demo music app",
                kind="app",
                volume=0.4,
                muted=False,
                endpointId="output:demo",
                routeId="demo-app",
            ),
        }

    def controls(self):
        return [dict(value) for value in self.values.values()]

    def set_control(self, control_id, volume, muted):
        self.values[control_id].update(volume=volume, muted=muted)

    def audio_devices(self):
        return [
            dict(id=0, name="Demo microphone", kind="input", default=True, endpointId="input:demo"),
            dict(id=1, name="Demo speakers", kind="output", default=True, endpointId="output:demo"),
            dict(id=2, name="Demo headphones", kind="output", endpointId="output:headphones"),
            dict(id=3, name="Demo USB microphone", kind="input"),
        ]
