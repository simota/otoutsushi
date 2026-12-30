import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { spawn, type ChildProcess } from "node:child_process";
import { EventEmitter, once } from "node:events";
import type { IncomingMessage, ServerResponse } from "node:http";
import { PassThrough, Readable, Writable } from "node:stream";
import type { ViteDevServer } from "vite";
import { localWorker, stopWorker } from "./localWorker";

vi.mock("node:child_process", () => ({ spawn: vi.fn() }));

class Worker extends EventEmitter {
  pid = 12345;
  stdin = new PassThrough();
  stdout = new PassThrough();
  stderr = new PassThrough();
  kill = vi.fn();
}

class Response extends Writable {
  statusCode = 200;
  headersSent = false;
  chunks: string[] = [];
  writeHead(status: number) {
    this.statusCode = status;
    this.headersSent = true;
    return this;
  }
  _write(chunk: Buffer, _encoding: BufferEncoding, callback: () => void) {
    this.chunks.push(chunk.toString());
    callback();
  }
}

const tick = () => new Promise<void>((resolve) => setImmediate(resolve));

function bridge() {
  let handler!: (req: IncomingMessage, res: ServerResponse) => Promise<void>;
  const server = {
    middlewares: {
      use(_route: string, callback: typeof handler) {
        handler = callback;
      },
    },
    httpServer: new EventEmitter(),
  };
  const plugin = localWorker();
  (plugin.configureServer as (server: ViteDevServer) => void)(
    server as unknown as ViteDevServer,
  );
  return {
    handle: (req: IncomingMessage, res: ServerResponse) => handler(req, res),
    stop: plugin.closeBundle as () => void,
    async request(
      route: string,
      payload: unknown,
      chunks?: Buffer[],
      headers: Record<string, string> = {},
      method = "POST",
    ) {
      const req = Object.assign(
        Readable.from(chunks ?? [Buffer.from(JSON.stringify(payload))], {
          objectMode: false,
        }),
        {
          url: route,
          method,
          headers: {
            host: "127.0.0.1:1420",
            "content-type": "application/json",
            ...headers,
          },
        },
      );
      const res = new Response();
      await handler(
        req as unknown as IncomingMessage,
        res as unknown as ServerResponse,
      );
      return res;
    },
  };
}

let worker: Worker;

beforeEach(() => {
  worker = new Worker();
  vi.mocked(spawn).mockReturnValue(worker as unknown as ChildProcess);
  vi.spyOn(process, "kill").mockReturnValue(true);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("development worker lifecycle", () => {
  it("handles EPIPE without an unhandled stream error and releases the id on close", async () => {
    const app = bridge();
    const res = await app.request("/rpc", {
      id: "job",
      request: { command: "status" },
    });
    const error = Object.assign(new Error("write EPIPE"), { code: "EPIPE" });
    expect(() => worker.stdin.emit("error", error)).not.toThrow();
    expect(res.writableEnded).toBe(true);
    expect(res.chunks.join("")).toContain('"event":"error"');
    expect(process.kill).toHaveBeenCalledWith(-worker.pid, "SIGKILL");
    worker.emit("close", 1);
    await app.request("/rpc", { id: "job", request: { command: "status" } });
    expect(spawn).toHaveBeenCalledTimes(2);
    worker.emit("close", 0);
  });

  it("stops the whole worker group when the HTTP client disconnects", async () => {
    const app = bridge();
    const res = await app.request("/rpc", {
      id: "job",
      request: { command: "analyze" },
    });
    expect(vi.mocked(spawn).mock.calls[0][2]).toMatchObject({
      detached: process.platform !== "win32",
    });
    res.destroy();
    await tick();
    expect(process.kill).toHaveBeenCalledWith(-worker.pid, "SIGKILL");
    worker.emit("close", null);
  });

  it("does not cancel a completed response and preserves split UTF-8 and its final line", async () => {
    const app = bridge();
    const request = { id: "job", request: { command: "save", title: "曲名" } };
    const body = Buffer.from(JSON.stringify(request));
    const cut = body.indexOf(Buffer.from("曲")) + 1;
    const res = await app.request("/rpc", request, [
      body.subarray(0, cut),
      body.subarray(cut),
    ]);
    expect(JSON.parse(worker.stdin.read().toString())).toEqual(request.request);
    const result = Buffer.from('{"event":"result","data":{"title":"曲名"}}');
    const split = result.indexOf(Buffer.from("曲")) + 1;
    worker.stdout.write(result.subarray(0, split));
    worker.stdout.write(result.subarray(split));
    worker.emit("close", 0);
    await tick();
    expect(JSON.parse(res.chunks.join(""))).toEqual({
      event: "result",
      data: { title: "曲名" },
    });
    expect(process.kill).not.toHaveBeenCalled();
  });

  it("rejects a duplicate id and an old close callback cannot remove its replacement", async () => {
    const app = bridge();
    const payload = { id: "same", request: { command: "status" } };
    await app.request("/rpc", payload);
    expect((await app.request("/rpc", payload)).statusCode).toBe(409);
    expect(spawn).toHaveBeenCalledTimes(1);
    const first = worker;
    first.emit("close", 0);
    worker = new Worker();
    worker.pid++;
    vi.mocked(spawn).mockReturnValue(worker as unknown as ChildProcess);
    await app.request("/rpc", payload);
    first.emit("close", 0);
    await app.request("/cancel", { id: "same" });
    expect(process.kill).toHaveBeenCalledWith(-worker.pid, "SIGKILL");
    worker.emit("close", 0);
  });

  it("stops active work before Vite waits for open HTTP connections to close", async () => {
    const app = bridge();
    await app.request("/rpc", { id: "job", request: { command: "analyze" } });
    app.stop();
    expect(process.kill).toHaveBeenCalledWith(-worker.pid, "SIGKILL");
    worker.emit("close", 0);
  });

  it("reports a worker spawn failure once even if stdin also fails", async () => {
    const app = bridge();
    const res = await app.request("/rpc", {
      id: "job",
      request: { command: "status" },
    });
    worker.emit("error", new Error("spawn ENOENT"));
    worker.stdin.emit("error", new Error("write EPIPE"));
    worker.emit("close", -2);
    expect(res.chunks).toHaveLength(1);
    expect(res.chunks[0]).toContain("spawn ENOENT");
    expect(res.writableEnded).toBe(true);
  });
});

it.each([
  ["//[invalid", { id: "job", request: { command: "status" } }, 400],
  ["/unknown", { id: "job", request: { command: "status" } }, 404],
  ["/rpc", null, 400],
  ["/rpc", { request: { command: "status" } }, 400],
  ["/rpc", { id: "" }, 400],
  ["/rpc", { id: "job", request: [] }, 400],
  ["/rpc", { id: "job", request: { command: 2 } }, 400],
  ["/cancel", { id: {} }, 400],
])(
  "rejects invalid requests before spawning a worker: %s %j",
  async (route, payload, status) => {
    const res = await bridge().request(route as string, payload);
    expect(res.statusCode).toBe(status);
    expect(spawn).not.toHaveBeenCalled();
  },
);

it.skipIf(process.platform === "win32")(
  "terminates its own real worker and decoder child together",
  async () => {
    vi.mocked(process.kill).mockRestore();
    const { spawn: realSpawn } =
      await vi.importActual<typeof import("node:child_process")>(
        "node:child_process",
      );
    const owned = realSpawn(
      process.execPath,
      [
        "-e",
        `
    const { spawn } = require('node:child_process');
    spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], { stdio: ['ignore', 'inherit', 'inherit'] });
    console.log('ready');
    setInterval(() => {}, 1000);
  `,
      ],
      { detached: true },
    );
    let timer: ReturnType<typeof setTimeout> | undefined;
    let completed = false;
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(
        () => reject(new Error("Owned worker did not exit")),
        2000,
      );
    });
    try {
      await Promise.race([once(owned.stdout, "data"), timeout]);
      // close needs both descendants to release their inherited stdout/stderr pipes.
      const closed = once(owned, "close");
      stopWorker(owned);
      const [code, signal] = await Promise.race([closed, timeout]);
      completed = true;
      expect(code).toBeNull();
      expect(signal).toBe("SIGKILL");
    } finally {
      clearTimeout(timer);
      if (!completed && owned.pid) {
        // Independent cleanup still works if the implementation under test regresses.
        try {
          process.kill(-owned.pid, "SIGKILL");
        } catch {
          /* already exited */
        }
      }
    }
  },
);

describe("development server requests from other sites", () => {
  // Vite checks the Host header only after plugin middleware, so a page whose name
  // rebinds to 127.0.0.1 would reach /api as same-origin and could read song files.
  it.each([
    ["/rpc", "POST", { host: "evil.example:1420" }],
    ["/cancel", "POST", { host: "evil.example:1420" }],
    ["/audio?path=/x.wav", "GET", { host: "evil.example:1420" }],
    // An <audio> element on another site sends no Origin header, but says where it is.
    ["/audio?path=/x.wav", "GET", { "sec-fetch-site": "cross-site" }],
    ["/rpc", "POST", { "sec-fetch-site": "same-site" }],
    ["/rpc", "POST", { origin: "http://localhost:1420" }],
  ])("refuses %s %s with %j", async (route, method, headers) => {
    const res = await bridge().request(
      route,
      { id: "job", request: { command: "status" } },
      undefined,
      headers,
      method,
    );
    expect(res.statusCode).toBe(403);
    expect(spawn).not.toHaveBeenCalled();
  });

  it("refuses a request without a Host header", async () => {
    const req = Object.assign(Readable.from([]), {
      url: "/audio?path=/x.wav",
      method: "GET",
      headers: {},
    });
    const res = new Response();
    await bridge().handle(
      req as unknown as IncomingMessage,
      res as unknown as ServerResponse,
    );
    expect(res.statusCode).toBe(403);
  });

  it("serves the app's own requests", async () => {
    const res = await bridge().request(
      "/rpc",
      { id: "job", request: { command: "status" } },
      undefined,
      { origin: "http://127.0.0.1:1420", "sec-fetch-site": "same-origin" },
    );
    expect(res.statusCode).toBe(200);
    expect(spawn).toHaveBeenCalledTimes(1);
    worker.emit("close", 0);
  });
});

it("keeps output that is not a protocol event from the app, as the native bridge does", async () => {
  const app = bridge();
  const res = await app.request("/rpc", {
    id: "job",
    request: { command: "save" },
  });
  vi.spyOn(process.stderr, "write").mockReturnValue(true);
  worker.stdout.write(
    'banner\n[1]\n{"event":"result","data":{"ok":true}}\n{"event":"res',
  );
  worker.emit("close", 0);
  await tick();
  expect(res.chunks.join("")).toBe('{"event":"result","data":{"ok":true}}\n');
});
