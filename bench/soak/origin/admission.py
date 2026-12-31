"""Check one busy and one successful fixed upload through a private nginx."""
import argparse
import asyncio
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time

from bench.rollout.canary import trial
from bench.soak import run
from comparison.duplex.proxy import observations
from . import outcomes

TEMPLATE = Path(__file__).with_name("nginx.conf.in")
HOLDER, UPLOAD = b"reserved", b"original"
WORKERS, CAPACITY = 8, run.LARGEST
HEAD = (b"POST /sum HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
        b"Expect: 100-continue\r\n%s\r\n\r\n")


async def begin(peer, framing, statuses):
    await peer.open()
    peer.writer.write(HEAD % framing)
    status, _ = await peer.head()
    statuses.append(status)
    if status != 100:
        raise ValueError(f"expected Continue, got {status}")


async def finish(peer, data, expected, statuses):
    # RFC 9110 §10.1.1. The edge can invite the body before the origin
    # decides. Only a final response can establish the result on this leg.
    await peer.writer.drain()
    status, head = await peer.head()
    statuses.append(status)
    if status != expected:
        raise ValueError(f"expected final {expected}, got {status}")
    wanted = b"" if status == 503 else b"%d %d" % (len(data), run.checksum(data))
    if b"content-length: %d" % len(wanted) not in head.split(b"\r\n"):
        raise ValueError("wrong response length")
    if await peer.reader.readexactly(len(wanted)) != wanted or await peer.reader.read(1):
        raise ValueError("wrong response body")


async def proxied(port, expected, statuses):
    peer = run.Peer(port)
    try:
        await begin(peer, b"Content-Length: %d" % len(UPLOAD), statuses)
        peer.writer.write(UPLOAD)
        await finish(peer, UPLOAD, expected, statuses)
    finally:
        peer.close()


async def sequence(origin, port, row):
    holder, observer = run.Peer(origin), run.Peer(origin)

    async def credit(expected):
        await observer.get(b"/free", str(expected).encode())
        row["free"].append(expected)

    try:
        await credit(CAPACITY)
        # A chunked holder reserves the entire body limit even for eight bytes.
        await begin(holder, b"Transfer-Encoding: chunked", row["holder"])
        holder.writer.write(b"%x\r\n" % len(HOLDER) + HOLDER[:1])
        await holder.writer.drain()
        await credit(0)
        await proxied(port, 503, row["busy"])
        await credit(0)
        holder.writer.write(HOLDER[1:] + b"\r\n0\r\n\r\n")
        await finish(holder, HOLDER, 200, row["holder"])
        await credit(CAPACITY)
        await proxied(port, 200, row["fresh"])
        await credit(CAPACITY)
    finally:
        holder.close()
        observer.close()


def attempts(log, origin):
    # The final read can precede the access log write. Wait for the two
    # complete rows, without issuing another request or discarding extras.
    until = time.monotonic() + 1
    while True:
        text = log.read_text()
        if text.count("\n") >= 2 or time.monotonic() >= until:
            return observations(text, origin)
        time.sleep(.01)


def check_attempts(lines):
    if len(lines) != 2:
        raise ValueError("expected two proxy exchanges")
    connections = set()
    for line, expected in zip(lines, (503, 200)):
        connection, _, result = line.partition(" ")
        if not connection.isdecimal() or result != f"1 POST /sum {expected} {expected}":
            raise ValueError("upstream and downstream must both match the final outcome")
        connections.add(connection)
    if len(connections) != 2:
        raise ValueError("expected fresh connections")


def command(name, origin, workers, capacity, connections=None):
    # The C# adapter takes a connection limit in place of the native worker count.
    args = [*run.SERVERS[name], str(origin)]
    if connections is None:
        return [*args, str(workers), str(capacity)]
    if name == "C#":
        return [*args, str(connections), str(capacity)]
    return [*args, str(workers), str(capacity), str(connections)]


def group_command(group, args, mount=Path("/sys/fs/cgroup")):
    """Use an existing delegated v2 leaf. Only the child joins it, before exec."""
    relative = group.resolve(strict=True).relative_to(mount)
    if not relative.parts or ":" in str(relative) or "," in str(relative):
        raise ValueError("expected an origin cgroup below the v2 mount")
    target = mount / relative
    if (target / "cgroup.procs").read_text().strip():
        raise ValueError("expected an empty origin cgroup")
    return ["cgexec", "-g", f"cpu,memory,cpuset:/{relative}", *args], target.stat().st_ino


@contextmanager
def origin_server(name, workers, capacity, *, connections=None, group=None, totals=None):
    with origin_process(name, workers, capacity, connections=connections, group=group, totals=totals) as (origin, child):
        yield origin, child.pid


@contextmanager
def origin_process(name, workers, capacity, *, connections=None, group=None, totals=None):
    """The reload check can signal stdin EOF before the last upload finishes."""
    if name == "Rattle":
        run.require_native()
    origin = trial.free_port()
    args = command(name, origin, workers, capacity, connections)
    if totals is not None:
        args.append("--outcomes")
    if group is not None:
        args, inode = group_command(group, args)
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            trial.wait_ready(child, origin)
            if group is not None:
                from .limits import identity
                _, _, current = identity(Path("/proc") / str(child.pid), Path("/sys/fs/cgroup"))
                if current != inode:
                    raise ValueError("origin did not enter the selected cgroup")
            yield origin, child
            output, _ = child.communicate(timeout=10)
            if child.returncode or (totals is None and output != b"stopped\n"):
                raise ValueError("origin did not drain")
            if totals is not None:
                totals.update(outcomes.parse(name, output))
        finally:
            trial.stop(child)


def check(name, nginx, row, *, report_outcomes=False):
    totals = {} if report_outcomes else None
    with origin_server(name, WORKERS, CAPACITY, totals=totals) as (origin, _):
        with trial.edge(nginx, origin, template=TEMPLATE.read_text()) as (port, _, log):
            try:
                asyncio.run(asyncio.wait_for(sequence(origin, port, row), timeout=10))
            finally:
                row["proxy"] = attempts(log, origin)
            check_attempts(row["proxy"])
    row["drained"] = True
    if totals is not None:
        row["outcomes"] = totals
        outcomes.admission(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("--outcomes", action="store_true", help="require exact final origin counters")
    args = parser.parse_args()
    record = dict(server=args.server, nginx=sha256(args.nginx.read_bytes()).hexdigest(),
                  template=sha256(TEMPLATE.read_bytes()).hexdigest(),
                  holder=[], busy=[], fresh=[], free=[], proxy=[], drained=False)
    try:
        check(args.server, args.nginx, record, report_outcomes=args.outcomes)
    finally:
        print(json.dumps(record))
