import { describe, expect, it } from "vitest";

import { makeTonePcm16, pcm16ToWav, peakToDbfs } from "./audio-test";

describe("speaker self-test helpers", () => {
  it("makes an audible, click-free 24 kHz tone", () => {
    const pcm = new Int16Array(makeTonePcm16(1, 440, 0.3));
    expect(pcm.length).toBe(24000);
    const peak = Math.max(...Array.from(pcm, Math.abs)) / 32767;
    expect(peak).toBeGreaterThan(0.28);
    expect(peak).toBeLessThanOrEqual(0.3);
    expect(pcm[0]).toBe(0); // faded in
  });

  it("wraps PCM16 in a valid mono WAV header", () => {
    const pcm = makeTonePcm16(0.1);
    const wav = new DataView(pcm16ToWav(pcm));
    const tag = (off: number) =>
      String.fromCharCode(...[0, 1, 2, 3].map((i) => wav.getUint8(off + i)));
    expect(tag(0)).toBe("RIFF");
    expect(tag(8)).toBe("WAVE");
    expect(wav.getUint16(22, true)).toBe(1);
    expect(wav.getUint32(24, true)).toBe(24000);
    expect(wav.getUint32(40, true)).toBe(pcm.byteLength);
    expect(wav.byteLength).toBe(44 + pcm.byteLength);
  });

  it("converts peaks to dBFS", () => {
    expect(peakToDbfs(1)).toBe(0);
    expect(Math.round(peakToDbfs(0.5))).toBe(-6);
    expect(peakToDbfs(0)).toBe(-90);
  });
});
