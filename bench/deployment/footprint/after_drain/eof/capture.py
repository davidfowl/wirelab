"""Exercise reuse and both orders of TCP half-close before counting turnover."""
import errno
import json
import os
from pathlib import Path
import socket
import sys
from unittest.mock import patch

from comparison.boundary.run import receive
from ...budget26.factors.capacity.capture import placement
from ...budget26.factors.run import GROUPS, PAYLOAD, PEERS, WAVES, base, pace, retained, require

ARMS = ("stock", "skip", "mutant")
LATE = b"last bytes"
MARKS = {"1": "ready", "2": "eof", "3": "fin", "4": "skip", "5": "drain"}


def pins(root):
    paths = ["client"] + [f"{arm}/{file}" for arm in ARMS for file in ("Http11.dll", "Store.dll")]
    return {p: base.digest(root / p) for p in paths}


def read(proc):
    proc.stdin.write("drains\n")
    proc.stdin.flush()
    return list(map(int, base.run.line(proc).split()))


def delta(before, after):
    return dict(zip(("skipped", "drained", "setup", "discarded", "confirmed"),
                    (b - a for a, b in zip(before[:-1], after[:-1], strict=True)), strict=True))


def exchange(client_first, arm):
    start = b"GET /stored-body HTTP/1.1\r\nHost: localhost\r\n"
    with socket.create_connection(("127.0.0.1", base.PORT), timeout=10) as peer, peer.makefile("rb") as reader:
        peer.sendall(start + b"\r\n")
        receive(reader, 200, PAYLOAD)
        peer.sendall(start + (b"\r\n" if client_first else b"Connection: close\r\n\r\n"))
        receive(reader, 200, PAYLOAD)
        if client_first:
            peer.shutdown(socket.SHUT_WR)
        require(reader.read(1) == b"", "server FIN")
        if not client_first:
            # TCP still permits this direction after the server's FIN.
            try:
                peer.sendall(LATE)
                peer.shutdown(socket.SHUT_WR)
            except OSError as exc:
                if arm != "mutant" or exc.errno not in (errno.EPIPE, errno.ECONNRESET, errno.ENOTCONN):
                    raise


def plain(root):
    cmd = ["dotnet", root / "ordinary/Store.dll", str(base.PORT), "16"]
    with base.port_lock(base.PORT), base.run.child(cmd) as proc:
        base.run.ready(proc)
        ids = base.identity(proc.pid)
        base.store(base.PORT, PAYLOAD)
        for _ in range(16):
            exchange(True, "plain")
            exchange(False, "plain")
        retained.drained(ids)
        require(proc.poll() is None and base.identity(proc.pid) == ids, "listener identity")
    print("64 GETs with reuse, both FIN orders and drain")


def half_close(proc, ids, client_first, arm):
    before = read(proc)
    exchange(client_first, arm)
    retained.drained(ids)
    after = read(proc)
    return dict(**delta(before, after), marks=[MARKS[d] for d in str(after[-1])])


def launch(root, arm):
    cmd = ["dotnet", root / arm / "Store.dll", str(base.PORT), "1024"]
    with base.port_lock(base.PORT), base.run.child(cmd) as proc:
        base.run.ready(proc)
        ids = base.identity(proc.pid)
        base.store(base.PORT, PAYLOAD)
        retained.drained(ids)
        half = {name: half_close(proc, ids, first, arm)
                for name, first in (("client", True), ("server", False))}
        groups = []
        if arm != "mutant":
            def point(*, empty=False):
                peers = retained.drained(ids) if empty else base.connected(ids)
                require(peers == (0 if empty else PEERS), "peer census")
                return read(proc)

            for _ in range(GROUPS):
                row = retained.cycle(root, proc, ids, point, PEERS, False, False)
                require(row["warm"] == row["end"], "cleanup while serving")
                groups.append(dict(**delta(row["end"], row["drained"]),
                                   checked=row["checked"], final=row["final_checked"]))
        return dict(arm=arm, half=half, groups=groups)


def capture(root, output):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1, 2}
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "3", "server CPU set")
    original = pins(root)
    with (output.open("x") as log, placement("both"), patch.object(retained, "WAVES", WAVES),
          patch.object(pace.clocks, "WAVES", WAVES)):
        print(json.dumps(original), file=log, flush=True)
        for arm in ARMS:
            print(arm, flush=True)
            print(json.dumps(launch(root, arm)), file=log, flush=True)
    require(pins(root) == original, "builds changed")


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    require(__debug__, "enable response checks")
    if sys.argv[2] == "--plain":
        plain(root)
    else:
        capture(root, Path(sys.argv[2]))
