"""Keep the same eight progress probes and two-second callback window on errors."""
import argparse
from contextlib import ExitStack
import csv
from itertools import product
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from bench.csharp.dispatch import PROBE, collect, event
from conformance.run import HOST, TIMEOUT, child, equal, fetch, fixed, reply
from ...dispatch import PEERS, WINDOW_MS
from ...run import setting
from ..pressure.run import PAYLOAD

BUILDS = ("default", "inline", "success", "both")
EXITS = {"close": "TransportFailed", "cancel": "ApplicationFailed"}


def schedule():
    return product(BUILDS, EXITS, ("async", "sync"))


def truncated(peer):
    # RFC 9112 §8. Verify all delivered payload bytes, even though the
    # response ends before its declared length. There is no second status.
    with peer.makefile("rb") as reader:
        reply(reader, {"status": 200, "length": len(PAYLOAD)}, b"")
        count = 0
        while data := reader.read(65536):
            if data != PAYLOAD[count:count + len(data)]:
                raise ValueError("unexpected bytes in partial reply")
            count += len(data)
    if count >= len(PAYLOAD):
        raise ValueError("expected incomplete response")
    return count


def measure(work, build, cause, wait, drain=False):
    folder = work / "probe" if build in ("default", "inline") else work / build / "publish"
    command = ["dotnet", str(folder / "Exits.dll"), cause, wait]
    with setting("default" if build == "default" else "inline"), ExitStack() as stack:
        proc = stack.enter_context(child(command, 0, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0))
        address = HOST, int(event(proc))

        def warm(owner=False):
            peer = stack.enter_context(socket.socket())
            peer.settimeout(TIMEOUT)
            if owner:
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32768)
            peer.connect(address)
            peer.sendall(fetch(b"/probe"))
            with peer.makefile("rb") as reader:
                fixed(reader, b"ok")
            return peer

        owner = warm(True)
        pending = {} if drain else {warm(): bytearray() for _ in range(PEERS)}
        owner.sendall(fetch(b"/pressure", close=True))
        equal(event(proc), "suspended", "pending write")
        if select.select([proc.stdout], [], [], .05)[0]:
            raise ValueError("producer resumed before trigger")
        if cause == "cancel":
            proc.stdin.write(b"cancel\n")
        else:
            owner.close()
        resumed, pool, error = event(proc).split()
        equal(resumed, "resumed", "exception observed")
        if pool not in ("True", "False"):
            raise ValueError("bad worker observation")

        start = time.monotonic()
        if drain:
            proc.stdin.write(b"drain\n")
            equal(event(proc), "draining", "stop pending without settlement")
        else:
            for peer in pending:
                peer.sendall(PROBE)
            sent = time.monotonic()
            deadline = start + WINDOW_MS / 1000
            collect(pending, deadline)
            time.sleep(max(0, deadline - time.monotonic()))
        held = len(pending)
        release = time.monotonic()
        proc.stdin.write(b"release\n")
        collect(pending, release + TIMEOUT)
        equal(len(pending), 0, "other peers recovered")
        recovered = time.monotonic()
        prefix = truncated(owner) if cause == "cancel" else ""
        if not drain:
            with socket.create_connection(address, TIMEOUT) as fresh:
                fresh.sendall(PROBE)
                with fresh.makefile("rb") as reader:
                    fixed(reader, b"ok")
                    equal(reader.read(1), b"", "fresh EOF")
            proc.stdin.write(b"stop\n")
        drained, completed, outcome = event(proc).split()
        equal(drained, "drained", "graceful stop")
        equal(int(completed), 1 if drain else 2 * PEERS + 2, "warmups, other peers and fresh request")
        equal(outcome, EXITS[cause], "single owner failure")
        equal(proc.wait(TIMEOUT), 0, "listener exit")
        row = dict(build=build, cause=cause, wait=wait, error=error, pool=int(pool == "True"),
                   held_us=round((release-start)*1e6), prefix=prefix, completed=completed, outcome=outcome)
        if not drain:
            row.update(probes=PEERS, window_ms=WINDOW_MS, complete=PEERS-held, pending=held,
                       send_us=round((sent-start)*1e6), recovery_us=round((recovered-release)*1e6))
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--drain", action="store_true")
    args = parser.parse_args()
    writer = None
    for key in schedule():
        print(*key, file=sys.stderr, flush=True)
        row = measure(args.work.resolve(), *key, drain=args.drain)
        if writer is None:
            writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
