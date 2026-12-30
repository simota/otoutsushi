import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHUNK } from "./mixSource";
import type { FromWorklet, ToWorklet } from "./player";

interface Processor {
  port: {
    onmessage: (event: { data: ToWorklet }) => void;
    postMessage: ReturnType<typeof vi.fn>;
  };
  process(inputs: Float32Array[][], outputs: Float32Array[][]): boolean;
}

let processor: Processor;
const send = (data: ToWorklet) => processor.port.onmessage({ data });
const render = () => {
  const output = [new Float32Array(128), new Float32Array(128)];
  processor.process([], [output]);
  return output;
};

beforeEach(async () => {
  vi.resetModules();
  vi.stubGlobal("sampleRate", 44100);
  vi.stubGlobal("currentTime", 0);
  vi.stubGlobal(
    "AudioWorkletProcessor",
    class {
      port = { onmessage: () => {}, postMessage: vi.fn() };
    },
  );
  vi.stubGlobal(
    "registerProcessor",
    (_name: string, ctor: new () => Processor) => {
      processor = new ctor();
    },
  );
  await import("./playerWorklet");
});

afterEach(() => vi.unstubAllGlobals());

describe("streaming worklet boundaries", () => {
  it("outputs silence when an incomplete block cannot advance playback", () => {
    send({
      type: "setup",
      generation: 1,
      channels: 1,
      length: CHUNK * 2,
      gains: [1],
      frame: CHUNK - 64,
    });
    send({
      type: "chunk",
      generation: 1,
      channel: 0,
      index: 0,
      left: new Float32Array(CHUNK).fill(0.5),
      right: new Float32Array(CHUNK).fill(0.5),
    });
    send({ type: "play", at: 0 });
    const [left, right] = render();
    // A failed source read may fill its first 64 samples, but the stretcher has
    // not consumed them. Playing them now would repeat them after buffering.
    expect(left.every((value) => value === 0)).toBe(true);
    expect(right.every((value) => value === 0)).toBe(true);
  });

  it("does not request audio past EOF after a stretched final quantum", () => {
    const length = CHUNK - 6;
    send({
      type: "setup",
      generation: 1,
      channels: 1,
      length,
      gains: [1],
      frame: length - 30,
    });
    send({
      type: "chunk",
      generation: 1,
      channel: 0,
      index: 0,
      left: new Float32Array(length),
      right: new Float32Array(length),
    });
    send({ type: "config", tempo: 1.5, pitch: 1 });
    processor.port.postMessage.mockClear();
    send({ type: "play", at: 0 });
    render();
    const messages = processor.port.postMessage.mock.calls.map(
      ([message]) => message as FromWorklet,
    );
    expect(messages.some((message) => message.type === "ended")).toBe(true);
    expect(
      messages
        .filter((message) => message.type === "need")
        .flatMap((message) => message.indices),
    ).not.toContain(1);
  });
});
