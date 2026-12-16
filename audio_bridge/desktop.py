"""Windows desktop and notification-area controls."""

import asyncio

from aiohttp.web_runner import GracefulExit

from .server import CONTROLLERS, SESSION, emergency_stop


def toggle_desktop(still_owned):
    import pythoncom
    from pywintypes import com_error
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        explorer = Dispatch("Shell.Application")
        try:
            if not still_owned():
                raise ValueError("The broadcast ended before the desktop command could be sent.")
            explorer.ToggleDesktop()
        finally:
            del explorer
    except com_error as error:
        raise ValueError("Windows Explorer could not toggle the desktop.") from error
    finally:
        pythoncom.CoUninitialize()


async def desktop_status(app):
    from .tray import TrayIcon

    loop = asyncio.get_running_loop()
    pending_stop = None

    def stop_audio():
        nonlocal pending_stop
        if pending_stop is None or pending_stop.done():
            pending_stop = loop.create_task(emergency_stop(app))

    def go_offline():
        raise GracefulExit()

    tray = TrayIcon(
        lambda: loop.call_soon_threadsafe(stop_audio), lambda: loop.call_soon_threadsafe(go_offline)
    )
    session = app[SESSION]
    timer = None

    def check_desktop(live):
        # Windows shows its own microphone indicator while WASAPI capture is active.
        # Keep local Stop audio available and wait for Explorer to provide the taskbar.
        if live and not tray.available():
            raise ValueError("Wait for the Mintline Audio tray icon on Windows, then try again.")

    session.indicator = check_desktop

    def poll():
        nonlocal timer
        connected = app[CONTROLLERS]
        if session.active:
            if not tray.available():
                stop_audio()
            peer = connected.get(session.owner, "controller")
            mode = "Mic live" if session.host_mic_enabled else "Speakers only"
            tip = f"{mode} · {peer}"
        elif connected:
            count = len(connected)
            tip = f"{count} connected · Audio idle"
        else:
            tip = "Ready · No controllers connected"
        tray.update(session.active, tip)
        timer = loop.call_later(0.25, poll)

    timer = loop.call_soon(poll)
    try:
        yield
    finally:
        timer.cancel()
        if pending_stop is not None:
            await asyncio.gather(pending_stop, return_exceptions=True)
        session.indicator = session.console_indicator
        await asyncio.to_thread(tray.close)
