"""Mix good clients, slow peers, resets and refused uploads for many minutes.

Every busy period ends with all clients gone. The server must then hold what
it held after the first one. The limits below were fixed before the first run."""
import argparse
import asyncio
import contextlib
import csv
from hashlib import sha256
import os
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import time

from bench.library import memory, process_clock
from bench.soak import origin

HERE = Path(__file__).parent
DEFAULT_SERVERS = ("C#", "Blood")
SERVERS = {
    "C#": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Probe.dll")],
    "Blood": [str(HERE / "blood/soak")],
    "Rattle": [str(HERE.parents[1] / "src/rattle/bazel-bin/soak")],
}
WORKERS, BUDGET, LARGEST = 64, 32 << 20, 4 << 20
# The plan in spec/CONNECTIONS.md. C# needs a heap limit to have a bound. The
# budget counts twice there because the blocks of a chunked body are copied
# into one array at the end.
HEAP_LIMIT = WORKERS * (512 << 10) + 2 * BUDGET
PLAN_KIB = {
    "C#": lambda empty: (HEAP_LIMIT >> 10) + (80 << 10),
    "Blood": lambda empty: empty + WORKERS * 512 + (BUDGET >> 10),
    "Rattle": lambda empty: empty + WORKERS * 512 + (BUDGET >> 10),
}
SLOWEST = 2.0
# The .NET thread pool adds threads in a burst and retires them after 20 quiet
# seconds. So more than these is a leak only if they are still there two periods later.
POOL_THREADS = {"C#": 4, "Blood": 0, "Rattle": 0}
POOL_PERIODS = {"C#": 3}
GROWTH = 1.10
# Every lane fits in a worker, so waiting for one is not part of the test.
STEADY, SLOW, STALLED, RESETS, BURST = 20, 6, 6, 8, 16
PATTERN = bytes(i % 251 for i in range(251)) * 8400


def require_native():
    """Check the local Bazel publication. Build provenance is recorded separately."""
    binary = Path(SERVERS["Rattle"][0])
    verdict = binary.with_suffix(".verdict")
    data = binary.read_bytes()
    if not data or data != verdict.read_bytes() or not os.access(binary, os.X_OK):
        raise ValueError("expected executable Rattle soak matching soak.verdict")
    digest = sha256(data).hexdigest()
    print("Rattle soak SHA-256", digest, file=sys.stderr)
    return digest


def checksum(data):
    total = 0
    for byte in data:
        total = (total * 31 + byte) & 0xffffffff
    return total


UPLOADS = [(PATTERN[:size], checksum(PATTERN[:size])) for size in (1, 1000, 65536, 300_000)]
BIG = PATTERN[:1] * LARGEST
BIG_SUM = checksum(BIG)


class Refused(Exception):
    pass


class Peer:
    def __init__(self, port):
        self.port, self.reader, self.writer = port, None, None

    async def open(self):
        if self.writer is None:
            self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 20)

    def close(self, reset=False):
        if self.writer is None:
            return
        if reset:
            # The server may have closed it already.
            with contextlib.suppress(OSError):
                self.writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.writer.transport.abort()
        else:
            self.writer.close()
        self.reader = self.writer = None

    async def head(self):
        head = await self.reader.readuntil(b"\r\n\r\n")
        return int(head[9:12]), head.lower()

    async def finish(self, status, head, wanted):
        if status != 200:
            raise AssertionError(f"status {status}")
        size = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
        body = await self.reader.readexactly(size)
        if body != wanted:
            raise AssertionError(f"{size} wrong bytes, expected {len(wanted)}")
        if b"connection: close" in head:
            self.close()

    async def get(self, target, wanted):
        await self.open()
        self.writer.write(b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n" % target)
        await self.finish(*await self.head(), wanted)

    # Ask first, so a refusal arrives before any content and stays readable.
    async def upload(self, data, total, chunked):
        await self.open()
        framing = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d" % len(data)
        self.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n%s\r\n\r\n" % framing)
        status, head = await self.head()
        if status == 503:
            self.close()
            raise Refused
        if status != 100:
            raise AssertionError(f"status {status} instead of 100")
        if chunked:
            for at in range(0, len(data), 40_000):
                part = data[at:at + 40_000]
                self.writer.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.writer.write(b"0\r\n\r\n")
        else:
            self.writer.write(data)
        await self.writer.drain()
        await self.finish(*await self.head(), b"%d %d" % (len(data), total))


class Traffic:
    def __init__(self, port, seed):
        self.port, self.random = port, random.Random(seed)
        self.served = self.refused = self.cut = self.reset = 0
        self.errors, self.small, self.completed = [], [], []

    async def steady(self, until):
        peer, serial, completed = Peer(self.port), 0, 0
        try:
            while time.monotonic() < until:
                serial += 1
                kind = self.random.random()
                try:
                    if kind < .7:
                        mark = b"?%d" % self.random.getrandbits(60)
                        start = time.monotonic()
                        await peer.get(b"/echo" + mark, mark)
                        self.small.append(time.monotonic() - start)
                    elif kind < .85:
                        size = self.random.choice((0, 1, 16384, 16385, 1_000_000))
                        await peer.get(b"/bytes/%d" % size, PATTERN[:size])
                    else:
                        await peer.upload(*self.random.choice(UPLOADS), self.random.random() < .5)
                    self.served += 1
                    completed += 1
                except Refused:
                    self.refused += 1
        except (AssertionError, OSError, EOFError) as error:
            self.errors.append(f"steady request {serial}: {error!r}")
        finally:
            self.completed.append(completed)
            peer.close()

    # The header deadline must end this, however regular the bytes are.
    async def slow(self, until):
        while time.monotonic() < until:
            peer = Peer(self.port)
            try:
                await peer.open()
                start = time.monotonic()
                for byte in b"GET / HTTP/1.1\r\nHost: a\r\nX-Slow: " + b"s" * 1000:
                    peer.writer.write(bytes([byte]))
                    await peer.writer.drain()
                    try:
                        if not await asyncio.wait_for(peer.reader.read(1), .1):
                            break
                    except TimeoutError:
                        pass
                    if time.monotonic() - start > 4:
                        self.errors.append("a slow head outlived its deadline")
                        break
            except OSError:
                pass
            finally:
                peer.close()
            self.cut += 1

    async def stalled(self, until):
        while time.monotonic() < until:
            peer = Peer(self.port)
            try:
                await peer.open()
                peer.writer.transport.pause_reading()
                peer.writer.write(b"GET /bytes/99999999 HTTP/1.1\r\nHost: a\r\n\r\n")
                await asyncio.sleep(3)
            except OSError:
                pass
            finally:
                peer.close(reset=True)
            self.cut += 1

    async def resets(self, until):
        while time.monotonic() < until:
            peer = Peer(self.port)
            try:
                await peer.open()
                if self.random.random() < .5:
                    peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nContent-Length: 300000\r\n\r\n" + PATTERN[:150_000])
                else:
                    peer.writer.write(b"GET /bytes/5000000 HTTP/1.1\r\nHost: a\r\n\r\n")
                await asyncio.sleep(self.random.random() * .05)
            except OSError:
                pass
            finally:
                peer.close(reset=True)
            self.reset += 1

    # Sixteen uploads of 4 MiB compete for 32 MiB.
    async def burst(self, until):
        async def one():
            peer = Peer(self.port)
            try:
                await peer.upload(BIG, BIG_SUM, self.random.random() < .5)
                self.served += 1
            except Refused:
                self.refused += 1
            except (AssertionError, OSError, EOFError) as error:
                self.errors.append(f"burst: {error!r}")
            finally:
                peer.close()
        while time.monotonic() < until - 2:
            await asyncio.gather(*(one() for _ in range(BURST)))
            await asyncio.sleep(1)

    async def run(self, seconds):
        await self.run_until(time.monotonic() + seconds)

    async def run_until(self, until):
        lanes = [self.steady] * STEADY + [self.slow] * SLOW + [self.stalled] * STALLED + [self.resets] * RESETS + [self.burst]
        await asyncio.gather(*(lane(until) for lane in lanes))


def holding(pid):
    return {"sockets": sum(1 for path in Path(f"/proc/{pid}/fd").iterdir() if path.is_symlink() and "socket" in str(path.readlink())),
            "threads": int(Path(f"/proc/{pid}/status").read_text().split("Threads:")[1].split()[0])}


async def ask(port, path):
    peer = Peer(port)
    await peer.open()
    peer.writer.write(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path)
    data = await peer.reader.read()
    peer.close()
    return data.rpartition(b"\r\n\r\n")[2]


def staying(name, rows, first):
    """The threads that did not go away again, or None if the server keeps its count."""
    lasting = POOL_PERIODS.get(name, 1)
    if len(rows) < lasting:
        return None
    least = min(row["threads"] for row in rows[-lasting:])
    return least if least > first + POOL_THREADS[name] else None


def quiet(pid, port, first):
    limit = time.monotonic() + 5
    while True:
        now = {"free": int(asyncio.run(ask(port, b"/free")))}
        time.sleep(.3)
        now |= holding(pid)
        settled = now["free"] == BUDGET and (first is None or now["sockets"] <= first["sockets"])
        if (settled and time.monotonic() > limit - 3) or time.monotonic() > limit:
            return now


# Periods before `warm` run and are recorded, but set no baseline.
def soak(name, periods, seconds, note=print, warm=0, *, resources=False, traffic_factory=Traffic,
         settle=None, observe=None, rss_warm=None, origin_limits=False, control_workers=None):
    # A longer RSS warmup must not move the first socket or thread sample.
    if rss_warm is None:
        rss_warm = warm
    elif not warm <= rss_warm <= periods - 2:
        raise ValueError("need two RSS samples after warmup")
    limits = origin.settings(name) if origin_limits else {}
    # Keep the same mixed RSS ceiling for the reduced-worker control.
    if origin_limits and (origin.WORKERS != WORKERS or origin.CONNECTIONS != WORKERS):
        raise ValueError("origin settings do not match the mixed soak memory plan")
    if control_workers is not None:
        if not origin_limits or name not in ("Blood", "Rattle") or not 1 <= control_workers < WORKERS:
            raise ValueError("expected fewer workers on a native origin")
        limits["workers"] = control_workers
    if name == "Rattle":
        require_native()
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    args = origin.arguments(name, port, limits.get("workers", WORKERS), BUDGET, limits.get("connections"))
    child = subprocess.Popen([*SERVERS[name], *args],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                             env={**os.environ, "DOTNET_GCHeapHardLimit": hex(HEAP_LIMIT)})
    rows, missed, first = [], [], None
    try:
        for _ in range(500):
            try:
                asyncio.run(ask(port, b"/free"))
                break
            except OSError:
                time.sleep(.01)
        empty = memory(child.pid, "status", "VmRSS")
        ceiling = PLAN_KIB[name](empty)
        if resources:
            server_cpu = process_clock(child.pid)
        for period in range(periods):
            traffic = traffic_factory(port, period)
            if resources:
                start = time.monotonic_ns()
                client_start, server_start = time.process_time_ns(), server_cpu()
            with observe(child.pid, period, traffic) if observe else contextlib.nullcontext():
                asyncio.run(traffic.run(seconds))
            if resources:
                # Include outstanding work in the final wave. Neither clock
                # includes the separate quiet interval or any forced collection.
                server_ns = server_cpu() - server_start
                client_ns = time.process_time_ns() - client_start
                wall_ns = time.monotonic_ns() - start
            now = quiet(child.pid, port, first)
            if period >= warm:
                first = first or now
            if resources:
                before_settle = memory(child.pid, "status", "VmRSS")
            # C# collects here. Otherwise RSS shows when it last happened to.
            if settle is None:
                asyncio.run(ask(port, b"/settle"))
            else:
                settle(port, child.pid)
            small = sorted(traffic.small)
            row = {"server": name, "period": period, "served": traffic.served, "refused": traffic.refused,
                   "cut": traffic.cut, "reset": traffic.reset, "errors": len(traffic.errors),
                   "p50_ms": round(small[len(small) // 2] * 1000, 2), "p99_ms": round(small[len(small) * 99 // 100] * 1000, 2),
                   "slowest_ms": round(small[-1] * 1000, 2), "empty_kib": empty, "quiet_kib": memory(child.pid, "status", "VmRSS"),
                   "peak_kib": memory(child.pid, "status", "VmHWM"), "ceiling_kib": ceiling, **now}
            row.update(limits)
            if resources:
                # A steady client can reconnect. Count only checked successes,
                # never a refusal or an unrelated burst upload.
                row.update(active_ns=wall_ns, server_cpu_ns=server_ns, client_cpu_ns=client_ns,
                           before_settle_kib=before_settle,
                           steady_count=len(traffic.completed), steady_min=min(traffic.completed, default=0),
                           steady_max=max(traffic.completed, default=0))
            # #397. Require progress even when resource columns are disabled.
            if len(traffic.completed) != STEADY or not all(traffic.completed):
                missed.append(f"period {period}: missing steady client progress")
            rows.append(row)
            note(row)
            missed += [f"period {period}: {error}" for error in traffic.errors[:3]]
            if small[-1] > SLOWEST:
                missed.append(f"period {period}: slowest small GET took {small[-1]:.2f} s")
            if now["free"] != BUDGET:
                missed.append(f"period {period}: {now['free']} of {BUDGET} budget bytes free")
            if first and now["sockets"] > first["sockets"]:
                missed.append(f"period {period}: {now['sockets']} sockets, first quiet count was {first['sockets']}")
            if first and (stayed := staying(name, rows[warm:], first["threads"])):
                missed.append(f"period {period}: {stayed} threads, first quiet count was {first['threads']}")
        # VmHWM read after /settle can be below an earlier VmRSS sample.
        # Retain the kernel fields verbatim but honor every observed excess.
        peak = max(max(row["peak_kib"], row["quiet_kib"], row.get("before_settle_kib", 0))
                   for row in rows)
        if peak > ceiling:
            missed.append(f"peak RSS {peak} KiB, planned {ceiling}")
        level = rows[rss_warm:]
        half = len(level) // 2
        if half:
            before, after = (max(row["quiet_kib"] for row in part) for part in (level[:half], level[half:]))
            if after > before * GROWTH:
                missed.append(f"quiet RSS grew from {before} to {after} KiB")
        output, _ = child.communicate(timeout=10)
        if child.returncode or output != "stopped\n":
            missed.append("the server did not stop cleanly")
    finally:
        child.kill()
        child.wait()
    return rows, missed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", nargs="+", default=list(DEFAULT_SERVERS), choices=SERVERS)
    parser.add_argument("--periods", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--csv", default="soak.csv")
    parser.add_argument("--resources", action="store_true",
                        help="include active duration and both process CPU times in the local CSV")
    parser.add_argument("--origin-limits", action="store_true",
                        help="use the private origin worker and slot limits, recording both and CPU in the CSV")
    parser.add_argument("--control-workers", type=int,
                        help="use fewer native workers with --origin-limits, retaining the same RSS ceiling")
    args = parser.parse_args()
    if args.control_workers is not None and (not args.origin_limits or "C#" in args.servers
                                            or not 1 <= args.control_workers < WORKERS):
        parser.error("--control-workers needs --origin-limits and only native servers with fewer workers")
    rows, failed = [], False
    for name in args.servers:
        result, missed = soak(name, args.periods, args.seconds, lambda row: print(row, flush=True),
                              resources=args.resources or args.origin_limits, origin_limits=args.origin_limits,
                              control_workers=args.control_workers)
        rows += result
        failed |= bool(missed)
        print(f"{name}: " + ("every limit held" if not missed else "missed limits\n  " + "\n  ".join(missed)), flush=True)
        with open(args.csv, "w", newline="") as file:
            writer = csv.DictWriter(file, rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    sys.exit(failed)
