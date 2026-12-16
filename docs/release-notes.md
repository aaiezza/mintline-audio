Mintline Audio 1.1.0 adds a **Host media** card with title, artist, artwork, and play/pause
controls for the current Windows player. The card uses details Windows supplies during
a broadcast.

Mintline Audio runs a two-way local intercom from a Windows 11 PC to an iPhone.
The Windows host serves the controller over HTTPS and requires setup authorization and
pairing before a broadcast can use the selected microphone and speakers.

- Select host input and output devices, adjust application audio, and pause or mute host
  apps while broadcasting.
- Use the local tray controls for status and audio stop. Windows shows its microphone
  indicator during capture.
- Save the controller to the iPhone Home Screen for remembered pairing and offline
  connection help.

Download the Windows x64 installer. During Setup, enter your PC’s private IPv4 address
and choose the Windows account that will use the intercom. Complete iPhone certificate
trust and pairing using the README. Audio is available after the configured user signs
in at the local Windows desktop.

The installer is unsigned. Windows CI tests installation, service control, and uninstall.
The hardware-validation guide covers checks that require a Windows desktop and an iPhone.
