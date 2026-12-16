"""Open the pairing-key utility without a console or an elevation prompt."""

import sys
import tkinter as tk
from tkinter import messagebox

import win32api
import win32con
import win32event
import winerror
from win32com.shell import shell

from audio_bridge.config import default_directory
from audio_bridge.pairing import installed_owner_settings
from audio_bridge.pairing_ui import APP_TITLE, PairingWindow


def locate_certificate(root):
    try:
        installed_owner_settings()
        certificate = default_directory() / "iphone-root-ca.cer"
        if not certificate.is_file():
            raise RuntimeError("Complete Configure Mintline Audio from the Start menu first.")
        shell.ShellExecuteEx(
            lpFile="explorer.exe", lpParameters=f'/select,"{certificate}"', nShow=win32con.SW_SHOW
        )
    except Exception as error:
        messagebox.showerror("Find iPhone certificate", str(error), parent=root)
        return 1
    finally:
        root.destroy()
    return 0


def main():
    root = tk.Tk()
    root.withdraw()
    if sys.argv[1:] == ["--locate-certificate"]:
        return locate_certificate(root)
    if sys.argv[1:] == ["--check"]:
        # Exercise the frozen Tk and pywin32 dependencies without touching a real key.
        import win32crypt

        from audio_bridge.pairing import UI_FORBIDDEN

        protected = win32crypt.CryptProtectData(
            b"installer smoke test", "", None, None, None, UI_FORBIDDEN
        )
        _, data = win32crypt.CryptUnprotectData(protected, None, None, None, UI_FORBIDDEN)
        root.destroy()
        return 0 if data == b"installer smoke test" else 1
    mutex = win32event.CreateMutex(None, False, r"Global\MintlineAudioPairingKeys")
    try:
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            messagebox.showinfo(APP_TITLE, "Pairing Keys is already open.", parent=root)
        else:
            PairingWindow(root, default_directory())
            root.deiconify()
            root.mainloop()
    finally:
        mutex.Close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
