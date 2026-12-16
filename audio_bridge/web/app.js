import {icon, setButton} from './icons.js';
import {mixerView} from './mixer-view.js';

const $ = (id) => document.getElementById(id);
const persistentPairing = location.protocol === 'https:';
const tabKey = 'mintline-audio-key';
const playbackButton = $('media-playback');
const pauseButton = $('pause-media');
const artworkImage = $('media-artwork');
const muteAppsButton = $('mute-apps');
const pauseAndMuteButton = $('pause-and-mute-apps');
const mediaStatus = $('media-status');
const desktopButton = $('desktop-toggle');
const startButton = $('start');
const micButton = $('mic-toggle');
const listenButton = $('listen-toggle');
const hostMicButton = $('host-mic-toggle');
const networkHint = 'Are you on the same network as the host? Check that Mintline Audio is running on Windows.';
const hostConnectionError = `Could not reach the host. ${networkHint}`;
const hostListError = `Could not load the host list. ${networkHint}`;
let socket = null;
let context = null;
let media = null;
let source = null;
let processor = null;
let heartbeat = null;
let lastPong = 0;
let live = false;
let starting = false;
let ending = false;
let micMuted = false;
let listeningMuted = false;
let wakeLock = null;
let lastState = null;
let nowPlaying = null;
let artworkId = null;
let artworkUrl = null;
let artworkRequest = null;
let audioGeneration = 0;
let switching = false;
let hostMicEnabled = true;
let desktopShown = false;
const renderMixer = mixerView($('mixer'), $('mixer-output'), command);

function notice(message = '') {
  $('notice').textContent = message;
  $('notice').hidden = !message;
}

function send(command) {
  if (socket?.readyState !== WebSocket.OPEN) throw new Error('Controller is disconnected. Pair again.');
  socket.send(JSON.stringify(command));
}

function deviceSelection(kind) {
  const selected = $(`${kind}-device`).value;
  return selected === '' ? null : Number(selected);
}

function deviceOptions(state) {
  for (const kind of ['input', 'output']) {
    const select = $(`${kind}-device`);
    const selected = live ? String(state.streamDevices[kind] ?? '') : select.value;
    const devices = state.devices.filter((item) => item.kind === kind);
    const fallback = devices.find((item) => item.default);
    select.replaceChildren(new Option(fallback ? `Windows default · ${fallback.name}` : 'Windows default', ''));
    for (const device of devices) select.add(new Option(device.name, String(device.id)));
    if (live && selected !== '' && !devices.some((device) => String(device.id) === selected)) {
      select.add(new Option('Current device (unavailable)', selected));
    }
    if ([...select.options].some((item) => item.value === selected)) select.value = selected;
    select.disabled = starting || switching || (state.active && !state.owned);
  }
  $('device-status').hidden = !switching;
  hostMicButton.disabled = switching || ending;
  setButton(hostMicButton, hostMicEnabled ? 'mic' : 'mic-off', 'Host mic',
    hostMicEnabled ? 'Turn host microphone off' : 'Turn host microphone on');
  hostMicButton.setAttribute('aria-pressed', String(hostMicEnabled));
}

function renderDesktop(shown) {
  desktopShown = shown;
  setButton(desktopButton, shown ? 'panels-top-left' : 'monitor', shown ? 'Restore windows' : 'Show desktop');
}

function renderState(state) {
  const refreshMedia = !lastState || state.owned !== live || state.active !== lastState.active;
  lastState = state;
  const undoBoth = state.mediaPaused || state.appsMuted;
  setButton(pauseButton, state.mediaPaused ? 'play' : 'pause',
    state.mediaPaused ? 'Resume media' : 'Pause media',
    state.mediaPaused ? 'Resume host media' : 'Pause host media');
  pauseButton.setAttribute('aria-pressed', String(state.mediaPaused));
  setButton(muteAppsButton, state.appsMuted ? 'volume-2' : 'volume-x',
    state.appsMuted ? 'Unmute apps' : 'Mute apps',
    state.appsMuted ? 'Unmute host applications' : 'Mute host applications');
  setButton(pauseAndMuteButton, undoBoth ? 'circle-play' : 'octagon-pause',
    undoBoth ? 'Resume + unmute apps' : 'Pause + mute apps',
    undoBoth ? 'Resume and unmute host applications' : 'Pause and mute host applications');
  muteAppsButton.setAttribute('aria-pressed', String(state.appsMuted));
  pauseAndMuteButton.setAttribute('aria-pressed', String(undoBoth));
  live = state.owned;
  hostMicEnabled = state.hostMicEnabled;
  if (live) starting = false;
  $('pair-section').hidden = true;
  $('session-section').hidden = false;
  $('mixer-section').hidden = false;
  $('live-controls').hidden = !live;
  desktopButton.hidden = !state.canToggleDesktop;
  renderDesktop(Boolean(state.desktopShown));
  $('start-audio-options').hidden = live;
  $('start-audio-options').disabled = starting;
  startButton.hidden = live;
  startButton.disabled = starting || state.active;
  setButton(startButton, 'radio', starting ? 'Starting broadcast…' : state.active ? 'Host is in use' : 'Start broadcast');
  $('forget').disabled = live || starting;
  $('status').textContent = state.simulated ? (live ? 'LIVE · DEMO' : 'DEMO') : live ? 'LIVE' : 'Paired';
  $('session-description').hidden = live;
  $('session-description').textContent = state.active ?
    'Another controller is broadcasting.' : 'Choose your host devices and starting microphones.';
  deviceOptions(state);
  renderMixer(state);
  updatePlaybackButton();
  if (refreshMedia) command({type: 'now_playing'});
  if (state.simulated && $('notice').hidden) notice('Simulation mode: audio is looped back.');
}

function renderNowPlaying(item) {
  nowPlaying = item;
  $('now-playing').hidden = !item;
  $('media-title').textContent = item ? (item.title || 'Media on Windows') : '';
  $('media-artist').textContent = item?.artist || '';
  setButton(playbackButton, item?.playing ? 'pause' : 'play', item?.playing ? 'Pause' : 'Play');
  updatePlaybackButton();
  void loadMediaArtwork(item?.artwork ?? null);
}

function updatePlaybackButton() {
  const canControlPlayer = Boolean(nowPlaying?.id && nowPlaying.canToggle);
  playbackButton.disabled = !live || !canControlPlayer || pauseAndMuteButton.disabled;
  const hint = $('media-hint');
  hint.hidden = Boolean(nowPlaying) && live;
  hint.textContent = nowPlaying ? 'Start a broadcast to control playback.' :
    lastState?.active && !live ? 'Another controller is broadcasting.' :
      'Host media appears here when Windows reports a player.';
}

function clearMediaArtwork() {
  artworkImage.hidden = true;
  artworkImage.removeAttribute('src');
  if (artworkUrl) URL.revokeObjectURL(artworkUrl);
  artworkUrl = null;
}

async function loadMediaArtwork(id) {
  if (id === artworkId) return;
  artworkId = id;
  artworkRequest?.abort();
  artworkRequest = null;
  clearMediaArtwork();
  if (!id) return;

  const request = new AbortController();
  artworkRequest = request;
  try {
    const response = await fetch('/api/media-artwork', {
      headers: {'X-Media-Artwork': id}, signal: request.signal,
    });
    if (!response.ok) throw new Error('Host media artwork unavailable');
    const image = await response.blob();
    if (request.signal.aborted) return;
    artworkUrl = URL.createObjectURL(image);
    artworkImage.src = artworkUrl;
    await artworkImage.decode();
    if (!request.signal.aborted) artworkImage.hidden = false;
  } catch {
    if (!request.signal.aborted) {
      artworkId = null;
      clearMediaArtwork();
    }
  }
}

async function releaseAudio() {
  audioGeneration++;
  live = false;
  starting = false;
  ending = false;
  switching = false;
  $('mic-toggle').disabled = false;
  desktopButton.disabled = false;
  setHostAppButtonsDisabled(false);
  renderNowPlaying(null);
  mediaStatus.hidden = true;
  media?.getTracks().forEach((track) => track.stop());
  media = null;
  source?.disconnect();
  processor?.disconnect();
  source = null;
  processor = null;
  const oldContext = context;
  context = null;
  const oldWakeLock = wakeLock;
  wakeLock = null;
  if (oldContext && oldContext.state !== 'closed') await oldContext.close().catch(() => {});
  if (oldWakeLock) await oldWakeLock.release().catch(() => {});
}

function disconnected(message) {
  clearInterval(heartbeat);
  heartbeat = null;
  lastState = null;
  releaseAudio();
  $('status').textContent = 'Offline';
  $('pair-section').hidden = false;
  $('session-section').hidden = true;
  $('mixer-section').hidden = true;
  $('pair-button').disabled = false;
  notice(message);
}

function closeController(message = '') {
  const current = socket;
  socket = null;
  current?.close();
  disconnected(message);
}

function clearTabKey() {
  try { sessionStorage.removeItem(tabKey); } catch { /* Storage unavailable. */ }
}

function restorePairing() {
  if (document.hidden) return;
  let saved;
  try { saved = sessionStorage.getItem(tabKey); } catch { /* Storage unavailable. */ }
  if (saved || persistentPairing) void pair(saved, true);
}

async function pair(token, restoring = false) {
  if (socket || $('pair-button').disabled) return;
  $('pair-button').disabled = true;
  notice();
  try {
    const save = persistentPairing && token;
    const response = await fetch(save ? '/api/pair' : '/api/state', {
      method: save ? 'POST' : 'GET',
      headers: token ? {Authorization: `Bearer ${token}`} : {},
    }).catch((error) => {
      throw new Error(hostConnectionError, {cause: error});
    });
    if (restoring && response.status === 401) {
      // The saved sign-in is absent or was revoked by key rotation.
      clearTabKey();
      return;
    }
    if (!response.ok) throw new Error(await response.text());
    if (document.hidden) return;
    const current = new WebSocket(`${persistentPairing ? 'wss:' : 'ws:'}//${location.host}/ws`);
    socket = current;
    current.binaryType = 'arraybuffer';
    let authenticated = false;
    const connectionTimeout = setTimeout(() => current.close(), 8000);
    current.onopen = () => current.send(JSON.stringify(token ? {type: 'auth', token} : {type: 'auth'}));
    current.onmessage = async ({data}) => {
      if (socket !== current) return;
      if (data instanceof ArrayBuffer) {
        if (hostMicEnabled) processor?.port.postMessage(data, [data]);
        return;
      }
      const message = JSON.parse(data);
      if (message.type === 'state') {
        clearTimeout(connectionTimeout);
        if (!authenticated) {
          authenticated = true;
          $('token').value = '';
          if (persistentPairing) clearTabKey();
          else {
            try { sessionStorage.setItem(tabKey, token); } catch { /* Storage unavailable. */ }
          }
        }
        if (message.devicesChanged) {
          switching = false;
          processor?.port.postMessage({resetPlayback: true});
        }
        renderState(message);
        if (message.deviceError) notice(message.deviceError);
        if (!heartbeat) {
          lastPong = Date.now();
          heartbeat = setInterval(() => {
            if (Date.now() - lastPong > 12000) {
              current.close();
              return;
            }
            if (current.readyState === WebSocket.OPEN) {
              current.send(JSON.stringify({type: 'ping'}));
              if (!ending) current.send(JSON.stringify({type: 'now_playing'}));
            }
          }, 3000);
        }
      } else if (message.type === 'pong') {
        lastPong = Date.now();
        if (typeof message.desktopShown === 'boolean') renderDesktop(message.desktopShown);
      } else if (message.type === 'now_playing') {
        if (!ending) renderNowPlaying(message.media);
      } else if (message.type === 'media_pause') {
        setHostAppButtonsDisabled(false);
        playbackButton.disabled = true;
        let playback = message.error;
        if (!playback) {
          if (message.resumed === true) playback = 'Resume sent to the host media player.';
          else if (message.resumed === false && !message.appsUnmuted) playback = 'The player is no longer paused.';
          else if (message.resumed === undefined) playback = 'Pause sent to the host media player.';
        }
        const mixer = message.appsUnmuted ? 'Host application mutes restored.' :
          message.appsMuted ? 'Host applications muted.' : message.muteError;
        mediaStatus.textContent = [playback, mixer].filter(Boolean).join(' ');
        mediaStatus.hidden = false;
        if (live && !ending) command({type: 'now_playing'});
      } else if (message.type === 'desktop_toggled') {
        desktopButton.disabled = false;
        renderDesktop(Boolean(message.desktopShown));
        if (message.error) notice(message.error);
      } else if (message.type === 'error') {
        desktopButton.disabled = false;
        setHostAppButtonsDisabled(false);
        mediaStatus.hidden = true;
        notice(message.message);
        if (starting && !live) {
          await releaseAudio();
          if (lastState) renderState(lastState);
        }
      } else if (message.type === 'ended') {
        await releaseAudio();
        notice(message.errors.length ? `Restoration needs attention on Windows: ${message.errors.join('; ')}` : 'Session ended. Volume levels restored.');
        send({type: 'state'});
        send({type: 'now_playing'});
      }
    };
    current.onclose = () => {
      clearTimeout(connectionTimeout);
      if (socket !== current) return;
      socket = null;
      disconnected(authenticated ? `Connection closed. Audio access stopped. ${networkHint}` : hostConnectionError);
      if (authenticated) restorePairing();
    };
    current.onerror = () => notice(hostConnectionError);
  } catch (error) {
    notice(error.message);
  } finally {
    if (!socket) $('pair-button').disabled = false;
  }
}

async function start() {
  if (starting || live) return;
  starting = true;
  const attempt = ++audioGeneration;
  notice();
  startButton.disabled = true;
  setButton(startButton, 'radio', 'Starting broadcast…');
  $('start-audio-options').disabled = true;
  for (const kind of ['input', 'output']) $(`${kind}-device`).disabled = true;
  const startPhoneMic = $('start-my-mic').checked;
  const startHostMic = $('start-host-mic').checked;
  try {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw new Error('Microphone access requires HTTPS with a trusted certificate. See the setup guide.');
    }
    // Start/resume within the button gesture, before awaiting Safari's microphone prompt.
    const audioContext = new AudioContext({latencyHint: 'interactive'});
    context = audioContext;
    await audioContext.resume();
    if (attempt !== audioGeneration) return;
    if (startPhoneMic) {
      const inputMedia = await getPhoneMic();
      if (attempt !== audioGeneration) {
        inputMedia.getTracks().forEach((track) => track.stop());
        return;
      }
      media = inputMedia;
    }
    await audioContext.audioWorklet.addModule('/audio-worklet.js').catch((error) => {
      throw new Error(`Could not load the audio controls. ${networkHint}`, {cause: error});
    });
    if (attempt !== audioGeneration) return;
    processor = new AudioWorkletNode(context, 'mintline-audio', {
      numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
    });
    processor.port.onmessage = ({data}) => {
      if (live && !micMuted && !ending && socket?.readyState === WebSocket.OPEN && socket.bufferedAmount < 11520) socket.send(data);
    };
    micMuted = !startPhoneMic;
    listeningMuted = false;
    updatePhoneMic();
    updateListeningButton();
    if (media) attachPhoneMic();
    processor.connect(context.destination);
    context.onstatechange = () => {
      if (live && context && context.state !== 'running') {
        socket?.close();
        notice('Audio was interrupted. Session stopped; tap Pair to reconnect.');
      }
    };
    send({type: 'start', input: deviceSelection('input'), output: deviceSelection('output'), hostMicEnabled: startHostMic});
    if (navigator.wakeLock) {
      const lock = await navigator.wakeLock.request('screen').catch(() => null);
      if (attempt !== audioGeneration) await lock?.release().catch(() => {});
      else wakeLock = lock;
    }
  } catch (error) {
    if (attempt !== audioGeneration) return;
    await releaseAudio();
    if (lastState && socket) renderState(lastState);
    notice(error.name === 'NotAllowedError' ? 'Allow microphone access in Safari, then try again.' : error.message);
  }
}

function getPhoneMic() {
  return navigator.mediaDevices.getUserMedia({audio: {
    channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
  }, video: false});
}

function attachPhoneMic() {
  source = context.createMediaStreamSource(media);
  source.connect(processor);
}

function updatePhoneMic() {
  media?.getAudioTracks().forEach((track) => { track.enabled = !micMuted; });
  processor?.port.postMessage({muted: micMuted});
  setButton(micButton, micMuted ? 'mic-off' : 'mic', 'My mic',
    micMuted ? 'Unmute my microphone' : 'Mute my microphone');
  micButton.setAttribute('aria-pressed', String(micMuted));
}

function updateListeningButton() {
  setButton(listenButton, listeningMuted ? 'headphone-off' : 'headphones', 'Listening',
    listeningMuted ? 'Unmute my listening' : 'Mute my listening');
  listenButton.setAttribute('aria-pressed', String(listeningMuted));
}

function command(value) {
  try { send(value); return true; } catch (error) { notice(error.message); return false; }
}

function end(keepMutes) {
  if (ending) return;
  ending = true;
  command({type: 'end', keepMutes});
  // Stop microphone transmission immediately while waiting for the host acknowledgement.
  media?.getTracks().forEach((track) => { track.enabled = false; });
}

async function loadServers() {
  try {
    const response = await fetch('/api/servers');
    if (!response.ok) throw new Error('Host unavailable');
    const metadata = await response.json();
    const version = $('app-version');
    version.hidden = !metadata.app_version;
    version.textContent = metadata.app_version ? `Mintline Audio v${metadata.app_version}` : '';
    $('servers').replaceChildren();
    const hosts = [{id: metadata.id, name: metadata.name, url: location.origin, current: true}, ...metadata.servers];
    for (const host of hosts) {
      const row = document.createElement('div');
      row.className = 'host';
      const info = document.createElement('div');
      info.className = 'host-details';
      const name = document.createElement('strong');
      name.textContent = host.name;
      const address = document.createElement('small');
      address.textContent = host.url;
      info.append(name, address);
      const link = document.createElement(host.current ? 'span' : 'a');
      if (host.current) {
        link.className = 'badge';
        link.textContent = 'Selected';
      } else {
        const url = new URL(host.url);
        if (url.protocol !== 'https:') continue;
        link.href = url.href;
        link.append('Open', icon('arrow-up-right'));
      }
      row.append(icon('server'), info, link);
      $('servers').append(row);
    }
    if ($('notice').textContent === hostListError) notice();
    if (metadata.simulated && $('notice').hidden) notice('Simulation mode: no Windows hardware is connected.');
  } catch {
    notice(hostListError);
  }
}

$('pair-form').onsubmit = (event) => { event.preventDefault(); pair($('token').value.trim()); };
$('start').onclick = start;
$('end').onclick = () => end(false);
$('end-keep').onclick = () => end(true);
$('mute-all').onclick = () => command({type: 'mute_all'});
desktopButton.onclick = () => {
  if (live && !ending && command({type: 'toggle_desktop', shown: !desktopShown})) {
    desktopButton.disabled = true;
    notice();
  }
};
muteAppsButton.onclick = () => {
  if (live && !ending && command({type: 'mute_apps', muted: !lastState.appsMuted})) mediaStatus.hidden = true;
};
function setHostAppButtonsDisabled(disabled) {
  pauseButton.disabled = disabled;
  muteAppsButton.disabled = disabled;
  pauseAndMuteButton.disabled = disabled;
  updatePlaybackButton();
}
function requestMediaPause(request, pendingMessage) {
  if (!live || ending || !command(request)) return;
  setHostAppButtonsDisabled(true);
  mediaStatus.textContent = pendingMessage;
  mediaStatus.hidden = false;
}
playbackButton.onclick = () => {
  const {playing, id} = nowPlaying;
  requestMediaPause({type: 'playback', id, paused: playing}, playing ? 'Sending pause…' : 'Sending play…');
};
pauseButton.onclick = () => {
  const paused = !lastState.mediaPaused;
  requestMediaPause({type: 'pause_media', paused}, paused ? 'Sending pause…' : 'Sending resume…');
};
pauseAndMuteButton.onclick = () => {
  const paused = !(lastState.mediaPaused || lastState.appsMuted);
  requestMediaPause({type: 'pause_and_mute_apps', paused}, paused ? 'Pausing and muting…' : 'Restoring playback and mutes…');
};
$('refresh-mixer').onclick = () => command({type: 'state'});
async function refresh() {
  if (socket?.readyState === WebSocket.OPEN) {
    command({type: 'state'});
    if (!ending) command({type: 'now_playing'});
  }
  await loadServers();
}
$('refresh').onclick = refresh;

function switchHostAudio(changes) {
  if (!live || switching || ending) return;
  notice();
  switching = true;
  processor?.port.postMessage({resetPlayback: true});
  if (!command({type: 'devices', ...changes})) switching = false;
  for (const flow of ['input', 'output']) $(`${flow}-device`).disabled = switching;
  $('host-mic-toggle').disabled = switching;
  $('device-status').hidden = !switching;
}
for (const kind of ['input', 'output']) {
  $(`${kind}-device`).onchange = () => switchHostAudio({[kind]: deviceSelection(kind)});
}
$('host-mic-toggle').onclick = () => switchHostAudio({hostMicEnabled: !hostMicEnabled});

// Refresh device and discovery state without reloading or ending the audio session.
const pull = $('pull-refresh');
let gesture;
let refreshing = false;
const pullThreshold = 72;
function resetPull() {
  gesture = undefined;
  if (!refreshing) pull.hidden = true;
}
document.addEventListener('touchstart', (event) => {
  resetPull();
  if (refreshing || window.scrollY > 0 || event.touches.length !== 1 ||
      event.target.closest?.('input, select, button, a, textarea, summary')) return;
  const {clientX, clientY} = event.touches[0];
  gesture = {clientX, clientY, distance: 0};
}, {passive: true});
document.addEventListener('touchmove', (event) => {
  if (!gesture) return;
  if (event.touches.length !== 1) return resetPull();
  const {clientX, clientY} = event.touches[0];
  const distance = clientY - gesture.clientY;
  if (distance < -8 || Math.abs(clientX - gesture.clientX) > Math.max(16, distance)) return resetPull();
  if (distance < 8 && !gesture.distance) return;
  if (event.cancelable) event.preventDefault();
  gesture.distance = distance;
  pull.textContent = distance >= pullThreshold ? 'Release to refresh' : 'Pull to refresh';
  pull.hidden = false;
}, {passive: false});
document.addEventListener('touchend', async () => {
  if (!gesture || gesture.distance < pullThreshold) return resetPull();
  refreshing = true;
  resetPull();
  pull.textContent = 'Refreshing…';
  try { await refresh(); } finally { refreshing = false; resetPull(); }
}, {passive: true});
document.addEventListener('touchcancel', resetPull, {passive: true});
$('mic-toggle').onclick = async () => {
  if (!live || ending) return;
  if (micMuted && !media) {
    const attempt = audioGeneration;
    $('mic-toggle').disabled = true;
    try {
      const inputMedia = await getPhoneMic();
      if (attempt !== audioGeneration || ending) {
        inputMedia.getTracks().forEach((track) => track.stop());
        return;
      }
      media = inputMedia;
      attachPhoneMic();
    } catch {
      if (attempt === audioGeneration) notice('Allow microphone access in your browser and try again.');
      return;
    } finally {
      if (attempt === audioGeneration) $('mic-toggle').disabled = false;
    }
  }
  micMuted = !micMuted;
  updatePhoneMic();
};
$('listen-toggle').onclick = () => {
  listeningMuted = !listeningMuted;
  processor?.port.postMessage({listening: !listeningMuted});
  updateListeningButton();
};
$('forget').onclick = async () => {
  clearTabKey();
  $('token').value = '';
  closeController();
  if (!persistentPairing) return;
  $('pair-button').disabled = true;
  try {
    const response = await fetch('/api/pair', {method: 'DELETE'});
    if (!response.ok) throw new Error(await response.text());
  } catch {
    notice('Could not clear saved pairing. Reconnect and try Forget key again.');
  } finally {
    $('pair-button').disabled = false;
  }
};
$('manual-form').onsubmit = (event) => {
  event.preventDefault();
  try {
    const target = new URL($('manual-url').value);
    if (target.protocol !== 'https:' || target.username || target.password) throw new Error('Enter an HTTPS host URL without credentials.');
    location.assign(target.origin);
  } catch (error) { notice(error.message); }
};
window.addEventListener('pagehide', () => { if (socket) closeController(); });
window.addEventListener('pageshow', (event) => { if (event.persisted) restorePairing(); });
document.addEventListener('visibilitychange', () => {
  if (document.hidden && (live || starting)) {
    closeController('Audio access stopped while the app was hidden.');
  } else if (!document.hidden) restorePairing();
});
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/service-worker.js').catch((error) => {
    console.warn('Could not prepare the offline screen.', error);
  });
}
void loadServers();
restorePairing();
