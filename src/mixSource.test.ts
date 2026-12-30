import { describe, expect, it } from "vitest";
import { CHUNK, ChunkMixer, SEAM } from "./mixSource";
import { decodeFrames, parseWav } from "./wav";

function constant(value: number) {
  return [
    new Float32Array(CHUNK).fill(value),
    new Float32Array(CHUNK).fill(-value),
  ] as const;
}

function ramp(index: number) {
  const left = Float32Array.from(
    { length: CHUNK },
    (_, i) => index * CHUNK + i,
  );
  return [left, left.slice()] as const;
}

describe("ChunkMixer", () => {
  it("sums channels with their gains and reports missing audio", () => {
    const m = new ChunkMixer();
    m.setup(2, CHUNK * 2);
    m.add(0, 0, ...constant(0.25));
    const l = new Float32Array(4);
    const r = new Float32Array(4);
    expect(m.read(10, 4, l, r)).toBe(false);
    expect(m.missing(0, 100)).toEqual([0]);
    m.add(1, 0, ...constant(0.5));
    m.setGains([1, 0.5], true);
    expect(m.read(10, 4, l, r)).toBe(true);
    expect(Array.from(l)).toEqual([0.5, 0.5, 0.5, 0.5]);
    expect(Array.from(r)).toEqual([-0.5, -0.5, -0.5, -0.5]);
    expect(m.missing(CHUNK - 10, 100)).toEqual([1]);
  });

  it("ramps a gain change instead of jumping", () => {
    const m = new ChunkMixer();
    m.setup(1, CHUNK);
    m.add(0, 0, ...constant(1));
    m.setGains([0]);
    const l = new Float32Array(128);
    const r = new Float32Array(128);
    m.read(0, 128, l, r);
    expect(l[0]).toBe(1);
    m.read(128, 128, l, r);
    expect(l[0]).toBeGreaterThan(0);
    expect(l[0]).toBeLessThan(1);
    for (let i = 0; i < 10; i++) m.read(0, 128, l, r);
    expect(l[127]).toBe(0);
  });

  it("is silent beyond the recording without asking for more audio", () => {
    const m = new ChunkMixer();
    m.setup(1, 100);
    m.add(0, 0, ...constant(1));
    const l = new Float32Array(10);
    const r = new Float32Array(10);
    expect(m.read(95, 10, l, r)).toBe(true);
    expect(Array.from(l)).toEqual([1, 1, 1, 1, 1, 0, 0, 0, 0, 0]);
    expect(m.missing(95, 1000)).toEqual([]);
  });

  it("repeats a loop on a continuous timeline and fades its seam", () => {
    const m = new ChunkMixer();
    m.setup(1, CHUNK * 3);
    for (const i of [0, 1, 2]) m.add(0, i, ...ramp(i));
    m.loop = { start: CHUNK, end: CHUNK + 4000 };
    expect(m.map(CHUNK + 3999)).toBe(CHUNK + 3999);
    expect(m.map(CHUNK + 4000)).toBe(CHUNK);
    expect(m.map(CHUNK + 8001)).toBe(CHUNK + 1);
    const l = new Float32Array(SEAM + 2);
    const r = new Float32Array(SEAM + 2);
    m.read(CHUNK + 4000 - SEAM, SEAM + 2, l, r);
    // The seam starts at the loop's end material and arrives at its start.
    expect(l[0]).toBe(
      (CHUNK + 4000 - SEAM) * (1 - 1 / SEAM) + (CHUNK - SEAM) / SEAM,
    );
    expect(l[SEAM - 1]).toBe(CHUNK - 1);
    expect(l[SEAM]).toBe(CHUNK);
    expect(l[SEAM + 1]).toBe(CHUNK + 1);
    m.evict(new Set([1]));
    expect(m.missing(CHUNK + 3000, 2000)).toEqual([0]);
  });

  it("loads the short final block when looking ahead across a long loop", () => {
    const m = new ChunkMixer();
    m.setup(1, CHUNK * 12);
    m.loop = { start: CHUNK * 3 + 100, end: CHUNK * 10 + 100 };
    const frame = CHUNK * 10 - 1500;
    const ahead = 44100 * 4;
    const wanted = m.wanted(frame, ahead);
    // Stepping by one chunk skips block 10 as the virtual position wraps into
    // block 3. The stretcher needs that final 100 frames before it can advance.
    expect(wanted.has(10)).toBe(true);
    for (const index of wanted) m.add(0, index, ...constant(0.25));
    const l = new Float32Array(5000);
    const r = new Float32Array(5000);
    expect(m.read(frame, l.length, l, r)).toBe(true);
    expect([...l, ...r].every(Number.isFinite)).toBe(true);
  });

  it("keeps both sides of every block crossed after a long loop wraps", () => {
    const m = new ChunkMixer();
    m.setup(1, CHUNK * 15);
    m.loop = { start: CHUNK * 3 + 100, end: CHUNK * 10 + 100 };
    const from = CHUNK * 10 - 1500;
    const wanted = m.wanted(from, CHUNK * 3);
    const crossed = new Set<number>();
    for (let frame = from; frame <= from + CHUNK * 3; frame++)
      crossed.add(Math.floor(m.map(frame) / CHUNK));
    expect([...crossed].every((index) => wanted.has(index))).toBe(true);
  });
});

/** The per-frame mix `read` computed before it looked blocks up once per run. */
function referenceRead(
  m: ChunkMixer,
  frame: number,
  count: number,
  left: Float32Array,
  right: Float32Array,
) {
  const sample = (at: number, i: number, weight: number, add: boolean) => {
    let l = 0;
    let r = 0;
    if (at >= 0 && at < m.length) {
      for (const c of m.channels) {
        const chunk = c.chunks.get(at >> 16);
        if (!chunk) return false;
        l += chunk[0][at & (CHUNK - 1)] * c.gain;
        r += chunk[1][at & (CHUNK - 1)] * c.gain;
      }
    }
    left[i] = (add ? left[i] : 0) + l * weight;
    right[i] = (add ? right[i] : 0) + r * weight;
    return true;
  };
  for (let i = 0; i < count; i++) {
    const at = m.map(frame + i);
    const loop = m.loop;
    if (loop && at >= loop.end - SEAM && loop.start >= SEAM) {
      const w = (at - (loop.end - SEAM) + 1) / SEAM;
      if (!sample(at, i, 1 - w, false)) return false;
      if (!sample(loop.start - (loop.end - at), i, w, true)) return false;
    } else if (!sample(at, i, 1, false)) return false;
  }
  return true;
}

describe("ChunkMixer.read", () => {
  it("matches the per-frame mix bit for bit, including partial reads", () => {
    let seed = 7;
    const random = () => {
      seed = (Math.imul(seed, 1103515245) + 12345) >>> 0;
      return seed / 2 ** 32;
    };
    const pool = Array.from({ length: 5 }, () =>
      Float32Array.from({ length: CHUNK }, () => random() * 2 - 1),
    );
    const noise = () => pool[Math.floor(random() * pool.length)];
    for (let trial = 0; trial < 120; trial++) {
      const channels = 1 + Math.floor(random() * 4);
      const length = CHUNK * 3 - Math.floor(random() * 3000);
      const m = new ChunkMixer();
      m.setup(channels, length);
      for (let c = 0; c < channels; c++)
        for (const index of [0, 1, 2])
          // Some blocks are missing, so reads stop part-way.
          if (trial % 3 || random() > 0.15) m.add(c, index, noise(), noise());
      m.setGains(
        Array.from({ length: channels }, () => random() * 1.5),
        true,
      );
      const kind = trial % 4;
      if (kind === 1) m.loop = { start: CHUNK - 100, end: CHUNK * 2 + 700 };
      if (kind === 2) m.loop = { start: 200, end: 1500 };
      if (kind === 3) m.loop = { start: CHUNK + 5, end: length + 40 };
      // Loop reads start near the seam, so runs meet it, the wrap and block ends.
      const frame = m.loop
        ? m.loop.end - SEAM - Math.floor(random() * 3000)
        : Math.floor(random() * (length + 4000)) - 2000;
      const count = 1 + Math.floor(random() * 6000);
      const expected = [new Float32Array(count), new Float32Array(count)];
      const actual = [new Float32Array(count), new Float32Array(count)];
      const ok = referenceRead(m, frame, count, expected[0], expected[1]);
      expect(m.read(frame, count, actual[0], actual[1])).toBe(ok);
      const differs = (a: Float32Array, b: Float32Array) =>
        a.findIndex((value, i) => !Object.is(value, b[i]));
      expect(differs(actual[0], expected[0])).toBe(-1);
      expect(differs(actual[1], expected[1])).toBe(-1);
    }
  });
});

function wav(format: 1 | 3, bits: number, channels: number, samples: number[]) {
  const bytesPer = bits / 8;
  // A LIST chunk before the data, as FFmpeg writes.
  const list = 26;
  const buffer = new ArrayBuffer(
    12 + 24 + 8 + list + 8 + samples.length * bytesPer,
  );
  const v = new DataView(buffer);
  const tag = (at: number, s: string) =>
    [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  tag(0, "RIFF");
  tag(8, "WAVE");
  tag(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, format, true);
  v.setUint16(22, channels, true);
  v.setUint32(24, 44100, true);
  v.setUint16(32, channels * bytesPer, true);
  v.setUint16(34, bits, true);
  tag(36, "LIST");
  v.setUint32(40, list, true);
  const data = 44 + list;
  tag(data, "data");
  v.setUint32(data + 4, samples.length * bytesPer, true);
  samples.forEach((s, i) =>
    bits === 16
      ? v.setInt16(data + 8 + i * 2, s, true)
      : v.setFloat32(data + 8 + i * 4, s, true),
  );
  return buffer;
}

describe("WAV", () => {
  it("finds the data after other chunks and decodes 16-bit stereo", () => {
    const bytes = wav(1, 16, 2, [16384, -16384, 8192, 0]);
    const info = parseWav(bytes);
    expect(info).toEqual({
      format: "pcm16",
      channels: 2,
      sampleRate: 44100,
      dataOffset: 78,
      frames: 2,
    });
    const [l, r] = decodeFrames(bytes.slice(info.dataOffset), info);
    expect(Array.from(l)).toEqual([0.5, 0.25]);
    expect(Array.from(r)).toEqual([-0.5, 0]);
  });

  it("decodes float mono to both sides and rejects other formats", () => {
    const bytes = wav(3, 32, 1, [0.5, -0.25]);
    const info = parseWav(bytes);
    expect(info.format).toBe("float32");
    const [l, r] = decodeFrames(bytes.slice(info.dataOffset), info);
    expect(Array.from(l)).toEqual([0.5, -0.25]);
    expect(Array.from(r)).toEqual([0.5, -0.25]);
    expect(() => parseWav(wav(1, 32, 1, [0]))).toThrow("対応していない");
  });
});
