"""An OS-owned lock prevents a second host from recovering an active host's journal."""

import os


class HostLockBusy(RuntimeError):
    pass


class HostLock:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "host.lock"
        self.file = None

    def __enter__(self):
        self.file = self.path.open("a+b")
        if self.path.stat().st_size == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.file.close()
            raise HostLockBusy(
                "Another host or setup command is using this configuration"
            ) from error
        return self

    def __exit__(self, *_):
        if self.file:
            self.file.close()  # OS also releases the lock after a crash.
