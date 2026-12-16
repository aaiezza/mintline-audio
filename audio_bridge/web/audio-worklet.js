// A bounded jitter buffer and streaming linear resampler, independent of the UI/transport.
// Protocol: little-endian signed PCM16, mono, 48 kHz, 960 samples per packet.
const targetSamples = 2880;
class BridgeProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.packet = new Int16Array(960);
    this.packetIndex = 0;
    this.inputPhase = 0;
    this.inputPrevious = 0;
    this.received = new Float32Array(48000 / 4);
    this.readPosition = 0;
    this.writePosition = 0;
    this.outputPhase = 0;
    this.playing = false;
    this.playbackGain = 0;
    this.lastOutput = 0;
    this.bufferEstimate = targetSamples;
    this.muted = false;
    this.listening = true;
    this.port.onmessage = ({data}) => {
      if (data instanceof ArrayBuffer) {
        if (data.byteLength !== 1920) return;
        const samples = new DataView(data);
        if (this.writePosition - this.readPosition + 960 > this.received.length) {
          this.readPosition = this.writePosition - targetSamples;
          this.outputPhase = 0;
          this.playbackGain = 0;
          this.bufferEstimate = targetSamples;
        }
        for (let i = 0; i < samples.byteLength; i += 2) {
          this.received[this.writePosition++ % this.received.length] = samples.getInt16(i, true) / 32768;
        }
      } else {
        if (data.resetPlayback) {
          this.readPosition = this.writePosition;
          this.playing = false;
          this.playbackGain = 0;
          this.outputPhase = 0;
          this.bufferEstimate = targetSamples;
        }
        if (data.muted !== undefined) this.muted = data.muted;
        if (data.listening !== undefined) this.listening = data.listening;
      }
    };
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    const output = outputs[0]?.[0];
    if (!output) return true;
    const ratio = 48000 / sampleRate;
    // Small clock differences otherwise cause periodic drops or buffer starvation.
    if (this.playing) this.bufferEstimate += 0.02 * (this.writePosition - this.readPosition - this.bufferEstimate);
    const clockAdjustment = Math.max(-0.006, Math.min(0.006, (this.bufferEstimate - targetSamples) / 240000));
    const playbackRatio = ratio * (1 + clockAdjustment);
    const fade = 1 / Math.max(1, sampleRate * 0.004);
    for (let frame = 0; frame < output.length; frame++) {
      const current = input?.[frame] || 0;
      // Accumulate time in native frames; interpolate when each 48 kHz sample falls due.
      this.inputPhase += ratio;
      while (this.inputPhase >= 1) {
        this.inputPhase -= 1;
        const fraction = Math.max(0, Math.min(1, 1 - this.inputPhase / ratio));
        const value = this.muted ? 0 : this.inputPrevious + (current - this.inputPrevious) * fraction;
        this.packet[this.packetIndex++] = Math.round(Math.max(-1, Math.min(1, value)) * 32767);
        if (this.packetIndex === 960) {
          const buffer = new ArrayBuffer(1920);
          const view = new DataView(buffer);
          for (let i = 0; i < 960; i++) view.setInt16(i * 2, this.packet[i], true);
          this.port.postMessage(buffer, [buffer]);
          this.packetIndex = 0;
        }
      }
      this.inputPrevious = current;
      const available = this.writePosition - this.readPosition;
      if (!this.playing && available >= targetSamples) this.playing = true;
      if (this.playing && available >= Math.max(2, Math.ceil(playbackRatio))) {
        const a = this.received[this.readPosition % this.received.length];
        const b = this.received[(this.readPosition + 1) % this.received.length];
        this.playbackGain = Math.min(1, this.playbackGain + fade);
        this.lastOutput = (a + (b - a) * this.outputPhase) * this.playbackGain;
        this.outputPhase += playbackRatio;
        const advance = Math.floor(this.outputPhase);
        this.readPosition += advance;
        this.outputPhase -= advance;
      } else {
        this.lastOutput *= 1 - 4 * fade;
        if (Math.abs(this.lastOutput) < 1 / 32768) this.lastOutput = 0;
        this.playbackGain = 0;
        this.playing = false;
        this.outputPhase = 0;
      }
      output[frame] = this.listening ? this.lastOutput : 0;
    }
    return true;
  }
}
registerProcessor('mintline-audio', BridgeProcessor);
