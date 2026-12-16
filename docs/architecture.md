# Architecture and protocol

## Windows service and installation

The Windows x64 installer bundles Python, native audio libraries and the web client under
Program Files. A delayed automatic LocalSystem service runs `--windows-service` in Session 0.
It reads an administrator-owned HKLM account-SID allowlist and supervises a separate,
visible desktop agent under the selected user's interactive token. The service never
parses user audio configuration or opens audio devices. The agent retains setup consent,
pairing checks, exclusive ownership, local Stop audio and Go offline controls, and restoration.

The supervisor polls local-console sign-in state, verifies the user SID again immediately
before launch, creates the child suspended, assigns it to a kill-on-close job, then resumes
it on `winsta0\\default` without allocating a terminal. A notification-area icon shows
the local connection status. Windows supplies the microphone privacy indicator during
WASAPI capture. The host requires an available taskbar and tray control to start audio.
Its working directory and executable
are installed, administrator-owned paths. The per-user data directory comes from that
user's Windows profile, not from a client-supplied path. No stored Windows password is needed.

A random named stop event grants access only to SYSTEM and the selected user. Service
stop signals graceful aiohttp shutdown, allowing the normal restore path to run, then
waits up to 20 seconds before closing the job. A crash or forced stop preserves recovery
data for the next agent start. Choosing Go offline suppresses restart until next sign-in
or service restart; nonzero exits are retried with backoff. No agent is available before
sign-in, for another active account, or in an RDP-only session. The service itself remains
installed and boot-starting. Locking the current desktop does not sign the user out.

Uninstall stops the service before removing binaries, unregisters it, and removes only
the installer-owned firewall rules and machine settings. Per-user pairing/certificates
and recovery journals remain available for restoration or a later reinstall.

## Current topology

```mermaid
flowchart LR
  Safari["iPhone Safari\nWeb Audio + mixer UI"] <-->|HTTPS / WSS| Host["Windows host\nauth + session ownership + recovery"]
  Host <-->|shared WASAPI| Devices["Microphone + speakers"]
  Host <-->|Core Audio| Mixer["Endpoint + application mixers"]
  Host <-->|AudioPolicyConfig| Routes["Application input/output routes"]
  Host <-->|LAN multicast metadata| Peers["Other Windows hosts"]
```

`server.py` serves static content and adapts HTTP/WebSocket requests to `Session`.
`Session` owns the exclusive lease, starts/stops streams, validates controls, and journals
original settings before mutating Windows state. That logic does not depend on a LAN
address, a browser implementation, or COM. `backend.py` defines the mixer boundary;
`windows.py` implements it. `routing.py` implements a separate app routing boundary.
`audio.py` bridges bounded audio queues to WASAPI callbacks. No COM objects cross threads.

`discovery.py` implements an advisory LAN registry. Beacons never authorize a controller
and never cause outgoing HTTP requests. Source IPs, not peer-supplied URLs, form host URLs.
Records expire in 12 seconds. A user can open a specific URL when discovery is unavailable.

The web app registers a same-origin service worker. It tries the host first for controller
navigations and shows a cached troubleshooting screen if the host is unreachable. The
offline cache contains the public screen, its stylesheet, and the icon. Pairing, API
responses, and audio stay on the live connection.

The browser's device picks select the bridge's own microphone/speaker streams without
changing Windows system defaults. Application routes change persisted input/output
policies independently. Devices and app sessions are enumerated on explicit refresh
and after control commands. The current UI does not subscribe to Windows mixer events.

## Wire protocol v1

All production traffic uses HTTPS/WSS and must pass the same-origin check. Static assets
and `GET /api/servers` are public; the latter returns host metadata and advisory peers.
`GET /api/state` accepts a pairing key in the `Authorization: Bearer` header or a valid
browser sign-in cookie. It returns current mixer, stream-device choices, and application
routes. `POST /api/pair` exchanges a valid Bearer key for a Secure, HttpOnly, SameSite=Strict
cookie. Its signature binds it to the HTTPS host and port, expiry, and current pairing key
hash. `GET /api/state` renews a valid cookie. `DELETE /api/pair` clears the cookie.

`GET /ws` upgrades to a WebSocket. The first message must authenticate within five
seconds. Cookie authentication requires the browser's same-origin `Origin` header.
Maximum inbound message size is 8192 bytes. Invalid authentication is limited per source
IP. Control sockets are capped.

Messages below are JSON text unless marked binary:

| Client message | Purpose |
| --- | --- |
| `{"type":"auth","token":"…"}` | Authenticate with a pairing key; must be first |
| `{"type":"auth"}` | Authenticate using the browser's sign-in cookie; must be first |
| `{"type":"start","input":null,"output":null}` | Acquire exclusive ownership and start streams; numeric device IDs optionally replace defaults |
| `{"type":"devices","output":2,"hostMicEnabled":false}` | Reopen stream devices during the session. Omitted values keep their existing choices |
| `{"type":"set","id":"…","volume":0.5,"muted":false}` | Change a live endpoint/app control; either value may be omitted |
| `{"type":"mute_all"}` | Mute all currently enumerated host endpoints and apps |
| `{"type":"mute_apps","muted":false}` | Restore app mutes applied by this control. `true` or omission applies app mutes |
| `{"type":"pause_media","paused":false}` | Resume the player paused during this broadcast. `true` or omission requests pause |
| `{"type":"pause_and_mute_apps","paused":false}` | Restore app mutes, then resume if this broadcast paused a player. `true` or omission pauses then mutes |
| `{"type":"now_playing"}` | Ask for the current Windows media title, artist, artwork, and playback state |
| `{"type":"playback","id":"…","paused":false}` | Play or pause the Windows media session identified by the latest `now_playing` reply |
| `{"type":"route","id":"…","flow":"output","device":"…"}` | Route app input/output for all three Windows roles; `null` restores system-default routing |
| `{"type":"state"}` | Refresh available controls/devices/routes |
| `{"type":"ping"}` | Application heartbeat; server replies `{"type":"pong"}` |
| `{"type":"end","keepMutes":false}` | Restore the snapshot and release ownership |
| `{"type":"end","keepMutes":true}` | Restore volumes/routes and preserve current mute states |
| Binary: 1920 bytes | 20 ms, 960 samples, mono PCM16 little-endian at 48000 Hz |

Server `state` messages contain `active`, socket-specific `owned`, `simulated`, `controls`,
`devices`, `streamDevices`, `hostMicEnabled`, `routes`, and `routeDevices`. The `start`
command also accepts `hostMicEnabled`, defaulting to true. A device change reply is a
`state` with `devicesChanged` and an optional `deviceError` when the prior streams were
reopened or validation failed. The `mediaPaused` and `appsMuted` fields track changes
made during this broadcast. Media requests return `{"type":"media_pause"}` with an
optional `error` string and the action results. Requests with `paused` and combined
requests send updated state before that reply. Only the owning socket may send audio or
controls.
Only the broadcast owner receives the media details. If the player supplies supported
artwork, the reply includes a short-lived capability for `GET /api/media-artwork` in the
`X-Media-Artwork` header. The host discards the image when the media or broadcast ends.
Other paired sockets can inspect state. Successful end returns `{"type":"ended","errors":[]}`;
nonempty errors require attention on the host. Validation failures return
`{"type":"error","message":"…"}`. Stream/connection failures end the session and restore.

The browser resamples native 44.1/48/96 kHz Web Audio to/from protocol 48 kHz. Capture is
packetized in an AudioWorklet. Both ends discard old queued audio under backpressure.
PCM consumes approximately 768 kbit/s per direction before TLS/TCP overhead. A future
Internet transport should use a compressed speech codec and congestion handling.

## Session and recovery invariants

1. Pairing alone never opens a microphone stream. Starting a session requires an explicit
   user gesture in Safari and host-side setup approval.
2. Only one socket owns audio at a time. Ownership never transfers implicitly on reconnect.
3. Original volume/mute values and changed app routes are persisted before mutations.
4. Cleanup restores synchronously before asynchronous cancellation/connection cleanup.
5. Restoration errors retain the journal and block subsequent sessions. Recovery runs on
   startup before a new listener accepts controllers.
6. The local host can end a session independently of the client or network.

Restoration cannot reverse changes instantly while the process is killed or power is off.
An absent device or exited routed application may need to return before recovery succeeds.
Windows rerouting is asynchronous; the hardware checklist explicitly checks this boundary.

## Future hub topology

A hub extension should add a registry implementation and an outbound host transport:

```mermaid
flowchart LR
  Client["Remote client"] <-->|authenticated control + relayed media| Hub["Hub\naccounts, host registry, relay"]
  Host["Windows host\noutbound connection"] <-->|TLS| Hub
  Host --> Local["Existing Session + Windows backends"]
```

The host's outbound connection avoids inbound NAT requirements. The transport adapter
should call the same ownership/control methods and supply authenticated media frames.
Add per-controller identity, device revocation, scoped leases, replay protection, a
hub protocol version negotiation, and end-to-end media key agreement before shipping
remote access. A hub account or discovery entry must not itself grant audio authority.
Host-visible indicators and local disconnect remain enforced at the host.

Direct WSS is a first transport, not a claim that PCM-over-TCP is appropriate for all WAN
conditions. WebRTC/Opus with TURN or an authenticated relay can replace media framing
without replacing Windows mixer control or recovery. Keep deployment optional: LAN
operation should continue when a future hub is unavailable.
