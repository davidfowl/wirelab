"""Rehearse 20 process replacements on a closed set of HTTP/1.1 connections."""
import argparse
import asyncio
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import time

from ...canary.trial import HOST, edge, free_port
from ...overlap.drain.run import resources
from ...run import PAUSE, valid_marker
from ..capture import binaries
from ..replay import require
from .account import CLIENTS, SWAPS, TIMEOUT, reconcile, replay

INTERVAL = .050  # seconds after a reply, one outstanding request per connection
BODY = b"p" * 9000
TEMPLATE = Path(__file__).with_name("nginx.conf.in")


async def exchange(reader, writer, probe, post):
    verb = "POST" if post else "GET"
    body = BODY if post else b""
    head = (f"{verb} /?{probe}- HTTP/1.1\r\nHost: a\r\nX-Probe: {probe}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n").encode()
    writer.write(head + body)
    await writer.drain()
    return await receive(reader, probe, verb, len(body))


async def receive(reader, probe, verb, length):
    headers = (await reader.readuntil(b"\r\n\r\n")).lower().split(b"\r\n")
    suffix = f"?{probe}-{length}".encode()
    size = len(suffix) + 1
    lengths = [h.partition(b":")[2].strip() for h in headers if h.startswith(b"content-length:")]
    require(headers[0].startswith(b"http/1.1 200 ") and lengths == [str(size).encode()]
            and not any(h.startswith(b"transfer-encoding:") for h in headers), "invalid edge head")
    data = await reader.readexactly(size)
    require(data[1:] == suffix, "incorrect application reply")
    return data[:1].decode("ascii"), size, verb


class Supervisor:
    def __init__(self, commands, ports, rows):
        self.commands, self.ports, self.rows = commands, ports, rows
        self.birth = time.monotonic_ns()
        self.selected = -1
        self.sent = [0] * CLIENTS
        self.done = [0] * CLIENTS
        self.requests = {}
        self.processes = {}
        self.running = True

    def now(self):
        return (time.monotonic_ns() - self.birth) // 1000

    async def start(self, index):
        tag = "on"[index % 2]
        port = self.ports[index % 2]
        row = dict(version=tag, counts=[0] * CLIENTS, witness=[0] * CLIENTS, drained=False)
        self.rows.append(row)
        with socket.create_server((HOST, port), backlog=1024) as listener:
            listener.setblocking(False)
            fd = listener.fileno()
            proc = await asyncio.create_subprocess_exec(
                *self.commands[tag], str(port), tag, str(fd), "receipts", pass_fds=(fd,),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self.processes[index] = proc
        async with asyncio.timeout(10):
            reader, writer = await asyncio.open_connection(HOST, port)
            with closing(writer):
                writer.write(b"GET /?ready HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                require(valid_marker(await reader.read(), tag), "private readiness")
        row["ready"] = self.now()
        return row

    async def retire(self, index):
        proc, row = self.processes[index], self.rows[index]
        row["stop"] = self.now()
        proc.stdin.close()
        stdout, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT)
        row["exit"] = self.now()
        summary, effects = stdout.decode("ascii").splitlines()
        result, calls = summary.split()
        label, count, *ids = effects.split()
        require(proc.returncode == 0 and result == "Drained", "failed drain")
        require(label == "Posts" and int(count) == len(ids), "incomplete receipt report")
        row.update(drained=True, calls=int(calls), posts=list(map(int, ids)))
        del self.processes[index]

    async def client(self, port, peer):
        reader, writer = await asyncio.wait_for(asyncio.open_connection(HOST, port), TIMEOUT)
        with closing(writer):
            while self.running:
                index, seq = self.selected, self.sent[peer]
                probe = str(seq * CLIENTS + peer + 1)
                post = bool(seq % 2)
                self.sent[peer] += 1
                async with asyncio.timeout(TIMEOUT):
                    tag, size, verb = await exchange(reader, writer, probe, post)
                # A request begun before the switch may reach either process.
                owner = index if tag == self.rows[index]["version"] else index + 1
                require(owner <= self.selected and self.rows[owner]["version"] == tag, "stale origin")
                self.requests[probe] = peer, seq + 1, verb, owner, size
                self.done[peer] += 1
                row = self.rows[owner]
                row["counts"][peer] += 1
                if post and index == owner and not row["witness"][peer]:
                    row["witness"][peer] = self.now()
                    if all(row["witness"]):
                        self.witnessed.set()
                await asyncio.sleep(INTERVAL)

    async def switch(self, index, port, flag, group):
        row = await self.start(index)
        # No await between changing the route and taking the per-peer snapshot.
        if index % 2:
            flag.touch(exist_ok=False)
        elif index:
            flag.unlink()
        self.selected = index
        self.witnessed = asyncio.Event()
        row.update(switch=self.now(), sent=self.sent.copy(), done=self.done.copy())
        if index == 0:
            for peer in range(CLIENTS):
                group.create_task(self.client(port, peer))
        async with asyncio.timeout(TIMEOUT):
            reader, writer = await asyncio.open_connection(HOST, port)
            with closing(writer):
                probe = f"f{index}"
                tag, size, verb = await exchange(reader, writer, probe, False)
                require(tag == row["version"], "fresh connection received stale reply")
                self.requests[probe] = probe, 1, verb, index, size
                row["fresh"] = self.now()
            await self.witnessed.wait()
        if index:
            row["overlap"] = dict(retiring=resources(self.processes[index - 1]),
                                  serving=resources(self.processes[index]))
            await self.retire(index - 1)
        await asyncio.sleep(PAUSE)

    async def exercise(self, port, flag):
        try:
            async with asyncio.TaskGroup() as group:
                for index in range(SWAPS + 1):
                    await self.switch(index, port, flag, group)
                self.running = False
            await self.retire(SWAPS)
        finally:
            for child in self.processes.values():
                if child.returncode is None:
                    child.kill()
                await child.wait()


def capture(args):
    commands, builds = binaries(args.server, args.previous, args.candidate)
    ports = [free_port(), free_port()]
    require(ports[0] != ports[1], "need distinct upstream ports")
    nginx = sha256(args.nginx.read_bytes()).hexdigest()
    data = dict(server=args.server, builds=builds, nginx=nginx, generations=[])
    supervisor = Supervisor(commands, ports, data["generations"])
    template = TEMPLATE.read_text().replace("PREVIOUS_PORT", str(ports[0]))
    with args.output.open("x") as out:
        try:
            with edge(args.nginx, ports[1], template=template) as (port, flag, log):
                require(port not in ports, "edge and upstream ports overlap")
                asyncio.run(supervisor.exercise(port, flag))
                data["attempts"] = len(supervisor.requests)
                data["connections"] = reconcile(log.read_text().splitlines(), supervisor.requests, ports)
            require(builds == binaries(args.server, args.previous, args.candidate)[1]
                    and sha256(args.nginx.read_bytes()).hexdigest() == nginx, "binary changed")
            print(args.server, replay(data))
        except BaseException as error:
            data.update(failure=type(error).__name__, sent=supervisor.sent, done=supervisor.done)
            raise
        finally:
            json.dump(data, out, separators=(",", ":"))
            print(file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=["C#", "Blood", "Rattle"])
    for name in ("nginx", "previous", "candidate", "output"):
        parser.add_argument(name, type=Path)
    capture(parser.parse_args())
