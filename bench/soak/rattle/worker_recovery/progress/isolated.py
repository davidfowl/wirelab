"""A second event loop and process for the 20 existing steady connections."""
import asyncio
from contextlib import contextmanager
import csv
import json
import socket
import subprocess
import sys
from time import monotonic_ns

from bench.soak import run
from ..fixed_length.measure import scheduler
from ..report import require
from ..resident.measure import WAVES

PACKET = 16384


async def get(peer, marker, row, on_write=None):
    request = b"GET /echo%s HTTP/1.1\r\nHost: a\r\n\r\n" % marker
    row["entered"] = monotonic_ns()
    peer.writer.write(request)
    row["submitted"] = monotonic_ns()
    if on_write:
        on_write()
    status, head = await peer.head()
    row["header"] = monotonic_ns()
    await peer.finish(status, head, marker)
    row["complete"] = monotonic_ns()


async def child(channel):
    # One handoff per period. No HTTP connection is opened or replaced here.
    channel.send(b"ready")
    period = 0
    while True:
        command, fds, flags, _ = socket.recv_fds(channel, PACKET, run.STEADY)
        if not command:
            return
        require(command == str(period).encode() and not flags and len(fds) == run.STEADY, "handoff")
        peers = [run.Peer(None) for _ in fds]
        for peer, fd in zip(peers, fds, strict=True):
            peer.reader, peer.writer = await asyncio.open_connection(sock=socket.socket(fileno=fd),
                                                                     limit=1 << 20)
        writers = [p.writer for p in peers]
        channel.send(b"attached")
        for wave in range(WAVES):
            turn = period * WAVES + wave
            signal = channel.recv(PACKET)
            received = monotonic_ns()
            require(signal == str(turn).encode(), "trigger")
            cpu, queued = scheduler()
            rows = []
            async with asyncio.TaskGroup() as group:
                for lane, peer in enumerate(peers):
                    row = dict(period=period, wave=wave, lane=lane, scheduled=monotonic_ns())
                    rows.append(row)
                    group.create_task(get(peer, b"?%d-%d" % (turn, lane), row))
            require(all(p.writer is w for p, w in zip(peers, writers, strict=True)), "closed GET")
            if wave == WAVES - 1:
                for peer in peers:
                    peer.close()
                await asyncio.gather(*(w.wait_closed() for w in writers))
            end_cpu, end_queued = scheduler()
            result = dict(turn=turn, received=received, rows=rows, helper_cpu_ns=end_cpu - cpu,
                          helper_queued_ns=end_queued - queued)
            packet = json.dumps(result).encode()
            require(len(packet) < PACKET and channel.send(packet) == len(packet), "reply")
        period += 1


async def receive(channel):
    packet = await asyncio.get_running_loop().sock_recv(channel, PACKET)
    require(0 < len(packet) < PACKET, "missing or oversized GET result")
    return packet


def prefix(writer, payload, chunked):
    """Preserve Chunks.finish wire bytes, including the final chunk size."""
    if not chunked:
        writer.write(payload[:-1])
        return payload[-1:]
    for at in range(0, len(payload), 40_000):
        part = payload[at:at + 40_000]
        head = b"%x\r\n" % len(part)
        if at + len(part) == len(payload):
            writer.write(head + part[:-1])
            return bytes(part[-1:]) + b"\r\n0\r\n\r\n"
        writer.write(head + part + b"\r\n")
    raise ValueError("empty upload")


def split(base, channel, records, windows, bodies, mode):
    class Split(base):
        async def wave(self, wave, peers, clients, probe):
            if wave == 0:
                # Pause before sharing descriptors. Only the helper reads or
                # writes these connections. The parent owns their final close.
                fds = []
                for peer in clients:
                    peer.writer.transport.pause_reading()
                    fds.append(peer.writer.get_extra_info("socket").fileno())
                message = str(self.period).encode()
                require(socket.send_fds(channel, [message], fds) == len(message), "send sockets")
                require(await receive(channel) == b"attached", "helper unavailable")
            self.batch_lanes = {peer: i for i, peer in enumerate(peers[1:-1], 1)}
            if mode == "held":
                self.prepared, self.resume = asyncio.Event(), asyncio.Event()
                self.waiting = 0
            self.window = dict(turn=self.period * WAVES + wave)
            windows.append(self.window)
            result = await super().wave(wave, peers, clients, probe)
            self.window["done"] = monotonic_ns()
            return result

        def start_gets(self, group, wave, clients):
            # The six upload tasks are enqueued but have not run yet.
            signal = str(self.window["turn"]).encode()
            self.window["trigger"] = monotonic_ns()
            if mode == "separate":
                require(channel.send(signal) == len(signal), "send trigger")
            group.create_task(self.collect(signal))

        async def collect(self, signal):
            if mode == "held":
                await self.prepared.wait()
            if mode != "separate":
                # In late mode this occupies the original steady task position.
                self.window["released"] = monotonic_ns()
                require(channel.send(signal) == len(signal), "send trigger")
            result = json.loads(await receive(channel))
            require(result.pop("turn") == self.window["turn"], "stale result")
            rows = result.pop("rows")
            require(len(rows) == run.STEADY, "missing steady reply")
            self.window.update(result)
            records.extend(rows)
            self.small.extend((r["complete"] - r["entered"]) / 1e9 for r in rows)
            self.served += len(rows)
            if mode == "held":
                self.resume.set()

        async def finish(self, peer):
            if peer not in self.batch_lanes:
                return await super().finish(peer)
            row = dict(turn=self.window["turn"], lane=self.batch_lanes[peer], start=monotonic_ns())
            bodies.append(row)
            if mode == "held":
                await self.hold_last_byte(peer, row)
            else:
                await super().finish(peer)
            row["finish"] = monotonic_ns()

        async def hold_last_byte(self, peer, row):
            payload = memoryview(self.payload)
            tail = prefix(peer.writer, payload, self.chunked)
            await peer.writer.drain()
            row["paused"] = monotonic_ns()
            self.waiting += 1
            if self.waiting == len(self.batch_lanes):
                self.prepared.set()
            await self.resume.wait()
            row["resumed"] = monotonic_ns()
            peer.writer.write(tail)
            await peer.writer.drain()
            await peer.finish(*await peer.head(), b"%d %d" % (len(payload), self.total))
            self.served += 1

    return Split


def save(path, rows):
    if rows:
        with path.open("x") as stream:
            writer = csv.DictWriter(stream, rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


@contextmanager
def driver(base, records, folder, work, mode):
    windows, bodies = [], []
    parent, remote = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with parent, remote:
        fd = remote.fileno()
        # The original trial measures RUSAGE_CHILDREN. Start outside it and
        # only reap after it returns, so helper CPU never enters server CPU.
        with subprocess.Popen([sys.executable, "-B", "-m", __spec__.name, str(fd)],
                              pass_fds=(fd,)) as helper:
            remote.close()
            try:
                parent.settimeout(20)
                require(parent.recv(PACKET) == b"ready", "helper startup")
                parent.setblocking(False)
                yield split(base, parent, records, windows, bodies, mode)
            finally:
                parent.close()
                try:
                    helper.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    helper.kill()
                    helper.wait()
                    raise
                finally:
                    save(folder / f"{work}-windows.csv", windows)
                    save(folder / f"{work}-bodies.csv", bodies)
            require(helper.returncode == 0, "GET process failed")


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as control:
        asyncio.run(child(control))
