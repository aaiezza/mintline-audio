"""Windows APIs are imported only on the Windows host, never by the web or test layers."""

from __future__ import annotations

import os


class WindowsMixer:
    def __init__(self):
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        self.utilities = AudioUtilities
        self.targets = {}
        self.endpoints = {}

    def controls(self):
        from pycaw.api.audiopolicy import IAudioSessionControl2
        from pycaw.utils import AudioSession

        targets = {}
        endpoints = {}
        controls = []
        # Enumerate both flows explicitly. GetAllSessions() alone only covers default speakers.
        for flow, kind in [(0, "output"), (1, "input")]:
            for device in self.utilities.GetAllDevices(data_flow=flow, device_state=1):
                endpoint = device.EndpointVolume
                key = f"{kind}:{device.id}"
                name = device.FriendlyName or key
                endpoints.setdefault((kind, name.casefold()), []).append(key)
                targets[key] = (endpoint, True)
                controls.append(
                    dict(
                        id=key,
                        name=name,
                        kind=kind,
                        volume=endpoint.GetMasterVolumeLevelScalar(),
                        muted=bool(endpoint.GetMute()),
                    )
                )
                enumerator = device.AudioSessionManager.GetSessionEnumerator()
                for index in range(enumerator.GetCount()):
                    session = AudioSession(
                        enumerator.GetSession(index).QueryInterface(IAudioSessionControl2)
                    )
                    if session.ProcessId == os.getpid() or session.State == 2:
                        continue  # Keep the bridge's own stream separate from application muting.
                    key = f"app:{device.id}:{session.InstanceIdentifier}"
                    volume = session.SimpleAudioVolume
                    process = session.Process
                    name = session.DisplayName or (process.name() if process else "System sounds")
                    created = process.create_time() if process else None
                    targets[key] = (volume, False)
                    controls.append(
                        dict(
                            id=key,
                            name=name,
                            kind="app",
                            device=device.FriendlyName,
                            endpointId=f"{kind}:{device.id}",
                            routeId=f"{session.ProcessId}:{created}"
                            if created is not None
                            else None,
                            flow=kind,
                            pid=session.ProcessId,
                            created=created,
                            volume=volume.GetMasterVolume(),
                            muted=bool(volume.GetMute()),
                        )
                    )
        self.targets = targets
        self.endpoints = endpoints
        return controls

    def set_control(self, control_id, volume, muted):
        if control_id not in self.targets:
            raise KeyError("This audio control is no longer available")
        target, endpoint = self.targets[control_id]
        if endpoint:
            target.SetMasterVolumeLevelScalar(volume, None)
        else:
            target.SetMasterVolume(volume, None)
        target.SetMute(int(muted), None)

    def restore_missing_app(self, saved):
        # Rerouting can recreate an application's session on a different endpoint.
        for current in self.controls():
            if (
                current["kind"] == "app"
                and current.get("pid") == saved.get("pid")
                and current.get("created") == saved.get("created")
                and current.get("flow") == saved.get("flow")
            ):
                self.set_control(current["id"], saved["volume"], saved["muted"])

    def audio_devices(self):
        import sounddevice as sd

        result = []
        apis = sd.query_hostapis()
        for index, device in enumerate(sd.query_devices()):
            api = apis[device["hostapi"]]
            if "WASAPI" not in api["name"]:
                continue
            for kind in ["input", "output"]:
                if device[f"max_{kind}_channels"]:
                    matches = self.endpoints.get((kind, device["name"].casefold()), [])
                    result.append(
                        dict(
                            id=index,
                            name=device["name"],
                            kind=kind,
                            default=index == api[f"default_{kind}_device"],
                            endpointId=matches[0] if len(matches) == 1 else None,
                        )
                    )
        return result
