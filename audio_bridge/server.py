from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import re
import time
from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from aiohttp import WSMsgType, web

from . import __version__
from .config import authorized
from .discovery import LanRegistry
from .media import SimulatedMedia
from .routing import SimulatedRouter
from .session import Session

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"
CONFIG = web.AppKey("config", dict)
SESSION = web.AppKey("session", Session)
REGISTRY = web.AppKey("registry", LanRegistry)
LIMITER = web.AppKey("limiter", dict)
SOCKETS = web.AppKey("sockets", set)
CONTROLLERS = web.AppKey("controllers", dict)
PAIRING_COOKIE = "__Host-mintline-audio"
PAIRING_LIFETIME = 365 * 24 * 60 * 60
PAIRING_COOKIE_OPTIONS = dict(secure=True, httponly=True, samesite="Strict")


class Desktop(Protocol):
    def is_shown(self) -> bool: ...
    def set_shown(self, shown: bool, still_owned: Callable[[], bool]) -> None: ...


DESKTOP = web.AppKey[Desktop]("desktop")


def check_attempt(request):
    now = time.monotonic()
    limiter = request.app[LIMITER]
    # Bound memory even when many IPs fail authentication.
    for key in list(limiter):
        if not limiter[key] or limiter[key][-1] < now - 60:
            del limiter[key]
    key = request.remote or "unknown"
    if key not in limiter and len(limiter) >= 1024:
        raise web.HTTPTooManyRequests(text="Too many authentication attempts")
    attempts = limiter[key]
    while attempts and attempts[0] < now - 60:
        attempts.popleft()
    if len(attempts) >= 10:
        raise web.HTTPTooManyRequests(text="Wait a minute before retrying pairing")
    attempts.append(now)


def pairing_signature(request, expires):
    key = bytes.fromhex(request.app[CONFIG]["token_hash"])
    return hmac.digest(
        key, f"mintline-audio:browser:v1:{request.host}:{expires}".encode(), "sha256"
    )


def browser_authorized(request):
    if not request.secure:
        return False
    saved = request.cookies.get(PAIRING_COOKIE, "")
    parts = re.fullmatch(r"([0-9]{10})\.([a-f0-9]{64})", saved)
    if not parts:
        return False
    expires, signature = parts.groups()
    return int(expires) > time.time() and hmac.compare_digest(
        bytes.fromhex(signature), pairing_signature(request, expires)
    )


def remember_browser(request, response):
    expires = int(time.time()) + PAIRING_LIFETIME
    response.set_cookie(
        PAIRING_COOKIE,
        f"{expires}.{pairing_signature(request, expires).hex()}",
        max_age=PAIRING_LIFETIME,
        **PAIRING_COOKIE_OPTIONS,
    )


def require_auth(request, *, allow_browser=False):
    check_attempt(request)
    header = request.headers.get("Authorization", "")
    use_browser = allow_browser and not header
    valid = (
        browser_authorized(request)
        if use_browser
        else authorized(request.app[CONFIG], header.removeprefix("Bearer "))
    )
    if not valid:
        raise web.HTTPUnauthorized(text="Invalid pairing key")
    request.app[LIMITER].pop(request.remote or "unknown", None)
    return use_browser


@web.middleware
async def security(request, handler):
    origin = request.headers.get("Origin")
    expected = f"{request.scheme}://{request.host}"
    if origin and origin != expected:
        raise web.HTTPForbidden(text="Cross-origin requests are not accepted")
    try:
        response = await handler(request)
    except web.HTTPException as error:
        response = web.Response(status=error.status, text=error.text, headers=error.headers)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self' blob:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    return response


def state(app, owner=None):
    session = app[SESSION]
    desktop = app.get(DESKTOP)
    return dict(
        type="state",
        active=session.active,
        owned=owner is not None and session.owner is owner,
        simulated=session.simulated,
        controls=session.mixer.controls(),
        devices=session.mixer.audio_devices(),
        streamDevices=dict(input=session.devices[0], output=session.devices[1]),
        hostMicEnabled=session.host_mic_enabled,
        canToggleDesktop=desktop is not None,
        desktopShown=desktop is not None and desktop.is_shown(),
        mediaPaused=session.paused_player is not None,
        appsMuted=bool(session.muted_apps),
        routes=[session.router.public(item) for item in session.router.snapshot()]
        if session.router
        else [],
        routeDevices=session.router.devices() if session.router else [],
    )


async def metadata(request):
    config = request.app[CONFIG]
    return web.json_response(
        dict(
            id=config["id"],
            name=config["name"],
            simulated=request.app[SESSION].simulated,
            app_version=__version__,
            active=request.app[SESSION].active,
            servers=request.app[REGISTRY].servers(),
        )
    )


async def get_state(request):
    remembered = require_auth(request, allow_browser=True)
    response = web.json_response(state(request.app))
    if remembered:
        remember_browser(request, response)
    return response


async def media_artwork(request):
    session = request.app[SESSION]
    artwork = session.media_artwork
    # This short-lived capability is issued only over an authorized WebSocket.
    if artwork is None or request.headers.get("X-Media-Artwork") != artwork[0]:
        raise web.HTTPNotFound()
    return web.Response(body=artwork[2], content_type=artwork[1])


async def pair_browser(request):
    if not request.secure:
        raise web.HTTPForbidden(text="Remembering pairing requires HTTPS")
    require_auth(request)
    response = web.Response(status=204)
    remember_browser(request, response)
    return response


async def forget_browser(request):
    response = web.Response(status=204)
    response.del_cookie(PAIRING_COOKIE, **PAIRING_COOKIE_OPTIONS)
    return response


async def static_file(request):
    name = request.match_info.get("name", "index.html")
    if name not in {
        "index.html",
        "app.js",
        "mixer-view.js",
        "icons.js",
        "control-icons.woff2",
        "control-icons.LICENSE.txt",
        "audio-worklet.js",
        "styles.css",
        "manifest.webmanifest",
        "service-worker.js",
        "offline.html",
        "offline.css",
        "apple-touch-icon.png",
        "icon-192.png",
        "icon-512.png",
    }:
        raise web.HTTPNotFound()
    if name == "manifest.webmanifest":
        return web.FileResponse(WEB / name, headers={"Content-Type": "application/manifest+json"})
    return web.FileResponse(WEB / name)


async def capture_sender(ws, stream):
    while True:
        packet = await stream.capture.get()
        if packet is None:
            raise RuntimeError("Windows audio device stopped unexpectedly")
        await ws.send_bytes(packet)


async def send_now_playing(ws, session):
    media = await session.now_playing(ws)
    if not ws.closed:
        with contextlib.suppress(ConnectionError):
            await ws.send_json(dict(type="now_playing", media=media))


async def websocket(request):
    check_attempt(request)
    if len(request.app[SOCKETS]) >= 8:
        raise web.HTTPServiceUnavailable(text="Too many controllers connected")
    ws = web.WebSocketResponse(max_msg_size=8192, heartbeat=5, compress=False)
    await ws.prepare(request)
    request.app[SOCKETS].add(ws)
    session = request.app[SESSION]
    desktop = request.app.get(DESKTOP)
    sender = None
    media_query = None
    try:
        message = await asyncio.wait_for(ws.receive(), timeout=5)
        if message.type != WSMsgType.TEXT:
            await ws.close(code=1008, message=b"Authenticate first")
            return ws
        auth = json.loads(message.data)
        if not isinstance(auth, dict) or auth.get("type") != "auth":
            await ws.close(code=1008, message=b"Authenticate first")
            return ws
        token = auth.get("token")
        using_cookie = token is None and request.headers.get("Origin")
        valid = (
            browser_authorized(request) if using_cookie else authorized(request.app[CONFIG], token)
        )
        if not valid:
            await ws.close(code=1008, message=b"Invalid pairing key")
            return ws
        request.app[LIMITER].pop(request.remote or "unknown", None)
        request.app[CONTROLLERS][ws] = request.remote or "unknown address"
        await ws.send_json(state(request.app, ws))
        while not ws.closed:
            message = await asyncio.wait_for(ws.receive(), timeout=12)
            if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
                break
            if message.type == WSMsgType.BINARY:
                if session.owner is not ws:
                    raise ValueError("No active audio session belongs to this connection")
                session.stream.receive(message.data)
                continue
            if message.type != WSMsgType.TEXT:
                continue
            command = json.loads(message.data)
            if not isinstance(command, dict):
                raise ValueError("Expected a command object")
            action = command.get("type")
            if action == "ping":
                pong = dict(type="pong")
                if desktop is not None and session.owner is ws:
                    pong["desktopShown"] = desktop.is_shown()
                await ws.send_json(pong)
                continue
            try:
                if action == "start":
                    session.start(
                        ws,
                        command.get("input"),
                        command.get("output"),
                        host_mic_enabled=command.get("hostMicEnabled", True),
                    )
                    sender = asyncio.create_task(capture_sender(ws, session.stream))
                    # A failed sender must also close the session and trigger restoration.
                    sender.add_done_callback(
                        lambda task: (
                            asyncio.create_task(ws.close())
                            if not task.cancelled() and task.exception()
                            else None
                        )
                    )
                elif action == "end":
                    if session.owner is not ws:
                        raise ValueError("This connection does not own the active session")
                    if type(command.get("keepMutes", False)) is not bool:
                        raise ValueError("keepMutes must be boolean")
                    if media_query:
                        media_query.cancel()
                        media_query = None
                    if sender:
                        sender.cancel()
                        await asyncio.gather(sender, return_exceptions=True)
                        sender = None
                    errors = session.end(command.get("keepMutes", False))
                    await ws.send_json(dict(type="ended", errors=errors))
                    continue
                elif action == "state":
                    pass
                elif action == "now_playing":
                    if media_query is None or media_query.done():
                        media_query = asyncio.create_task(send_now_playing(ws, session))
                    continue
                elif (
                    action in ("pause_media", "pause_and_mute_apps", "playback")
                    and session.owner is ws
                ):
                    result = {"type": "media_pause"}
                    paused = command.get("paused", True)
                    if type(paused) is not bool:
                        raise ValueError("Media pause must be on or off")
                    selection = command.get("id") if action == "playback" else None
                    if action == "playback" and not isinstance(selection, str):
                        raise ValueError("Select a current media player")
                    if media_query:
                        media_query.cancel()
                        media_query = None
                    combined = action == "pause_and_mute_apps"
                    if combined and not paused:
                        session.control({"type": "mute_apps", "muted": False})
                        result["appsUnmuted"] = True
                    try:
                        changed = await session.set_media_paused(ws, paused, selection=selection)
                        if not paused:
                            result["resumed"] = changed
                    except ValueError as error:
                        result["error"] = str(error)
                    if session.owner is not ws or ws.closed:
                        break
                    if combined and paused:
                        try:
                            session.control({"type": "mute_apps"})
                        except (ValueError, KeyError) as error:
                            result["muteError"] = str(error)
                        else:
                            result["appsMuted"] = True
                    if combined or "paused" in command:
                        await ws.send_json(state(request.app, ws))
                    await ws.send_json(result)
                    continue
                elif action == "toggle_desktop" and session.owner is ws:
                    if desktop is None:
                        raise ValueError("Show desktop is unavailable on this host.")
                    shown = command["shown"] if "shown" in command else not desktop.is_shown()
                    if type(shown) is not bool:
                        raise ValueError("Show desktop must be on or off.")
                    result = dict(type="desktop_toggled")
                    try:
                        await asyncio.to_thread(
                            desktop.set_shown, shown, lambda: session.owner is ws and not ws.closed
                        )
                    except ValueError as error:
                        result["error"] = str(error)
                    if session.owner is ws and not ws.closed:
                        result["desktopShown"] = desktop.is_shown()
                        await ws.send_json(result)
                    continue
                elif action == "devices" and session.owner is ws:
                    result = {"devicesChanged": True}
                    try:
                        session.switch_devices(
                            command.get("input", session.devices[0]),
                            command.get("output", session.devices[1]),
                            host_mic_enabled=command.get(
                                "hostMicEnabled", session.host_mic_enabled
                            ),
                        )
                    except ValueError as error:
                        result["deviceError"] = str(error)
                    await ws.send_json({**state(request.app, ws), **result})
                    continue
                elif session.owner is ws:
                    session.control(command)
                else:
                    raise ValueError("Start your own session before changing audio")
                await ws.send_json(state(request.app, ws))
            except (ValueError, KeyError) as error:
                await ws.send_json(dict(type="error", message=str(error)))
            except Exception:
                log.exception("Audio operation failed")
                await ws.send_json(
                    dict(
                        type="error",
                        message=(
                            "Windows audio operation failed. "
                            "Check the host console and audio permissions."
                        ),
                    )
                )
                break
    except (TimeoutError, ValueError, ConnectionError):
        await ws.close(code=1008, message=b"Invalid message or controller timed out")
    except Exception:
        log.exception("Controller connection failed")
    finally:
        # Restore synchronously before any cancellation point. A disconnected aiohttp
        # handler may receive another cancellation while awaiting sender cleanup.
        if session.owner is ws:
            errors = session.end()
            if errors:
                log.error("Recovery required: %s", errors)
        request.app[SOCKETS].discard(ws)
        request.app[CONTROLLERS].pop(ws, None)
        if media_query:
            media_query.cancel()
        if sender:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        await ws.close()
    return ws


async def emergency_stop(app):
    owner = app[SESSION].owner
    errors = app[SESSION].end()
    if owner is not None:
        await owner.close(code=1001, message=b"Host stopped the session")
    if errors:
        log.error("Restoration needs attention: %s", errors)


def create_app(
    config,
    mixer,
    directory,
    simulated=False,
    discovery=True,
    router=None,
    media=None,
    *,
    desktop=None,
):
    app = web.Application(middlewares=[security], client_max_size=8192)
    app[CONFIG] = config
    if router is None and simulated:
        router = SimulatedRouter()
    if media is None and simulated:
        media = SimulatedMedia()
    app[SESSION] = Session(mixer, directory, simulated, router, media)
    app[REGISTRY] = LanRegistry(config)
    app[LIMITER] = defaultdict(deque)
    app[SOCKETS] = set()
    app[CONTROLLERS] = {}
    if desktop is not None:
        app[DESKTOP] = desktop
    app.router.add_get("/", static_file)
    app.router.add_get("/api/servers", metadata)
    app.router.add_get("/api/state", get_state)
    app.router.add_get("/api/media-artwork", media_artwork)
    app.router.add_post("/api/pair", pair_browser)
    app.router.add_delete("/api/pair", forget_browser)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/{name}", static_file)

    async def startup(app):
        errors = app[SESSION].recover()
        if errors:
            raise RuntimeError("Cannot restore previous audio settings: " + "; ".join(errors))
        if discovery:
            await app[REGISTRY].start()

    async def shutdown(app):
        await emergency_stop(app)
        for ws in list(app[SOCKETS]):
            with contextlib.suppress(ConnectionError):
                await ws.close(code=1001, message=b"Host shutting down")
        await app[REGISTRY].close()

    app.on_startup.append(startup)
    app.on_shutdown.append(shutdown)
    return app
