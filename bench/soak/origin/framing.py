"""Observe the paced driver's ordinary uploads at the origin end of nginx."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import socket

from bench.soak import paced, run
from . import proxied


async def observe(reader, data):
    """Check the narrow /sum profile. nginx may choose its own chunk boundaries."""
    head = await reader.readuntil(b"\r\n\r\n")
    start, *lines = head[:-4].split(b"\r\n")
    if start != b"POST /sum HTTP/1.1":
        raise ValueError("expected the HTTP/1.1 upload route")
    fields = {}
    for line in lines:
        name, sep, value = line.partition(b":")
        if not sep or name != name.strip():
            raise ValueError("expected a field line")
        fields.setdefault(name.lower(), []).append(value.strip(b" \t").lower())
    if (fields.get(b"connection") != [b"close"]
            or fields.keys() & {b"expect", b"x-wirelab-offer", b"trailer"}):
        raise ValueError("unexpected forwarding policy")

    length = fields.get(b"content-length")
    coding = fields.get(b"transfer-encoding")
    if length == [str(len(data)).encode()] and coding is None:
        if await reader.readexactly(len(data)) != data:
            raise ValueError("fixed upload changed")
        return "fixed"
    if length is not None or coding != [b"chunked"]:
        raise ValueError("expected a length or one bare chunked coding")

    # RFC 9112 §7.1.1 allows extensions. The RC6 origin profile excludes
    # them even on the last chunk. Check the actual size line every time.
    offset = 0
    while True:
        line = await reader.readuntil(b"\r\n")
        if not re.fullmatch(rb"[0-9A-Fa-f]+\r\n", line):
            raise ValueError("expected a bare hexadecimal size")
        size = int(line, 16)
        if size == 0:
            if offset != len(data) or await reader.readexactly(2) != b"\r\n":
                raise ValueError("incomplete upload or nonempty trailer section")
            return "chunked"
        end = offset + size
        if end > len(data) or await reader.readexactly(size) != data[offset:end]:
            raise ValueError("chunked upload changed")
        if await reader.readexactly(2) != b"\r\n":
            raise ValueError("expected the chunk delimiter")
        offset = end


async def receive(listener, data, total):
    conn, _ = await asyncio.get_running_loop().sock_accept(listener)
    reader, writer = await asyncio.open_connection(sock=conn)
    try:
        form = await observe(reader, data)
        result = b"%d %d" % (len(data), total)
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s"
                     % (len(result), result))
        await writer.drain()
        return form
    finally:
        writer.close()
        await writer.wait_closed()


async def check(nginx):
    def inputs():
        return dict(nginx=sha256(nginx.read_bytes()).hexdigest(),
                    template=sha256(proxied.TEMPLATE.read_bytes()).hexdigest())

    recorded = inputs()
    rows, log = [], {}
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.setblocking(False)
        origin = listener.getsockname()[1]
        with proxied.recorded_edge(nginx, origin, log) as (port, _, _):
            peer = proxied.Peer(port)
            try:
                for data, total in [*run.UPLOADS, (run.BIG, run.BIG_SUM)]:
                    for chunked in (False, True):
                        peer.ordinal = len(rows)
                        async with asyncio.timeout(paced.EXCHANGE_TIMEOUT), asyncio.TaskGroup() as tasks:
                            seen = tasks.create_task(receive(listener, data, total))
                            tasks.create_task(peer.upload(data, total, chunked))
                        rows.append(dict(size=len(data), client="chunked" if chunked else "fixed",
                                         origin=seen.result()))
            finally:
                peer.close()
    expected = [f"{n} POST /sum PASSED 127.0.0.1:{origin} 200 200\n" for n in range(len(rows))]
    if sorted(log["attempt_log"].splitlines(keepends=True)) != sorted(expected):
        raise ValueError("expected one successful upstream attempt per upload")
    if recorded != inputs():
        raise ValueError("nginx or paced template changed")
    return dict(**recorded, attempts=len(rows), uploads=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nginx", type=Path)
    print(json.dumps(asyncio.run(check(parser.parse_args().nginx)), indent=2))
