"""Check privileged launch boundaries without opening any real desktop or audio device."""

import sys
import uuid
from types import SimpleNamespace

import pytest

from audio_bridge.installation import service_control
from audio_bridge.service import (
    SERVICE_NAME,
    WindowsRuntime,
    create_agent_job,
    create_stop_event,
    maintenance_event_name,
    request_agent_stop,
)


@pytest.mark.parametrize(
    ("state", "simultaneous_start", "expected"),
    [
        ("stopped", False, ["start", "running"]),
        ("stop_pending", False, ["stopped", "start", "running"]),
        ("start_pending", False, ["running"]),
        ("running", False, []),
        ("stopped", True, ["start", "running"]),
    ],
)
def test_service_start_handles_pending_and_concurrent_requests(
    monkeypatch, state, simultaneous_start, expected
):
    calls = []
    already_running = 1056

    def start(name):
        assert name == SERVICE_NAME
        calls.append("start")
        if simultaneous_start:
            error = OSError("Another request already started the service")
            error.winerror = already_running
            raise error

    def wait(name, status, timeout):
        assert name == SERVICE_NAME
        calls.append(status)

    monkeypatch.setitem(
        sys.modules,
        "win32service",
        SimpleNamespace(
            SERVICE_STOPPED="stopped",
            SERVICE_STOP_PENDING="stop_pending",
            SERVICE_START_PENDING="start_pending",
            SERVICE_RUNNING="running",
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "win32serviceutil",
        SimpleNamespace(
            QueryServiceStatus=lambda name: (None, state),
            StartService=start,
            WaitForServiceStatus=wait,
        ),
    )
    monkeypatch.setitem(
        sys.modules, "winerror", SimpleNamespace(ERROR_SERVICE_ALREADY_RUNNING=already_running)
    )

    service_control("start")
    assert calls == expected


@pytest.fixture
def native(monkeypatch, tmp_path):
    order, handles = [], []

    class Handle:
        def __init__(self, name):
            self.name, self.closed = name, False
            handles.append(self)

        def Close(self):
            self.closed = True

    token = Handle("token")
    process, thread, job, event = [Handle(name) for name in ["process", "thread", "job", "event"]]
    state = SimpleNamespace(sid="owner", startup=None, command=None)

    def create(*args):
        order.append("create")
        state.command, state.flags, state.startup = args[2], args[6], args[-1]
        return process, thread, 123, 124

    def create_job(attributes, name):
        assert isinstance(name, str) and name.startswith("MintlineAudioAgent-")
        return job

    modules = {
        "pywintypes": dict(SECURITY_ATTRIBUTES=SimpleNamespace),
        "win32con": dict(
            SYNCHRONIZE=0x100000,
            CREATE_NO_WINDOW=134217728,
            CREATE_UNICODE_ENVIRONMENT=1024,
            CREATE_SUSPENDED=4,
        ),
        "win32event": dict(
            EVENT_ALL_ACCESS=0x1F0003,
            SYNCHRONIZE=0x100000,
            EVENT_MODIFY_STATE=2,
            CreateEvent=lambda *args: event,
        ),
        "win32job": dict(
            CreateJobObject=create_job,
            QueryInformationJobObject=lambda *args: {"BasicLimitInformation": {"LimitFlags": 0}},
            JobObjectExtendedLimitInformation=9,
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE=8192,
            SetInformationJobObject=lambda *args: None,
            AssignProcessToJobObject=lambda *args: order.append("assign"),
        ),
        "win32process": dict(
            STARTUPINFO=SimpleNamespace,
            CreateProcessAsUser=create,
            ResumeThread=lambda *args: order.append("resume"),
            TerminateProcess=lambda *args: order.append("terminate"),
        ),
        "win32profile": dict(CreateEnvironmentBlock=lambda *args: {}),
        "win32security": dict(
            ConvertSidToStringSid=lambda sid: sid,
            GetTokenInformation=lambda *args: (state.sid, 0),
            TokenUser=1,
            ACL=lambda: SimpleNamespace(AddAccessAllowedAce=lambda *args: None),
            ConvertStringSidToSid=lambda sid: sid,
            ACL_REVISION=2,
            SECURITY_DESCRIPTOR=lambda: SimpleNamespace(
                SetSecurityDescriptorDacl=lambda *args: None
            ),
        ),
        "win32ts": dict(WTSQueryUserToken=lambda *args: token),
    }
    for name, values in modules.items():
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(**values))
    return SimpleNamespace(
        runtime=WindowsRuntime(tmp_path / "mintline-audio.exe", "owner"),
        state=state,
        order=order,
        handles=handles,
        directory=tmp_path,
    )


def test_launch_is_visible_and_job_owned_before_execution(native):
    child = native.runtime.launch(dict(session=1, directory=native.directory))
    assert native.order == ["create", "assign", "resume"]
    assert native.state.startup.lpDesktop == r"winsta0\default"
    assert native.state.flags & sys.modules["win32con"].CREATE_NO_WINDOW
    assert "serve --stop-event Global\\MintlineAudioStop-" in native.state.command
    assert [item.name for item in native.handles if item.closed] == ["token", "thread"]
    assert child.process is not None


def test_changed_user_is_rejected_and_token_closed(native):
    native.state.sid = "other"
    with pytest.raises(RuntimeError, match="changed"):
        native.runtime.launch(dict(session=1, directory=native.directory))
    assert not native.order
    assert native.handles[0].closed


def test_failed_job_assignment_cannot_leave_a_running_agent(native, monkeypatch):
    def denied(*args):
        raise PermissionError("job assignment failed")

    monkeypatch.setattr(sys.modules["win32job"], "AssignProcessToJobObject", denied)
    with pytest.raises(PermissionError):
        native.runtime.launch(dict(session=1, directory=native.directory))
    assert native.order == ["create", "terminate"]
    assert all(item.closed for item in native.handles)


@pytest.mark.skipif(sys.platform != "win32", reason="Requires the native pywin32 job API")
def test_native_job_can_be_created_with_termination_on_close():
    import win32job

    job = create_agent_job(uuid.uuid4())
    try:
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        assert info["BasicLimitInformation"]["LimitFlags"] & (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
    finally:
        job.Close()


@pytest.mark.skipif(sys.platform != "win32", reason="Requires native Windows event APIs")
def test_authenticated_local_maintenance_signal_reaches_agent():
    import os

    import win32api
    import win32event
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        sid = win32security.ConvertSidToStringSid(
            win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        )
    finally:
        token.Close()
    event = create_stop_event(maintenance_event_name(os.getpid()), sid, administrators=True)
    try:
        request_agent_stop(os.getpid())
        assert win32event.WaitForSingleObject(event, 0) == win32event.WAIT_OBJECT_0
    finally:
        event.Close()
