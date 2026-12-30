import type { Source } from "./stretch";

/** Frames per loaded block of each channel. A power of two, so a shift finds the block. */
export const CHUNK_SHIFT = 16;
export const CHUNK = 1 << CHUNK_SHIFT;
/** Frames over which a loop's end fades into the audio before its start. */
export const SEAM = 512;
// A gain change spread over ~12 ms, so muting mid-note does not click.
const GAIN_STEP = 1 / 512;

interface Channel {
  target: number;
  gain: number;
  chunks: Map<number, [Float32Array, Float32Array]>;
}

/**
 * The player's channels summed with their gains, on a timeline that repeats the loop.
 *
 * Frames handed to the stretcher are virtual: past a loop's end they continue from its
 * start, so the stretcher reads one continuous stream across the jump.
 */
export class ChunkMixer implements Source {
  channels: Channel[] = [];
  length = 0;
  loop: { start: number; end: number } | null = null;
  /** Each channel's block during `run`; reused so the audio thread does not allocate. */
  private blocks: [Float32Array, Float32Array][] = [];

  setup(channels: number, length: number) {
    this.channels = Array.from({ length: channels }, () => ({
      target: 1,
      gain: 1,
      chunks: new Map(),
    }));
    this.length = length;
  }

  setGains(gains: number[], immediate = false) {
    this.channels.forEach((c, i) => {
      c.target = gains[i] ?? 1;
      if (immediate) c.gain = c.target;
    });
  }

  add(channel: number, index: number, left: Float32Array, right: Float32Array) {
    this.channels[channel]?.chunks.set(index, [left, right]);
  }

  /** Actual frame for a virtual one. */
  map(frame: number) {
    const loop = this.loop;
    if (!loop || frame < loop.end) return frame;
    return loop.start + ((frame - loop.start) % (loop.end - loop.start));
  }

  loaded(index: number) {
    return this.channels.every((c) => c.chunks.has(index));
  }

  /** Blocks that play `ahead` frames from virtual `frame`, and the whole loop. */
  wanted(frame: number, ahead: number) {
    const wanted = new Set<number>();
    const add = (start: number, end: number) => {
      const first = Math.max(0, start) >> CHUNK_SHIFT;
      const last = Math.min(this.length - 1, end);
      for (let i = first; i <= Math.floor(last / CHUNK); i++) wanted.add(i);
    };
    const from = Math.max(0, frame);
    const until = Math.max(from, frame + ahead);
    const loop = this.loop;
    if (!loop || until < loop.end) add(from, until);
    else {
      if (from < loop.end) add(from, loop.end - 1);
      const start = Math.max(from, loop.end);
      const remaining = until - start;
      const length = loop.end - loop.start;
      if (remaining >= length) add(loop.start, loop.end - 1);
      else {
        // Enumerate each continuous source interval. Sampling the virtual timeline
        // one chunk apart can skip a short final block just before the loop wraps.
        const mapped = this.map(start);
        add(mapped, Math.min(loop.end - 1, mapped + remaining));
        if (mapped + remaining >= loop.end)
          add(loop.start, loop.start + mapped + remaining - loop.end);
      }
    }
    if (loop) {
      // The seam reads before the loop's start; a short loop is wanted whole.
      const last = loop.end - loop.start <= ahead ? loop.end - 1 : loop.start;
      add(loop.start - SEAM, last);
    }
    return wanted;
  }

  missing(frame: number, ahead: number) {
    return [...this.wanted(frame, ahead)].filter((i) => !this.loaded(i));
  }

  /** Drops blocks outside `keep`. */
  evict(keep: Set<number>) {
    for (const c of this.channels)
      for (const index of c.chunks.keys())
        if (!keep.has(index)) c.chunks.delete(index);
  }

  read(frame: number, count: number, left: Float32Array, right: Float32Array) {
    const loop = this.loop;
    // Frames from here to the loop's end fade into the audio before its start.
    const seam =
      loop && loop.start >= SEAM ? loop.end - SEAM : Number.POSITIVE_INFINITY;
    let i = 0;
    while (i < count) {
      const at = this.map(frame + i);
      if (at >= seam) {
        // Fade the loop's last frames into the audio leading to its start.
        const w = (at - seam + 1) / SEAM;
        const before = loop!.start - (loop!.end - at);
        if (!this.sample(at, i, left, right, 1 - w, false)) return false;
        if (!this.sample(before, i, left, right, w, true)) return false;
        i++;
      } else if (at < 0 || at >= this.length) {
        if (!this.sample(at, i, left, right, 1, false)) return false;
        i++;
      } else {
        // A run of consecutive frames inside one block, before the seam and the loop's
        // end: each channel's block is looked up once instead of once per frame.
        let n = Math.min(
          count - i,
          CHUNK - (at & (CHUNK - 1)),
          Math.ceil(this.length - at),
        );
        if (loop) n = Math.min(n, Math.ceil(Math.min(seam, loop.end) - at));
        if (!this.run(at, n, i, left, right)) return false;
        i += n;
      }
    }
    for (const c of this.channels)
      if (c.gain !== c.target) {
        const step = GAIN_STEP * count;
        c.gain =
          Math.abs(c.target - c.gain) <= step
            ? c.target
            : c.gain + Math.sign(c.target - c.gain) * step;
      }
    return true;
  }

  /** `count` frames from `at` within one block, as `sample` computes each. */
  private run(
    at: number,
    count: number,
    i: number,
    left: Float32Array,
    right: Float32Array,
  ) {
    const index = at >> CHUNK_SHIFT;
    const offset = at & (CHUNK - 1);
    const channels = this.channels;
    const blocks = this.blocks;
    blocks.length = 0;
    for (const c of channels) {
      const chunk = c.chunks.get(index);
      if (!chunk) return false;
      blocks.push(chunk);
    }
    for (let k = 0; k < count; k++) {
      // Summed in channel order in double precision, exactly as `sample` does.
      let l = 0;
      let r = 0;
      for (let c = 0; c < blocks.length; c++) {
        const gain = channels[c].gain;
        l += blocks[c][0][offset + k] * gain;
        r += blocks[c][1][offset + k] * gain;
      }
      left[i + k] = l;
      right[i + k] = r;
    }
    return true;
  }

  private sample(
    at: number,
    i: number,
    left: Float32Array,
    right: Float32Array,
    weight: number,
    add: boolean,
  ) {
    let l = 0;
    let r = 0;
    if (at >= 0 && at < this.length) {
      const index = at >> CHUNK_SHIFT;
      const offset = at & (CHUNK - 1);
      for (const c of this.channels) {
        const chunk = c.chunks.get(index);
        if (!chunk) return false;
        l += chunk[0][offset] * c.gain;
        r += chunk[1][offset] * c.gain;
      }
    }
    left[i] = (add ? left[i] : 0) + l * weight;
    right[i] = (add ? right[i] : 0) + r * weight;
    return true;
  }
}
