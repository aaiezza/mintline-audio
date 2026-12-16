# Windows 11 + iPhone acceptance test

Not yet executed in this Linux development environment. Record Windows build, Python,
iOS, browser, headset/device models, and results here when running on real hardware.

Installer/service additions (the CI smoke test covers service registration, not audio):

- Install the release `.exe` normally, approve UAC, and verify the chosen Windows account
  owns the configuration and sees the authorization/pairing console. Test alternate-admin
  elevation as well: the agent must never run as SYSTEM or the installer administrator.
- Reboot. Before sign-in the service runs without an audio agent. After the chosen user
  signs in locally, a visible host agent starts and the iPhone can pair/broadcast. Check
  lock/unlock, sign-out, fast user switching, crash/restart, and local Go offline suppression.
  Verify that no terminal window opens during normal service-managed operation.
- Stop/restart the service during a broadcast and verify restoration. Upgrade while the
  agent is running; confirm configuration is retained. Test uninstall with an active
  broadcast; service/program/firewall rules must be removed and recovery data retained.
- If you configured a DNS alias, verify that the certificate includes it and that the
  alias resolves to the selected Windows IP. Check that applied settings match Setup.

1. **Setup and trust:** complete setup on Windows, grant desktop microphone access,
   add Private-network firewall rules, transfer/install/trust the `.cer`, and load the
   HTTPS page in Safari without a certificate warning. Denied microphone permission
   should produce an actionable client error and leave host audio settings unchanged.
2. **Discovery:** run two hosts on the same LAN. Each client should list the other after
   about three seconds and remove it about 12 seconds after shutdown. Open each host;
   each requires its own certificate trust and pairing key. Try the manual URL fallback.
3. **Authorization:** a wrong key cannot read state or start audio. Repeated failures are
   rate-limited. Open another paired tab while broadcasting; it cannot change audio,
   start a competing session, or end the first tab's session.
4. **Two-way audio:** wear headphones, press Start, and verify speech in both directions.
   Verify the native Windows microphone icon during capture. Start once with both
   microphones off and enable them individually. Switch devices while audio is active
   and check that the mixer and connection remain available.
5. **Mute controls:** verify controller mic mute and listening mute independently.
   Verify Mute applications silences other app audio while allowing the broadcast.
   Verify Mute all silences host inputs/outputs; manually unmute speakers and check speech.
6. **Mixer:** note device/app slider and mute values before starting. Change several
   controls. Start another audio app during the session, refresh, change it, and verify
   restoration of its pre-change values on normal disconnect.
7. **Routes:** record an app's original input and output policies, including distinct role
   policies where possible. Route output to a second device and input to a second mic.
   Restart playback/recording if needed. Disconnect and verify the original routes and
   volume/mute states, including an app whose Windows audio session was recreated.
8. **Both disconnect modes:** normal end restores original volume/mute/routes. Keep mutes
   restores volumes/routes while retaining the current mute switches. Check that local
   manual changes made during the session follow this same explicit restore policy.
9. **Interrupted connections:** close Safari; switch apps; disable Wi-Fi; pull the host
   network cable. Audio access stops and restores immediately after normal closure or
   within about 12 seconds of a stalled connection. No session restarts automatically.
10. **Local stop and shutdown:** Stop audio from the tray ends the active session and
    restores settings. Go offline stops the agent. Stop Windows
    service in the tray prompts for elevation and stops the service.
    A disconnected client must not continue playing or
    capturing audio. Reconnecting requires an explicit new Start.
11. **Crash recovery:** change mixer/routes, terminate the host process, then restart it.
    Original settings restore before another session is accepted. A hard kill cannot
    restore anything until the host runs again.
12. **Missing dependencies during recovery:** unplug a changed device or exit an app
    whose route changed. End the session. The host reports failed restoration, retains
    recovery.json, and blocks new sessions. Reconnect/reopen the resource and restart
    the host; recovery should succeed. Verify PID reuse does not target an unrelated app.
13. **Device loss while live:** unplug the selected USB mic or speakers. The host should
    close the session when WASAPI stops the stream and retain any unresolved recovery.
14. **Rotation:** rotate the key, restart the host, and verify the old key is rejected.
    Renew certificates and verify that the old certificate profile is insufficient for
    the new host certificate; install the new root and test again.
15. **Home Screen sign-in:** open from the saved iPhone icon and pair. Close and reopen
    the app, then verify it signs in with audio idle. Check that **Forget key** prompts
    for pairing on the next launch. Pair again, rotate the Windows key, and verify that
    reopening the app asks for the new key.
16. **Media pause:** play a show or song in a Windows player that appears in the system
    media controls. Start a broadcast and choose **Pause host media**. Verify playback
    stops at its current position and mute/volume settings are unchanged. Tap **Resume
    host media** and verify playback resumes. Pause again, then disconnect and verify
    that playback stays paused until resumed locally.
    Resume locally, start a new broadcast, and choose **Pause and mute host applications**.
    Verify the player pauses, app audio is muted, and intercom playback can still be heard.
    Tap **Resume and unmute host applications**. Check playback resumes and apps already
    muted before the toggle stay muted.
17. **Offline launch:** open the Home Screen app on the host’s network to prepare the
    offline screen. Close the app, leave the network, then reopen it. Verify that the app
    displays the network hint. Rejoin the network, tap **Try again**, and verify the saved
    sign-in returns with audio idle.

If any case fails, retain the journal and host console error (never the pairing key),
and report the precise OS/device/app combination before using the software unattended.
