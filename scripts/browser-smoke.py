"""Optional real-browser test: pip install -e '.[browser]' && playwright install chromium."""

import asyncio
import re
import ssl
import tempfile
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestServer
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from playwright.async_api import async_playwright, expect

from audio_bridge.backend import SimulatedMixer
from audio_bridge.certificates import generate
from audio_bridge.config import new_config, token_digest
from audio_bridge.server import SESSION, WEB, create_app


async def launch_controller(playwright, profile, certificate):
    key = x509.load_pem_x509_certificate(certificate.read_bytes()).public_key()
    spki = key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    certificate_pin = b64encode(sha256(spki).digest()).decode("ascii")
    return await playwright.chromium.launch_persistent_context(
        profile,
        args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required",
            f"--ignore-certificate-errors-spki-list={certificate_pin}",
        ],
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
        permissions=["microphone"],
    )


async def main():
    config, token = new_config("Simulated Windows host", 8443, "192.168.1.4")
    mixer = SimulatedMixer()
    before = mixer.controls()
    desktop_shown = False

    def set_desktop_shown(shown, still_owned):
        nonlocal desktop_shown
        assert still_owned()
        desktop_shown = shown

    desktop = SimpleNamespace(is_shown=lambda: desktop_shown, set_shown=set_desktop_shown)
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory)
        generate(data, "127.0.0.1")
        certificate = data / "server.pem"
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(certificate, data / "server-key.pem")
        app = create_app(config, mixer, data, simulated=True, discovery=False, desktop=desktop)
        app[SESSION].media.artwork = ("image/png", (WEB / "icon-192.png").read_bytes())
        server = TestServer(app)
        await server.start_server(ssl=tls)
        async with server, async_playwright() as playwright:
            url = str(server.make_url("/"))
            context = await launch_controller(playwright, data / "profile", certificate)
            page = context.pages[0]
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(url)
            assert await page.evaluate("""async () => {
              const glyph = document.querySelector('#refresh .control-icon');
              const style = getComputedStyle(glyph, '::before');
              const fonts = await document.fonts.load(style.font, style.content.slice(1, -1));
              return fonts.some(font => font.status === 'loaded');
            }""")
            network_hint = "Are you on the same network as the host?"
            await page.route("**/api/servers", lambda route: route.abort())
            await page.locator("#refresh").click()
            await expect(page.locator("#notice")).to_contain_text(network_hint)
            await page.unroute("**/api/servers")
            await page.locator("#refresh").click()
            await expect(page.locator("#notice")).not_to_contain_text(network_hint)
            await page.route("**/api/pair", lambda route: route.abort())
            await page.locator("#token").fill(token)
            await page.locator("#pair-button").click()
            await expect(page.locator("#notice")).to_contain_text(network_hint)
            await page.unroute("**/api/pair")
            await page.locator("#token").fill("incorrect-key")
            await page.locator("#pair-button").click()
            await expect(page.locator("#notice")).to_have_text("Invalid pairing key")
            await page.locator("#token").fill(token)
            await page.locator("#pair-button").click()
            await page.locator("#start").wait_for(state="visible")
            await expect(page.locator("#desktop-toggle")).to_be_hidden()
            await expect(page.locator("#app-version")).to_have_text(
                re.compile(r"Mintline Audio v.+")
            )
            await expect(page.locator("#media-title")).to_have_text("Demo track")
            await expect(page.locator("#media-artwork")).to_be_visible()
            await expect(page.locator("#media-playback")).to_be_disabled()
            await page.get_by_label("Default mixer output").select_option("output:headphones")
            assert page.url == url
            assert not await page.evaluate("sessionStorage.getItem('mintline-audio-key')")
            assert not await page.evaluate("document.cookie")
            (cookie,) = await context.cookies(url)
            assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict"
            assert cookie["expires"] > 0 and token not in cookie["value"]
            await page.wait_for_function(
                "() => Boolean(navigator.serviceWorker?.controller)", timeout=8000
            )
            cached_paths = await page.evaluate("""async () => {
              const [name] = await caches.keys();
              const cache = await caches.open(name);
              return (await cache.keys()).map((request) => new URL(request.url).pathname).sort();
            }""")
            assert cached_paths == ["/icon-192.png", "/offline.css", "/offline.html"]
            await context.close()
            context = await launch_controller(playwright, data / "profile", certificate)
            page = context.pages[0]
            page.on("pageerror", lambda error: errors.append(str(error)))
            await context.set_offline(True)
            await page.goto(url)
            await expect(page.get_by_role("heading", name="Can’t reach the host")).to_be_visible()
            await expect(page.get_by_text(network_hint)).to_be_visible()
            await page.wait_for_function(
                "() => document.querySelector('main img').naturalWidth === 192"
            )
            assert not app[SESSION].active
            await context.set_offline(False)
            await page.get_by_role("link", name="Try again").click()
            await expect(page.locator("#start")).to_be_visible()
            assert not app[SESSION].active
            await expect(page.get_by_label("Default mixer output")).to_have_value(
                "output:headphones"
            )
            await page.locator("#start-my-mic").uncheck()
            await page.locator("#start-host-mic").uncheck()
            await page.locator("#start").click()
            await page.locator("#live-controls").wait_for(state="visible")
            assert app[SESSION].active
            assert not app[SESSION].host_mic_enabled
            desktop_button = page.locator("#desktop-toggle")
            await expect(desktop_button).to_have_text("Show desktop")
            await desktop_button.click()
            await expect(desktop_button).to_have_text("Restore windows")
            assert desktop_shown and app[SESSION].active
            await desktop_button.click()
            await expect(desktop_button).to_have_text("Show desktop")
            assert not desktop_shown and app[SESSION].active
            await desktop_button.click()
            await expect(desktop_button).to_have_text("Restore windows")
            desktop_shown = False  # Simulate the user restoring the windows on the host.
            await expect(desktop_button).to_have_text("Show desktop")
            assert await page.locator(".host-app-controls").evaluate(
                "row => row.children[0].offsetTop === row.children[1].offsetTop"
            )
            await expect(page.locator("#mic-toggle")).to_have_attribute(
                "aria-label", "Unmute my microphone"
            )
            await expect(page.locator("#mic-toggle .control-icon")).to_have_attribute(
                "data-icon", "mic-off"
            )
            await page.locator("#host-mic-toggle").click()
            await expect(page.locator("#host-mic-toggle")).to_have_attribute(
                "aria-label", "Turn host microphone off"
            )
            assert app[SESSION].host_mic_enabled
            await page.locator("#mic-toggle").click()
            await expect(page.locator("#mic-toggle")).to_have_attribute(
                "aria-label", "Mute my microphone"
            )
            assert (
                await page.locator('[data-group="output:headphones"]').get_attribute("open")
                is not None
            )
            assert await page.locator('[data-group="output:demo"]').get_attribute("open") is None
            await page.locator("#output-device").select_option("2")
            await expect(page.locator("#output-device")).to_be_enabled()
            await page.locator("#input-device").select_option("3")
            await expect(page.locator("#input-device")).to_be_enabled()
            assert app[SESSION].devices == (3, 2)
            await page.get_by_label("Default mixer output").select_option("output:demo")
            group = page.locator('[data-group="apps:output:demo"]')
            assert await group.get_attribute("open") is None
            await group.locator("summary").first.click()
            await group.get_by_text("Application routing", exact=True).click()
            await page.get_by_label("Demo music app output device").select_option("headphones")
            await expect(page.get_by_label("Demo music app output device")).to_have_value(
                "headphones"
            )
            async with page.expect_request("**/api/servers"):
                await page.evaluate("""() => {
                  window.scrollTo(0, 0);
                  const target = document.querySelector('main');
                  const events = [['touchstart', 80], ['touchmove', 175], ['touchend', 175]];
                  for (const [type, y] of events) {
                    const finger = new Touch({identifier: 1, target, clientX: 40, clientY: y});
                    target.dispatchEvent(new TouchEvent(type, {bubbles: true, cancelable: true,
                      touches: type === 'touchend' ? [] : [finger], changedTouches: [finger]}));
                  }
                }""")
            assert app[SESSION].active
            await expect(page.locator("#pause-and-mute-apps")).to_be_visible()
            await expect(page.locator("#media-title")).to_have_text("Demo track")
            await expect(page.locator("#media-artist")).to_have_text("Demo artist")
            await expect(page.locator("#media-artwork")).to_be_visible()
            await expect(page.locator("#pause-media")).to_be_visible()
            await page.get_by_role("button", name="Pause", exact=True).click()
            await expect(page.locator("#media-status")).to_have_text(
                "Pause sent to the host media player."
            )
            assert not app[SESSION].media.playing
            assert not mixer.values["app:demo"]["muted"]
            await page.get_by_role("button", name="Play", exact=True).click()
            await expect(page.locator("#media-status")).to_have_text(
                "Resume sent to the host media player."
            )
            assert app[SESSION].media.playing
            await page.locator("#mute-apps").click()
            await page.get_by_role("button", name="Unmute Demo music app", exact=True).wait_for()
            assert mixer.values["app:demo"]["muted"]
            assert not mixer.values["output:demo"]["muted"]
            await page.get_by_role("button", name="Unmute host applications", exact=True).click()
            await expect(page.locator("#mute-apps")).to_have_attribute(
                "aria-label", "Mute host applications"
            )
            assert not mixer.values["app:demo"]["muted"]
            await page.locator("#mic-toggle").click()
            assert await page.locator("#mic-toggle").get_attribute("aria-pressed") == "true"
            await page.locator("#listen-toggle").click()
            assert await page.locator("#listen-toggle").get_attribute("aria-pressed") == "true"
            await expect(page.locator("#listen-toggle .control-icon")).to_have_attribute(
                "data-icon", "headphone-off"
            )
            screenshot = Path(tempfile.gettempdir()) / "mintline-audio-client.png"
            await page.screenshot(path=str(screenshot), full_page=True)
            await page.locator("#end").click()
            await page.locator("#live-controls").wait_for(state="hidden")
            assert mixer.controls() == before
            assert app[SESSION].router.apps["demo-app"]["output"] == [None] * 3
            app[SESSION].media.playing = True  # Simulate the viewer resuming playback locally.
            await page.locator("#start").click()
            await page.locator("#live-controls").wait_for(state="visible")
            await page.locator("#pause-and-mute-apps").click()
            await expect(page.locator("#media-status")).to_have_text(
                "Pause sent to the host media player. Host applications muted."
            )
            assert not app[SESSION].media.playing
            assert mixer.values["app:demo"]["muted"] and not mixer.values["output:demo"]["muted"]
            await page.get_by_role("button", name="Resume and unmute host applications").click()
            await expect(page.locator("#media-status")).to_have_text(
                "Resume sent to the host media player. Host application mutes restored."
            )
            assert app[SESSION].media.playing and not mixer.values["app:demo"]["muted"]
            app[SESSION].media.title = None  # Playback remains controllable without metadata.
            await expect(page.locator("#now-playing")).to_be_hidden()
            await page.get_by_role("button", name="Pause host media", exact=True).click()
            await expect(page.locator("#media-status")).to_have_text(
                "Pause sent to the host media player."
            )
            assert not app[SESSION].media.playing and not mixer.values["app:demo"]["muted"]
            await page.get_by_role("button", name="Resume host media", exact=True).click()
            await expect(page.locator("#media-status")).to_have_text(
                "Resume sent to the host media player."
            )
            assert app[SESSION].media.playing and not mixer.values["app:demo"]["muted"]
            app[SESSION].media.title = "Another demo track"
            app[SESSION].media.artwork = None
            await expect(page.locator("#media-title")).to_have_text("Another demo track")
            await expect(page.locator("#now-playing")).to_be_visible()
            await expect(page.locator("#pause-media")).to_be_visible()
            await expect(page.locator("#media-artwork")).to_be_hidden()
            await page.locator("#mute-all").click()
            await page.get_by_role("button", name="Unmute Demo speakers", exact=True).wait_for()
            await page.locator("#end-keep").click()
            await page.locator("#live-controls").wait_for(state="hidden")
            assert all(item["muted"] for item in mixer.controls())
            await page.locator("#start").click()
            await page.locator("#live-controls").wait_for(state="visible")
            await page.close()
            async with asyncio.timeout(3):
                await app[SESSION].idle.wait()
            assert not app[SESSION].journal.exists()
            _, rotated_key = new_config("Replacement", 8443, "127.0.0.1")
            config["token_hash"] = token_digest(rotated_key)
            page = await context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            async with page.expect_response("**/api/state") as check:
                await page.goto(url)
            assert (await check.value).status == 401
            await expect(page.locator("#pair-button")).to_be_enabled()
            await page.locator("#token").fill(rotated_key)
            await page.locator("#pair-button").click()
            await expect(page.locator("#start")).to_be_visible()
            async with page.expect_response("**/api/pair") as forget:
                await page.locator("#forget").click()
            assert (await forget.value).status == 204
            async with page.expect_response("**/api/state") as check:
                await page.reload()
            assert (await check.value).status == 401
            await expect(page.locator("#pair-button")).to_be_enabled()
            assert not errors, errors
            await context.close()
            print(f"Browser smoke test passed; mobile viewport screenshot: {screenshot}")


asyncio.run(main())
