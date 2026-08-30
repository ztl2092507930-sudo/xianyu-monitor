"""极简 TCP 端口转发：监听 0.0.0.0:8080 -> 127.0.0.1:8000
手机端访问 http://192.168.0.14:8080/app 就等于 http://192.168.0.14:8000/app，
避开 Windows 防火墙默认拦截 8000 的问题。"""
import asyncio, sys

LISTEN_HOST, LISTEN_PORT = "0.0.0.0", 8080
UPSTREAM_HOST, UPSTREAM_PORT = "127.0.0.1", 8000
BUF = 64 * 1024


async def _pipe(r, w):
    try:
        while True:
            data = await r.read(BUF)
            if not data:
                break
            w.write(data)
            await w.drain()
    finally:
        try:
            w.close()
            await w.wait_closed()
        except Exception:
            pass


async def _handle(client_reader, client_writer):
    try:
        (up_reader, up_writer) = await asyncio.open_connection(
            UPSTREAM_HOST, UPSTREAM_PORT
        )
    except OSError as e:
        print(f"[8080->8000] 连不上上游 {UPSTREAM_HOST}:{UPSTREAM_PORT}: {e}")
        client_writer.close()
        try:
            await client_writer.wait_closed()
        except Exception:
            pass
        return
    t1 = asyncio.create_task(_pipe(client_reader, up_writer))
    t2 = asyncio.create_task(_pipe(up_reader, client_writer))
    try:
        await asyncio.gather(t1, t2)
    except Exception:
        pass


async def main():
    server = await asyncio.start_server(_handle, LISTEN_HOST, LISTEN_PORT, reuse_port=False)
    print(f"[port-forward] 0.0.0.0:{LISTEN_PORT}  ->  {UPSTREAM_HOST}:{UPSTREAM_PORT}   (READY)")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("port-forward exit")
        sys.exit(0)
