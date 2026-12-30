import { afterEach, describe, expect, it, vi } from "vitest";
import { cancel, confirmAction, messageOf, rpc, savingJob, setConfirmation } from "./bridge";

vi.mock("@tauri-apps/api/core", () => ({ isTauri: () => false }));

afterEach(() => {
  setConfirmation(null);
  vi.unstubAllGlobals();
});

function response(chunks: string[], close = true) {
  const cancelled = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
      if (close) controller.close();
    },
    cancel: cancelled,
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
  return { body, cancelled };
}

describe("worker stream lifetime", () => {
  it("releases the response when the worker reports an error", async () => {
    const { body, cancelled } = response([
      '{"event":"error","message":"保存できません"}\n',
    ], false);
    await expect(rpc({ command: "save" })).rejects.toThrow("保存できません");
    expect(cancelled).toHaveBeenCalledOnce();
    expect(body.locked).toBe(false);
  });

  it("releases malformed responses instead of retaining a running stream", async () => {
    const { body, cancelled } = response(["invalid JSON\n"], false);
    await expect(rpc({ command: "status" })).rejects.toThrow();
    expect(cancelled).toHaveBeenCalledOnce();
    expect(body.locked).toBe(false);
  });

  it("accepts a final result without a trailing newline", async () => {
    const onProgress = vi.fn();
    const { body } = response([
      '{"event":"heartbeat"}\n{"event":"res',
      'ult","data":{"title":"曲名"}}',
    ]);
    await expect(rpc({ command: "load" }, onProgress)).resolves.toEqual({ title: "曲名" });
    expect(body.locked).toBe(false);
  });

  it("keeps the last progress while only heartbeats arrive", async () => {
    const onProgress = vi.fn();
    response([
      '{"event":"progress","stage":"separate","fraction":0.15,"message":"分離中"}\n',
      '{"event":"heartbeat"}\n',
      '{"event":"result","data":{}}\n',
    ]);
    await rpc({ command: "analyze" }, onProgress);
    expect(onProgress.mock.calls).toEqual([
      [{ event: "progress", stage: "separate", fraction: 0.15, message: "分離中" }],
    ]);
  });

  it("releases a truncated stream with no result", async () => {
    const { body } = response(['{"event":"heartbeat"}\n']);
    await expect(rpc({ command: "load" })).rejects.toThrow("エンジンが終了");
    expect(body.locked).toBe(false);
  });
});

describe("cancellation", () => {
  it("does not start an operation whose job was cancelled before it began", async () => {
    // e.g. 中止 while the save that precedes an analysis is still running.
    const fetch = vi.fn().mockResolvedValue(new Response(null));
    vi.stubGlobal("fetch", fetch);
    await cancel("job-before-start");
    fetch.mockClear();
    await expect(
      rpc({ command: "analyze" }, undefined, "job-before-start"),
    ).rejects.toThrow("処理を中止しました");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("runs operations under other ids", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null)));
    await cancel("job-cancelled");
    response(['{"event":"result","data":{"ok":true}}\n']);
    await expect(rpc({ command: "status" }, undefined, "job-other")).resolves.toEqual({
      ok: true,
    });
  });
});

describe("a stopped job that saves the song", () => {
  // The analysis stream ends without a result, as when its worker is stopped; a later
  // request reads the song as saved.
  function worker(saved: number | Error) {
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/cancel") return new Response("{}");
      const { request } = JSON.parse(String(init?.body));
      if (request.command === "load") {
        if (saved instanceof Error) throw saved;
        return new Response(
          JSON.stringify({ event: "result", data: { project: { revision: saved } } }) + "\n",
        );
      }
      return new Response('{"event":"heartbeat"}\n');
    });
    vi.stubGlobal("fetch", fetch);
    return fetch;
  }
  const commands = (fetch: ReturnType<typeof worker>) =>
    fetch.mock.calls
      .filter(([url]) => url === "/api/rpc")
      .map(([, init]) => JSON.parse(String(init?.body)).request.command);

  it("returns the song saved before the stop took effect", async () => {
    const fetch = worker(4);
    await cancel("stopped-after-save");
    await expect(
      savingJob({ command: "analyze", root: "/song" }, 3, () => {}, "stopped-after-save"),
    ).resolves.toEqual({ project: { revision: 4 } });
    expect(commands(fetch)).toEqual(["load"]);
  });

  it("stays stopped when nothing was saved", async () => {
    const fetch = worker(3);
    // The stop reached the worker while the job was running.
    const running = savingJob({ command: "lyrics", root: "/song" }, 3, () => {}, "stopped-before");
    await cancel("stopped-before");
    await expect(running).rejects.toThrow("処理を中止しました");
    expect(commands(fetch)).toEqual(["lyrics", "load"]);
  });

  it("keeps the stop when the song cannot be read", async () => {
    worker(new Error("network"));
    const running = savingJob({ command: "harmony", root: "/song" }, 3, () => {}, "unreadable");
    await cancel("unreadable");
    await expect(running).rejects.toThrow("処理を中止しました");
  });

  it("reports a failure that was not a stop without reading the song", async () => {
    const fetch = worker(4);
    await expect(
      savingJob({ command: "analyze", root: "/song" }, 3, () => {}, "failed"),
    ).rejects.toThrow("エンジンが終了");
    expect(commands(fetch)).toEqual(["analyze"]);
  });
});

it("declines overlapping confirmations without replacing the visible question", async () => {
  let finish!: (accepted: boolean) => void;
  const handler = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
  setConfirmation(handler);
  const first = confirmAction("曲を削除しますか？", "削除");
  const second = confirmAction("変更を破棄しますか？", "破棄");
  expect(handler).toHaveBeenCalledTimes(1);
  await expect(second).resolves.toBe(false);
  finish(true);
  await expect(first).resolves.toBe(true);
  setConfirmation(async () => false);
  await expect(confirmAction("次の確認", "実行")).resolves.toBe(false);
});

it("shows a failure by its own message, without the English Error: prefix", () => {
  expect(messageOf(new Error("曲を開けません"))).toBe("曲を開けません");
  expect(messageOf(new TypeError("x"))).toBe("x");
  expect(messageOf("ワーカーが終了しました")).toBe("ワーカーが終了しました");
});
