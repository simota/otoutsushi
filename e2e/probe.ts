import type { Page } from "@playwright/test";

/**
 * Observes the app's player from outside: the position reports its AudioWorklet sends,
 * and the sound it outputs, measured in 2048-sample blocks at the test tones.
 * Installed before the page loads; the app itself has no test hooks.
 */
export interface Block {
  /** Context time at which the block was heard. */
  t: number;
  rms: number;
  /** Goertzel amplitude by frequency in Hz. */
  levels: Record<number, number>;
}

export async function installProbe(
  page: Page,
  tones = [110, 220, 330, 440, 880],
) {
  await page.addInitScript((frequencies: number[]) => {
    const w = window as unknown as {
      __probe: {
        report: { frame: number; running: boolean; time: number } | null;
        blocks: Block[];
        ctx: BaseAudioContext | null;
      };
    };
    w.__probe = { report: null, blocks: [], ctx: null };
    const Native = window.AudioWorkletNode;
    const level = (x: Float32Array, hz: number, rate: number) => {
      const k = 2 * Math.cos((2 * Math.PI * hz) / rate);
      let a = 0;
      let b = 0;
      for (const v of x) [a, b] = [v + k * a - b, a];
      return (Math.sqrt(Math.max(0, a * a + b * b - k * a * b)) / x.length) * 2;
    };
    window.AudioWorkletNode = class extends Native {
      constructor(
        ctx: BaseAudioContext,
        name: string,
        options?: AudioWorkletNodeOptions,
      ) {
        super(ctx, name, options);
        if (name !== "otoutsushi-player") return;
        w.__probe.ctx = ctx;
        this.port.addEventListener("message", (e: MessageEvent) => {
          if (e.data.type === "position") w.__probe.report = e.data;
        });
        const tap = (ctx as AudioContext).createScriptProcessor(2048, 2, 1);
        tap.onaudioprocess = (e) => {
          const x = e.inputBuffer.getChannelData(0);
          const levels: Record<number, number> = {};
          for (const f of frequencies) levels[f] = level(x, f, ctx.sampleRate);
          w.__probe.blocks.push({
            t: e.playbackTime,
            rms: Math.sqrt(x.reduce((n, v) => n + v * v, 0) / x.length),
            levels,
          });
          // The tap only listens; its own output stays silent.
          e.outputBuffer.getChannelData(0).fill(0);
        };
        // The player feeds the master gain; listen to what leaves it.
        const connect = this.connect.bind(this) as (n: AudioNode) => AudioNode;
        this.connect = ((node: AudioNode) => {
          const out = connect(node);
          node.connect(tap);
          tap.connect(ctx.destination);
          return out;
        }) as typeof this.connect;
      }
    } as typeof AudioWorkletNode;
  }, tones);
}

type Probe = {
  report: { frame: number; running: boolean } | null;
  blocks: Block[];
};

/** Seconds of the recording the player last reported. */
export function position(page: Page) {
  return page.evaluate(() => {
    const r = (window as unknown as { __probe: Probe }).__probe.report;
    return r ? r.frame / 44100 : -1;
  });
}

export function running(page: Page) {
  return page.evaluate(
    () =>
      (window as unknown as { __probe: Probe }).__probe.report?.running ??
      false,
  );
}

/** Mean level at `hz` over the last `count` blocks (~46 ms each). */
export function recent(page: Page, hz: number, count = 4) {
  return page.evaluate(
    ([hz, count]) => {
      const blocks = (window as unknown as { __probe: Probe }).__probe.blocks;
      const last = blocks.slice(-count);
      return last.length
        ? last.reduce((n, b) => n + (b.levels[hz] ?? 0), 0) / last.length
        : 0;
    },
    [hz, count] as const,
  );
}

export function blocks(page: Page) {
  return page.evaluate(
    () => (window as unknown as { __probe: Probe }).__probe.blocks,
  );
}
