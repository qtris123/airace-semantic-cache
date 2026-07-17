#!/usr/bin/env python3
"""Minimal TCP proxy used to delay Athena health until cache generation ends."""

from __future__ import annotations

import asyncio


async def copy_stream(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def proxy(
    client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
) -> None:
    server_reader, server_writer = await asyncio.open_connection("127.0.0.1", 8001)
    await asyncio.gather(
        copy_stream(client_reader, server_writer),
        copy_stream(server_reader, client_writer),
    )


async def main() -> None:
    server = await asyncio.start_server(proxy, "0.0.0.0", 8000)
    print("CACHE_PROXY_READY", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
