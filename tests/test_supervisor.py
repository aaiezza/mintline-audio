from types import SimpleNamespace

from audio_bridge.supervisor import Supervisor


class Child:
    def __init__(self):
        self.code = None
        self.stopped = False

    def exit_code(self):
        return self.code

    def stop(self):
        self.stopped = True


class Runtime:
    def __init__(self):
        self.identity = dict(session=1, sid="owner")
        self.ready = True
        self.launched = []

    def active_identity(self):
        return self.identity

    def configured(self, identity):
        return self.ready

    def launch(self, identity):
        child = Child()
        self.launched.append(child)
        return child


def test_waits_for_selected_account_and_configuration():
    runtime = Runtime()
    supervisor = Supervisor(runtime, "owner")
    for identity, ready in [
        (None, True),
        (dict(session=2, sid="other"), True),
        (dict(session=1, sid="owner"), False),
    ]:
        runtime.identity, runtime.ready = identity, ready
        supervisor.step()
        assert not runtime.launched
    runtime.ready = True
    supervisor.step()
    supervisor.step()
    assert len(runtime.launched) == 1


def test_local_clean_exit_stays_stopped_until_next_sign_in():
    runtime = Runtime()
    supervisor = Supervisor(runtime, "owner")
    supervisor.step()
    runtime.launched[-1].code = 0
    supervisor.step()
    supervisor.step()
    assert len(runtime.launched) == 1
    runtime.identity = None
    supervisor.step()
    runtime.identity = dict(session=1, sid="owner")
    supervisor.step()
    assert len(runtime.launched) == 2


def test_crash_backoff_and_restart():
    runtime, clock = Runtime(), SimpleNamespace(now=10)
    supervisor = Supervisor(runtime, "owner", clock=lambda: clock.now)
    supervisor.step()
    runtime.launched[-1].code = 1
    supervisor.step()
    clock.now = 24
    supervisor.step()
    assert len(runtime.launched) == 1
    clock.now = 25
    supervisor.step()
    assert len(runtime.launched) == 2


def test_logoff_user_switch_and_service_stop_close_child():
    runtime = Runtime()
    supervisor = Supervisor(runtime, "owner")
    supervisor.step()
    runtime.identity = dict(session=2, sid="other")
    supervisor.step()
    assert runtime.launched[0].stopped
    assert supervisor.child is None
    runtime.identity = dict(session=3, sid="owner")
    supervisor.step()
    assert len(runtime.launched) == 2
    supervisor.stop()
    assert runtime.launched[-1].stopped


def test_windows_native_token_contract():
    import sys

    import pytest

    if sys.platform != "win32":
        pytest.skip("Windows token APIs")
    import win32api
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        assert win32security.ConvertSidToStringSid(sid).startswith("S-1-")
    finally:
        token.Close()
