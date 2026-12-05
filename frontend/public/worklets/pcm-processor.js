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

// Playback: agent PCM16 at 24 kHz. Must run in a 24 kHz AudioContext (see voice page),
// otherwise speech plays at the wrong speed and pitch.
class SutraPlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = [];
    this.offset = 0;
    this.played = 0; // samples actually rendered from agent audio (evidence for demos/tests)
    this.lastReport = 0;
    this.peak = 0; // loudest rendered sample since the last report (level meter)
    this.port.onmessage = (event) => {
      if (event.data && event.data.type === "flush") {
        this.queue = [];
        this.offset = 0;
        return;
      }
      if (event.data instanceof ArrayBuffer) {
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
      out[i] = head[this.offset] / 32768;
      const a = out[i] < 0 ? -out[i] : out[i];
      if (a > this.peak) this.peak = a;
      this.offset += 1;
      this.played += 1;
      if (this.offset >= head.length) {
        this.queue.shift();
        this.offset = 0;
      }
    }
    for (let c = 1; c < output.length; c += 1) output[c].set(out);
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
