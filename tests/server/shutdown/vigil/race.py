"""Send requests at the very moment a server is told to stop, and write the marks for
spec/vigil/stop_race.vigil. With --cut, let the grace period run out while requests end, for
spec/vigil/stop_cut.vigil.

    python3 tests/server/shutdown/vigil/race.py [--cut] OUT.trace c17|blood|csharp|rattle [stops]

In each stop sixty clients ask within a few milliseconds of the order. Half of them opened
their connection before. The hosts are those of run.py. A stop in which every client won, or
every client lost, was no race, so the program fails unless both happened often enough.

With --cut all sixty ask well before the order. Half are uploads whose last bytes, and half are
handlers whose work, end within a few milliseconds of the end of the grace period."""
import asyncio
import os
import random
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as hosts

CLIENTS = 60
WINDOW = (-0.012, 0.004)  # seconds around the order to stop. This program needs some of them to send
PATIENCE = 5.0
GRACE = 0.150       # with --cut
CUT = (-0.008, 0.016)  # seconds around the end of the grace period. C# sees the end some milliseconds late


async def client(port, ident, opened, when, work, marks, rest=None):
    """One request. Any reply that is not a whole 200 counts as being told.
    With `rest`, an upload whose last two bytes leave at those times."""
    loop = asyncio.get_running_loop()
    with socket.socket() as peer:
        peer.setblocking(False)
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if opened:
            await loop.sock_connect(peer, ("127.0.0.1", port))
        await asyncio.sleep(max(0, when - time.monotonic()))
        marks.append((f"asked({ident})", time.monotonic_ns()))
        data = b""
        try:
            async with asyncio.timeout(PATIENCE):
                if not opened:
                    await loop.sock_connect(peer, ("127.0.0.1", port))
                if rest is None:
                    await loop.sock_sendall(peer, b"GET /work/%d/%d HTTP/1.1\r\nHost: test\r\n\r\n" % (ident, work))
                else:
                    head = b"POST /work/%d/0 HTTP/1.1\r\nHost: test\r\nContent-Length: 4\r\n\r\nab" % ident
                    await loop.sock_sendall(peer, head)
                    for byte, due in zip((b"c", b"d"), rest):
                        # A reply can come before the byte is due.
                        try:
                            async with asyncio.timeout(max(0, due - time.monotonic())):
                                data = await loop.sock_recv(peer, 4096)
                            break
                        except TimeoutError:
                            await loop.sock_sendall(peer, byte)
                while not whole(data):
                    piece = await loop.sock_recv(peer, 4096)
                    if not piece:
                        break
                    data += piece
        except TimeoutError:
            marks.append((f"left_in_the_dark({ident})", time.monotonic_ns()))
            return
        except OSError:
            pass  # refused or reset
        won = whole(data) and data.startswith(b"HTTP/1.1 200 ")
        marks.append((f"{'answered' if won else 'told'}({ident})", time.monotonic_ns()))


def whole(data):
    head, end, body = data.partition(b"\r\n\r\n")
    lengths = [int(line.split(b":")[1]) for line in head.split(b"\r\n")[1:] if line.lower().startswith(b"content-length:")]
    return bool(end) and lengths and len(body) >= lengths[0]


async def clients(host, port, seed, cut):
    chance, marks = random.Random(seed), []
    stop = time.monotonic() + 0.15
    tasks = []
    for n in range(1, CLIENTS + 1):
        if cut:
            asks, ends = stop - chance.uniform(0.04, 0.10), stop + GRACE + chance.uniform(*CUT)
            # An upload also sends one byte while the stop is under way, or just before it.
            rest = (stop + chance.uniform(-0.010, 0.060), ends) if n % 2 else None
            one = client(port, n, True, asks, round((ends - asks) * 1000), marks, rest)
        else:
            one = client(port, n, n % 2 == 0, stop + chance.uniform(*WINDOW), chance.randrange(3), marks)
        tasks.append(asyncio.create_task(one))
    await asyncio.sleep(max(0, stop - time.monotonic()))
    host.stdin.write("stop\n")
    host.stdin.flush()
    await asyncio.gather(*tasks)
    return marks


def trial(exe, seed, cut):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    args = [{"GRACE": "%d" % (GRACE * 1000) if cut else "1000", "PORT": port}.get(part, part) for part in exe]
    host = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        port = int(host.stdout.readline().split()[1])
        # One request before the race, so that no client pays for the start of the host.
        with socket.create_connection(("127.0.0.1", port), 5) as first:
            first.sendall(b"GET /nothing HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n")
            while first.recv(4096):
                pass
        marks = asyncio.run(clients(host, port, seed, cut))
        rest, _ = host.communicate(timeout=10)
    finally:
        host.kill()
        host.wait()
    if host.returncode:
        raise SystemExit(f"the host ended with {host.returncode}")
    result = None
    for line in rest.splitlines():
        # A handler may still write its last mark after the result.
        if line.startswith("result"):
            result = line.removeprefix("result").strip()
        else:
            name, at = line.split()
            # What a handler sees, and what Blood's watcher sees, is the same thing here.
            marks.append((name.replace("watch_cut", "expired").replace("cut", "expired"), int(at)))
    return sorted(marks, key=lambda mark: mark[1]), result


def main(out, server, stops, cut):
    model = "stop_cut" if cut else "stop_race"
    lines = [f"-- Marks of spec/vigil/{model}.vigil recorded from {hosts.TITLE[server]} by",
             "-- tests/server/shutdown/vigil/race.py. Times are ns on CLOCK_MONOTONIC."]
    won = lost = 0
    slowest = 0
    with tempfile.TemporaryDirectory() as directory:
        exe = hosts.BUILD[server](directory) + ["race"]
        for seed in range(1, stops + 1):
            marks, result = trial(exe, seed, cut)
            lines += ["", f'trace "{server} stop {seed}, the listener returned {result}"', f"  from scenario {7 if cut else 5} seed 0"]
            lines += [f"  {name} {at}" for name, at in marks]
            won += sum(name.startswith("answered") for name, _ in marks)
            lost += sum(name.startswith("told") for name, _ in marks)
            at = dict(marks)
            slowest = max(slowest, at["stopped"] - at["stop_began"])
    with open(out, "w") as file:
        file.write("\n".join(lines) + "\n")
    print(f"{server}: {stops} stops, {won} requests won and {lost} lost, the slowest stop took {slowest / 1e6:.1f} ms")
    if min(won, lost) < stops * CLIENTS / 10:
        raise SystemExit("too few on one side for a race")


if __name__ == "__main__":
    words = [word for word in sys.argv[1:] if word != "--cut"]
    main(words[0], words[1], int(words[2]) if len(words) > 2 else 10, "--cut" in sys.argv[1:])
