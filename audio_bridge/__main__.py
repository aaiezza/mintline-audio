from __future__ import annotations

import argparse
import asyncio
import getpass
import ipaddress
import json
import logging
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

from aiohttp import web

from .audio import AudioStream
from .backend import SimulatedMixer
from .certificates import generate
from .config import atomic_json, default_directory, new_config
from .locking import HostLock, HostLockBusy
from .server import create_app, emergency_stop


def protect_directory(directory):
    directory.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        user = f"{os.environ['USERDOMAIN']}\\{getpass.getuser()}"
        subprocess.run(
            [
                "icacls",
                str(directory),
                "/inheritance:r",
                "/grant:r",
                f"{user}:(OI)(CI)F",
                "*S-1-5-18:(OI)(CI)F",
            ],
            check=True,
            capture_output=True,
        )
    else:
        directory.chmod(0o700)


async def check_audio():
    stream = AudioStream()
    try:
        stream.start()
        await asyncio.sleep(0.25)
        if stream.capture.empty():
            raise RuntimeError("No microphone frames arrived; check Windows privacy settings")
    finally:
        stream.stop()


def setup(args, *, show_key=True):
    from .pairing import protect_key

    if os.name != "nt":
        raise SystemExit("Real audio setup must run on Windows. Use 'demo' for development.")
    address = ipaddress.ip_address(args.host_ip)
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise SystemExit("Supply the Windows machine's private LAN IPv4 address")
    path = args.directory / "config.json"
    if path.exists():
        raise SystemExit(
            "Setup already exists. Use rotate-key to revoke controllers; "
            "use renew-certificate to change the IP or renew TLS."
        )
    print("This host will allow a paired controller to use its microphone, speakers, and mixer.")
    print("Windows shows a local indicator and lets you stop access while audio is live.")
    if input("Authorize this access? Type YES: ").strip() != "YES":
        raise SystemExit("Setup cancelled")
    from .routing import WindowsRouter
    from .windows import WindowsMixer

    protect_directory(args.directory)
    mixer = WindowsMixer()
    mixer.controls()
    WindowsRouter(mixer).snapshot()
    asyncio.run(check_audio())
    generate(args.directory, args.host_ip, args.dns_name)
    config, token = new_config(args.name, args.port, args.host_ip)
    config["dns_names"] = args.dns_name
    protect_key(config, token)
    atomic_json(path, config)
    print(f"\nHost URL: https://{args.host_ip}:{args.port}")
    for name in args.dns_name:
        print(f"DNS URL: https://{name}:{args.port}")
    if show_key:
        print(f"Pairing key (save securely): {token}")
    print(f"iPhone trust certificate: {args.directory / 'iphone-root-ca.cer'}")
    print("Transfer only that .cer file to your iPhone and install/trust it; see README.md.")
    print("Run: mintline-audio serve")


def load_config(directory):
    path = directory / "config.json"
    if not path.exists():
        raise SystemExit("Run mintline-audio setup --host-ip <Windows LAN IP> first")
    return json.loads(path.read_text(encoding="utf-8"))


def local_stop_thread(app, loop):
    import msvcrt

    while not loop.is_closed():
        if msvcrt.kbhit() and msvcrt.getwch() == "\x1b":
            asyncio.run_coroutine_threadsafe(emergency_stop(app), loop)
        time.sleep(0.1)


def service_stop_thread(loop, events):
    import win32event

    try:
        while not loop.is_closed():
            if win32event.WaitForMultipleObjects(events, False, 200) != win32event.WAIT_TIMEOUT:
                # Graceful aiohttp exit runs normal session restoration and socket shutdown.
                def stop():
                    from aiohttp.web_runner import GracefulExit

                    raise GracefulExit()

                loop.call_soon_threadsafe(stop)
                break
    finally:
        for event in events:
            event.Close()


def serve(args):
    if os.name != "nt":
        raise SystemExit("The audio host requires Windows. Use 'demo' for simulated development.")
    from .desktop import desktop_status
    from .media import WindowsMedia
    from .routing import WindowsRouter
    from .windows import WindowsMixer
    from .windows_desktop import WindowsDesktop

    config = load_config(args.directory)
    if args.stop_event:
        from .service import settings

        if not host_settings_match(config, registered_host(settings())):
            raise RuntimeError(
                "Host configuration differs from installer settings. Stop the "
                "service and open Configure Mintline Audio to apply the settings."
            )
    if not config.get("audio_access_approved"):
        raise SystemExit("Host audio access has not been approved at setup")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.directory / "server.pem", args.directory / "server-key.pem")
    mixer = WindowsMixer()
    app = create_app(
        config,
        mixer,
        args.directory,
        router=WindowsRouter(mixer),
        media=WindowsMedia(),
        desktop=WindowsDesktop(),
    )

    async def start_keyboard(app):
        import win32api
        import win32event
        import win32security

        from .service import create_stop_event, maintenance_event_name

        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
        )
        try:
            sid = win32security.ConvertSidToStringSid(
                win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            )
        finally:
            token.Close()
        events = [create_stop_event(maintenance_event_name(os.getpid()), sid, administrators=True)]
        try:
            if args.stop_event:
                events.append(win32event.OpenEvent(win32event.SYNCHRONIZE, False, args.stop_event))
            threading.Thread(
                target=service_stop_thread, args=(asyncio.get_running_loop(), events), daemon=True
            ).start()
        except BaseException:
            for event in events:
                event.Close()
            raise
        if not args.stop_event:
            thread = threading.Thread(
                target=local_stop_thread, args=(app, asyncio.get_running_loop()), daemon=True
            )
            thread.start()

    app.on_startup.append(start_keyboard)
    if args.stop_event:
        app.cleanup_ctx.append(desktop_status)
    else:
        print(f"Authorized audio host: https://{config['host_ip']}:{config['port']}")
        print("Esc stops the active session. Ctrl+C shuts down the host.")
    web.run_app(app, host=config["host_ip"], port=config["port"], ssl_context=context)


def run_host(args):
    if not args.stop_event:
        with HostLock(args.directory):
            serve(args)
        return

    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        args.directory / "agent.log", maxBytes=256 * 1024, backupCount=1, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        with HostLock(args.directory):
            serve(args)
    except (Exception, SystemExit):
        logging.exception("Mintline Audio desktop agent could not serve HTTPS")
        raise
    finally:
        root.removeHandler(handler)
        handler.close()


def registered_host(values):
    return {
        "host_ip": values["HostIp"],
        "dns_names": [values["HostDns"]] if values["HostDns"] else [],
        "name": values["HostName"],
        "port": values["Port"],
    }


def host_settings_match(config, expected):
    return all(
        config.get(key, [] if key == "dns_names" else None) == value
        for key, value in expected.items()
    )


def configure(args):
    from .pairing import installed_owner_settings

    path = args.directory / "config.json"
    expected = registered_host(installed_owner_settings())
    config = load_config(args.directory) if path.is_file() else None
    if config is None or not host_settings_match(config, expected):
        try:
            with HostLock(args.directory):
                # An installer or another Configure window may have completed while we started.
                expected = registered_host(installed_owner_settings())
                config = load_config(args.directory) if path.is_file() else None
                if config is None:
                    args.host_ip = expected["host_ip"]
                    args.name = expected["name"]
                    args.port = expected["port"]
                    args.dns_name = expected["dns_names"]
                    setup(args, show_key=False)
                elif not host_settings_match(config, expected):
                    renew = (
                        config["host_ip"] != expected["host_ip"]
                        or config.get("dns_names", []) != expected["dns_names"]
                    )
                    print("Setup has new host settings.")
                    if renew:
                        print("Trust the new iphone-root-ca.cer after this change.")
                    if input("Apply these settings? Type YES: ").strip() != "YES":
                        raise SystemExit("No changes applied.")
                    if renew:
                        generate(args.directory, expected["host_ip"], expected["dns_names"])
                    config.update(expected)
                    atomic_json(path, config)
        except HostLockBusy as error:
            raise RuntimeError(
                "Stop the Mintline Audio service from the Windows tray or Services, "
                "then reopen Configure Mintline Audio. Start the service again after saving."
            ) from error
    if config is not None:
        print(f"Host URL: https://{config['host_ip']}:{config['port']}")
        for name in config.get("dns_names", []):
            print(f"DNS URL: https://{name}:{config['port']}")
        print(f"iPhone trust certificate: {args.directory / 'iphone-root-ca.cer'}")
    print("View or copy your key on the Setup completion screen or in Mintline Audio Pairing Keys.")
    input("Press Enter to close. ")


def demo(args):
    # HTTP is allowed only on loopback, where browsers treat it as a secure context.
    directory = args.directory / "demo"
    protect_directory(directory)
    config, token = new_config("SIMULATED AUDIO — development only", args.port, "127.0.0.1")
    print("SIMULATED HOST: no access to any real microphone, speaker, or Windows mixer.")
    print(f"Open http://localhost:{args.port} and pair with: {token}")
    app = create_app(config, SimulatedMixer(), directory, simulated=True, discovery=False)
    web.run_app(app, host="127.0.0.1", port=args.port)


def main():
    parser = argparse.ArgumentParser(description="Visible, paired Windows audio host")
    parser.add_argument("--directory", type=Path, default=default_directory())
    subcommands = parser.add_subparsers(dest="command", required=True)
    setup_parser = subcommands.add_parser("setup")
    setup_parser.add_argument("--host-ip", required=True)
    setup_parser.add_argument("--dns-name", action="append", default=[])
    setup_parser.add_argument("--name", default=socket.gethostname())
    setup_parser.add_argument("--port", type=int, default=8443)
    serving = subcommands.add_parser("serve")
    serving.add_argument("--stop-event", default=None, help=argparse.SUPPRESS)
    subcommands.add_parser("configure")
    subcommands.add_parser("runtime-check")
    installing = subcommands.add_parser("service-install")
    installing.add_argument("--account", required=True)
    installing.add_argument("--host-ip", required=True)
    installing.add_argument("--dns-name", default="")
    installing.add_argument("--name", default=socket.gethostname())
    installing.add_argument("--port", type=int, default=8443)
    subcommands.add_parser("service-uninstall")
    stopping = subcommands.add_parser("service-control")
    stopping.add_argument("action", choices=["start", "stop", "prepare-maintenance"])
    demo_parser = subcommands.add_parser("demo")
    demo_parser.add_argument("--port", type=int, default=8080)
    subcommands.add_parser("rotate-key")
    installer_key = subcommands.add_parser("installer-pairing-key")
    installer_key.add_argument("--copy", action="store_true")
    renewal = subcommands.add_parser("renew-certificate")
    renewal.add_argument("--host-ip", required=True)
    renewal.add_argument("--dns-name", action="append", default=None)
    args = parser.parse_args()
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    if args.command == "serve":
        run_host(args)
        return
    if args.command == "runtime-check":
        import sounddevice

        from .media import WindowsMedia
        from .routing import WindowsRouter
        from .windows import WindowsMixer
        from .windows_desktop import WindowsDesktop

        print("PortAudio:", sounddevice.get_portaudio_version())
        mixer = WindowsMixer()
        WindowsRouter(
            mixer
        )  # Import the packaged routing/WinRT dependencies without changing state.
        WindowsMedia()  # Load the frozen WinRT projections without sending a pause command.
        WindowsDesktop()  # Load the frozen window control dependencies without moving windows.
        print("Core Audio, routing, media, and desktop control modules imported successfully")
        from .tray import TrayIcon

        tray = TrayIcon(lambda: None, lambda: None)
        try:
            if not tray.ready.wait(5):
                raise RuntimeError("No notification-area window started")
            if not tray.branded:
                raise RuntimeError("Could not load both Mintline Audio tray icons")
            tray.update(True, "LIVE from test controller")
            tray.update(False, "No controllers connected")
            if " v" not in tray.status[1]:
                raise RuntimeError("The tray tooltip is missing the app version")
        finally:
            tray.close()
        return
    if args.command.startswith("service-"):
        from . import installation

        if args.command == "service-install":
            installation.install(args)
        elif args.command == "service-uninstall":
            installation.uninstall()
        elif args.action == "prepare-maintenance":
            installation.stop_for_maintenance()
        else:
            installation.service_control(args.action)
        return
    if args.command == "installer-pairing-key":
        from .pairing import copy_key, installed_owner_settings, read_key

        try:
            installed_owner_settings()
            key = read_key(args.directory)
            if key is None:
                raise SystemExit(2)
            if args.copy:
                import win32api
                import win32gui

                hwnd = win32gui.CreateWindow(
                    "STATIC", "", 0, 0, 0, 0, 0, 0, 0, win32api.GetModuleHandle(None), None
                )
                try:
                    copy_key(key, hwnd)
                finally:
                    win32gui.DestroyWindow(hwnd)
            else:
                print(key)
        except Exception:
            raise SystemExit(1) from None
        return
    if args.command == "configure":
        try:
            configure(args)
        except (OSError, RuntimeError, ValueError, SystemExit) as error:
            print(f"Configure Mintline Audio: {error}", file=sys.stderr)
            if sys.stdin.isatty():
                input("Press Enter to close. ")
            raise SystemExit(1) from None
        return
    lock_directory = args.directory / "demo" if args.command == "demo" else args.directory
    with HostLock(lock_directory):
        if args.command == "setup":
            setup(args)
        elif args.command == "demo":
            demo(args)
        elif args.command == "rotate-key":
            from .pairing import rotate_key

            token = rotate_key(args.directory)
            print(f"New pairing key: {token}\nStart the host and pair with the new key.")
        elif args.command == "renew-certificate":
            address = ipaddress.ip_address(args.host_ip)
            if address.version != 4 or not address.is_private or address.is_loopback:
                parser.error("Supply the host's private LAN IPv4 address")
            config = load_config(args.directory)
            names = args.dns_name if args.dns_name is not None else config.get("dns_names", [])
            generate(args.directory, args.host_ip, names)
            config["host_ip"] = args.host_ip
            config["dns_names"] = names
            atomic_json(args.directory / "config.json", config)
            print(
                "Restart the host and install/trust the NEW iphone-root-ca.cer on every controller."
            )


if __name__ == "__main__":
    main()
