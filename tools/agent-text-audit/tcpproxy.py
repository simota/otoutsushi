"""TCP filtering CONNECT proxy for eval runs: forwards only api.anthropic.com to the upstream proxy."""
import asyncio, sys, time
PORT, UPSTREAM, LOG = int(sys.argv[1]), sys.argv[2], sys.argv[3]
ALLOW = {"api.anthropic.com"}
uh, up = UPSTREAM.rsplit(":", 1)
def log(l):
    with open(LOG, "a") as f: f.write(f"{time.time():.3f} {l}\n")
async def pipe(r, w):
    try:
        while d := await r.read(65536):
            w.write(d); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(r, w):
    try: head = await r.readuntil(b"\r\n\r\n")
    except Exception: w.close(); return
    first = head.split(b"\r\n", 1)[0].decode("latin1"); p = first.split()
    host = p[1].rsplit(":", 1)[0] if len(p) > 1 and p[0] == "CONNECT" else None
    if host not in ALLOW:
        log(f"DENY {first}"); w.write(b"HTTP/1.1 403 Forbidden\r\n\r\n"); await w.drain(); w.close(); return
    log(f"ALLOW {first}")
    ur, uw = await asyncio.open_connection(uh, int(up)); uw.write(head); await uw.drain()
    await asyncio.gather(pipe(r, uw), pipe(ur, w))
async def main():
    s = await asyncio.start_server(handle, "127.0.0.1", PORT)
    async with s: await s.serve_forever()
asyncio.run(main())
