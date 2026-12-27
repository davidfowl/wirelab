"""Fill many connections to the documented limits and measure what they hold.

Each state keeps every connection open at once. The slope between two
connection counts removes the fixed cost of the process."""
import argparse
import csv
from pathlib import Path
import resource
import socket
import statistics
import subprocess
import sys
import time

from bench.library import memory

HERE = Path(__file__).parent
SERVERS = {
    "C#": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Probe.dll")],
    "Blood": [str(HERE / "blood/ceiling")],
}
SECTION, FIELDS = 65536, 100
# Measured while Blood needed a thread per connection and allowed 190 workers here.
COUNTS = (32, 160)
QUIET = ("idle", "downloaded", "uploaded")
STATES = (*QUIET, "head", "trailers", "full")
LARGE, BODY = 1 << 20, 16 << 20
# Many short fields maximize objects. Long ones just above 4 KiB can leave
# the most spare room in a buffer that grows by doubling.
SHAPES = {"many": FIELDS - 4, "long": 15}


def fields(room, count):
    """Exactly `room` bytes of field lines, spread over `count` fields."""
    sizes = [room // count + (i < room % count) for i in range(count)]
    return b"".join(b"X-%03d: " % i + b"v" * (size - 9) + b"\r\n" for i, size in enumerate(sizes))


def request(state, shape, extra=0):
    count = SHAPES[shape]
    path = b"/respond" if state == "full" else b"/hold"
    method, framing = (b"GET", b"") if state == "head" else (b"POST", b"Transfer-Encoding: chunked\r\nTE: trailers\r\nConnection: TE\r\n")
    head = method + b" " + path + b" HTTP/1.1\r\nHost: a\r\n" + framing
    if state in ("head", "full"):
        head += fields(SECTION - len(head) - 2 + extra, count)
    head += b"\r\n"
    if state == "head":
        return head
    room = SECTION - 2 + (extra if state == "trailers" else 0)
    return head + b"0\r\n" + fields(room, count) + b"\r\n"


def ask(address, path):
    with socket.create_connection(address, 30) as peer:
        peer.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path)
        with peer.makefile("rb") as reader:
            data = reader.read()
    if not data.startswith(b"HTTP/1.1 200"):
        raise RuntimeError(data[:100])
    return int(data.rpartition(b"\r\n\r\n")[2])


def greet(peer):
    peer.sendall(b"GET /entered HTTP/1.1\r\nHost: a\r\n\r\n")
    if not (reply := peer.recv(4096)).startswith(b"HTTP/1.1 200"):
        raise RuntimeError(reply[:100])


# Finish one large response and leave the connection open.
def download(peer):
    peer.sendall(b"GET /large HTTP/1.1\r\nHost: a\r\n\r\n")
    data = b""
    while b"\r\n\r\n" not in data:
        data += peer.recv(65536)
    left = LARGE - len(data.partition(b"\r\n\r\n")[2])
    while left:
        left -= len(peer.recv(min(left, 65536)))


# One upload at a time, so the budget never holds more than one body.
def upload(peer):
    peer.sendall(b"POST /upload HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n" % BODY + bytes(BODY))
    reply = peer.recv(65536)
    if not reply.endswith(b"\r\n\r\n%d" % BODY):
        raise RuntimeError(reply[:200])


# One byte more must be refused, or the state is not at its limit.
def boundary(address, state, shape):
    with socket.create_connection(address, 30) as peer:
        peer.sendall(request(state, shape, 1))
        status = peer.recv(12)
    if status not in (b"HTTP/1.1 431", b"HTTP/1.1 400"):
        raise RuntimeError(f"{state} accepted one byte too many: {status}")


def measure(name, state, shape, count):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        address = probe.getsockname()
    # Two spare slots answer the driver while the others are held.
    child = subprocess.Popen([*SERVERS[name], str(address[1]), str(count + 2),
                              str(BODY if state == "uploaded" else 1)])
    peers = []
    try:
        for _ in range(500):
            try:
                ask(address, b"/entered")
                break
            except ConnectionError:
                time.sleep(.01)
        if state in ("head", "trailers"):
            boundary(address, state, shape)
        for _ in range(count):
            peer = socket.create_connection(address, 30)
            peers.append(peer)
            # A reply shows that a worker holds this connection. Without one
            # it could still be waiting in the accept queue.
            if state in QUIET:
                greet(peer)
            if state == "downloaded":
                download(peer)
            elif state == "uploaded":
                upload(peer)
            elif state not in QUIET:
                peer.sendall(request(state, shape))
        limit = time.monotonic() + 60
        while state not in QUIET and (entered := ask(address, b"/entered")) != count:
            if time.monotonic() > limit:
                raise RuntimeError(f"{entered} of {count} exchanges held")
            time.sleep(.02)
        time.sleep(.3)
        row = {"server": name, "state": state, "shape": shape, "connections": count,
               "rss_kib": memory(child.pid, "status", "VmRSS"), "peak_kib": memory(child.pid, "status", "VmHWM")}
        if name == "C#":
            row["heap_bytes"] = ask(address, b"/collect")
            row["collected_rss_kib"] = memory(child.pid, "status", "VmRSS")
        return row
    finally:
        for peer in peers:
            peer.close()
        child.kill()
        child.wait()


def report(rows):
    print("| Server | State | Fields | RSS per connection | After a forced collection | Live heap |")
    print("| --- | --- | --- | ---: | ---: | ---: |")
    low, high = COUNTS

    def slope(group, column, unit):
        if not group[0].get(column):
            return "n/a"
        middle = {n: statistics.median(int(row[column]) for row in group if int(row["connections"]) == n) for n in COUNTS}
        return f"{(middle[high] - middle[low]) * unit / (high - low) / 1024:.1f} KiB"

    keys = dict.fromkeys((row["server"], row["state"], row["shape"]) for row in rows)
    for key in keys:
        group = [row for row in rows if (row["server"], row["state"], row["shape"]) == key]
        print("|", " | ".join([*key, slope(group, "rss_kib", 1024), slope(group, "collected_rss_kib", 1024),
                               slope(group, "heap_bytes", 1)]), "|")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", nargs="+", default=list(SERVERS), choices=SERVERS)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--csv", default=str(HERE / "results.csv"))
    parser.add_argument("--report")
    args = parser.parse_args()
    if args.report:
        with open(args.report, newline="") as file:
            report(list(csv.DictReader(file)))
        sys.exit()
    resource.setrlimit(resource.RLIMIT_NOFILE, (4096, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
    rows = []
    for _ in range(args.trials):
        for name in args.servers:
            for state in STATES:
                for shape in ("-",) if state in QUIET else SHAPES:
                    rows += [measure(name, state, shape, count) for count in COUNTS]
    with open(args.csv, "w", newline="") as file:
        writer = csv.DictWriter(file, ["server", "state", "shape", "connections", "rss_kib", "peak_kib",
                                       "heap_bytes", "collected_rss_kib"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report(rows)
