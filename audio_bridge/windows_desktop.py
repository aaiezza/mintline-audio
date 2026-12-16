"""Minimize and restore the current desktop's application windows."""

import threading
import time
from ctypes import WinDLL, byref, sizeof, wintypes
from dataclasses import dataclass

import pywintypes
import win32con
import win32gui
import win32process

DWMWA_CLOAKED = 14
WPF_ASYNCWINDOWPLACEMENT = 4
SHELL_WINDOWS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


@dataclass(frozen=True)
class DesktopWindow:
    hwnd: int
    owner: tuple[int, int]
    placement: tuple

    def exists(self):
        try:
            return win32gui.IsWindow(self.hwnd) and (
                win32process.GetWindowThreadProcessId(self.hwnd) == self.owner
            )
        except pywintypes.error:
            return False

    def minimized(self):
        return self.exists() and bool(win32gui.IsIconic(self.hwnd))


class WindowsDesktop:
    def __init__(self):
        self._minimized = ()
        self._lock = threading.Lock()
        self._show_window = WinDLL("user32").ShowWindowAsync
        self._show_window.argtypes = (wintypes.HWND, wintypes.INT)
        self._show_window.restype = wintypes.BOOL
        self._dwm_window_attribute = WinDLL("dwmapi").DwmGetWindowAttribute
        self._dwm_window_attribute.argtypes = (
            wintypes.HWND,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
        )
        self._dwm_window_attribute.restype = wintypes.LONG

    def is_shown(self):
        return any(window.minimized() for window in self._minimized)

    def _open_windows(self):
        windows = []

        def collect(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                    return
                if win32gui.GetClassName(hwnd) in SHELL_WINDOWS:
                    return
                style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if style & (win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW):
                    return
                owner = win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                if (
                    owner
                    and win32gui.IsWindowVisible(owner)
                    and not style & win32con.WS_EX_APPWINDOW
                ):
                    return
                cloaked = wintypes.DWORD()
                status = self._dwm_window_attribute(
                    hwnd, DWMWA_CLOAKED, byref(cloaked), sizeof(cloaked)
                )
                if status == 0 and cloaked.value:
                    return
                windows.append(
                    DesktopWindow(
                        hwnd,
                        win32process.GetWindowThreadProcessId(hwnd),
                        win32gui.GetWindowPlacement(hwnd),
                    )
                )
            except pywintypes.error:
                # A window can disappear between enumeration and inspection.
                pass

        win32gui.EnumWindows(collect, None)
        return windows

    def set_shown(self, shown, still_owned):
        with self._lock:
            if not still_owned():
                return
            if shown and self.is_shown():
                return
            targets = (
                self._open_windows()
                if shown
                else [window for window in self._minimized if window.minimized()]
            )
            if shown and not targets:
                raise ValueError("No open application windows to minimize.")
            requested = []
            failed = False
            for window in targets:
                if not still_owned():
                    break
                if not window.exists() or window.minimized() == shown:
                    continue
                if shown:
                    if not self._show_window(window.hwnd, win32con.SW_SHOWMINNOACTIVE):
                        failed = True
                        continue
                else:
                    flags, *placement = window.placement
                    try:
                        win32gui.SetWindowPlacement(
                            window.hwnd, (flags | WPF_ASYNCWINDOWPLACEMENT, *placement)
                        )
                    except pywintypes.error:
                        failed = failed or window.exists()
                        continue
                requested.append(window)

            if shown and requested:
                self._minimized = tuple(requested)

            deadline = time.monotonic() + 1
            while any(window.minimized() != shown and window.exists() for window in requested):
                if time.monotonic() >= deadline:
                    failed = True
                    break
                time.sleep(0.025)

            if not shown:
                self._minimized = tuple(window for window in self._minimized if window.minimized())
            if failed or (shown and not self.is_shown()):
                action = "minimize" if shown else "restore"
                raise ValueError(f"Windows could not {action} every application window.")
