"""Compare short windows on one Blood process, including a same-code control."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess

from comparison.boundary.run import TIMEOUT, read_head
from tests.interop import server
from tests.library.consumers import request
from ...run import digest, measure
from ..run import CASES, PATH, PORT, host, payload

# A, C and D all copy inside the lock. Only B copies after release.
# Each label occupies every position once over four launches per load.
ORDERS = ("ABBACDDC", "DCCDBAAB", "BAABDCCD", "CDDCABBA")
SIZE, CONNECTIONS, _, _ = CASES["64 KiB"]
WARMUP, COUNT = 1000, 5000


def schedule():
    for i, order in enumerate(ORDERS):
        for senders in ((1, 4) if i % 2 == 0 else (4, 1)):
            yield order, senders


def counters():
    # Only read or clear the counters after all the responses have arrived.
    with socket.create_connection(("127.0.0.1", PORT), TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", PATH.encode() + b"?T", b"Connection: close\r\n"))
        fields = read_head(reader, 200)
        body = reader.read()
        if fields.get_all("Content-Length") != [str(len(body))]:
            raise ValueError("expected fixed-length statistics")
        return body


def window(proc, args, senders, label):
    params = (PORT, PATH + "?" + label, SIZE, CONNECTIONS, senders, WARMUP, COUNT)
    with subprocess.Popen(["taskset", "-c", "2,3", args.load, *map(str, params)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        try:
            row = measure(proc, client, [proc.pid], None)
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()
    if proc.poll() is not None or row["requests"] != COUNT:
        raise ValueError("incomplete window")
    if args.observed:
        calls, outside, enter, inner, finish = map(int, counters().split())
        if calls != WARMUP + COUNT or outside != (calls if label == "B" else 0):
            raise ValueError("handler dispatch mismatch")
        return dict(calls=calls, outside=outside, enter_ns=enter, inner_ns=inner, finish_ns=finish)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reply", type=Path, required=True)
    parser.add_argument("--load", type=Path, required=True)
    parser.add_argument("--observed", action="store_true")
    args = parser.parse_args()
    if not __debug__ or any(k.startswith("CPUPROFILE") or k == "LD_PRELOAD" for k in os.environ):
        parser.error("run with checks enabled and without profiler overrides")
    os.sched_setaffinity(0, {4})
    print(json.dumps(dict(load=digest(args.load), reply=digest(args.reply), observed=args.observed)), flush=True)
    for order, senders in schedule():
        cmd = host(args, "alternate", SIZE, CONNECTIONS)
        with server(["taskset", "-c", "0,1", *cmd], PORT) as proc:
            if counters() != (b"0 0 0 0 0" if args.observed else payload(SIZE)):
                raise ValueError("wrong benchmark build")
            for label in order:
                row = window(proc, args, senders, label)
                print(json.dumps(dict(order=order, senders=senders, label=label, **row)), flush=True)


if __name__ == "__main__":
    main()
