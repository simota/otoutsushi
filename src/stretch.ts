/**
 * Streaming tempo and key change for stereo audio, independent of each other.
 *
 * Tempo: WSOLA. Overlapping sequences are read from the source at the tempo's pace and
 * joined where their waveforms line up best, so the pitch stays put.
 * Key: the WSOLA output is resampled by the pitch factor, which also changes its pace;
 * WSOLA runs at tempo / pitch to leave the requested tempo.
 * At tempo 1 and the original key the source is copied sample for sample.
 */

/** Mixed source frames, from a random-access position. */
export interface Source {
  /** Fills `left`/`right` from `frame`; false when that audio is not loaded yet. */
  read(
    frame: number,
    count: number,
    left: Float32Array,
    right: Float32Array,
  ): boolean;
}

class Fifo {
  left = new Float32Array(16384);
  right = new Float32Array(16384);
  /** Source frame each sample stands for, for the playback position. */
  pos = new Float64Array(16384);
  start = 0;
  end = 0;
  get length() {
    return this.end - this.start;
  }
  clear() {
    this.start = this.end = 0;
  }
  reserve(count: number) {
    if (this.end + count <= this.left.length) return;
    const length = this.length;
    const size = Math.max(this.left.length, (length + count) * 2);
    const grow = <T extends Float32Array | Float64Array>(a: T, b: T) => {
      b.set(a.subarray(this.start, this.end));
      return b;
    };
    this.left = grow(this.left, new Float32Array(size));
    this.right = grow(this.right, new Float32Array(size));
    this.pos = grow(this.pos, new Float64Array(size));
    this.start = 0;
    this.end = length;
  }
  push(l: number, r: number, p: number) {
    this.left[this.end] = l;
    this.right[this.end] = r;
    this.pos[this.end++] = p;
  }
  drop(count: number) {
    this.start += count;
    if (this.start === this.end) this.start = this.end = 0;
  }
}

export class Stretcher {
  readonly sequence: number;
  readonly overlap: number;
  readonly seek: number;
  private tempo = 1;
  private pitch = 1;
  /** Next source frame: exact while copying, the next sequence's nominal start otherwise. */
  private input = 0;
  private tail: [Float32Array, Float32Array];
  private hasTail = false;
  private fifo = new Fifo();
  /** Fractional read position of the resampler inside the FIFO. */
  private phase = 0;
  private window: [Float32Array, Float32Array];

  // Sequence, seek window and overlap follow SoundTouch's defaults for music.
  constructor(sampleRate: number) {
    this.sequence = Math.round(sampleRate * 0.082);
    this.seek = Math.round(sampleRate * 0.028);
    this.overlap = Math.round(sampleRate * 0.012);
    this.tail = [
      new Float32Array(this.overlap),
      new Float32Array(this.overlap),
    ];
    const size = this.sequence + this.seek;
    this.window = [new Float32Array(size), new Float32Array(size)];
  }

  get copying() {
    return this.tempo === 1 && this.pitch === 1;
  }

  /** Source frame heard at the start of the next `process` output. */
  position() {
    if (this.copying || !this.fifo.length) return this.input;
    const i = this.fifo.start + Math.floor(this.phase);
    return this.fifo.pos[Math.min(i, this.fifo.end - 1)];
  }

  setPosition(frame: number) {
    this.input = frame;
    this.hasTail = false;
    this.fifo.clear();
    this.phase = 0;
  }

  /** Source frames per output frame, and the frequency factor. */
  configure(tempo: number, pitch: number) {
    if (tempo === this.tempo && pitch === this.pitch) return;
    const at = this.position();
    this.tempo = tempo;
    this.pitch = pitch;
    this.setPosition(this.copying ? Math.round(at) : at);
  }

  /** Writes up to `count` frames; returns how many, fewer when the source ran out. */
  process(
    source: Source,
    left: Float32Array,
    right: Float32Array,
    count: number,
  ) {
    if (this.copying) {
      if (!source.read(this.input, count, left, right)) return 0;
      this.input += count;
      return count;
    }
    let written = 0;
    while (written < count) {
      // Linear interpolation needs the sample after the read position.
      while (this.fifo.length < Math.floor(this.phase) + 2)
        if (!this.produce(source)) return written;
      const i = Math.floor(this.phase);
      const f = this.phase - i;
      const at = this.fifo.start + i;
      left[written] =
        this.fifo.left[at] + (this.fifo.left[at + 1] - this.fifo.left[at]) * f;
      right[written] =
        this.fifo.right[at] +
        (this.fifo.right[at + 1] - this.fifo.right[at]) * f;
      written++;
      this.phase += this.pitch;
      const used = Math.floor(this.phase);
      if (used) {
        this.fifo.drop(used);
        this.phase -= used;
      }
    }
    return written;
  }

  /** One WSOLA sequence into the FIFO. */
  private produce(source: Source) {
    const { sequence, overlap, seek } = this;
    const [wl, wr] = this.window;
    const begin = Math.floor(this.input);
    if (!source.read(begin, sequence + seek, wl, wr)) return false;
    const best = this.hasTail ? this.bestOffset() : 0;
    const step = sequence - overlap;
    const pace = this.tempo / this.pitch;
    this.fifo.reserve(step);
    const [tl, tr] = this.tail;
    for (let k = 0; k < step; k++) {
      let l = wl[best + k];
      let r = wr[best + k];
      if (k < overlap && this.hasTail) {
        const w = k / overlap;
        l = tl[k] * (1 - w) + l * w;
        r = tr[k] * (1 - w) + r * w;
      }
      this.fifo.push(l, r, this.input + k * pace);
    }
    tl.set(wl.subarray(best + step, best + sequence));
    tr.set(wr.subarray(best + step, best + sequence));
    this.hasTail = true;
    this.input += step * pace;
    return true;
  }

  /** Offset in the seek window whose start continues the held tail best. */
  private bestOffset() {
    const { overlap, seek } = this;
    const [tl, tr] = this.tail;
    const [wl, wr] = this.window;
    let best = 0;
    let bestScore = -Infinity;
    // Coarse pass every 4 frames, then refine around the winner. Channels are
    // compared separately: a mono sum cancels in recordings with opposite polarity.
    const score = (offset: number) => {
      let dot = 0;
      let energy = 1e-9;
      for (let k = 0; k < overlap; k += 2) {
        const l = wl[offset + k];
        const r = wr[offset + k];
        dot += tl[k] * l + tr[k] * r;
        energy += l * l + r * r;
      }
      return dot / Math.sqrt(energy);
    };
    for (let offset = 0; offset < seek; offset += 4) {
      const s = score(offset);
      if (s > bestScore) [best, bestScore] = [offset, s];
    }
    const coarse = best;
    for (
      let offset = Math.max(0, coarse - 3);
      offset <= Math.min(seek - 1, coarse + 3);
      offset++
    ) {
      const s = score(offset);
      if (s > bestScore) [best, bestScore] = [offset, s];
    }
    return best;
  }
}
