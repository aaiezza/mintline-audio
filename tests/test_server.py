import asyncio
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, WSMsgType
from aiohttp.test_utils import TestServer

from audio_bridge.audio import PACKET_BYTES
from audio_bridge.backend import SimulatedMixer
from audio_bridge.config import new_config
from audio_bridge.server import SESSION, create_app, emergency_stop


@pytest.fixture
async def host(tmp_path):
    config, token = new_config("Test host", 8443, "192.168.1.4")
    mixer = SimulatedMixer()
    app = create_app(config, mixer, tmp_path, simulated=True, discovery=False)
    async with TestServer(app) as server, ClientSession() as client:
        yield server, client, token, mixer


async def connect(host):
    server, client, token, _ = host
    ws = await client.ws_connect(server.make_url("/ws"))
    await ws.send_json(dict(type="auth", token=token))
    initial = await ws.receive_json(timeout=2)
    assert initial["type"] == "state"
    return ws


async def wait_idle(server):
    async with asyncio.timeout(2):
        await server.app[SESSION].idle.wait()


async def test_static_assets_and_api_auth(host):
    server, client, token, _ = host
    for path in [
        "/",
        "/app.js",
        "/mixer-view.js",
        "/icons.js",
        "/control-icons.woff2",
        "/control-icons.LICENSE.txt",
        "/styles.css",
        "/audio-worklet.js",
        "/service-worker.js",
        "/offline.html",
        "/offline.css",
        "/apple-touch-icon.png",
        "/icon-192.png",
        "/icon-512.png",
    ]:
        response = await client.get(server.make_url(path))
        assert response.status == 200
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    manifest = await client.get(server.make_url("/manifest.webmanifest"))
    assert manifest.content_type == "application/manifest+json"
    assert (await manifest.json(content_type=None))["display"] == "standalone"
    response = await client.get(server.make_url("/api/state"))
    assert response.status == 401
    response = await client.get(
        server.make_url("/api/state"), headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status == 200
    assert not (await response.json())["active"]
    assert (await client.get(server.make_url("/config.json"))).status == 404


async def test_websocket_requires_auth_before_audio(host):
    server, client, _, _ = host
    ws = await client.ws_connect(server.make_url("/ws"))
    await ws.send_json(dict(type="start"))
    assert (await ws.receive(timeout=2)).type == WSMsgType.CLOSE
    assert not server.app[SESSION].active


async def test_foreign_origin_is_rejected(host):
    server, client, _, _ = host
    response = await client.get(
        server.make_url("/api/servers"), headers={"Origin": "https://foreign.example"}
    )
    assert response.status == 403


async def test_pairing_cookie_requires_https_and_same_origin(host):
    server, client, token, _ = host
    url = server.make_url("/api/pair")
    response = await client.post(url, headers={"Authorization": f"Bearer {token}"})
    assert response.status == 403
    assert not response.cookies
    response = await client.delete(url, headers={"Origin": "https://foreign.example"})
    assert response.status == 403
    assert not response.cookies


async def test_pairing_attempts_are_rate_limited(host):
    server, client, _, _ = host
    for _ in range(10):
        assert (await client.get(server.make_url("/api/state"))).status == 401
    assert (await client.get(server.make_url("/api/state"))).status == 429


async def test_full_duplex_session_mixer_and_restore(host):
    server, _, _, mixer = host
    before = mixer.controls()
    ws = await connect(host)
    await ws.send_json(dict(type="start"))
    assert (await ws.receive_json(timeout=2))["owned"]
    frame = b"\x12\x34" * (PACKET_BYTES // 2)
    await ws.send_bytes(frame)
    result = await ws.receive(timeout=2)
    assert result.type == WSMsgType.BINARY and result.data == frame
    await ws.send_json(dict(type="mute_all"))
    assert all(item["muted"] for item in (await ws.receive_json(timeout=2))["controls"])
    await ws.send_json(dict(type="end", keepMutes=False))
    assert await ws.receive_json(timeout=2) == dict(type="ended", errors=[])
    assert mixer.controls() == before
    assert not server.app[SESSION].journal.exists()
    await ws.close()


async def test_second_controller_cannot_control_or_disconnect_first(host):
    first = await connect(host)
    await first.send_json(dict(type="start"))
    await first.receive_json(timeout=2)
    second = await connect(host)
    await second.send_json(dict(type="now_playing"))
    assert await second.receive_json(timeout=2) == dict(type="now_playing", media=None)
    for action in [
        dict(type="start"),
        dict(type="mute_all"),
        dict(type="pause_media"),
        dict(type="playback", id="other", paused=False),
        dict(type="pause_and_mute_apps"),
        dict(type="end"),
        dict(type="devices", output=2),
    ]:
        await second.send_json(action)
        assert (await second.receive_json(timeout=2))["type"] == "error"
    await second.close()
    assert host[0].app[SESSION].active
    assert host[0].app[SESSION].media.playing
    await first.close()
    await wait_idle(host[0])


async def test_show_desktop_toggles_only_for_the_broadcast_owner(tmp_path):
    config, token = new_config("Test host", 8443, "192.168.1.4")
    mixer = SimulatedMixer()
    changes = []

    def set_shown(shown, still_owned):
        assert still_owned()
        changes.append(shown)

    desktop = SimpleNamespace(is_shown=lambda: bool(changes and changes[-1]), set_shown=set_shown)
    app = create_app(config, mixer, tmp_path, simulated=True, discovery=False, desktop=desktop)
    async with TestServer(app) as server, ClientSession() as client:
        host = (server, client, token, mixer)
        async with await connect(host) as owner, await connect(host) as observer:
            await owner.send_json(dict(type="toggle_desktop"))
            assert (await owner.receive_json(timeout=2))["type"] == "error"
            await owner.send_json(dict(type="start"))
            assert (await owner.receive_json(timeout=2))["canToggleDesktop"]
            await observer.send_json(dict(type="toggle_desktop"))
            assert (await observer.receive_json(timeout=2))["type"] == "error"
            assert changes == []
            for shown in (True, False):
                await owner.send_json(dict(type="toggle_desktop", shown=shown))
                assert await owner.receive_json(timeout=2) == dict(
                    type="desktop_toggled", desktopShown=shown
                )
                await owner.send_json(dict(type="ping"))
                assert await owner.receive_json(timeout=2) == dict(type="pong", desktopShown=shown)
            assert changes == [True, False]
            assert app[SESSION].active


async def test_now_playing_shows_locally_paused_media_and_targets_the_displayed_player(host):
    server, _, _, _ = host
    media = server.app[SESSION].media
    media.playing = False
    async with await connect(host) as ws:
        await ws.send_json(dict(type="start"))
        await ws.receive_json(timeout=2)
        await ws.send_json(dict(type="now_playing"))
        displayed = (await ws.receive_json(timeout=2))["media"]
        assert displayed["title"] == "Demo track" and displayed["artist"] == "Demo artist"
        assert not displayed["playing"] and displayed["canToggle"]
        await ws.send_json(dict(type="playback", id="stale", paused=False))
        await ws.receive_json(timeout=2)
        assert "media player changed" in (await ws.receive_json(timeout=2))["error"]
        assert not media.playing
        await ws.send_json(dict(type="playback", id=displayed["id"], paused=False))
        await ws.receive_json(timeout=2)
        assert (await ws.receive_json(timeout=2))["resumed"]
        assert media.playing


async def test_pause_media_is_independent_of_mixer_and_does_not_resume_on_end(host):
    server, _, _, mixer = host
    state = server.app[SESSION]
    before = mixer.controls()
    async with await connect(host) as ws:
        await ws.send_json(dict(type="pause_media"))
        assert (await ws.receive_json(timeout=2))["type"] == "error"
        assert state.media.playing
        await ws.send_json(dict(type="start"))
        await ws.receive_json(timeout=2)
        await ws.send_json(dict(type="pause_media", paused=True))
        assert (await ws.receive_json(timeout=2))["mediaPaused"]
        assert (await ws.receive_json(timeout=2)) == dict(type="media_pause")
        assert not state.media.playing
        assert mixer.controls() == before
        await ws.send_json(dict(type="pause_media", paused=False))
        assert not (await ws.receive_json(timeout=2))["mediaPaused"]
        assert (await ws.receive_json(timeout=2))["resumed"]
        assert state.media.playing and mixer.controls() == before
        await ws.send_json(dict(type="pause_media"))
        assert (await ws.receive_json(timeout=2))["type"] == "media_pause"
        assert state.active
        await ws.send_json(dict(type="end"))
        assert (await ws.receive_json(timeout=2))["type"] == "ended"
        assert not state.media.playing


async def test_media_artwork_requires_current_capability(host):
    server, client, _, _ = host
    media = server.app[SESSION].media
    media.artwork = ("image/png", b"\x89PNG\r\n\x1a\nartwork")
    url = server.make_url("/api/media-artwork")

    async with await connect(host) as ws:
        await ws.send_json(dict(type="now_playing"))
        idle_media = (await ws.receive_json(timeout=2))["media"]
        assert idle_media["title"] == "Demo track" and idle_media["id"] is None
        idle_headers = {"X-Media-Artwork": idle_media["artwork"]}
        assert (await client.get(url, headers=idle_headers)).status == 200
        await ws.send_json(dict(type="playback", id="fake", paused=True))
        assert (await ws.receive_json(timeout=2))["type"] == "error"
        assert media.playing

        await ws.send_json(dict(type="start"))
        await ws.receive_json(timeout=2)
        assert (await client.get(url)).status == 404
        assert (await client.get(url, headers=idle_headers)).status == 404
        await ws.send_json(dict(type="now_playing"))
        key = (await ws.receive_json(timeout=2))["media"]["artwork"]
        headers = {"X-Media-Artwork": key}
        response = await client.get(url, headers=headers)
        assert response.content_type == "image/png"
        assert response.headers["Cache-Control"] == "no-store"
        assert await response.read() == media.artwork[1]

        await ws.send_json(dict(type="now_playing"))
        assert (await ws.receive_json(timeout=2))["media"]["artwork"] == key
        await ws.send_json(dict(type="end"))
        assert (await ws.receive_json(timeout=2))["type"] == "ended"
        assert (await client.get(url, headers=headers)).status == 404


@pytest.mark.parametrize("playing", [True, False])
async def test_pause_and_mute_apps_pauses_first_and_restores_mutes(host, monkeypatch, playing):
    server, _, _, mixer = host
    media = server.app[SESSION].media
    before = mixer.controls()
    media.playing = playing
    try_pause = media.pause
    try_resume = media.resume
    pause_attempts = []

    async def pause(still_owned):
        assert mixer.controls() == before
        pause_attempts.append(True)
        return await try_pause(still_owned)

    async def resume(player):
        assert mixer.controls() == before
        return await try_resume(player)

    monkeypatch.setattr(media, "pause", pause)
    monkeypatch.setattr(media, "resume", resume)
    async with await connect(host) as ws:
        await ws.send_json(dict(type="start"))
        await ws.receive_json(timeout=2)
        await ws.send_json(dict(type="pause_and_mute_apps"))
        updated = await ws.receive_json(timeout=2)
        assert updated["owned"]
        muted = [control["id"] for control in updated["controls"] if control["muted"]]
        assert muted == ["app:demo"]
        result = await ws.receive_json(timeout=2)
        assert result["type"] == "media_pause" and result["appsMuted"]
        assert pause_attempts == [True] and not media.playing
        if playing:
            assert "error" not in result
        else:
            assert "already paused" in result["error"]
        await ws.send_json(dict(type="pause_and_mute_apps", paused=False))
        updated = await ws.receive_json(timeout=2)
        assert not updated["appsMuted"] and not updated["mediaPaused"]
        result = await ws.receive_json(timeout=2)
        assert result["appsUnmuted"] and result["resumed"] is playing
        assert media.playing is playing
        await ws.send_json(dict(type="end"))
        assert (await ws.receive_json(timeout=2))["type"] == "ended"
        assert mixer.controls() == before


async def test_pause_and_mute_apps_cannot_mute_after_a_local_stop(host, monkeypatch):
    server, _, _, mixer = host
    session = server.app[SESSION]
    before = mixer.controls()
    pausing = asyncio.Event()
    resume = asyncio.Event()

    async def pause(still_owned):
        pausing.set()
        await resume.wait()
        assert not still_owned()
        raise ValueError("Broadcast ended while pausing")

    monkeypatch.setattr(session.media, "pause", pause)
    async with await connect(host) as ws:
        await ws.send_json(dict(type="start"))
        await ws.receive_json(timeout=2)
        await ws.send_json(dict(type="pause_and_mute_apps"))
        await asyncio.wait_for(pausing.wait(), timeout=2)
        session.end()
        resume.set()
        assert (await ws.receive(timeout=2)).type == WSMsgType.CLOSE
        assert mixer.controls() == before


async def test_switching_keeps_owner_audio_and_mixer_recovery(host):
    server, _, _, mixer = host
    before = mixer.controls()
    ws = await connect(host)
    await ws.send_json(dict(type="start", input=0, output=1))
    await ws.receive_json(timeout=2)
    await ws.send_json(dict(type="mute_apps"))
    await ws.receive_json(timeout=2)
    session = server.app[SESSION]
    owner = session.owner
    await ws.send_json(dict(type="devices", output=2))
    status = await ws.receive_json(timeout=2)
    assert status["owned"] and status["devicesChanged"]
    assert status["streamDevices"] == dict(input=0, output=2)
    assert session.owner is owner and mixer.values["app:demo"]["muted"]
    await ws.send_json(dict(type="devices", input=True))
    status = await ws.receive_json(timeout=2)
    assert "Invalid input" in status["deviceError"] and status["owned"]
    frame = b"\x12\x34" * (PACKET_BYTES // 2)
    await ws.send_bytes(frame)
    assert (await ws.receive(timeout=2)).data == frame
    await ws.close()
    await wait_idle(server)
    assert mixer.controls() == before


async def test_network_disconnect_restores_audio(host):
    server, _, _, mixer = host
    before = mixer.controls()
    ws = await connect(host)
    await ws.send_json(dict(type="start"))
    await ws.receive_json(timeout=2)
    await ws.send_json(dict(type="mute_all"))
    await ws.receive_json(timeout=2)
    await ws.close()
    await wait_idle(server)
    assert mixer.controls() == before


async def test_emergency_stop_revokes_live_access(host):
    server, _, _, mixer = host
    before = mixer.controls()
    ws = await connect(host)
    await ws.send_json(dict(type="start"))
    await ws.receive_json(timeout=2)
    await ws.send_json(dict(type="mute_all"))
    await ws.receive_json(timeout=2)
    await emergency_stop(server.app)
    assert not server.app[SESSION].active
    assert mixer.controls() == before
    await ws.close()


async def test_keep_mutes_and_malformed_pcm(host):
    server, _, _, mixer = host
    ws = await connect(host)
    await ws.send_json(dict(type="start"))
    await ws.receive_json(timeout=2)
    await ws.send_json(dict(type="mute_all"))
    await ws.receive_json(timeout=2)
    await ws.send_json(dict(type="end", keepMutes=True))
    await ws.receive_json(timeout=2)
    assert all(item["muted"] for item in mixer.controls())
    await ws.send_json(dict(type="start"))
    await ws.receive_json(timeout=2)
    await ws.send_bytes(b"bad frame")
    assert (await ws.receive(timeout=2)).type == WSMsgType.CLOSE
    await wait_idle(server)
    assert all(item["muted"] for item in mixer.controls())


async def test_json_array_does_not_bypass_command_validation(host):
    server, client, _, _ = host
    ws = await client.ws_connect(server.make_url("/ws"))
    await ws.send_json([])
    assert (await ws.receive(timeout=2)).type == WSMsgType.CLOSE
    assert not server.app[SESSION].active
