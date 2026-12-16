"""Read and control the Windows media session independently of mixer controls."""

import asyncio
from contextlib import closing

MAX_ARTWORK_BYTES = 512 * 1024


def artwork_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class WindowsMedia:
    def __init__(self):
        # PyWinRT resolves IAsyncOperation return types through this projection.
        import winrt.windows.foundation  # noqa: F401
        import winrt.windows.foundation.collections  # noqa: F401
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus,
        )
        from winrt.windows.storage.streams import Buffer, InputStreamOptions

        self.request_manager = GlobalSystemMediaTransportControlsSessionManager.request_async
        self.playing = GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
        self.paused = GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED
        self.buffer = Buffer
        self.read_options = InputStreamOptions.NONE

    async def read_artwork(self, thumbnail):
        if thumbnail is None:
            return None
        try:
            async with asyncio.timeout(0.75):
                with closing(await thumbnail.open_read_async()) as stream:
                    size = stream.size
                    if not 0 < size <= MAX_ARTWORK_BYTES:
                        return None
                    data = bytes(
                        await stream.read_async(self.buffer(size), size, self.read_options)
                    )
        except (OSError, RuntimeError, ValueError, TypeError, BufferError):
            return None
        if len(data) == size and (content_type := artwork_type(data)):
            return content_type, data
        return None

    def select_player(self, manager):
        current = manager.get_current_session()
        if current is not None:
            info = current.get_playback_info()
            if info is not None and info.playback_status in (self.playing, self.paused):
                return current, info
        paused = None
        for player in manager.get_sessions() or ():
            info = player.get_playback_info()
            if info is not None and info.playback_status == self.playing:
                return player, info
            if paused is None and info is not None and info.playback_status == self.paused:
                paused = player, info
        return paused

    async def now_playing(self):
        selection = self.select_player(await self.request_manager())
        if selection is None:
            return None
        player, info = selection
        # Metadata and artwork are optional for a controllable player.
        try:
            async with asyncio.timeout(1):
                properties = await player.try_get_media_properties_async()
        except (OSError, RuntimeError):
            properties = None
        playing = info.playback_status == self.playing
        controls = info.controls
        details = dict(
            title=(properties.title or "")[:256] if properties else "",
            artist=(properties.artist or "")[:128] if properties else "",
            playing=playing,
            canToggle=bool(
                controls and (controls.is_pause_enabled if playing else controls.is_play_enabled)
            ),
        )
        artwork = await self.read_artwork(properties.thumbnail) if properties else None
        return player, details, artwork

    async def pause(self, still_owned):
        manager = await self.request_manager()
        if not still_owned():
            raise ValueError("The broadcast ended before the pause request could be sent.")
        selection = self.select_player(manager)
        if selection is None:
            raise ValueError("Windows has no current media player to pause.")
        player, _ = selection
        await self.pause_player(player)
        return player

    async def pause_player(self, player):
        info = player.get_playback_info()
        if info is None or info.playback_status != self.playing:
            raise ValueError("The current Windows media player is not playing.")
        if not info.controls or not info.controls.is_pause_enabled:
            raise ValueError("The current media player does not allow Windows to pause it.")
        if not await player.try_pause_async():
            raise ValueError("The current media player declined the pause request.")
        return True

    async def resume(self, player):
        info = player.get_playback_info()
        if info is None or info.playback_status != self.paused:
            return False
        if not info.controls or not info.controls.is_play_enabled:
            raise ValueError("The paused media player does not allow Windows to resume it.")
        if not await player.try_play_async():
            raise ValueError("The paused media player declined the resume request.")
        return True


class SimulatedMedia:
    def __init__(self):
        self.playing = True
        self.title = "Demo track"
        self.artwork = None

    async def now_playing(self):
        if self.title is None:
            return None
        details = dict(title=self.title, artist="Demo artist", playing=self.playing, canToggle=True)
        return self, details, self.artwork

    async def pause(self, still_owned):
        await self.pause_player(self)
        return self

    async def pause_player(self, player):
        if not self.playing:
            raise ValueError("The demo media player is already paused.")
        self.playing = False
        return True

    async def resume(self, player):
        was_paused = not self.playing
        self.playing = True
        return was_paused
