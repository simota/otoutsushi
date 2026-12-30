import type { Plugin } from "vite";
import { spawn, type ChildProcess } from "node:child_process";
import { createReadStream, realpathSync, statSync } from "node:fs";
import path from "node:path";

/** Each worker owns a process group, including any decoder or inference children. */
export function stopWorker(worker: ChildProcess) {
  if (!worker.pid) return;
  if (process.platform === "win32") {
    const killer = spawn("taskkill", ["/PID", String(worker.pid), "/T", "/F"], {
      stdio: "ignore",
    });
    killer.on("error", () => worker.kill());
    return;
  }
  try {
    // A cancelled RPC must not keep writing files or consuming CPU in a descendant.
    process.kill(-worker.pid, "SIGKILL");
  } catch {
    // The group may already have exited between cancellation and this signal.
  }
}

const ORIGIN = "http://127.0.0.1:1420";

/**
 * Whether a request comes from the app's own page. Vite checks the Host header only
 * after plugin middleware, so this does: a page whose name rebinds to 127.0.0.1 is
 * same-origin with the server and sends no Origin header on a GET. An element on
 * another site (<audio src>) sends none either, but browsers say where it is from.
 */
export function fromApp(headers: {
  host?: string;
  origin?: string;
  "sec-fetch-site"?: string | string[];
}) {
  const site = headers["sec-fetch-site"];
  return (
    headers.host === new URL(ORIGIN).host &&
    (!headers.origin || headers.origin === ORIGIN) &&
    (site === undefined || site === "same-origin" || site === "none")
  );
}

// Development-only bridge exercises the identical Python protocol used by Tauri.
export function localWorker(): Plugin {
  const running = new Map<string, ChildProcess>();
  const roots = new Set<string>();
  const stopAll = () => {
    for (const worker of running.values()) stopWorker(worker);
  };
  return {
    name: "local-worker",
    closeBundle: stopAll,
    configureServer(server) {
      server.middlewares.use("/api", async (req, res) => {
        if (!fromApp(req.headers)) {
          res.writeHead(403).end();
          return;
        }
        let url: URL;
        try {
          url = new URL(req.url ?? "/", "http://127.0.0.1");
        } catch {
          res.writeHead(400).end();
          return;
        }
        if (url.pathname === "/audio") {
          if (req.method !== "GET" && req.method !== "HEAD") {
            res.writeHead(405).end();
            return;
          }
          let file: string;
          let size: number;
          try {
            file = realpathSync(
              path.resolve(url.searchParams.get("path") ?? ""),
            );
            if (![...roots].some((root) => file.startsWith(root + path.sep))) {
              res.writeHead(404).end();
              return;
            }
            const info = statSync(file);
            if (!info.isFile()) {
              res.writeHead(404).end();
              return;
            }
            size = info.size;
          } catch {
            res.writeHead(404).end();
            return;
          }
          const range = req.headers.range?.match(/^bytes=(\d+)-(\d*)$/);
          const start = range ? Number(range[1]) : 0;
          const end = range?.[2]
            ? Math.min(Number(range[2]), size - 1)
            : size - 1;
          if (
            !Number.isSafeInteger(start) ||
            !Number.isSafeInteger(end) ||
            start > end ||
            start >= size
          ) {
            res.writeHead(416).end();
            return;
          }
          res.writeHead(range ? 206 : 200, {
            "Content-Type": file.endsWith(".m4a") ? "audio/mp4" : "audio/wav",
            "Accept-Ranges": "bytes",
            "Content-Length": end - start + 1,
            ...(range
              ? { "Content-Range": `bytes ${start}-${end}/${size}` }
              : {}),
          });
          if (req.method === "HEAD") {
            res.end();
            return;
          }
          const audio = createReadStream(file, { start, end });
          audio.on("error", () => res.destroy());
          res.on("close", () => audio.destroy());
          audio.pipe(res);
          return;
        }
        if (url.pathname !== "/rpc" && url.pathname !== "/cancel") {
          res.writeHead(404).end();
          return;
        }
        if (
          req.method !== "POST" ||
          req.headers["content-type"] !== "application/json"
        ) {
          res.writeHead(405).end();
          return;
        }
        try {
          let body = "";
          let size = 0;
          req.setEncoding("utf8");
          for await (const chunk of req) {
            size += Buffer.byteLength(chunk);
            if (size > 50_000_000) {
              res.writeHead(413).end();
              return;
            }
            body += chunk;
          }
          const payload = JSON.parse(body);
          const id = payload?.id;
          const request = payload?.request;
          if (typeof id !== "string" || !id.trim() || id.length > 128) {
            res.writeHead(400).end();
            return;
          }
          if (url.pathname === "/cancel") {
            const worker = running.get(id);
            if (worker) stopWorker(worker);
            res.end("{}");
            return;
          }
          if (
            !request ||
            typeof request !== "object" ||
            Array.isArray(request) ||
            typeof request.command !== "string" ||
            !request.command.trim()
          ) {
            res.writeHead(400).end();
            return;
          }
          if (running.has(id)) {
            res.writeHead(409).end();
            return;
          }
          if (res.destroyed) return;
          const worker = spawn(
            ".venv/bin/python",
            ["-m", "otoutsushi.worker"],
            {
              detached: process.platform !== "win32",
              env: {
                ...process.env,
                NUMBA_CACHE_DIR: path.resolve(".runtime/numba-cache"),
                MPLCONFIGDIR: path.resolve(".runtime/matplotlib"),
              },
            },
          );
          running.set(id, worker);
          res.writeHead(200, { "Content-Type": "application/x-ndjson" });
          let buffer = "";
          const finish = () => {
            if (!res.destroyed && !res.writableEnded) res.end();
          };
          const fail = (error: Error) => {
            if (!res.destroyed && !res.writableEnded) {
              res.write(
                JSON.stringify({ event: "error", message: error.message }) +
                  "\n",
              );
              finish();
            }
            stopWorker(worker);
          };
          const forward = (line: string) => {
            if (!line.trim() || res.destroyed || res.writableEnded) return;
            let event: unknown;
            try {
              event = JSON.parse(line);
            } catch {
              event = undefined;
            }
            // As the native bridge does (worker_line): text that is not an event, e.g.
            // from a native library or a line cut off by a stopped worker, stays out
            // of the protocol, where the app would fail a finished job on it.
            if (!event || typeof event !== "object" || Array.isArray(event)) {
              process.stderr.write(line + "\n");
              return;
            }
            const { event: kind, data } = event as {
              event?: unknown;
              data?: { root?: unknown };
            };
            if (kind === "result" && typeof data?.root === "string") {
              try {
                roots.add(realpathSync(data.root));
              } catch {
                /* a root that is gone serves no audio */
              }
            }
            if (!res.write(line + "\n")) {
              worker.stdout.pause();
              res.once("drain", () => worker.stdout.resume());
            }
          };
          worker.stdout.setEncoding("utf8");
          worker.stdout.on("data", (chunk: string) => {
            buffer += chunk;
            let index;
            while ((index = buffer.indexOf("\n")) >= 0) {
              forward(buffer.slice(0, index));
              buffer = buffer.slice(index + 1);
            }
          });
          worker.stderr.on("data", (chunk) => process.stderr.write(chunk));
          worker.on("error", fail);
          worker.stdin.on("error", fail);
          worker.stdout.on("error", fail);
          worker.stderr.on("error", fail);
          worker.on("close", () => {
            if (running.get(id) === worker) running.delete(id);
            forward(buffer);
            buffer = "";
            finish();
          });
          res.on("close", () => {
            if (!res.writableEnded) stopWorker(worker);
          });
          res.on("error", () => stopWorker(worker));
          try {
            worker.stdin.end(JSON.stringify(request) + "\n");
          } catch (error) {
            fail(error instanceof Error ? error : new Error(String(error)));
          }
        } catch {
          if (!res.destroyed && !res.writableEnded) {
            if (!res.headersSent) res.writeHead(400);
            res.end();
          }
        }
      });
      server.httpServer?.on("close", stopAll);
    },
  };
}
