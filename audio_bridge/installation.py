"""Elevated installer operations. No user-writable executable is registered as a service."""

from __future__ import annotations

import contextlib
import ipaddress
import os
import subprocess
import sys
import time
from pathlib import Path

from .service import REGISTRY_PATH, SERVICE_NAME


def service_control(action):
    import win32service
    import win32serviceutil
    import winerror

    try:
        if action == "stop":
            state = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
            if state == win32service.SERVICE_STOPPED:
                return
            if state != win32service.SERVICE_STOP_PENDING:
                win32serviceutil.StopService(SERVICE_NAME)
            win32serviceutil.WaitForServiceStatus(SERVICE_NAME, win32service.SERVICE_STOPPED, 30)
        elif action == "start":
            state = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
            if state == win32service.SERVICE_RUNNING:
                return
            if state == win32service.SERVICE_STOP_PENDING:
                win32serviceutil.WaitForServiceStatus(
                    SERVICE_NAME, win32service.SERVICE_STOPPED, 30
                )
            if state != win32service.SERVICE_START_PENDING:
                try:
                    win32serviceutil.StartService(SERVICE_NAME)
                except Exception as error:
                    if getattr(error, "winerror", None) != winerror.ERROR_SERVICE_ALREADY_RUNNING:
                        raise
            win32serviceutil.WaitForServiceStatus(SERVICE_NAME, win32service.SERVICE_RUNNING, 30)
    except Exception as error:
        code = getattr(error, "winerror", None)
        if action == "stop" and code in (
            winerror.ERROR_SERVICE_DOES_NOT_EXIST,
            winerror.ERROR_SERVICE_NOT_ACTIVE,
        ):
            return
        raise


def installed_processes(executable):
    """Return only Mintline Audio processes from this installation, excluding the helper."""
    import psutil

    target = os.path.normcase(str(executable))
    for process in psutil.process_iter(["name", "exe"]):
        if (
            process.pid == os.getpid()
            or (process.info["name"] or "").casefold() != executable.name.casefold()
        ):
            continue
        path = process.info["exe"]
        if path and os.path.normcase(path) == target:
            yield process


def stop_for_maintenance():
    import psutil

    from .service import request_agent_stop

    executable = Path(sys.executable).resolve()
    if not getattr(sys, "frozen", False) or executable.name.casefold() != "mintline-audio.exe":
        raise RuntimeError("Run maintenance from the installed Mintline Audio executable")
    # The supervisor normally restores and closes its child via the service stop event.
    service_control("stop")
    processes = list(installed_processes(executable))
    for process in processes:
        request_agent_stop(process.pid)
    # SCM can report Stopped before Windows unloads the service's extension modules.
    _, remaining = psutil.wait_procs(processes, timeout=10)
    for process in remaining:
        print(f"Stopping remaining Mintline Audio process {process.pid}.", flush=True)
        # psutil checks process identity before termination. Any recovery journal stays on disk.
        with contextlib.suppress(psutil.NoSuchProcess):
            process.kill()
    _, remaining = psutil.wait_procs(remaining, timeout=5)
    if remaining:
        pids = ", ".join(str(process.pid) for process in remaining)
        raise RuntimeError(f"Mintline Audio files are still in use by process IDs {pids}")


def firewall(executable, port, remove=False):
    for name in ["Mintline Audio HTTPS", "Mintline Audio discovery"]:
        result = subprocess.run(
            ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"],
            capture_output=True,
        )
        if result.returncode not in (0, 1):  # netsh returns 1 when the rule is absent.
            raise RuntimeError(f"Cannot remove firewall rule {name}")
    if not remove:
        for name, protocol, number in [
            ("Mintline Audio HTTPS", "TCP", port),
            ("Mintline Audio discovery", "UDP", 45823),
        ]:
            subprocess.run(
                [
                    "netsh",
                    "advfirewall",
                    "firewall",
                    "add",
                    "rule",
                    f"name={name}",
                    "dir=in",
                    "action=allow",
                    f"program={executable}",
                    f"protocol={protocol}",
                    f"localport={number}",
                    "profile=private",
                    "remoteip=localsubnet",
                ],
                check=True,
                capture_output=True,
            )


def install(args):
    import winreg

    import win32security

    if not getattr(sys, "frozen", False):
        raise RuntimeError("Install the packaged application before registering its service")
    executable = Path(sys.executable).resolve()
    program_files = Path(os.environ["ProgramFiles"]).resolve()
    if not executable.is_relative_to(program_files):
        raise RuntimeError("The service executable must be installed under Program Files")
    address = ipaddress.ip_address(args.host_ip)
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise ValueError("Host IP must be a private LAN IPv4 address")
    if not 1 <= args.port <= 65535:
        raise ValueError("Invalid HTTPS port")
    # Validate the DNS alias before changing service state.
    if args.dns_name:
        from cryptography import x509

        x509.DNSName(args.dns_name.encode("idna").decode("ascii"))
    sid, _, kind = win32security.LookupAccountName(None, args.account)
    if kind != win32security.SidTypeUser:
        raise ValueError("Select an individual Windows account, not a group")
    owner = win32security.ConvertSidToStringSid(sid)
    service_control("stop")
    with winreg.CreateKeyEx(
        winreg.HKEY_LOCAL_MACHINE, REGISTRY_PATH, 0, winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY
    ) as key:
        for name, value in dict(
            OwnerSid=owner,
            HostIp=args.host_ip,
            HostDns=args.dns_name,
            HostName=args.name,
            Port=args.port,
        ).items():
            winreg.SetValueEx(
                key, name, 0, winreg.REG_DWORD if type(value) is int else winreg.REG_SZ, value
            )
    binary = subprocess.list2cmdline([str(executable), "--windows-service"])
    result = subprocess.run(["sc.exe", "query", SERVICE_NAME], capture_output=True)
    verb = "config" if result.returncode == 0 else "create"
    subprocess.run(
        [
            "sc.exe",
            verb,
            SERVICE_NAME,
            "binPath=",
            binary,
            "start=",
            "delayed-auto",
            "obj=",
            "LocalSystem",
            "DisplayName=",
            "Mintline Audio",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "sc.exe",
            "description",
            SERVICE_NAME,
            "Supervises the authorized user's visible microphone/speaker agent at sign-in.",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "sc.exe",
            "failure",
            SERVICE_NAME,
            "reset=",
            "86400",
            "actions=",
            "restart/15000/restart/30000/restart/60000",
        ],
        check=True,
        capture_output=True,
    )
    firewall(executable, args.port)
    # The installer configures the original desktop user before starting the service.


def uninstall():
    import winreg

    stop_for_maintenance()
    result = subprocess.run(["sc.exe", "delete", SERVICE_NAME], capture_output=True)
    if result.returncode not in (0, 1060):
        raise RuntimeError("Could not remove the Mintline Audio service")
    # SCM deletion is asynchronous. Do not leave Program Files in use during uninstall.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if (
            subprocess.run(["sc.exe", "query", SERVICE_NAME], capture_output=True).returncode
            == 1060
        ):
            break
        time.sleep(0.2)
    firewall(sys.executable, 8443, remove=True)
    with contextlib.suppress(FileNotFoundError):
        winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, REGISTRY_PATH, winreg.KEY_WOW64_64KEY)
    # Preserve per-user keys and recovery journals. A later reinstall can finish recovery.
