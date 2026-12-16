from __future__ import annotations

import asyncio
import logging
import math
import os
from pathlib import Path
from uuid import uuid4

from .audio import AudioStream
from .config import atomic_json

log = logging.getLogger(__name__)


class Session:
    def __init__(self, mixer, directory: Path, simulated=False, router=None, media=None):
        self.mixer = mixer
        self.journal = directory / "recovery.json"
        self.simulated = simulated
        self.owner = None
        self.snapshot = {}
        self.stream = None
        self.devices = (None, None)
        self.host_mic_enabled = True
        self.indicator = self.console_indicator
        self.router = router
        self.media = media
        self.paused_player = None
        self.current_media = None
        self.media_artwork = None
        self.muted_apps = set()
        self.route_baseline = {}
        self.route_changes = {}
        self.idle = asyncio.Event()
        self.idle.set()

    @property
    def active(self):
        return self.owner is not None

    def _save(self):
        atomic_json(
            self.journal,
            {
                "version": 1,
                "controls": list(self.snapshot.values()),
                "routes": list(self.route_changes.values()),
            },
        )

    def _remember(self, controls):
        for control in controls:
            if (
                control["id"] not in self.snapshot
                and control.get("pid")
                and any(
                    route.get("pid") == control["pid"]
                    and route.get("created") == control.get("created")
                    for route in self.route_changes.values()
                )
            ):
                previous = next(
                    (
                        item
                        for item in self.snapshot.values()
                        if item.get("pid") == control["pid"]
                        and item.get("created") == control.get("created")
                        and item.get("flow") == control.get("flow")
                    ),
                    None,
                )
                if previous:
                    control = dict(control, volume=previous["volume"], muted=previous["muted"])
            self.snapshot.setdefault(control["id"], control)
        self._save()

    @staticmethod
    def console_indicator(live):
        if os.name == "nt":
            import ctypes

            ctypes.windll.kernel32.SetConsoleTitleW(
                "Mintline Audio — LIVE MICROPHONE / SPEAKERS"
                if live
                else "Mintline Audio — ready, no active audio session"
            )

    def validate_devices(self, input_device, output_device):
        devices = self.mixer.audio_devices()
        for device, kind in [(input_device, "input"), (output_device, "output")]:
            if device is not None and (
                type(device) is not int
                or not any(item["id"] == device and item["kind"] == kind for item in devices)
            ):
                raise ValueError(f"Invalid {kind} device")

    def start(self, owner, input_device=None, output_device=None, *, host_mic_enabled=True):
        if self.active:
            raise ValueError("Another controller already has an active session")
        if self.journal.exists():
            raise ValueError("Audio recovery is pending; restart the host to retry restoration")
        self.validate_devices(input_device, output_device)
        if type(host_mic_enabled) is not bool:
            raise ValueError("Host microphone must be on or off")
        self.snapshot = {}
        self.route_changes = {}
        self.route_baseline = (
            {item["id"]: item for item in self.router.snapshot()} if self.router else {}
        )
        self._remember(self.mixer.controls())
        self.media_artwork = None
        self.owner = owner
        self.idle.clear()
        self.stream = AudioStream(self.simulated)
        try:
            self.indicator(True)
            self.stream.start(input_device, output_device, capture=host_mic_enabled)
            self.devices = (input_device, output_device)
            self.host_mic_enabled = host_mic_enabled
        except Exception:
            self.end()
            raise
        log.warning("LIVE AUDIO SESSION — authenticated controller connected; press Esc to stop")

    def switch_devices(self, input_device, output_device, *, host_mic_enabled):
        if not self.active:
            raise ValueError("Start a session before changing audio devices")
        self.validate_devices(input_device, output_device)
        if type(host_mic_enabled) is not bool:
            raise ValueError("Host microphone must be on or off")
        choices = (input_device, output_device)
        previous = self.devices
        previous_capture = self.host_mic_enabled
        if choices == previous and host_mic_enabled == previous_capture and None not in choices:
            return

        # The websocket sender keeps this queue. Discard old packets and reopen WASAPI
        # without dropping ownership, restoring mixer settings or stopping the phone mic.
        capture = self.stream.capture

        def reopen(devices, has_capture):
            self.stream = AudioStream(self.simulated)
            self.stream.capture = capture
            self.stream.start(*devices, capture=has_capture)
            self.devices = devices
            self.host_mic_enabled = has_capture

        try:
            self.stream.stop()
        except Exception:
            self.end()
            raise
        while not capture.empty():
            capture.get_nowait()
        try:
            reopen(choices, host_mic_enabled)
        except Exception:
            log.warning("Could not switch host audio devices", exc_info=True)
            try:
                reopen(previous, previous_capture)
            except Exception as error:
                self.end()
                raise RuntimeError("Could not reopen previous audio devices") from error
            raise ValueError(
                "Could not open that device. The previous devices are still in use."
            ) from None

    async def now_playing(self, owner):
        broadcast_owner = self.owner
        if self.media is None or (broadcast_owner is not None and broadcast_owner is not owner):
            return None
        try:
            async with asyncio.timeout(3):
                item = await self.media.now_playing()
        except (OSError, RuntimeError):
            item = None
        if self.owner is not broadcast_owner:
            return None
        self.current_media = None
        if item is None:
            self.media_artwork = None
            return None
        player, details, artwork = item
        identifier = None
        if broadcast_owner is owner:
            identifier = uuid4().hex
            self.current_media = (identifier, player)
        if artwork is None:
            self.media_artwork = None
        elif self.media_artwork is None or self.media_artwork[1:] != artwork:
            self.media_artwork = (uuid4().hex, *artwork)
        return dict(
            id=identifier, artwork=self.media_artwork[0] if self.media_artwork else None, **details
        )

    async def set_media_paused(self, owner, paused, *, selection=None):
        if not self.active or self.owner is not owner:
            raise ValueError("Start your own session before controlling media.")
        if selection is None and paused == (self.paused_player is not None):
            return False
        if self.media is None:
            raise ValueError("Media pause is unavailable on this host.")
        player = self.paused_player
        if selection is not None:
            if self.current_media is None or selection != self.current_media[0]:
                raise ValueError("The media player changed. Try the updated control.")
            player = self.current_media[1]
        try:
            async with asyncio.timeout(3):
                if paused:
                    if selection is None:
                        player = await self.media.pause(lambda: self.owner is owner)
                    else:
                        await self.media.pause_player(player)
                    if self.owner is owner:
                        self.paused_player = player
                    return True
                resumed = await self.media.resume(player)
                if self.owner is owner:
                    self.paused_player = None
                return resumed
        except TimeoutError as error:
            raise ValueError("Windows did not respond to the media request.") from error
        except (OSError, RuntimeError) as error:
            log.warning("Windows media control failed", exc_info=True)
            raise ValueError("Windows media controls are unavailable.") from error

    def control(self, command):
        if not self.active:
            raise ValueError("Start a session before changing audio")
        controls = self.mixer.controls()
        self._remember(controls)  # Include applications/devices created after session start.
        by_id = {item["id"]: item for item in controls}
        action = command.get("type")
        if action == "route":
            if not self.router:
                raise ValueError("Application routing is unavailable")
            app_id, flow, device_id = command.get("id"), command.get("flow"), command.get("device")
            if flow not in ("input", "output"):
                raise ValueError("Route flow must be input or output")
            if device_id is not None and not any(
                item["id"] == device_id and item["kind"] == flow for item in self.router.devices()
            ):
                raise ValueError("Invalid routing device")
            current = next((item for item in self.router.snapshot() if item["id"] == app_id), None)
            if current is None:
                raise ValueError("Application is no longer available")
            self.route_changes.setdefault(app_id, self.route_baseline.get(app_id, current))
            self._save()  # Must be durable before the first role is changed.
            self.router.set_route(app_id, flow, device_id)
        elif action == "set":
            control = by_id.get(command.get("id"))
            if control is None:
                raise ValueError("Audio control is no longer available")
            volume = command.get("volume", control["volume"])
            muted = command.get("muted", control["muted"])
            if (
                type(volume) not in (int, float)
                or not math.isfinite(volume)
                or not 0 <= volume <= 1
                or type(muted) is not bool
            ):
                raise ValueError("Volume must be 0–1 and muted must be boolean")
            self.mixer.set_control(control["id"], volume, muted)
            if "muted" in command:
                self.muted_apps.discard(control["id"])
        elif action == "mute_apps":
            muted = command.get("muted", True)
            if type(muted) is not bool:
                raise ValueError("Application mute must be on or off")
            for control in controls:
                key = control["id"]
                if control["kind"] != "app":
                    continue
                if muted and not control["muted"]:
                    self.mixer.set_control(key, control["volume"], True)
                    self.muted_apps.add(key)
                elif not muted and key in self.muted_apps:
                    if control["muted"]:
                        self.mixer.set_control(key, control["volume"], False)
                    self.muted_apps.discard(key)
            if not muted:
                self.muted_apps.clear()  # An application may have exited while muted.
        elif action == "mute_all":
            for control in controls:
                self.mixer.set_control(control["id"], control["volume"], True)
        else:
            raise ValueError("Unknown mixer command")

    def restore(self, controls, keep_mutes=False):
        errors = []
        try:
            available = {item["id"]: item for item in self.mixer.controls()}
        except Exception as error:
            return [f"Cannot enumerate audio for restoration: {error}"]
        for saved in controls:
            current = available.get(saved["id"])
            if current is None:
                if saved["kind"] == "app":
                    if hasattr(self.mixer, "restore_missing_app"):
                        try:
                            self.mixer.restore_missing_app(saved)
                        except Exception as error:
                            errors.append(f"{saved['name']}: {error}")
                    continue  # An exited application has no live session left to restore.
                errors.append(f"Device unavailable: {saved['name']}")
                continue
            try:
                muted = current["muted"] if keep_mutes else saved["muted"]
                self.mixer.set_control(saved["id"], saved["volume"], muted)
            except Exception as error:
                errors.append(f"{saved['name']}: {error}")
        return errors

    def restore_routes(self, routes):
        errors = []
        for saved in routes:
            try:
                if not self.router:
                    raise RuntimeError("Routing backend unavailable")
                self.router.restore(saved)
            except Exception as error:
                errors.append(str(error))
        return errors

    def end(self, keep_mutes=False):
        if not self.active:
            return []
        errors = []
        try:
            if self.stream:
                self.stream.stop()
        except Exception as error:
            errors.append(str(error))
        # Journal the final intended mute values before attempting restoration.
        # A crash during this step can safely retry the same operation on startup.
        if keep_mutes:
            try:
                current = {item["id"]: item for item in self.mixer.controls()}
                for key, saved in self.snapshot.items():
                    if key in current:
                        saved["muted"] = current[key]["muted"]
                    elif saved.get("pid"):
                        match = next(
                            (
                                item
                                for item in current.values()
                                if item.get("pid") == saved["pid"]
                                and item.get("created") == saved.get("created")
                                and item.get("flow") == saved.get("flow")
                            ),
                            None,
                        )
                        if match:
                            saved["muted"] = match["muted"]
                self._save()
            except Exception as error:
                errors.append(f"Cannot persist mute policy: {error}")
        errors.extend(self.restore_routes(list(self.route_changes.values())))
        errors.extend(self.restore(list(self.snapshot.values())))
        self.owner = None
        self.stream = None
        self.devices = (None, None)
        self.host_mic_enabled = True
        self.paused_player = None
        self.current_media = None
        self.media_artwork = None
        self.muted_apps.clear()
        self.idle.set()
        try:
            self.indicator(False)
        except Exception:
            log.exception("Could not update the local audio indicator")
        if not errors:
            self.journal.unlink(missing_ok=True)
        log.warning(
            "AUDIO SESSION ENDED — %s", "; ".join(errors) if errors else "settings restored"
        )
        return errors

    def recover(self):
        import json

        if not self.journal.exists():
            return []
        value = json.loads(self.journal.read_text(encoding="utf-8"))
        errors = self.restore_routes(value.get("routes", []))
        errors.extend(self.restore(value["controls"]))
        if not errors:
            self.journal.unlink()
        return errors
