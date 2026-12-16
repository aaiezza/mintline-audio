"""Windows notification icon. Its thread keeps the menu independent of audio I/O."""

import contextlib
import logging
import subprocess
import sys
import threading
import uuid
from importlib.metadata import version
from pathlib import Path

import pywintypes
import win32api
import win32con
import win32gui
from win32com.shell import shell

log = logging.getLogger(__name__)
NOTIFY = win32con.WM_APP + 1
UPDATE = win32con.WM_APP + 2


class TrayIcon:
    def __init__(self, stop_audio, go_offline):
        self.stop_audio = stop_audio
        self.go_offline = go_offline
        self.title = f"Mintline Audio v{version('mintline-audio')}"
        self.status = (False, f"{self.title} | Ready")
        self.hwnd = None
        self.branded = False
        self.closed = threading.Event()
        self.ready = threading.Event()
        self.registered = threading.Event()
        self.worker = threading.Thread(target=self._run, name="Mintline Audio tray", daemon=True)
        self.worker.start()

    def update(self, live, tip):
        status = (live, f"{self.title} | {tip}"[:63])
        if self.status != status:
            self.status = status
            if self.hwnd:
                with contextlib.suppress(pywintypes.error):
                    win32gui.PostMessage(self.hwnd, UPDATE, 0, 0)

    def available(self):
        if self.registered.is_set():
            with contextlib.suppress(pywintypes.error):
                return bool(win32gui.FindWindow("Shell_TrayWnd", None))
        return False

    def _run(self):
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = f"MintlineAudioTray-{uuid.uuid4()}"
        self.restart_message = win32gui.RegisterWindowMessage("TaskbarCreated")
        wc.lpfnWndProc = self._message
        registered = False
        owned_icons = []
        try:
            win32gui.RegisterClass(wc)
            registered = True
            self.hwnd = win32gui.CreateWindow(
                wc.lpszClassName, "Mintline Audio tray", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None
            )
            width = win32api.GetSystemMetrics(win32con.SM_CXSMICON)
            height = win32api.GetSystemMetrics(win32con.SM_CYSMICON)
            self.icons = []
            for filename, fallback in (
                ("mintline-audio.ico", win32con.IDI_INFORMATION),
                ("mintline-audio-live.ico", win32con.IDI_WARNING),
            ):
                try:
                    icon = win32gui.LoadImage(
                        0,
                        str(Path(__file__).with_name(filename)),
                        win32con.IMAGE_ICON,
                        width,
                        height,
                        win32con.LR_LOADFROMFILE,
                    )
                except pywintypes.error:
                    log.warning("Could not load tray icon %s", filename, exc_info=True)
                    icon = win32gui.LoadIcon(0, fallback)
                else:
                    owned_icons.append(icon)
                self.icons.append(icon)
            self.branded = len(owned_icons) == len(self.icons)
            if not self.closed.is_set():
                self._notify(win32gui.NIM_ADD)
                self.ready.set()
                win32gui.PumpMessages()
        except Exception:
            log.exception("The Mintline Audio notification icon stopped")
        finally:
            if self.hwnd and win32gui.IsWindow(self.hwnd):
                win32gui.DestroyWindow(self.hwnd)
            for icon in owned_icons:
                with contextlib.suppress(pywintypes.error):
                    win32gui.DestroyIcon(icon)
            self.hwnd = None
            self.registered.clear()
            if registered:
                win32gui.UnregisterClass(wc.lpszClassName, wc.hInstance)

    def _notify(self, action):
        live, tip = self.status
        flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
        data = (self.hwnd, 0, flags, NOTIFY, self.icons[live], tip)
        # Explorer may still be starting or may restart. TaskbarCreated retries registration.
        try:
            win32gui.Shell_NotifyIcon(action, data)
        except pywintypes.error:
            self.registered.clear()
        else:
            self.registered.set()

    def _message(self, hwnd, message, wparam, lparam):
        if message == self.restart_message:
            self._notify(win32gui.NIM_ADD)
        elif message == UPDATE:
            self._notify(win32gui.NIM_MODIFY if self.registered.is_set() else win32gui.NIM_ADD)
        elif message == NOTIFY and lparam in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP):
            self._menu(hwnd)
        elif message == win32con.WM_COMMAND:
            selection = win32api.LOWORD(wparam)
            if selection == 1:
                self.stop_audio()
            elif selection == 2:
                self.go_offline()
            elif selection == 3:
                self._stop_service(hwnd)
        elif message == win32con.WM_DESTROY:
            self.registered.clear()
            with contextlib.suppress(pywintypes.error):
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 0))
            win32gui.PostQuitMessage(0)
        else:
            return win32gui.DefWindowProc(hwnd, message, wparam, lparam)
        return 0

    def _menu(self, hwnd):
        menu = win32gui.CreatePopupMenu()
        try:
            live, tip = self.status
            win32gui.AppendMenu(menu, win32con.MF_GRAYED, 0, tip)
            win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            win32gui.AppendMenu(
                menu, win32con.MF_ENABLED if live else win32con.MF_GRAYED, 1, "Stop audio"
            )
            win32gui.AppendMenu(menu, win32con.MF_STRING, 2, "Go offline until next sign-in")
            win32gui.AppendMenu(menu, win32con.MF_STRING, 3, "Stop Windows service…")
            x, y = win32gui.GetCursorPos()
            with contextlib.suppress(pywintypes.error):
                win32gui.SetForegroundWindow(hwnd)
            win32gui.TrackPopupMenu(menu, win32con.TPM_LEFTALIGN, x, y, 0, hwnd, None)
            win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
        finally:
            win32gui.DestroyMenu(menu)

    @staticmethod
    def _stop_service(hwnd):
        params = subprocess.list2cmdline(["service-control", "stop"])
        try:
            shell.ShellExecuteEx(
                hwnd=hwnd,
                lpVerb="runas",
                lpFile=sys.executable,
                lpParameters=params,
                nShow=win32con.SW_HIDE,
            )
        except pywintypes.error as error:
            if error.winerror != 1223:  # UAC was cancelled.
                log.exception("Could not request Windows service stop")
                win32gui.MessageBox(
                    hwnd,
                    "Could not stop the service. Check Windows Services.",
                    "Mintline Audio",
                    win32con.MB_OK | win32con.MB_ICONERROR,
                )

    def close(self):
        self.closed.set()
        if self.hwnd:
            with contextlib.suppress(pywintypes.error):
                win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
        self.worker.join(timeout=1)
