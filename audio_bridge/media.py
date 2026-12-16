"""Pause the media player selected by Windows, independently of mixer controls."""


class WindowsMedia:
    def __init__(self):
        # PyWinRT resolves IAsyncOperation return types through this projection.
        import winrt.windows.foundation  # noqa: F401
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus,
        )

        self.request_manager = GlobalSystemMediaTransportControlsSessionManager.request_async
        self.playing = GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
        self.paused = GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED

    async def pause(self, still_owned):
        manager = await self.request_manager()
        if not still_owned():
            raise ValueError("The broadcast ended before the pause request could be sent.")
        player = manager.get_current_session()
        if player is None:
            raise ValueError("Windows has no current media player to pause.")
        info = player.get_playback_info()
        if info is None or info.playback_status != self.playing:
            raise ValueError("The current Windows media player is not playing.")
        if not info.controls or not info.controls.is_pause_enabled:
            raise ValueError("The current media player does not allow Windows to pause it.")
        if not await player.try_pause_async():
            raise ValueError("The current media player declined the pause request.")
        return player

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

    async def pause(self, still_owned):
        if not self.playing:
            raise ValueError("The demo media player is already paused.")
        self.playing = False
        return self

    async def resume(self, player):
        was_paused = not self.playing
        self.playing = True
        return was_paused
