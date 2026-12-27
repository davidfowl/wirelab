"""Run unchanged §656 schedules. Separately estimate when the first byte reached each client."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import struct
import sys
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from ..announced_turn.capture import STAMP, bracket, listener, require, run
from ..drain_dispatch import capture as serial, writers


def order(reverse):
    cases = (("ack", 0), ("fifo", 0), ("fifo", 15), ("ack", 15))
    return cases[::-1] if reverse else cases


def observed(folder, arm, delay):
    stamps = [None] * 16
    costs = {}
    start = clock = None
    count = 0

    def epoch():
        # The first call in exercise is immediately after owner one's refresh.
        nonlocal start
        t = monotonic_ns()
        if start is None:
            start = t
        return t

    @contextmanager
    def measured(program):
        nonlocal clock
        with listener(program) as (proc, port):
            clock = run.process_clock(proc.pid)
            costs["pss"] = [run.memory(proc.pid, "smaps_rollup", "Pss")]
            yield proc, port
            costs["server_ns"] = clock() - costs["server_ns"]
            costs["client_ns"] = process_time_ns() - costs["client_ns"]
            costs["pss"].append(run.memory(proc.pid, "smaps_rollup", "Pss"))

    class Client(run.Client):
        def __init__(self, port):
            nonlocal count
            if count == 0:
                costs.update(server_ns=clock(), client_ns=process_time_ns())
            super().__init__(port)
            self.index = count
            count += 1
            self.left = 3 if self.index < 8 else 1
            self.peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)

        def reply(self):
            self.left -= 1
            if self.left == 0:
                lo, hi = bracket()
                data, anc, flags, _ = self.peer.recvmsg(1, socket.CMSG_SPACE(16), socket.MSG_PEEK)
                peek = monotonic_ns()
                left, right = bracket()
                require(data == b"H" and not flags & socket.MSG_CTRUNC, "first byte")
                stamp, = [v for level, kind, v in anc if level == socket.SOL_SOCKET and kind == STAMP]
                sec, ns = struct.unpack("=qq", stamp)
                wall = sec*10**9 + ns - start
                stamps[self.index] = [wall + min(lo, left), wall + max(hi, right), peek - start]
            return super().reply()

    with (patch.object(writers, "listener", measured), patch.object(writers, "now", epoch),
          patch.object(run, "Client", Client)):
        row = writers.trial(folder, arm, delay)
    require(count == 16 and None not in stamps, "missing receipt")
    return dict(row, stamps=stamps, **costs)


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0,1 with assertions")
    name = mode.removesuffix("_reverse")
    if name in ("plain", "clock"):
        trial = writers.trial if name == "plain" else observed
        failed = False
        for arm, delay in order(name != mode):
            row = trial(folder, arm, delay)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= not writers.check(row)
        return int(failed)
    with patch.object(serial, "ARM", "fifo"):
        return serial.capture(folder, mode)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
