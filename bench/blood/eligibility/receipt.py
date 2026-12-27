"""Keep the failed 70 ms schedule and bracket packet times on separate executions."""
import json
import os
from pathlib import Path
import socket
import struct
import sys
from time import monotonic_ns, sleep
from unittest.mock import patch

from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.capture import (
    STAMP, bracket)
from .capture import failures, require, run, wave

PAUSES = (0, 443, 550, 0)


def measure(root, order, pause):
    ports, samples = [], []

    class Timed(run.Client):
        def __init__(self, port):
            super().__init__(port)
            self.index = len(ports) - 8
            ports.append(self.peer.getsockname()[1])
            if self.index >= 0:
                self.peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)

        def reply(self):
            if self.index < 0 or self.index < len(samples):
                return super().reply()
            require(self.index == len(samples), "out of order read")
            before = monotonic_ns()
            if pause and self.index == 5:
                sleep(pause / 1000)
            resumed = monotonic_ns()
            lo, hi = bracket()
            data, controls, flags, _ = self.peer.recvmsg(1, socket.CMSG_SPACE(16), socket.MSG_PEEK)
            peek = monotonic_ns()
            require(data == b"H" and not flags & socket.MSG_CTRUNC, "missing first byte")
            stamp, = [v for level, kind, v in controls if level == socket.SOL_SOCKET and kind == STAMP]
            sec, ns = struct.unpack("=qq", stamp)
            left, right = bracket()
            wall = sec * 10**9 + ns
            result = super().reply()
            samples.append([before, resumed, wall + min(lo, left), wall + max(hi, right), peek, monotonic_ns()])
            return result

    with patch.object(run, "Client", Timed):
        row = wave(root, (order, 70, 8, False, "age_trace"))
    row.update(pause_ms=pause, samples=samples)
    for event in row["events"]:
        if event[0] == "A":
            event[3] = ports.index(event[3]) if event[3] in ports else -1
    return row


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    failed = False
    for index, ms in enumerate(PAUSES):
        result = measure(Path(sys.argv[1]).resolve(), index, ms)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= bool(failures(result))
    sys.exit(int(failed))
