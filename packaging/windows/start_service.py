"""Start the installed service from Explorer without opening a terminal."""

import ctypes


def main():
    try:
        from audio_bridge.installation import service_control

        service_control("start")
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(
            None,
            f"Could not start the Mintline Audio service.\n\n{error}",
            "Start Mintline Audio",
            0x10,  # MB_ICONERROR
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
