import { describe, expect, it } from "vitest";
import { Stretcher, type Source } from "./stretch";

const RATE = 44100;

function sine(frequency: number, seconds: number) {
  return Float32Array.from(
    { length: RATE * seconds },
    (_, i) => 0.5 * Math.sin((2 * Math.PI * frequency * i) / RATE),
  );
}

function source(signal: Float32Array, loaded = signal.length): Source {
  return {
    read(frame, count, left, right) {
      if (frame + count > loaded) return false;
      for (let i = 0; i < count; i++) {
        const v = signal[frame + i] ?? 0;
        left[i] = v;
        right[i] = -v;
      }
      return true;
    },
  };
}

function render(stretcher: Stretcher, from: Source, frames: number) {
  const left = new Float32Array(frames);
  const right = new Float32Array(frames);
  let done = 0;
  while (done < frames) {
    const n = Math.min(128, frames - done);
    const l = new Float32Array(n);
    const r = new Float32Array(n);
    const got = stretcher.process(from, l, r, n);
    left.set(l.subarray(0, got), done);
    right.set(r.subarray(0, got), done);
    done += got;
    if (got < n) break;
  }
  return { left: left.subarray(0, done), right: right.subarray(0, done) };
}

/** Dominant frequency over one second, by correlating against candidate sinusoids. */
function dominant(signal: Float32Array, from: number, to: number) {
  const part = signal.subarray(RATE / 2, RATE / 2 + RATE);
  let best = 0;
  let bestPower = -1;
  for (let f = from; f <= to; f += 1) {
    let re = 0;
    let im = 0;
    for (let i = 0; i < part.length; i++) {
      const a = (2 * Math.PI * f * i) / RATE;
      re += part[i] * Math.cos(a);
      im += part[i] * Math.sin(a);
    }
    const power = re * re + im * im;
    if (power > bestPower) [best, bestPower] = [f, power];
  }
  return best;
}

describe("Stretcher", () => {
  it("copies the source exactly at the original tempo and key", () => {
    const signal = sine(440, 1);
    const s = new Stretcher(RATE);
    s.setPosition(1000);
    const out = render(s, source(signal), 20000);
    expect(Array.from(out.left)).toEqual(
      Array.from(signal.subarray(1000, 21000)),
    );
    expect(s.position()).toBe(21000);
  });

  it("slows down without changing the pitch", () => {
    const s = new Stretcher(RATE);
    s.configure(0.5, 1);
    const out = render(s, source(sine(440, 4)), RATE * 2);
    expect(out.left.length).toBe(RATE * 2);
    expect(Math.abs(dominant(out.left, 380, 900) - 440)).toBeLessThanOrEqual(2);
    // Two seconds at half speed have used about one second of the source.
    expect(Math.abs(s.position() - RATE)).toBeLessThan(RATE * 0.1);
    // The channels stay distinct; nothing is mixed down.
    expect(out.right[RATE] + out.left[RATE]).toBeCloseTo(0, 5);
  });

  it("raises the key without changing the tempo", () => {
    const s = new Stretcher(RATE);
    s.configure(1, 2 ** (7 / 12));
    const out = render(s, source(sine(440, 4)), RATE * 2);
    expect(
      Math.abs(dominant(out.left, 380, 900) - 440 * 2 ** (7 / 12)),
    ).toBeLessThanOrEqual(2);
    expect(Math.abs(s.position() - RATE * 2)).toBeLessThan(RATE * 0.1);
  });

  it("stops at missing audio and resumes from the same place", () => {
    const signal = sine(440, 2);
    const s = new Stretcher(RATE);
    s.configure(0.8, 1);
    const partial = render(s, source(signal, RATE / 2), RATE);
    expect(partial.left.length).toBeLessThan(RATE);
    const at = s.position();
    const rest = render(s, source(signal), 1000);
    expect(rest.left.length).toBe(1000);
    expect(s.position()).toBeGreaterThan(at);
  });

  it("returns to an exact copy from where a stretch left off", () => {
    const signal = sine(440, 3);
    const s = new Stretcher(RATE);
    s.configure(0.75, 1);
    render(s, source(signal), RATE);
    const at = Math.round(s.position());
    s.configure(1, 1);
    expect(s.position()).toBe(at);
    const out = render(s, source(signal), 100);
    expect(Array.from(out.left)).toEqual(
      Array.from(signal.subarray(at, at + 100)),
    );
  });
});
