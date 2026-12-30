import { describe, expect, it } from "vitest";
import { decodeFrames, parseWav } from "./wav";

function wav({ format = 1, channels = 2, bits = 16, extensible = false } = {}) {
  const align = channels * (bits / 8);
  const data = extensible ? 60 : 36;
  const bytes = new ArrayBuffer(data + 8 + align * 2);
  const view = new DataView(bytes);
  const tag = (at: number, value: string) => {
    for (let i = 0; i < value.length; i++)
      view.setUint8(at + i, value.charCodeAt(i));
  };
  tag(0, "RIFF");
  view.setUint32(4, bytes.byteLength - 8, true);
  tag(8, "WAVEfmt ");
  view.setUint32(16, extensible ? 40 : 16, true);
  view.setUint16(20, extensible ? 0xfffe : format, true);
  view.setUint16(22, channels, true);
  view.setUint32(24, 44100, true);
  view.setUint32(28, 44100 * align, true);
  view.setUint16(32, align, true);
  view.setUint16(34, bits, true);
  if (extensible) {
    view.setUint16(36, 22, true);
    view.setUint16(38, bits, true);
    view.setUint32(44, format, true);
    new Uint8Array(bytes, 48, 12).set([
      0, 0, 0x10, 0, 0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71,
    ]);
  }
  tag(data, "data");
  view.setUint32(data + 4, align * 2, true);
  return bytes;
}

describe("WAV validation", () => {
  it.each([
    ["zero channels", 22, 0],
    ["zero block alignment", 32, 0],
    ["inconsistent block alignment", 32, 2],
  ])("rejects %s before allocating or decoding samples", (_, offset, value) => {
    const bytes = wav();
    new DataView(bytes).setUint16(offset as number, value as number, true);
    expect(() => parseWav(bytes)).toThrow("形式情報");
  });

  it("rejects a zero sample rate", () => {
    const bytes = wav();
    new DataView(bytes).setUint32(24, 0, true);
    expect(() => parseWav(bytes)).toThrow("形式情報");
  });

  it("reports a truncated or undersized format chunk without a DataView exception", () => {
    expect(() => parseWav(wav().slice(0, 30))).toThrow("形式情報");
    const bytes = wav();
    new DataView(bytes).setUint32(16, 12, true);
    expect(() => parseWav(bytes)).toThrow("形式情報");
  });

  it.each([0, 3])(
    "rejects data size %i that cannot hold complete frames",
    (size) => {
      const bytes = wav();
      new DataView(bytes).setUint32(40, size, true);
      expect(() => parseWav(bytes)).toThrow("音声データ");
    },
  );

  it("accepts supported extensible formats and checks their complete subformat", () => {
    expect(parseWav(wav({ extensible: true })).format).toBe("pcm16");
    expect(
      parseWav(wav({ extensible: true, format: 3, bits: 32 })).format,
    ).toBe("float32");
    const bytes = wav({ extensible: true });
    new DataView(bytes).setUint8(59, 0);
    expect(() => parseWav(bytes)).toThrow("対応していない");
    const short = wav({ extensible: true });
    new DataView(short).setUint16(36, 0, true);
    expect(() => parseWav(short)).toThrow("形式情報");
  });

  it("rejects an incomplete interleaved frame", () => {
    const info = parseWav(wav());
    expect(() => decodeFrames(new ArrayBuffer(3), info)).toThrow("音声データ");
  });

  it("keeps finite float samples beyond full scale for cancellation in the mixer", () => {
    const info = parseWav(wav({ format: 3, bits: 32 }));
    const [left, right] = decodeFrames(
      Float32Array.of(1.5, -1.5, 0.5, -0.5).buffer,
      info,
    );
    expect([...left]).toEqual([1.5, 0.5]);
    expect([...right]).toEqual([-1.5, -0.5]);
  });

  it.each([NaN, Infinity, -Infinity])(
    "rejects non-finite float sample %s",
    (sample) => {
      const info = parseWav(wav({ format: 3, bits: 32 }));
      expect(() =>
        decodeFrames(Float32Array.of(0, sample).buffer, info),
      ).toThrow("音声データ");
    },
  );
});
