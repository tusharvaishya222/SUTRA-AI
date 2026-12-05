// Speaker self-test helpers: a known tone, as raw PCM16 (for the agent playback path) and
// as a WAV blob (for a plain <audio> element, the path YouTube-style media uses).

export const AGENT_SAMPLE_RATE = 24000;

/** A sine tone as little-endian PCM16 with short fades (no clicks). */
export function makeTonePcm16(
  seconds = 1.2,
  frequencyHz = 440,
  amplitude = 0.3,
  sampleRate = AGENT_SAMPLE_RATE,
): ArrayBuffer {
  const n = Math.round(seconds * sampleRate);
  const fade = Math.min(Math.round(0.02 * sampleRate), Math.floor(n / 2));
  const pcm = new Int16Array(n);
  for (let i = 0; i < n; i += 1) {
    const env = Math.min(1, i / fade, (n - 1 - i) / fade);
    pcm[i] = Math.round(Math.sin((2 * Math.PI * frequencyHz * i) / sampleRate) * amplitude * env * 32767);
  }
  return pcm.buffer;
}

/** Wrap mono PCM16 in a WAV container. */
export function pcm16ToWav(pcm: ArrayBuffer, sampleRate = AGENT_SAMPLE_RATE): ArrayBuffer {
  const header = new ArrayBuffer(44);
  const v = new DataView(header);
  const ascii = (off: number, s: string) => {
    for (let i = 0; i < s.length; i += 1) v.setUint8(off + i, s.charCodeAt(i));
  };
  ascii(0, "RIFF");
  v.setUint32(4, 36 + pcm.byteLength, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  v.setUint32(16, 16, true); // PCM fmt chunk size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, sampleRate, true);
  v.setUint32(28, sampleRate * 2, true); // byte rate
  v.setUint16(32, 2, true); // block align
  v.setUint16(34, 16, true); // bits per sample
  ascii(36, "data");
  v.setUint32(40, pcm.byteLength, true);
  const out = new Uint8Array(44 + pcm.byteLength);
  out.set(new Uint8Array(header), 0);
  out.set(new Uint8Array(pcm), 44);
  return out.buffer;
}

/** Peak (0..1) as dBFS, floored at -90 so silence still renders. */
export function peakToDbfs(peak: number): number {
  return peak > 0 ? Math.max(-90, 20 * Math.log10(peak)) : -90;
}
