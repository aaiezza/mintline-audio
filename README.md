# Mintline Audio

<img src="audio_bridge/web/icon-192.png" alt="Mintline Audio logo" width="112" height="112">

A Windows 11 audio host and locally hosted, mobile web controller for iPhone Safari.
The host serves the web application itself; there is no separate Node server or cloud account.

Host setup approves microphone and speaker access and creates a pairing key. The Windows
service launches the agent after sign-in. Find **Mintline Audio** by the clock or under the
taskbar's hidden-icons arrow. Hover to see the installed version and connection status.
Use the tray menu to stop audio. Windows shows its microphone icon during capture.
[Microsoft's microphone privacy guide](https://support.microsoft.com/en-us/windows/privacy/windows-camera-microphone-and-privacy)

## What works in this version

- Local-network host discovery, a host list, and manual HTTPS host URLs.
- Setup-time host authorization, TLS certificates, and a high-entropy pairing key.
- Two-way microphone audio: iPhone → Windows speakers and Windows microphone → iPhone.
- Host input/output selection for the broadcast, plus independent controller mic/listening mutes.
- One-button mute of all host endpoints and current application sessions, or only applications.
- Host endpoint and application volume/mute controls across active audio devices.
- Per-application input/output device routing for the three Windows audio roles.
- Disconnect and restore, or disconnect and keep current mute states while restoring volumes/routes.
- Exclusive session ownership, local emergency stop, heartbeat timeout, and recovery after a crash.
- A clearly labeled simulation mode for development without Windows audio hardware.

## Windows setup (installer recommended)

Open **Releases** on the GitHub repository page and download the Windows x64 `*-setup.exe`.
The installer bundles Python and all audio dependencies. No
PowerShell script or separate Python installation is needed.

1. In **Settings → Privacy & security → Microphone**, enable **Microphone access** and
   **Let desktop apps access your microphone**.
2. Launch Setup normally and approve its administrator prompt. Review the selected Windows
   account: it must be the account that signs in to use the microphone and speakers. If
   elevation uses a different administrator account, explicitly select your usual account.
3. Enter the private IPv4 address of your Windows PC. Find it under **Settings →
   Network & Internet → your connection → Properties**. The display name defaults to
   the computer name and HTTPS defaults to port **8443**. If you enter an optional DNS
   alias, configure it on your LAN first. Setup includes the entered address and alias
   in the TLS certificate and binds the listener to that IP.
4. Setup installs under `C:\Program Files\Mintline Audio`, registers the **Mintline Audio**
   Windows service with automatic delayed startup, and adds Private-network, local-subnet
   firewall rules for HTTPS and UDP discovery. It opens a visible console as the original
   desktop user to approve audio access (`YES`). Close the console when prompted. If you
   selected another account, sign in to it and open **Configure Mintline Audio** from Start.
5. On the final Setup page, use the **eye** icon to show or hide the key and the **copy**
   icon to copy it while it stays masked. Hover over either icon for its label. Select
   **Find iPhone certificate** to open File Explorer with `iphone-root-ca.cer` selected.
   When Setup used a separate administrator account, open these tools from the Start
   menu while signed in to the Windows account selected in Setup.
6. Complete the [iPhone trust steps](#iphone-setup) and open the HTTPS URL shown by
   setup. For example, use `https://192.168.50.20:8443` if that is the PC’s address.
   Setup starts the service without requiring a reboot.

The service starts at Windows boot and supervises a **visible, unelevated audio agent**
after the selected user signs in at the local console. Windows services run in Session 0,
separate from the interactive desktop; see [Microsoft's service guidance](https://learn.microsoft.com/en-us/windows/win32/services/interactive-services).
The service itself never opens audio devices. **Audio is unavailable before sign-in or
while another account is active**. Locking the screen retains the signed-in session.
RDP-only sessions are not supported by this version of the supervisor.

The agent starts again after reboot/sign-in and restarts after a crash with a delay.
The tray shows the Mintline Audio logo with an amber dot during a broadcast.
The web controller shows its host’s installed version at the bottom of the page.
From the tray menu, **Stop audio** ends the broadcast, **Go offline until next sign-in**
pauses the agent, and **Stop Windows service** requests administrator approval to stop the
service. To bring it back, open **Start Mintline Audio** from the Windows Start menu and
approve the administrator prompt. You can also run
`C:\Program Files\Mintline Audio\start-mintline-audio.exe` directly.
A normal service stop restores audio. If the agent is stuck, recovery runs at next start.

In the browser, pull down from the top to refresh discovery and the mixer while keeping
your session connected. **Default mixer output** saves which output opens first in this
browser. The other outputs and each output's app list start collapsed. **Host speakers**
and **Host microphone** choose the actual broadcast devices, including during a session.
Changing devices can briefly interrupt audio while the new streams open.

The **Microphones at start** switches both default to On. Turn **My microphone** off to
start without opening the phone mic, or turn **Host microphone** off to start without
opening the Windows mic. The live session has separate controls for both microphones.

### Verify startup and both audio directions

1. Restart Windows and sign in locally to the account selected during Setup. Wait for the
   Mintline Audio tray icon. Open the page on the iPhone without manually starting a host.
   If you want to see service status in PowerShell, run:

   ```powershell
   Get-Service MintlineAudio | Select-Object Status, StartType
   Get-NetTCPConnection -State Listen -LocalPort 8443 | Select-Object LocalAddress, OwningProcess
   ```

   The service should show **Running** and **Automatic**, with the listener on the host IP.
2. Pair, select the intended host microphone and speakers, and start a broadcast.
   For **Windows → iPhone**, tap **My mic** until its icon is crossed out. Speak near
   the Windows mic and listen on the iPhone, preferably with headphones.
3. For **iPhone → Windows**, turn **My mic** on and mute **Listening**.
   Speak into the phone and listen at the PC. Keep the devices apart to avoid feedback.
4. Disconnect and verify that the tray tooltip shows audio idle. Windows removes its
   microphone icon when no application is using the microphone.

If the Windows microphone still sounds clipped, test the same mic in **Windows Settings →
System → Sound → Input**. If it sounds distorted there too, lower input gain. If only the
intercom sounds distorted, note the selected mic, whether you hear crackle or dropouts,
and any clipping warnings in `%LOCALAPPDATA%\.mintline-audio\agent.log`.

Upgrading retains per-user settings and pairing keys. If the new IP/DNS/name differs,
Configure offers to apply it; renewing the certificate requires trusting the new `.cer`
on the iPhone. First close a manually started development host to release its config lock.

Uninstall through **Settings → Apps → Installed apps → Mintline Audio → Uninstall** or the
Start-menu uninstaller. This stops/removes the service, installed program and owned
firewall rules. Per-user configuration and recovery journals are retained intentionally;
reinstalling can complete interrupted restoration. An iPhone certificate profile must be
removed separately on the iPhone if you no longer use the host.

The uninstaller requests graceful shutdown and waits for Mintline Audio processes to release
installed files. If an older uninstaller reports a file in use, close any foreground host
with **Ctrl+C** and run `Stop-Service MintlineAudio` in administrator PowerShell before
retrying. `Get-Process -Name mintline-audio -ErrorAction SilentlyContinue` lists any copies
still running.

### Optional PowerShell setup wrapper

This downloads the pinned release installer, verifies its published SHA-256 checksum,
and launches the same permanent installation. It does not create a separate source/venv host:

```powershell
.\scripts\setup-windows.ps1 -Repository 'OWNER/mintline-audio' -HostIp 192.168.50.20
```

Use the repository’s `OWNER/REPO` and your PC’s address. The DNS alias is optional and the
name defaults to the computer name. If Wi-Fi isolation or blocked multicast prevents
discovery, open the host’s HTTPS URL directly.

## Troubleshooting

### PowerShell reports that running scripts is disabled

The release installer avoids PowerShell execution policy entirely. If you prefer the
wrapper, run these commands from the checkout in your current PowerShell window:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\scripts\setup-windows.ps1 -Repository 'OWNER/mintline-audio' -HostIp 192.168.50.20
```

`Process` changes only this PowerShell window and its child processes; closing it removes
the override. It does not require administrator access or permanently change machine
policy. [Microsoft documents execution policy scopes here](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_execution_policies).
If it is rejected, inspect `Get-ExecutionPolicy -List`; organization Group Policy can
override the process setting.

### The service is running but the host is unavailable

If the controller reports a load error, confirm the phone is on the same local network
as the Windows host. Check that **Mintline Audio** is running, then refresh the controller.

On the Windows host, sign in locally as the account selected during installation and run
these commands in PowerShell. Substitute your configured IP and port if you changed them.

```powershell
Get-Service MintlineAudio
Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue
Get-NetConnectionProfile | Select-Object InterfaceAlias, NetworkCategory
curl.exe -k --noproxy "*" --connect-timeout 3 --max-time 6 https://192.168.50.20:8443/api/servers
```

- **No listener on the configured IP.** The Windows service can run while it waits for
  the selected user and approved audio setup. Check the visible agent console and
  **Event Viewer → Windows Logs → Application** for errors. Finish **Configure Mintline
  Audio** if setup was incomplete. If you previously used Ctrl+C in the agent console,
  restart the service or sign out and back in. Check that the configured IP is still on
  this PC. If Event Viewer says the desktop agent exited, check
  `%LOCALAPPDATA%\.mintline-audio\agent.log` for the startup error. Recovery errors identify
  which device or application to restore.
- **Windows gets a JSON response, but the iPhone times out at the IP.** The web host is
  running. Check that the Windows adapter for that IP uses the **Private** network profile
  and that the **Mintline Audio HTTPS** inbound rule is enabled. The installer limits that
  rule to the local subnet. Connect the iPhone to the same LAN and check for guest Wi-Fi
  isolation if the rule and Windows profile are correct.
- **The iPhone reaches the IP, but the DNS name fails.** Check that the iPhone's Wi-Fi DNS
  server resolves your configured alias to the PC’s IP address. The IP URL can be used directly. If the hostname works on the iPhone, save that URL.
- **Safari shows a certificate warning.** Verify that full trust is enabled for the current
  **Mintline Audio private CA** in **Settings → General → About → Certificate Trust Settings**.
  The `-k` flag above checks the Windows HTTPS listener while skipping certificate
  verification for that one request. Safari still needs the trusted root certificate.

### Configure closes right after launch

In Mintline Audio 1.3.3 and later, **Configure Mintline Audio** shows the host URLs even
while the service is running. If Setup has pending changes, stop **Mintline Audio**
from the tray or Windows Services, open **Configure Mintline Audio**, and start the service
again after saving. Changing the HTTPS port alone keeps the current iPhone certificate.

If another program is listening on the chosen address and port, select an unused port
during Setup. Use the new port in the controller URL.

### The DNS name shows a certificate warning

The certificate must include your configured DNS alias. Stop the service and run
**Configure Mintline Audio** to apply installer settings, then restart the service and
install the new `.cer` on the iPhone. Your LAN DNS server must resolve the alias to the
same Windows PC address selected in Setup.

### The host media card is missing

After pairing, **Host media** appears when Windows reports a playing or paused session.
Start a broadcast to use **Play** and **Pause**. **Pause media** is always
available in the broadcast controls. It asks Windows to pause the
current player and reports if Windows cannot do so. After upgrading, close and reopen
the iPhone Home Screen app and check the version at the bottom.

## iPhone setup

Use Safari on the same Wi-Fi/LAN. Safari requires a **secure context with a trusted TLS
certificate** for microphone access; clicking past an untrusted certificate is insufficient.
See [MDN's microphone security requirements](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia#privacy_and_security).

1. Open **Find Mintline Audio iPhone Certificate** from the Windows Start menu, or select
   **Find iPhone certificate** on the Setup finish page. File Explorer highlights
   `%LOCALAPPDATA%\.mintline-audio\iphone-root-ca.cer`. Transfer that public `.cer` to
   your iPhone through a channel you control. Keep `server-key.pem` and the pairing key private.
2. Open the `.cer` on the iPhone and install the downloaded certificate profile in
   **Settings → General → VPN & Device Management** (or **Profile Downloaded**, when shown).
3. Enable full trust for **Mintline Audio private CA** in
   **Settings → General → About → Certificate Trust Settings**.
   [Apple describes manual certificate trust here](https://support.apple.com/en-us/102390).
4. Open the URL printed by setup, for example `https://intercom.home.arpa:8443`.
5. Enter the pairing key and press **Pair with host**, then **Start broadcast**.
   Allow Safari's microphone prompt. Host authorization cannot pre-grant iPhone permissions.

When Windows reports a player, **Host media** shows the title, artist, and album art
or video thumbnail when available. Start a broadcast to use **Play** or **Pause**.
The separate **Pause media** button changes to **Resume media** after it pauses
a player. It leaves application mute settings untouched.

**Mute apps** changes to **Unmute apps** after it mutes the
apps. Unmuting restores the mutes that the button applied and keeps current volumes.

Use **Pause + mute apps** to do both in one tap. Tap it again to restore
whichever changes are active. If the player cannot pause, the apps still mute and the
controller reports the playback issue. Playback stays paused on disconnect until someone
resumes it from the player.

Tap **Show desktop** during a broadcast to minimize the open application windows.
The button changes to **Restore windows** once Windows minimizes them. Tap it to
restore those windows to their previous size and state.

**Mute apps** keeps intercom playback available through the PC speakers.
**Mute all** includes the host microphone and speakers. Unmute
the relevant endpoint sliders/buttons to use them again. The two controller mute buttons
affect your own microphone transmission and listening only.

Keep Safari visible and the iPhone awake. The client requests a screen wake lock where
available. Switching away ends the session; iOS background audio execution is not promised.

Open Mintline Audio from its Home Screen icon and enter the pairing key. The app
remembers your sign-in with a secure cookie and reconnects
the next time you open that URL. **Start broadcast** is still required to begin audio.
Use the same host URL each time. Pair separately if you switch between the DNS name and
the IP address.

**Forget key** clears the remembered sign-in in the browser or Home Screen app you are
using. Rotating the key revokes saved sign-ins on all controllers. The cookie renews when
you reconnect and expires after a year of inactivity or when its browser data is cleared.

After updating, open Mintline Audio from its Home Screen icon once while you can reach
the host. The app saves a troubleshooting screen for launches away from that network.
Tap **Try again** when you return to the host’s network. If your existing icon still
shows the previous artwork, add the site again from Safari with **Open as Web App**.
[Apple’s Home Screen instructions](https://support.apple.com/guide/iphone/open-as-web-app-iphea86e5236/ios)

Each host has a distinct private trust root and key. Install/trust each host's `.cer`
before opening it from the discovered host list. Discovery entries are unverified LAN
announcements; pairing and TLS establish access separately.

## Settings restoration and recovery

Before starting audio, the host saves active device and application volume/mute settings.
Before any change to an application's route, it durably journals the original input/output
policies for console, multimedia, and communications roles. Applications/devices that appear
later are captured before their first mixer change. The journal lives alongside host config.

| End condition | Volume levels | Mute switches | App device routes |
| --- | --- | --- | --- |
| Disconnect & restore | Restore | Restore | Restore |
| Disconnect & keep mutes | Restore | Keep current | Restore |
| Lost connection / local Esc / normal shutdown | Restore | Restore | Restore |
| Host process crash / power loss | Restore on next host start | Restore on next host start | Restore on next host start |

Normal socket closure triggers immediate cleanup. A stalled controller is disconnected
within approximately 12 seconds without incoming application traffic; transport heartbeat
can detect failure sooner. Audio queues are bounded to avoid replaying a long backlog.
These are best-effort application guarantees, not hard real-time deadlines.

If a device needed for restoration is unplugged, reconnect it and restart the host. If an
application whose routing changed has exited, reopen that same application as the same
Windows user and restart the host. Windows' routing API requires a live process to restore
the app's persisted policy. Recovery failures are reported and the journal is retained;
new sessions are refused until recovery succeeds. Do not delete the journal to suppress
an unresolved restore failure.

Application sessions that have exited no longer have live volume controls. Rerouting can
recreate sessions; the backend restores matching live sessions for the same process and
audio flow. App-specific behavior and asynchronous Windows rerouting require hardware
verification. This version does not capture or restore settings it does not change, such
as system default devices, spatial effects, exclusive-mode properties, or driver panels.

## Pairing keys

Open **Mintline Audio Pairing Keys** from the Windows Start menu while signed in to the
account selected in Setup. Use **Show** and **Hide** to change visibility, or **Copy**
to use the key without showing it on screen.

<img src="docs/images/pairing-keys-hidden.png" alt="Mintline Audio Pairing Keys with the key masked" width="480">
<img src="docs/images/pairing-keys-revealed.png" alt="Mintline Audio Pairing Keys showing an example key" width="480">

*Desktop preview of the utility with an example key. The Windows theme looks different.*

Select **Rotate pairing key…** and confirm to revoke the old key and existing browser
sign-ins. Rotation ends any broadcast and stops and restarts a running service.
Approve the Windows prompts when they appear, then pair each controller with the new key.
If Windows blocks the restart, open **Start Mintline Audio** from the Start menu.

Older versions stored only a hash. Your existing key and paired devices keep working
after an upgrade. Rotate once if you need a viewable key. Windows encrypts new and
rotated keys for the account that approved host setup.

## Certificate renewal and host data

Stop the service, then run this as the Windows account selected in Setup.

```powershell
& "$env:ProgramFiles\Mintline Audio\mintline-audio.exe" renew-certificate --host-ip 192.168.50.20 --dns-name intercom.home.arpa
```

Start the service and install and trust the new `iphone-root-ca.cer` on each controller.
Use the certificate shortcut to locate the new file. A configuration lock keeps host
and maintenance operations from using the same state concurrently. Leaf certificates
last one year. Renewal creates a new root because setup discards the CA signing key.
Remove the previous certificate profile from the iPhone after you install the new one.

Config, the TLS private key, public certificate, and recovery journal are stored in
`%LOCALAPPDATA%\.mintline-audio`, protected with Windows ACLs for the current user and SYSTEM.
Use `mintline-audio --directory <path> ...` for another location consistently across commands.
Pairing keys travel in authorization headers or the first encrypted WebSocket message,
not URLs or access logs. Audio is streamed in memory and is not recorded to disk.

## Development and validation

The web controller and installer bundle Lucide icons. [Icon licenses](audio_bridge/web/control-icons.LICENSE.txt)

Python 3.11+ and Node 22+ are enough for the core test suites. On Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/pytest -q
.venv/bin/ruff check audio_bridge tests scripts
.venv/bin/ruff format --check audio_bridge tests scripts
node --test tests/audio-worklet.test.mjs
.venv/bin/mintline-audio demo
```

Open `http://localhost:8080` and use the demo key printed in the terminal. HTTP demo is
bound only to loopback; it cannot be used as an iPhone LAN host. Its audio is microphone
loopback and its devices/routes are simulated. It never changes real audio settings.

For the optional Chromium browser smoke test, including a mobile-size viewport, actual
Web Audio worklet execution with a fake microphone, both disconnect modes, and routing:

```bash
.venv/bin/python -m pip install -e '.[browser]'
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/browser-smoke.py
```

The simulated suites run without Windows hardware. They do **not** certify Windows COM
behavior, driver compatibility, latency, acoustic quality, or iPhone Safari behavior.
See [the development validation record](docs/validation.md) for executed checks.
Use [the hardware acceptance procedure](docs/hardware-validation.md) before relying on
the host. All code and setup scripts should be reviewed as a first development release.

## Architecture and future remote access

See [architecture and protocol](docs/architecture.md). The LAN registry, authenticated
session state machine, PCM transport, Windows mixer, and application router are separate
modules. A future hub can supply discovery and relay the same session messages while
the host retains authorization, exclusive ownership, recovery, and visible local control.
There is no hub, NAT traversal, remote account system, or Internet relay in this release.

Audio uses shared-mode WASAPI through [sounddevice](https://python-sounddevice.readthedocs.io/en/latest/api/raw-streams.html),
Windows Core Audio through [pycaw](https://andremiras.github.io/pycaw/), and app routing
through [winappaudiorouter](https://github.com/rostok2112/winappaudiorouter).
The routing API is an internal Windows interface and may change with Windows updates.
Some apps require playback/recording to restart before their route changes apply.
Shared-mode 48 kHz mono PCM16 prioritizes speech; compressed codecs and music-quality
stereo are future work. Use headphones during initial testing to avoid acoustic feedback.

## Building the Windows installer

The [Windows installer workflow](.github/workflows/windows-installer.yml) builds a frozen
application with PyInstaller, compiles an Inno Setup installer, tests install/service
start-stop-restart/uninstall on Windows, and uploads an artifact. A `v*` tag publishes
the tested installer and `SHA256SUMS` on GitHub. Tags with a prerelease suffix publish
as prereleases, while stable tags publish as regular releases.

For a local Windows build, install Python 3.13 and Inno Setup 6, then run:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev,installer]'
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm packaging/windows/host.spec
.\.venv\Scripts\python.exe packaging/windows/collect_notices.py
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" packaging/windows/installer.iss
```

The installer is under `dist/installer`. Run `scripts/test-installer.ps1` only on a
disposable Windows machine or runner: it installs and then removes Mintline Audio. The
installer is unsigned. See [hardware validation](docs/hardware-validation.md) for
checks that require an interactive Windows desktop and an iPhone.

## License

Mintline Audio is available under the [MIT License](LICENSE). The Windows installer
includes separate license notices for its bundled dependencies.
