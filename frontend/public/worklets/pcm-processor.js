class SutraCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.bandpassEnabled = true;
    this.prevX = 0;
    this.prevY = 0;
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
    const pcm = new Int16Array(channel.length);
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
      pcm[i] = clamped < 0 ? clamped * 32768 : clamped * 32767;
    }

    this.port.postMessage(pcm.buffer, [pcm.buffer]);
    return true;
  }
}

class SutraPlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = [];
    this.offset = 0;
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
      this.offset += 1;
      if (this.offset >= head.length) {
        this.queue.shift();
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor("sutra-capture-processor", SutraCaptureProcessor);
registerProcessor("sutra-playback-processor", SutraPlaybackProcessor);
