// Capture: mic (16 kHz context) -> PCM16 frames of ~40 ms for the uplink.
// Gemini Live recommends 20-100 ms chunks; the render quantum (128 samples = 8 ms)
// is too small to send one WebSocket message each.
const CAPTURE_FRAME_SAMPLES = 640; // 40 ms at 16 kHz

class SutraCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.bandpassEnabled = true;
    this.prevX = 0;
    this.prevY = 0;
    this.frame = new Int16Array(CAPTURE_FRAME_SAMPLES);
    this.fill = 0;
    this.port.onmessage = (event) => {
      if (event.data && typeof event.data.bandpassEnabled === "boolean") {
        this.bandpassEnabled = event.data.bandpassEnabled;
      }
    };
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;
    const channel = input[0];
    const alpha = 0.9;

    for (let i = 0; i < channel.length; i += 1) {
      let sample = channel[i];
      if (this.bandpassEnabled) {
        const y = alpha * (this.prevY + sample - this.prevX);
        this.prevX = sample;
        this.prevY = y;
        sample = y;
      }
      const clamped = Math.max(-1, Math.min(1, sample));
      this.frame[this.fill] = clamped < 0 ? clamped * 32768 : clamped * 32767;
      this.fill += 1;
      if (this.fill === CAPTURE_FRAME_SAMPLES) {
        const out = this.frame;
        this.port.postMessage(out.buffer, [out.buffer]);
        this.frame = new Int16Array(CAPTURE_FRAME_SAMPLES);
        this.fill = 0;
      }
    }
    return true;
  }
}

// Playback: agent PCM16 at 24 kHz (processorOptions.inputRate). The context runs at the
// output device's native rate (often 48 kHz) and this processor resamples with linear
// interpolation. A context forced to 24 kHz rendered fine but was silent on some Windows
// devices, while the plain <audio> path played.
class SutraPlaybackProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.step = (opts.inputRate || 24000) / sampleRate; // input samples per output sample
    this.queue = [];
    this.pos = 0; // fractional read position inside queue[0]
    this.consumed = 0; // input samples of finished chunks
    this.played = 0; // agent input samples actually rendered (evidence for demos/tests)
    this.lastReport = 0;
    this.peak = 0; // loudest rendered sample since the last report (level meter)
    this.port.onmessage = (event) => {
      if (event.data && event.data.type === "flush") {
        if (this.queue.length) this.consumed += Math.floor(this.pos);
        this.queue = [];
        this.pos = 0;
        return;
      }
      if (event.data instanceof ArrayBuffer && event.data.byteLength >= 2) {
        this.queue.push(new Int16Array(event.data));
      }
    };
  }

  process(_inputs, outputs) {
    const output = outputs[0];
    if (!output || !output[0]) return true;
    const out = output[0];

    for (let i = 0; i < out.length; i += 1) {
      if (this.queue.length === 0) {
        out[i] = 0;
        continue;
      }
      const head = this.queue[0];
      const i0 = Math.floor(this.pos);
      const frac = this.pos - i0;
      const s0 = head[i0];
      let s1 = s0;
      if (i0 + 1 < head.length) s1 = head[i0 + 1];
      else if (this.queue.length > 1) s1 = this.queue[1][0];
      out[i] = (s0 + (s1 - s0) * frac) / 32768;
      const a = out[i] < 0 ? -out[i] : out[i];
      if (a > this.peak) this.peak = a;
      this.pos += this.step;
      while (this.queue.length && this.pos >= this.queue[0].length) {
        this.pos -= this.queue[0].length;
        this.consumed += this.queue[0].length;
        this.queue.shift();
      }
      if (this.queue.length === 0) this.pos = 0;
    }
    for (let c = 1; c < output.length; c += 1) output[c].set(out);
    this.played = this.consumed + (this.queue.length ? Math.floor(this.pos) : 0);
    if (this.played - this.lastReport >= 4800 || (this.queue.length === 0 && this.played !== this.lastReport)) {
      this.lastReport = this.played;
      this.port.postMessage({ type: "played", samples: this.played, peak: this.peak });
      this.peak = 0;
    }
    return true;
  }
}

registerProcessor("sutra-capture-processor", SutraCaptureProcessor);
registerProcessor("sutra-playback-processor", SutraPlaybackProcessor);
