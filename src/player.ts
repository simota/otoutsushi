import workletUrl from "./playerWorklet.ts?worker&url";
import { CHUNK } from "./mixSource";
import { decodeFrames, parseWav, type WavInfo } from "./wav";

export type ToWorklet =
  | {
      type: "setup";
      generation: number;
      channels: number;
      length: number;
      gains: number[];
      frame: number;
    }
  | {
      type: "chunk";
      generation: number;
      channel: number;
      index: number;
      left: Float32Array;
      right: Float32Array;
    }
  | { type: "gains"; gains: number[] }
  | { type: "play"; at: number }
  | { type: "pause" }
  | { type: "seek"; frame: number }
  | { type: "config"; tempo: number; pitch: number }
  | { type: "loop"; loop: { start: number; end: number } | null };

/** Whether a span is long enough to repeat. Spans rounded to 0.01 s can fall a
 * float error short of 0.2 s, e.g. 0.21 - 0.01. */
export const loopable = (start: number, end: number) =>
  end - start >= 0.2 - 1e-9;

export type FromWorklet =
  | {
      type: "position";
      generation: number;
      frame: number;
      /** Context time at which `frame` is rendered. */
      time: number;
      running: boolean;
    }
  | { type: "need"; generation: number; indices: number[] }
  | { type: "ended"; generation: number };

const UNAVAILABLE =
  "音声を再生できません。曲のフォルダ内の音声ファイルが移動・削除されていないか確認してください";

// Enough of the file to reach the data chunk past FFmpeg's metadata.
const HEADER_BYTES = 65536;

async function fetchRange(url: string, start: number, end: number) {
  const response = await fetch(url, {
    headers: { Range: `bytes=${start}-${end}` },
  });
  if (!response.ok) throw new Error(UNAVAILABLE);
  const bytes = await response.arrayBuffer();
  // A server that ignores Range sends the whole file.
  return response.status === 206 ? bytes : bytes.slice(start, end + 1);
}

/**
 * Plays the project's channels in step through one AudioWorklet node: per-channel gains,
 * tempo and key, and loops, all on the audio clock. Audio is fetched in blocks as the
 * read position needs it, so a 20-minute recording is never decoded whole.
 */
export class Player {
  private sources: { url: string; info: WavInfo }[] = [];
  // The newest load, and the one the worklet plays: they differ while a load is pending
  // or after one failed.
  private generation = 0;
  private active = 0;
  private last = { frame: 0, time: 0, running: false };
  private tempo = 1;
  private sampleRate: number;
  onEnded = () => {};
  onError = (_message: string) => {};

  static async create(ctx: AudioContext, output: AudioNode) {
    await ctx.audioWorklet.addModule(workletUrl);
    return new Player(ctx, output);
  }

  private node: AudioWorkletNode;

  private constructor(
    private ctx: AudioContext,
    output: AudioNode,
  ) {
    this.sampleRate = ctx.sampleRate;
    this.node = new AudioWorkletNode(ctx, "otoutsushi-player", {
      numberOfInputs: 0,
      outputChannelCount: [2],
    });
    this.node.connect(output);
    this.node.port.onmessage = (event: MessageEvent<FromWorklet>) =>
      this.receive(event.data);
  }

  private send(message: ToWorklet, transfer: Transferable[] = []) {
    this.node.port.postMessage(message, transfer);
  }

  private receive(m: FromWorklet) {
    if (m.generation !== this.active) return;
    if (m.type === "position") this.last = m;
    else if (m.type === "ended") this.onEnded();
    else for (const index of m.indices) void this.fetchChunk(index);
  }

  private async fetchChunk(index: number) {
    const generation = this.active;
    try {
      const blocks = await Promise.all(
        this.sources.map(async ({ url, info }) => {
          const align = info.channels * (info.format === "pcm16" ? 2 : 4);
          const first = info.dataOffset + index * CHUNK * align;
          const last =
            info.dataOffset +
            Math.min(info.frames, (index + 1) * CHUNK) * align;
          const bytes = await fetchRange(url, first, last - 1);
          if (bytes.byteLength !== last - first) throw new Error(UNAVAILABLE);
          return decodeFrames(bytes, info);
        }),
      );
      if (generation !== this.active) return;
      blocks.forEach(([left, right], channel) =>
        this.send({ type: "chunk", generation, channel, index, left, right }, [
          left.buffer,
          right.buffer,
        ]),
      );
    } catch {
      if (generation === this.active) this.onError(UNAVAILABLE);
    }
  }

  /**
   * Replaces the channels, continuing from where playback is when they are ready, so a
   * seek made while their headers load is kept.
   */
  async load(urls: string[], gains: number[]) {
    const generation = ++this.generation;
    const sources = await Promise.all(
      urls.map(async (url) => ({
        url,
        info: parseWav(await fetchRange(url, 0, HEADER_BYTES - 1)),
      })),
    );
    if (generation !== this.generation) return false;
    if (sources.some(({ info }) => info.sampleRate !== this.sampleRate))
      throw new Error("音声のサンプルレートが再生環境と一致しません");
    this.setup(generation, sources, gains);
    return true;
  }

  /** Stops playing the loaded audio, e.g. when the next song's could not be read. */
  clear() {
    this.setup(++this.generation, [], []);
  }

  private setup(
    generation: number,
    sources: { url: string; info: WavInfo }[],
    gains: number[],
  ) {
    this.active = generation;
    this.sources = sources;
    const length = sources.length
      ? Math.min(...sources.map((s) => s.info.frames))
      : 0;
    this.last = { ...this.last, frame: Math.round(this.frameNow()) };
    this.send({
      type: "setup",
      generation,
      channels: sources.length,
      length,
      gains,
      frame: this.last.frame,
    });
  }

  setGains(gains: number[]) {
    this.send({ type: "gains", gains });
  }

  play(at = this.ctx.currentTime) {
    this.send({ type: "play", at });
  }

  pause() {
    // The worklet has rendered one output latency past what was heard; resume from what was.
    const frame = Math.round(this.frameNow());
    this.send({ type: "pause" });
    this.send({ type: "seek", frame });
    this.last = { frame, time: this.ctx.currentTime, running: false };
  }

  seek(seconds: number) {
    const frame = Math.max(0, Math.round(seconds * this.sampleRate));
    this.last = { frame, time: this.ctx.currentTime, running: false };
    this.send({ type: "seek", frame });
  }

  configure(tempo: number, semitones: number) {
    this.tempo = tempo;
    this.send({ type: "config", tempo, pitch: 2 ** (semitones / 12) });
  }

  setLoop(loop: [number, number] | null) {
    this.send({
      type: "loop",
      loop: loop && {
        start: Math.round(loop[0] * this.sampleRate),
        end: Math.round(loop[1] * this.sampleRate),
      },
    });
  }

  private frameNow() {
    const { frame, time, running } = this.last;
    if (!running) return frame;
    // What is heard now left the worklet one output latency ago.
    const heard = this.ctx.currentTime - (this.ctx.outputLatency || 0);
    return Math.max(0, frame + (heard - time) * this.tempo * this.sampleRate);
  }

  /** Seconds of the recording being heard. */
  position() {
    return this.frameNow() / this.sampleRate;
  }
}
