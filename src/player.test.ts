import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loopable, Player, type FromWorklet, type ToWorklet } from "./player";

function wav() {
  const bytes = new ArrayBuffer(44 + 64 * 4);
  const view = new DataView(bytes);
  const tag = (at: number, text: string) => {
    for (let i = 0; i < text.length; i++)
      view.setUint8(at + i, text.charCodeAt(i));
  };
  tag(0, "RIFF");
  view.setUint32(4, bytes.byteLength - 8, true);
  tag(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 2, true);
  view.setUint32(24, 44100, true);
  view.setUint16(32, 4, true);
  view.setUint16(34, 16, true);
  tag(36, "data");
  view.setUint32(40, 64 * 4, true);
  return bytes;
}

const port = {
  postMessage: vi.fn(),
  onmessage: null as ((event: { data: FromWorklet }) => void) | null,
};
let player: Player;
const needFirstBlock = () =>
  port.onmessage!({ data: { type: "need", generation: 1, indices: [0] } });
const sent = () =>
  port.postMessage.mock.calls.map(([message]) => message as ToWorklet);

beforeEach(async () => {
  port.postMessage.mockReset();
  vi.stubGlobal(
    "AudioWorkletNode",
    class {
      port = port;
      connect() {}
    },
  );
  const context = {
    audioWorklet: { addModule: vi.fn().mockResolvedValue(undefined) },
    sampleRate: 44100,
    currentTime: 0,
    outputLatency: 0,
  } as unknown as AudioContext;
  player = await Player.create(context, {} as AudioNode);
});

afterEach(() => vi.unstubAllGlobals());

describe("streamed audio loading", () => {
  it("rejects a short range response instead of sending an incomplete channel", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(wav()))
        .mockResolvedValueOnce(
          new Response(new ArrayBuffer(32), { status: 206 }),
        ),
    );
    const error = vi.fn();
    player.onError = error;
    await player.load(["/recording.wav"], [1]);
    needFirstBlock();
    await vi.waitFor(() => expect(error).toHaveBeenCalledOnce());
    expect(sent().some((message) => message.type === "chunk")).toBe(false);
  });

  it("delivers complete frames when the server returns the whole file", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => Promise.resolve(new Response(wav()))),
    );
    const error = vi.fn();
    player.onError = error;
    await player.load(["/recording.wav"], [1]);
    needFirstBlock();
    await vi.waitFor(() =>
      expect(sent().some((message) => message.type === "chunk")).toBe(true),
    );
    const chunk = sent().find((message) => message.type === "chunk")!;
    expect(chunk.left).toHaveLength(64);
    expect(chunk.right).toHaveLength(64);
    expect(error).not.toHaveBeenCalled();
  });

  it("rejects a sample rate the playback clock cannot interpret", async () => {
    const bytes = wav();
    new DataView(bytes).setUint32(24, 48000, true);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(bytes)));
    await expect(player.load(["/recording.wav"], [1])).rejects.toThrow(
      "サンプルレート",
    );
    expect(sent().some((message) => message.type === "setup")).toBe(false);
  });
});

describe("loopable", () => {
  it("accepts a 0.2 s span that rounding left a float error short", () => {
    expect(0.21 - 0.01 >= 0.2).toBe(false);
    expect(loopable(0.01, 0.21)).toBe(true);
    expect(loopable(3.07, 3.27)).toBe(true);
    expect(loopable(0.01, 0.2)).toBe(false);
    expect(loopable(5, 5)).toBe(false);
  });
});
