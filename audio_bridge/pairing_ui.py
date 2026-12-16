"""Windows desktop utility for the locally authorized host account."""

from __future__ import annotations

import sys
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, ttk

from .locking import HostLock
from .pairing import copy_key, installed_owner_settings, read_key, rotate_key

APP_TITLE = "Mintline Audio Pairing Keys"


def change_service(action, hwnd):
    import pythoncom
    import pywintypes
    import win32con
    import win32event
    import win32process
    from win32com.shell import shell, shellcon

    pythoncom.CoInitialize()
    try:
        try:
            process = shell.ShellExecuteEx(
                fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
                hwnd=hwnd,
                lpVerb="runas",
                lpFile=str(Path(sys.executable).with_name("mintline-audio.exe")),
                lpParameters=f"service-control {action}",
                nShow=win32con.SW_HIDE,
            )["hProcess"]
        except pywintypes.error as error:
            if error.winerror == 1223:
                raise RuntimeError("Windows administrator approval was cancelled.") from error
            raise
    finally:
        pythoncom.CoUninitialize()
    try:
        win32event.WaitForSingleObject(process, win32event.INFINITE)
        if win32process.GetExitCodeProcess(process):
            raise RuntimeError(f"Could not {action} the Windows service.")
    finally:
        process.Close()


def rotate_installed_key(directory, hwnd):
    import win32service
    import win32serviceutil

    from .service import SERVICE_NAME

    installed_owner_settings()
    state = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
    restart = state in (win32service.SERVICE_RUNNING, win32service.SERVICE_START_PENDING)
    if state != win32service.SERVICE_STOPPED:
        change_service("stop", hwnd)
    try:
        with HostLock(directory):
            key = rotate_key(directory)
    except Exception:
        if restart:
            try:
                change_service("start", hwnd)
            except Exception as error:
                raise RuntimeError(
                    "Could not rotate the key or restart the service. Open Start Mintline Audio."
                ) from error
        raise
    if restart:
        try:
            change_service("start", hwnd)
        except Exception:
            return key, "Key rotated. Open Start Mintline Audio to restart the service."
    return key, "Key rotated. Pair your devices again with the new key."


class PairingWindow:
    def __init__(self, root, directory):
        self.root = root
        self.directory = directory
        self.key = None
        self.revealed = False
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None

        root.title(APP_TITLE)
        if sys.platform == "win32":
            root.iconbitmap(default=str(Path(__file__).with_name("mintline-audio.ico")))
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=22)
        panel.grid(sticky="nsew")
        ttk.Label(panel, text="Pairing key", font=("TkDefaultFont", 15, "bold")).grid(
            columnspan=3, sticky="w"
        )
        ttk.Label(panel, text="Use this key to pair a phone or browser with this host.").grid(
            row=1, columnspan=3, sticky="w", pady=(5, 14)
        )
        self.display = tk.StringVar(value="")
        ttk.Entry(
            panel, textvariable=self.display, state="readonly", width=45, font="TkFixedFont"
        ).grid(row=2, column=0, sticky="ew", ipady=3)
        self.show = ttk.Button(panel, text="Show", width=6, command=self.toggle)
        self.show.grid(row=2, column=1, padx=(8, 4))
        self.copy = ttk.Button(panel, text="Copy", width=6, command=self.copy_current)
        self.copy.grid(row=2, column=2)
        self.status = tk.StringVar()
        ttk.Label(panel, textvariable=self.status, wraplength=420).grid(
            row=3, columnspan=3, sticky="w", pady=(12, 14)
        )
        self.rotate = ttk.Button(panel, text="Rotate pairing key…", command=self.confirm_rotate)
        self.rotate.grid(row=4, column=0, sticky="w")
        self.done = ttk.Button(panel, text="Close", command=self.close)
        self.done.grid(row=4, column=1, columnspan=2, sticky="e")
        self.available = False
        try:
            installed_owner_settings()
            self.available = (directory / "config.json").is_file()
            self.key = read_key(directory)
            self.status.set(
                "Key hidden."
                if self.key
                else "This installation stored only a hash. Rotate the key to view or copy it."
            )
        except Exception as error:
            self.status.set(str(error))
        self.render()

    def render(self):
        self.display.set((self.key if self.revealed else "•" * len(self.key)) if self.key else "")
        self.show.configure(text="Hide" if self.revealed else "Show")
        for button in (self.show, self.copy):
            button.configure(state="normal" if self.key and self.pending is None else "disabled")
        self.rotate.configure(
            state="normal" if self.available and self.pending is None else "disabled"
        )
        self.done.configure(state="normal" if self.pending is None else "disabled")

    def toggle(self):
        self.revealed = not self.revealed
        self.status.set("Key visible." if self.revealed else "Key hidden.")
        self.render()

    def copy_current(self):
        try:
            copy_key(self.key, self.root.winfo_id())
        except Exception:
            self.status.set("Could not access the Windows clipboard. Try Copy again.")
        else:
            self.status.set("Pairing key copied.")

    def confirm_rotate(self):
        if not messagebox.askyesno(
            "Rotate pairing key?",
            "This disconnects active broadcasts and revokes access for previously paired "
            "devices. If the host service is running, Windows may ask for administrator "
            "approval to stop and start it. Continue?",
            icon="warning",
            parent=self.root,
        ):
            return
        self.revealed = False
        self.status.set("Rotating pairing key…")
        self.pending = self.worker.submit(
            rotate_installed_key, self.directory, self.root.winfo_id()
        )
        self.render()
        self.root.after(100, self.finish_rotation)

    def finish_rotation(self):
        if not self.pending.done():
            self.root.after(100, self.finish_rotation)
            return
        try:
            self.key, status = self.pending.result()
            self.status.set(status)
        except Exception as error:
            self.status.set(str(error))
        self.pending = None
        self.render()

    def close(self):
        if self.pending is None:
            self.worker.shutdown(wait=False)
            self.root.destroy()
