"""Delay opposite ends of two known requests in a separate control process."""
import os
from pathlib import Path
import sys

from .capture import trial
from .client import build_client, client_source
from .report import measured


def control():
    source = client_source()
    # join sorts peers by port. During the final sweep each peer is used
    # exactly once, independent of the order in which senders pop sockets.
    for old, new in (
        ("for range peers {\n\t\tc := dial(port)", "low, high := 65536, 0\n\tfor range peers {\n\t\tc := dial(port)\n"
         "\t\tp := c.peer.LocalAddr().(*net.TCPAddr).Port\n\t\tlow, high = min(low, p), max(high, p)"),
        ("buffer []byte) (bool", "buffer []byte, pause bool) (bool"),
        ("sent := time.Now()", "sent := time.Now()\n\tif pause { time.Sleep(25 * time.Millisecond) }"),
        ("want, buffers[i][:])", "want, buffers[i][:], phase == 2 && s.port == low)\n"
         "\t\t\t\t\tif phase == 2 && s.port == high { time.Sleep(25 * time.Millisecond) }"),
    ):
        if source.count(old) != 1:
            raise ValueError("check client before placing delays")
        source = source.replace(old, new)
    return source


def check(work):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4:
        raise ValueError("requires four CPUs")
    build_client(work, control())
    peers = trial(work, "stock", cpus)
    _, width = measured(peers, split=True)
    before = peers[0][-1][-1]
    _, _, exchange, head, reply, _, gap = peers[-1][-1]
    after = exchange - head - reply - gap - width
    print(f"Lower bounds in ms, before read {before/1e6:.3f}, after submission {after/1e6:.3f}")
    if min(before, after) < 20_000_000:
        raise ValueError("did not locate both 25 ms delays within 5 ms")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
