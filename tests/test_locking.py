import pytest

from audio_bridge.locking import HostLock


def test_running_host_excludes_recovery_or_setup(tmp_path):
    with HostLock(tmp_path), pytest.raises(RuntimeError, match="Another host"):
        with HostLock(tmp_path):
            pytest.fail("Acquired a duplicate host lock")
    with HostLock(tmp_path):
        pass
