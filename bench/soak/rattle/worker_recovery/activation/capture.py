"""Compare unmodified and gated listeners, then run a separate blocking handler control."""
import argparse
from contextlib import ExitStack, redirect_stdout
import json
from pathlib import Path
import select
import socket
import subprocess
import sys
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from conformance.run import child, equal, fields, HOST, line, read_exact, TIMEOUT
from ..cold_get.capture import collect, WORK
from ..report import require
from ..room.eight.refund.parked.capture import connect, pins

ARMS = ("ordinary", "idle")


def order(reverse):
    pairs = [(work, arm) for i, work in enumerate(WORK)
             for arm in (ARMS if i % 2 == 0 else ARMS[::-1])]
    return pairs[::-1] if reverse else pairs


def held(app, workers):
    """The barrier exists only in a separate process. No change to the timed handler."""
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    cmd = [str(app.resolve()), str(port), str(workers), str(run.BUDGET)]
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peers = [connect(stack, port, proc) for _ in range(workers)]
            leaders = []
            for wave in range(2):
                markers = [b"/hold?%d-%d" % (wave, i) for i in range(workers)]
                for i, (sock, _) in enumerate(peers):
                    if workers > 1 and i == workers - 1:
                        quiet = select.select([s for s, _ in peers[:-1]], [], [], .05)[0]
                        require(not quiet, "early release")
                    sock.sendall(b"GET " + markers[i] + b" HTTP/1.1\r\nHost: a\r\n\r\n")
                last = []
                for i, (_, reader) in enumerate(peers):
                    equal(line(reader)[:13], b"HTTP/1.1 200 ", "held status")
                    headers = fields(reader)
                    equal(headers.get(b"transfer-encoding"), None, "held coding")
                    equal(headers[b"content-length"], [str(4 + len(markers[i])).encode()], "held length")
                    role = read_exact(reader, 4)
                    require(role in (b"wait", b"last"), "bad role")
                    equal(read_exact(reader, len(markers[i])), markers[i], "wrong marker")
                    if role == b"last":
                        last.append(i)
                require(len(last) == 1, "missing or duplicated leader")
                leaders.extend(last)
            for sock, reader in peers:
                sock.shutdown(socket.SHUT_WR)
                equal(reader.read(1), b"", "unexpected successor")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    return leaders


def capture(apps, reverse):
    binaries = dict(zip((*ARMS, "hold"), apps, strict=True))
    hashes = {k: pins("Rattle", v)[0] for k, v in binaries.items()}
    require(len(set(hashes.values())) == 3, "three distinct binaries")
    for arm in ARMS:
        with patch.dict(run.SERVERS, Rattle=[str(binaries[arm].resolve())]), redirect_stdout(sys.stderr):
            routes.main()
    leaders = [held(binaries["hold"], n) for n in (1, 64)]
    print(json.dumps(dict(hashes=hashes, leaders=leaders, reverse=reverse)), flush=True)
    failed = False
    for start, (work, arm) in enumerate(order(reverse)):
        with patch.dict(run.SERVERS, Rattle=[str(binaries[arm].resolve())]):
            require(run.require_native() == hashes[arm], "changed build")
            record = collect(start, work, hashes[arm])
            require(run.require_native() == hashes[arm], "changed build")
        for row in (record["attempt"], *record["samples"]):
            row["build"] = arm
        print(json.dumps(record, separators=(",", ":")), flush=True)
        failed |= bool(record["reasons"] or record["attempt"]["over_peak"])
    require(hashes == {k: pins("Rattle", v)[0] for k, v in binaries.items()}, "changed builds")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*ARMS, "hold"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture((args.ordinary, args.idle, args.hold), args.reverse))
