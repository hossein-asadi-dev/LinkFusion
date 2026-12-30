"""Loopback-only throughput target for an authenticated LinkFusion test."""
import asyncio

async def serve(reader, writer):
    try:
        header = await asyncio.wait_for(reader.readexactly(5), 10)
        size = int.from_bytes(header[1:], 'big')
        if not 0 < size <= 16000000:
            return
        if header[:1] == b'U':
            while size:
                n = min(size, 65536)
                await asyncio.wait_for(reader.readexactly(n), 15)
                size -= n
            writer.write(b'OK')
        elif header[:1] == b'D':
            while size:
                n = min(size, 65536)
                writer.write(bytes(n))
                await asyncio.wait_for(writer.drain(), 15)
                size -= n
        await writer.drain()
    except (OSError, EOFError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()

async def main():
    server = await asyncio.start_server(serve, '127.0.0.1', 19841)
    async with server:
        await server.serve_forever()

if __name__ == '__main__':
    asyncio.run(main())
