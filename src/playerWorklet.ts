import { CHUNK_SHIFT, ChunkMixer } from "./mixSource";
import type { FromWorklet, ToWorklet } from "./player";
import { Stretcher } from "./stretch";

// The AudioWorkletGlobalScope names this module uses; TypeScript's DOM library lacks them.
declare const sampleRate: number;
declare const currentTime: number;
declare function registerProcessor(name: string, processor: unknown): void;
declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}

const QUANTUM = 128;
// Audio requested ahead of the read position, in seconds of source at the current tempo.
const AHEAD = 4;
// Position reports every ~12 ms: often enough for a smooth cursor between them.
const REPORT_EVERY = 4;

class PlayerProcessor extends AudioWorkletProcessor {
  private mixer = new ChunkMixer();
  private stretcher = new Stretcher(sampleRate);
  private generation = 0;
  private tempo = 1;
  private playing = false;
  private startAt = 0;
  private waiting = false;
  private requested = new Set<number>();
  private quanta = 0;

  constructor() {
    super();
    this.port.onmessage = (event: MessageEvent<ToWorklet>) =>
      this.receive(event.data);
  }

  private post(message: FromWorklet, transfer: Transferable[] = []) {
    this.port.postMessage(message, transfer);
  }

  private receive(m: ToWorklet) {
    switch (m.type) {
      case "setup":
        this.generation = m.generation;
        this.mixer.setup(m.channels, m.length);
        this.mixer.setGains(m.gains, true);
        this.requested.clear();
        this.stretcher.setPosition(m.frame);
        break;
      case "chunk":
        if (m.generation === this.generation)
          this.mixer.add(m.channel, m.index, m.left, m.right);
        break;
      case "gains":
        this.mixer.setGains(m.gains);
        break;
      case "play":
        // Retry blocks whose fetch failed and stopped playback.
        this.requested.clear();
        this.playing = true;
        this.startAt = m.at;
        break;
      case "pause":
        this.playing = false;
        break;
      case "seek":
        this.stretcher.setPosition(this.intoLoop(m.frame));
        break;
      case "config":
        this.tempo = m.tempo;
        this.stretcher.configure(m.tempo, m.pitch);
        break;
      case "loop": {
        // The stretcher's frames are virtual; restart it on the new timeline where it is.
        const at = this.mixer.map(Math.round(this.stretcher.position()));
        this.mixer.loop = m.loop;
        this.stretcher.setPosition(this.intoLoop(at));
        break;
      }
    }
    this.report();
  }

  // Past a loop's end, playback starts the loop over rather than somewhere inside it.
  private intoLoop(frame: number) {
    const loop = this.mixer.loop;
    return loop && frame >= loop.end ? loop.start : frame;
  }

  private report() {
    const virtual = Math.round(this.stretcher.position());
    const frame = this.mixer.map(virtual);
    this.post({
      type: "position",
      generation: this.generation,
      frame,
      time: currentTime + QUANTUM / sampleRate,
      running: this.playing && !this.waiting && currentTime >= this.startAt,
    });
    const ahead = Math.ceil(AHEAD * sampleRate * Math.max(1, this.tempo));
    const wanted = this.mixer.wanted(virtual, ahead);
    if (this.mixer.length)
      wanted.add(
        Math.max(0, Math.min(this.mixer.length - 1, frame - 1)) >> CHUNK_SHIFT,
      );
    this.mixer.evict(wanted);
    for (const index of this.requested)
      if (!wanted.has(index)) this.requested.delete(index);
    const need = [...wanted].filter(
      (i) => !this.mixer.loaded(i) && !this.requested.has(i),
    );
    if (need.length) {
      for (const i of need) this.requested.add(i);
      this.post({ type: "need", generation: this.generation, indices: need });
    }
  }

  process(_inputs: Float32Array[][], outputs: Float32Array[][]) {
    const [left, right] = outputs[0];
    if (this.playing) {
      const offset = Math.min(
        QUANTUM,
        Math.max(0, Math.ceil((this.startAt - currentTime) * sampleRate)),
      );
      if (offset < QUANTUM) {
        const count = QUANTUM - offset;
        const got = this.stretcher.process(
          this.mixer,
          left.subarray(offset),
          right.subarray(offset),
          count,
        );
        this.waiting = got < count;
        if (this.waiting) {
          // A source read can fill part of a quantum before discovering a missing
          // block. The stretcher has not consumed that tail; do not play it twice.
          left.fill(0, offset + got);
          right.fill(0, offset + got);
        }
      }
      if (
        !this.mixer.loop &&
        this.mixer.length &&
        this.stretcher.position() >= this.mixer.length
      ) {
        this.playing = false;
        // The last report may predate the end; the player must not resume short of it.
        this.report();
        this.post({ type: "ended", generation: this.generation });
      }
    }
    // A paused player reports when told something; see receive().
    if (this.playing && ++this.quanta % REPORT_EVERY === 0) this.report();
    return true;
  }
}

registerProcessor("otoutsushi-player", PlayerProcessor);
