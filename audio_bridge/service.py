"""LocalSystem supervisor. Only the visible, unelevated desktop agent touches audio."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

from .supervisor import Supervisor

SERVICE_NAME = "MintlineAudio"
REGISTRY_PATH = r"SOFTWARE\MintlineAudio"


def create_stop_event(name, owner_sid, *, administrators=False):
    import pywintypes
    import win32event
    import win32security

    acl = win32security.ACL()
    rights = win32event.SYNCHRONIZE | win32event.EVENT_MODIFY_STATE
    allowed = [("S-1-5-18", win32event.EVENT_ALL_ACCESS), (owner_sid, rights)]
    if administrators:
        allowed.append(("S-1-5-32-544", rights))
    for sid, access in allowed:
        acl.AddAccessAllowedAce(
            win32security.ACL_REVISION, access, win32security.ConvertStringSidToSid(sid)
        )
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorDacl(True, acl, False)
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.bInheritHandle = False
    attributes.SECURITY_DESCRIPTOR = descriptor
    return win32event.CreateEvent(attributes, True, False, name)


def maintenance_event_name(pid):
    return f"Global\\MintlineAudioMaintenance-{pid}"


def request_agent_stop(pid):
    import pywintypes
    import win32event
    import winerror

    try:
        event = win32event.OpenEvent(
            win32event.EVENT_MODIFY_STATE, False, maintenance_event_name(pid)
        )
    except pywintypes.error as error:
        if error.winerror in (winerror.ERROR_FILE_NOT_FOUND, winerror.ERROR_ACCESS_DENIED):
            return
        raise
    try:
        win32event.SetEvent(event)
    finally:
        event.Close()


def create_agent_job(launch_id):
    import win32job

    # Unlike the native API, pywin32 requires a string for the job name.
    job = win32job.CreateJobObject(None, f"MintlineAudioAgent-{launch_id}")
    try:
        info_class = win32job.JobObjectExtendedLimitInformation
        limits = win32job.QueryInformationJobObject(job, info_class)
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, info_class, limits)
    except BaseException:
        job.Close()
        raise
    return job


def settings():
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE, REGISTRY_PATH, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    ) as key:
        return {
            name: winreg.QueryValueEx(key, name)[0]
            for name in ["OwnerSid", "HostIp", "HostDns", "HostName", "Port"]
        }


class NativeChild:
    def __init__(self, process, stop_event, job):
        self.process, self.stop_event, self.job = process, stop_event, job

    def exit_code(self):
        import win32event
        import win32process

        if win32event.WaitForSingleObject(self.process, 0) == win32event.WAIT_TIMEOUT:
            return None
        return win32process.GetExitCodeProcess(self.process)

    def stop(self):
        import servicemanager
        import win32event

        win32event.SetEvent(self.stop_event)
        if win32event.WaitForSingleObject(self.process, 20000) == win32event.WAIT_TIMEOUT:
            servicemanager.LogErrorMsg(
                "Mintline Audio agent did not stop in 20 seconds; "
                "recovery will run at next agent start"
            )
        # Closing the job terminates a stuck agent; its journal remains for recovery.
        for handle in [self.job, self.process, self.stop_event]:
            handle.Close()


class WindowsRuntime:
    def __init__(self, executable, owner_sid, *, report=None):
        self.executable = Path(executable).resolve()
        self.owner_sid = owner_sid
        self.report = report
        self.previous_status = None

    def status(self, message):
        if self.report is not None and message != self.previous_status:
            self.report(f"Mintline Audio: {message}")
            self.previous_status = message

    def active_identity(self):
        import win32api
        import win32profile
        import win32security
        import win32ts

        session = win32ts.WTSGetActiveConsoleSessionId()
        if session in (0, 0xFFFFFFFF):
            self.status("Waiting for a local Windows desktop session")
            return None
        token = None
        try:
            if win32ts.WTSQuerySessionInformation(None, session, win32ts.WTSConnectState) != 0:
                self.status(f"Waiting for the local desktop in session {session} to become active")
                return None
            token = win32ts.WTSQueryUserToken(session)
            sid = win32security.ConvertSidToStringSid(
                win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            )
            if sid != self.owner_sid:
                self.status(
                    f"The Windows account in session {session} differs from the setup account"
                )
                return None
            profile = Path(win32profile.GetUserProfileDirectory(token))
            environment = win32profile.CreateEnvironmentBlock(token, False)
            local_data = next(
                (value for key, value in environment.items() if key.casefold() == "localappdata"),
                None,
            )
            directory = Path(local_data) if local_data else profile / "AppData/Local"
            # The service checks for a file as SYSTEM. Keep that check inside the local
            # profile and ignore redirected or user-supplied network locations.
            if not directory.is_relative_to(profile) or ".." in directory.parts:
                directory = profile / "AppData/Local"
            return dict(session=session, sid=sid, directory=directory / ".mintline-audio")
        except win32api.error as error:
            if error.winerror in (1008, 1312, 7022):  # No logged-on user yet.
                self.status(f"Waiting for the setup account to sign in locally (session {session})")
                return None
            raise
        finally:
            if token is not None:
                token.Close()

    def configured(self, identity):
        # Never parse or execute the user's config in the privileged service.
        if not (identity["directory"] / "config.json").is_file():
            self.status(
                "Waiting for Configure Mintline Audio to create config.json in "
                f"{identity['directory']}"
            )
            return False
        return True

    def launch(self, identity):
        import win32con
        import win32job
        import win32process
        import win32profile
        import win32security
        import win32ts

        token = win32ts.WTSQueryUserToken(identity["session"])
        event = job = process = thread = None
        try:
            actual = win32security.ConvertSidToStringSid(
                win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            )
            if actual != self.owner_sid:
                raise RuntimeError("Interactive user changed before agent launch")
            launch_id = uuid.uuid4()
            event_name = f"Global\\MintlineAudioStop-{launch_id}"
            event = create_stop_event(event_name, actual)
            job = create_agent_job(launch_id)
            startup = win32process.STARTUPINFO()
            startup.lpDesktop = r"winsta0\default"
            command = subprocess.list2cmdline(
                [
                    str(self.executable),
                    "--directory",
                    str(identity["directory"]),
                    "serve",
                    "--stop-event",
                    event_name,
                ]
            )
            # The executable and working directory are installer-owned Program Files paths.
            process, thread, pid, _ = win32process.CreateProcessAsUser(
                token,
                str(self.executable),
                command,
                None,
                None,
                False,
                win32con.CREATE_NO_WINDOW
                | win32con.CREATE_UNICODE_ENVIRONMENT
                | win32con.CREATE_SUSPENDED,
                win32profile.CreateEnvironmentBlock(token, False),
                str(self.executable.parent),
                startup,
            )
            win32job.AssignProcessToJobObject(job, process)
            win32process.ResumeThread(thread)
            self.status(f"Started desktop agent PID {pid} in session {identity['session']}")
            return NativeChild(process, event, job)
        except BaseException:
            if process is not None:
                win32process.TerminateProcess(process, 1)
                process.Close()
            for handle in [event, job]:
                if handle is not None:
                    handle.Close()
            raise
        finally:
            if thread is not None:
                thread.Close()
            token.Close()


def run_service():
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class IntercomService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = "Mintline Audio"
        _svc_description_ = "Starts the authorized user's visible LAN audio agent after sign-in."

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = win32event.CreateEvent(None, True, False, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING, waitHint=30000)
            win32event.SetEvent(self.stop_event)

        def SvcShutdown(self):
            self.SvcStop()

        def SvcDoRun(self):
            config = settings()
            runtime = WindowsRuntime(
                sys.executable, config["OwnerSid"], report=servicemanager.LogInfoMsg
            )
            supervisor = Supervisor(
                runtime,
                config["OwnerSid"],
                on_agent_exit=lambda code: runtime.status(
                    f"Desktop agent exited with code {code}. "
                    "Check agent.log in your Mintline Audio user data folder."
                ),
            )
            previous_error = None
            servicemanager.LogInfoMsg(
                "Mintline Audio service started; waiting for authorized sign-in"
            )
            try:
                while (
                    win32event.WaitForSingleObject(self.stop_event, 3000) == win32event.WAIT_TIMEOUT
                ):
                    try:
                        supervisor.step()
                        previous_error = None
                    except Exception as error:
                        if str(error) != previous_error:
                            servicemanager.LogErrorMsg(f"Mintline Audio supervisor: {error}")
                            previous_error = str(error)
            finally:
                supervisor.stop()

    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(IntercomService)
    servicemanager.StartServiceCtrlDispatcher()
