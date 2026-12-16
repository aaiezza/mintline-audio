import {icon, setButton} from './icons.js';

const preferenceKey = 'mintline-audio-mixer-output';

function text(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

function disclosure(key, label, open, className, glyph) {
  const details = document.createElement('details');
  details.dataset.group = key;
  details.className = className;
  details.open = open;
  const summary = text('summary', label);
  summary.prepend(icon(glyph));
  details.append(summary);
  return details;
}

export function mixerView(container, preference, command) {
  let preferredOutput = '';
  try { preferredOutput = localStorage.getItem(preferenceKey) || ''; } catch { /* Storage unavailable. */ }
  let state;
  let lastFocus;

  function controlRow(control, index) {
    const row = text('div', '', 'mixer-row');
    const heading = text('div', '', 'mixer-heading');
    const label = text('label', control.name);
    label.htmlFor = `volume-${index}`;
    const mute = text('button', '', 'secondary icon-action');
    const glyph = control.kind === 'input' ?
      (control.muted ? 'mic-off' : 'mic') : (control.muted ? 'volume-x' : 'volume-2');
    mute.append(icon(glyph));
    setButton(mute, glyph, `${control.muted ? 'Unmute' : 'Mute'} ${control.name}`);
    mute.setAttribute('aria-pressed', String(control.muted));
    mute.onclick = () => command({type: 'set', id: control.id, muted: !control.muted});
    heading.append(label, mute);

    const rangeRow = text('div', '', 'range-row');
    const slider = document.createElement('input');
    slider.id = label.htmlFor;
    slider.type = 'range';
    slider.min = '0';
    slider.max = '100';
    slider.value = String(Math.round(control.volume * 100));
    const output = text('output', `${slider.value}%`);
    output.setAttribute('for', slider.id);
    slider.oninput = () => { output.textContent = `${slider.value}%`; };
    slider.onchange = () => command({type: 'set', id: control.id, volume: Number(slider.value) / 100});
    rangeRow.append(slider, output);
    row.append(heading, rangeRow);
    return row;
  }

  function routeControls(control, route, open) {
    const panel = disclosure(`route:${control.id}`, 'Application routing', open, 'app-route', 'route');
    const grid = text('div', '', 'device-grid');
    for (const kind of ['output', 'input']) {
      const label = text('label', kind === 'output' ? 'Output device' : 'Input device');
      const select = document.createElement('select');
      select.add(new Option('System default', ''));
      for (const device of state.routeDevices.filter((item) => item.kind === kind)) {
        select.add(new Option(device.name, device.id));
      }
      if (route[kind] && ![...select.options].some((item) => item.value === route[kind])) {
        select.add(new Option('Previously selected (unavailable)', route[kind]));
      }
      select.value = route[kind] || '';
      select.setAttribute('aria-label', `${route.name} ${kind} device`);
      select.onchange = () => command({type: 'route', id: route.id, flow: kind, device: select.value || null});
      label.append(select);
      grid.append(label);
    }
    panel.append(grid);
    return panel;
  }

  function render(next, reset = false) {
    state = next;
    const outputs = state.controls.filter((control) => control.kind === 'output');
    const validOutput = (id) => outputs.some((output) => output.id === id);
    preference.replaceChildren(new Option('Follow host speakers', ''));
    for (const output of outputs) preference.add(new Option(output.name, output.id));
    if (preferredOutput && !validOutput(preferredOutput)) preference.add(new Option('Saved output (unavailable)', preferredOutput));
    preference.value = preferredOutput;
    preference.disabled = !outputs.length;

    if (!state.owned) {
      container.replaceChildren();
      lastFocus = undefined;
      return;
    }
    const outputDevices = state.devices.filter((device) => device.kind === 'output');
    const defaultDevice = outputDevices.find((device) => device.default);
    const selected = outputDevices.find((device) => device.id === state.streamDevices.output) || defaultDevice;
    const focus = [preferredOutput, selected?.endpointId, defaultDevice?.endpointId, outputs[0]?.id].find(validOutput);
    const prior = new Map([...container.querySelectorAll('details[data-group]')].map((item) => [item.dataset.group, item.open]));
    const open = (key, fallback = false) => (!reset && lastFocus === focus && prior.has(key)) ? prior.get(key) : fallback;
    lastFocus = focus;

    const routes = new Map(state.routes.map((route) => [route.id, route]));
    const endpoints = new Set(state.controls.filter((control) => control.kind !== 'app').map((control) => control.id));
    const apps = state.controls.filter((control) => control.kind === 'app');
    const fragment = document.createDocumentFragment();
    let index = 0;
    const appendApps = (parent, id, controls) => {
      if (!controls.length) return;
      const key = `apps:${id}`;
      const group = disclosure(key, `Applications (${controls.length})`, open(key), 'app-group', 'layout-grid');
      for (const control of controls) {
        const row = controlRow(control, index++);
        const route = routes.get(control.routeId);
        if (route) row.append(routeControls(control, route, open(`route:${control.id}`)));
        group.append(row);
      }
      parent.append(group);
    };
    const appendEndpoint = (parent, output, expanded = false) => {
      const group = disclosure(
        output.id, output.name, open(output.id, expanded), 'endpoint-group',
        output.kind === 'input' ? 'mic' : 'speaker',
      );
      group.append(controlRow(output, index++));
      appendApps(group, output.id, apps.filter((app) => app.endpointId === output.id));
      parent.append(group);
    };
    const focused = outputs.find((output) => output.id === focus);
    if (focused) appendEndpoint(fragment, focused, true);
    for (const output of outputs.filter((item) => item !== focused)) appendEndpoint(fragment, output);
    const inputs = state.controls.filter((control) => control.kind === 'input');
    if (inputs.length) {
      const inputGroup = disclosure('inputs', `Inputs (${inputs.length})`, open('inputs'), 'endpoint-group', 'mic');
      for (const input of inputs) appendEndpoint(inputGroup, input);
      fragment.append(inputGroup);
    }
    appendApps(fragment, 'other', apps.filter((app) => !endpoints.has(app.endpointId)));
    container.replaceChildren(fragment);
  }

  preference.onchange = () => {
    preferredOutput = preference.value;
    try { localStorage.setItem(preferenceKey, preferredOutput); } catch { /* Storage unavailable. */ }
    render(state, true);
  };
  return render;
}
