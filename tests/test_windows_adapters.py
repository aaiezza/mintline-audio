"""Contract tests for native adapters using fakes; real COM/driver checks are separate."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from audio_bridge.audio import AudioStream
from audio_bridge.media import MAX_ARTWORK_BYTES, WindowsMedia
from audio_bridge.routing import WindowsRouter


@pytest.mark.skipif(sys.platform != "win32", reason="Requires native Windows windows")
async def test_windows_desktop_restores_visible_normal_and_maximized_windows(monkeypatch):
    import win32api
    import win32con
    import win32gui

    from audio_bridge.windows_desktop import WindowsDesktop

    windows = []
    try:
        for command in (
            win32con.SW_SHOWNORMAL,
            win32con.SW_SHOWMAXIMIZED,
            win32con.SW_SHOWMINIMIZED,
        ):
            hwnd = win32gui.CreateWindow(
                "STATIC",
                "Desktop fixture",
                win32con.WS_OVERLAPPEDWINDOW,
                40,
                40,
                320,
                240,
                0,
                0,
                win32api.GetModuleHandle(None),
                None,
            )
            windows.append(hwnd)
            win32gui.ShowWindow(hwnd, command)

        def enumerate_fixtures(callback, context):
            for hwnd in windows:
                callback(hwnd, context)

        monkeypatch.setattr(win32gui, "EnumWindows", enumerate_fixtures)
        desktop = WindowsDesktop()
        normal, maximized, previously_minimized = windows
        original_rect = win32gui.GetWindowPlacement(normal)[4]
        assert win32gui.GetWindowPlacement(maximized)[1] == win32con.SW_SHOWMAXIMIZED
        assert win32gui.IsIconic(previously_minimized)

        async def change(shown):
            task = asyncio.create_task(asyncio.to_thread(desktop.set_shown, shown, lambda: True))
            while not task.done():
                win32gui.PumpWaitingMessages()
                await asyncio.sleep(0.01)
            await task

        assert not desktop.is_shown()
        await change(True)
        assert desktop.is_shown()
        assert win32gui.IsIconic(normal) and win32gui.IsIconic(maximized)
        await change(False)
        assert not desktop.is_shown()
        normal_placement = win32gui.GetWindowPlacement(normal)
        assert normal_placement[1] == win32con.SW_SHOWNORMAL
        assert normal_placement[4] == original_rect
        assert win32gui.GetWindowPlacement(maximized)[1] == win32con.SW_SHOWMAXIMIZED
        assert win32gui.IsIconic(previously_minimized)
    finally:
        for hwnd in windows:
            win32gui.DestroyWindow(hwnd)


async def test_stream_uses_shared_wasapi_and_closes_partial_start(monkeypatch):
    opened = []

    class NativeStream:
        def __init__(self, **kwargs):
            self.options = kwargs
            self.closed = False
            opened.append(self)

        def start(self):
            if len(opened) == 2 and self is opened[1]:
                raise RuntimeError("Output could not start")

        def close(self):
            self.closed = True

    fake = SimpleNamespace(
        query_hostapis=lambda: [
            {"name": "Windows WASAPI", "default_input_device": 3, "default_output_device": 4}
        ],
        query_devices=lambda index: {"name": "Test microphone", "default_samplerate": 44100},
        WasapiSettings=lambda **kwargs: kwargs,
        RawInputStream=NativeStream,
        RawOutputStream=NativeStream,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    stream = AudioStream()
    with pytest.raises(RuntimeError, match="Output"):
        stream.start()
    assert [item.options["device"] for item in opened] == [3, 4]
    assert opened[0].options["samplerate"] == 44100 and opened[0].options["blocksize"] == 0
    assert opened[1].options["samplerate"] == 48000
    assert all(item.options["extra_settings"] == {"auto_convert": True} for item in opened)
    assert all(item.closed for item in opened)
    assert not stream.running


async def test_unexpected_device_finish_signals_sender_failure():
    stream = AudioStream(simulated=True)
    stream.start()
    stream._finished()
    assert await asyncio.wait_for(stream.capture.get(), 1) is None
    stream.stop()
    stream._finished()
    assert stream.capture.empty()


async def test_muted_host_can_open_output_without_opening_a_microphone(monkeypatch):
    def open_input(**kwargs):
        pytest.fail("A muted session attempted to open the Windows microphone")

    fake = SimpleNamespace(
        query_hostapis=lambda: [
            {"name": "Windows WASAPI", "default_input_device": -1, "default_output_device": 4}
        ],
        WasapiSettings=lambda **kwargs: kwargs,
        RawInputStream=open_input,
        RawOutputStream=lambda **kwargs: SimpleNamespace(start=lambda: None, close=lambda: None),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    stream = AudioStream()
    stream.start(capture=False)
    assert stream.running and len(stream.streams) == 1
    stream.stop()


@pytest.mark.parametrize(
    ("status", "can_pause", "owned", "accepted", "expected_error", "requests"),
    [
        (None, False, True, False, "no current media player", 0),
        ("playing", True, False, True, "broadcast ended", 0),
        ("paused", True, True, True, "is not playing", 0),
        ("playing", False, True, True, "does not allow Windows", 0),
        ("playing", True, True, False, "declined", 1),
        ("playing", True, True, True, None, 1),
    ],
)
async def test_windows_media_pause(status, can_pause, owned, accepted, expected_error, requests):
    calls = []

    async def pause():
        calls.append(True)
        return accepted

    async def manager():
        playback = SimpleNamespace(
            playback_status=status, controls=SimpleNamespace(is_pause_enabled=can_pause)
        )
        player = SimpleNamespace(get_playback_info=lambda: playback, try_pause_async=pause)
        return SimpleNamespace(
            get_current_session=lambda: player if status else None, get_sessions=lambda: []
        )

    media = WindowsMedia.__new__(WindowsMedia)
    media.request_manager = manager
    media.playing, media.paused = "playing", "paused"
    if expected_error:
        with pytest.raises(ValueError, match=expected_error):
            await media.pause(lambda: owned)
    else:
        await media.pause(lambda: owned)
    assert len(calls) == requests


def test_windows_media_falls_back_when_the_current_player_is_stopped():
    stopped = SimpleNamespace(get_playback_info=lambda: SimpleNamespace(playback_status="stopped"))
    playing = SimpleNamespace(get_playback_info=lambda: SimpleNamespace(playback_status="playing"))
    paused = SimpleNamespace(get_playback_info=lambda: SimpleNamespace(playback_status="paused"))
    manager = SimpleNamespace(
        get_current_session=lambda: stopped, get_sessions=lambda: [stopped, paused, playing]
    )
    media = WindowsMedia.__new__(WindowsMedia)
    media.playing, media.paused = "playing", "paused"
    player, _ = media.select_player(manager)
    assert player is playing
    manager.get_sessions = lambda: [paused]
    player, _ = media.select_player(manager)
    assert player is paused


async def test_windows_media_keeps_playback_controls_when_properties_time_out():
    async def read_properties():
        raise TimeoutError

    info = SimpleNamespace(
        playback_status="playing", controls=SimpleNamespace(is_pause_enabled=True)
    )
    player = SimpleNamespace(
        get_playback_info=lambda: info, try_get_media_properties_async=read_properties
    )

    async def request_manager():
        return SimpleNamespace(get_current_session=lambda: player)

    media = WindowsMedia.__new__(WindowsMedia)
    media.request_manager = request_manager
    media.playing, media.paused = "playing", "paused"
    selected, details, artwork = await media.now_playing()
    assert selected is player
    assert details == dict(title="", artist="", playing=True, canToggle=True)
    assert artwork is None


async def test_windows_media_resumes_only_the_player_it_paused():
    calls = []
    playback = SimpleNamespace(
        playback_status="playing",
        controls=SimpleNamespace(is_pause_enabled=True, is_play_enabled=True),
    )

    async def pause():
        playback.playback_status = "paused"
        return True

    async def play():
        calls.append("original player")
        return True

    async def properties():
        return SimpleNamespace(title="Test title", artist="Test artist", thumbnail=None)

    first = SimpleNamespace(
        get_playback_info=lambda: playback,
        try_pause_async=pause,
        try_play_async=play,
        try_get_media_properties_async=properties,
    )
    manager = SimpleNamespace(get_current_session=lambda: first)

    async def request_manager():
        return manager

    media = WindowsMedia.__new__(WindowsMedia)
    media.request_manager = request_manager
    media.playing, media.paused = "playing", "paused"
    player = await media.pause(lambda: True)
    target, details, artwork = await media.now_playing()
    assert target is first
    assert details == dict(title="Test title", artist="Test artist", playing=False, canToggle=True)
    assert artwork is None
    manager.get_current_session = lambda: pytest.fail("Resume looked up a different media player")
    assert await media.resume(player)
    assert calls == ["original player"]


@pytest.mark.parametrize(
    ("data", "size", "expected"),
    [
        (b"\x89PNG\r\n\x1a\nimage", 13, "image/png"),
        (b"<svg></svg>", 11, None),
        (b"\xff\xd8\xff", MAX_ARTWORK_BYTES + 1, None),
        (b"\xff\xd8\xff", 10, None),
    ],
)
async def test_windows_artwork_reads_only_bounded_supported_images(data, size, expected):
    closed = []

    async def read(buffer, requested_size, options):
        assert requested_size <= MAX_ARTWORK_BYTES
        assert len(buffer) == requested_size == size
        return data

    async def open_stream():
        return SimpleNamespace(size=size, read_async=read, close=lambda: closed.append(True))

    media = WindowsMedia.__new__(WindowsMedia)
    media.buffer = bytearray
    media.read_options = None
    artwork = await media.read_artwork(SimpleNamespace(open_read_async=open_stream))
    assert artwork == ((expected, data) if expected else None)
    assert closed == [True]


def test_restoring_routes_uses_every_saved_role_without_collapsing_defaults():
    calls = []

    class Policy:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def set_persisted_default_endpoint(self, *args):
            calls.append(args)

    router = WindowsRouter.__new__(WindowsRouter)
    router.factory = Policy
    router._process = lambda saved: 123
    router.restore(dict(output=[None, "speaker-A", "speaker-B"], input=["mic-A", None, "mic-B"]))
    assert calls == [
        (123, 0, 0, None),
        (123, 0, 1, "speaker-A"),
        (123, 0, 2, "speaker-B"),
        (123, 1, 0, "mic-A"),
        (123, 1, 1, None),
        (123, 1, 2, "mic-B"),
    ]


def test_route_recovery_does_not_use_recycled_pid():
    router = WindowsRouter.__new__(WindowsRouter)
    router.processes = SimpleNamespace(
        Process=lambda pid: SimpleNamespace(pid=pid, create_time=lambda: 20),
        process_iter=lambda attrs: [],
        NoSuchProcess=LookupError,
        AccessDenied=PermissionError,
    )
    saved = dict(pid=123, created=10, executable="C:\\app.exe", username="local-user", name="App")
    with pytest.raises(RuntimeError, match="Reopen App"):
        router._process(saved)


def test_route_recovery_uses_same_executable_and_user_after_restart():
    router = WindowsRouter.__new__(WindowsRouter)
    matching = SimpleNamespace(pid=456, info={"exe": "C:\\APP.EXE", "username": "local-user"})
    unrelated = SimpleNamespace(pid=789, info={"exe": "C:\\app.exe", "username": "other-user"})
    router.processes = SimpleNamespace(
        Process=lambda pid: SimpleNamespace(pid=pid, create_time=lambda: 20),
        process_iter=lambda attrs: [unrelated, matching],
        NoSuchProcess=LookupError,
        AccessDenied=PermissionError,
    )
    saved = dict(pid=123, created=10, executable="C:\\app.exe", username="local-user", name="App")
    assert router._process(saved) == 456
