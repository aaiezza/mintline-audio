import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

function makeProcessor(sampleRate) {
  let Processor;
  const packets = [];
  const sandbox = vm.createContext({
    sampleRate, ArrayBuffer, DataView, Float32Array, Int16Array,
    AudioWorkletProcessor: class {
      constructor() { this.port = {postMessage: (packet) => packets.push(packet)}; }
    },
    registerProcessor: (_, implementation) => { Processor = implementation; },
  });
  vm.runInContext(fs.readFileSync(new URL('../audio_bridge/web/audio-worklet.js', import.meta.url), 'utf8'), sandbox);
  return {processor: new Processor(), packets};
}

for (const rate of [44100, 48000, 96000]) {
  test(`microphone at ${rate} Hz sends exactly 48 kHz PCM`, () => {
    const {processor, packets} = makeProcessor(rate);
    for (let position = 0; position < rate; position += 128) {
      const frames = Math.min(128, rate - position);
      processor.process([[new Float32Array(frames).fill(0.5)]], [[new Float32Array(frames)]]);
    }
    const samples = packets.length * 960 + processor.packetIndex;
    assert.ok(Math.abs(samples - 48000) <= 1, `Unexpected sample count: ${samples}`);
    assert.ok(packets.every((packet) => packet.byteLength === 1920));
    assert.equal(new DataView(packets[1]).getInt16(0, true), 16384);
  });

  test(`host audio at 48 kHz plays continuously at ${rate} Hz`, () => {
    const {processor} = makeProcessor(rate);
    const packet = new ArrayBuffer(1920);
    const view = new DataView(packet);
    for (let i = 0; i < 960; i++) view.setInt16(i * 2, 8192, true);
    for (let i = 0; i < 4; i++) processor.port.onmessage({data: packet});
    const output = new Float32Array(128);
    for (let i = 0; i < 5; i++) processor.process([[]], [[output]]);
    assert.ok(output.every((sample) => sample === 0.25));
    processor.port.onmessage({data: {listening: false}});
    processor.process([[]], [[output]]);
    assert.ok(output.every((sample) => sample === 0));
  });
}

test('microphone mute produces silence and playback buffering stays bounded', () => {
  const {processor, packets} = makeProcessor(48000);
  processor.port.onmessage({data: {muted: true}});
  for (let i = 0; i < 8; i++) {
    processor.process([[new Float32Array(128).fill(1)]], [[new Float32Array(128)]]);
  }
  assert.ok(new Int16Array(packets[0]).every((sample) => sample === 0));
  for (let i = 0; i < 100; i++) processor.port.onmessage({data: new ArrayBuffer(1920)});
  assert.ok(processor.writePosition - processor.readPosition <= processor.received.length);
});

test('irregular microphone packet timing stays audible without full-scale steps', () => {
  const {processor} = makeProcessor(44100);
  const packet = new ArrayBuffer(1920);
  const view = new DataView(packet);
  for (let i = 0; i < 960; i++) view.setInt16(i * 2, 8192, true);
  for (let i = 0; i < 4; i++) processor.port.onmessage({data: packet});
  const output = new Float32Array(128);
  let previous = 0;
  let activeFrames = 0;
  let next = 0;
  const gaps = [720, 1040, 880, 920, 850];
  let packetIndex = 0;
  for (let frame = 0; frame < 44100 * 4; frame += output.length) {
    if (frame >= next) {
      processor.port.onmessage({data: packet});
      next += gaps[packetIndex++ % gaps.length];
    }
    processor.process([[]], [[output]]);
    for (const sample of output) {
      assert.ok(Math.abs(sample - previous) < 0.02);
      if (sample > 0.2) activeFrames++;
      previous = sample;
    }
  }
  assert.ok(activeFrames > 44100 * 3.9);
});
