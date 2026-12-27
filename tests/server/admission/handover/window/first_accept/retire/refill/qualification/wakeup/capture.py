"""Vary arrival time. Trace first-byte delivery separately from client verification."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
from unittest.mock import patch

from ..poll.capture import child, run, WINDOW, require

STAMP = getattr(socket, "SO_TIMESTAMPNS", 35)


def schedule(reverse):
    rows = [(name + suffix, phase, False)
            for phase in (0, 20, 40, 60, 80)
            for suffix in ("", "_trace")
            for name in ("fresh", "wake")]
    rows.append(("wake_trace", 40, True))
    return rows[::-1] if reverse else rows


def bracket():
    start = time.monotonic_ns()
    wall = time.time_ns()
    return start - wall, time.monotonic_ns() - wall


def measure(folder, name, phase, paused):
    peers, samples = [], {}
    sleeps = 0

    def sleep(seconds):
        nonlocal sleeps
        if seconds == run.SETTLE:
            sleeps += 1
            if sleeps == 2:
                seconds += phase / 1000
        time.sleep(seconds)

    class Timed(run.Client):
        def __init__(self, port):
            super().__init__(port)
            self.number = len(peers) - 8
            peers.append(self)
            if self.number >= 0:
                self.peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)

        def reply(self):
            i = self.number
            if i < 0 or i in samples:
                return super().reply()
            lo, hi = bracket()
            data, ancillary, flags, _ = self.peer.recvmsg(1, socket.CMSG_SPACE(16), socket.MSG_PEEK)
            peek = time.monotonic_ns()
            require(data == b"H" and not flags & socket.MSG_CTRUNC, "missing first byte")
            stamp, = [value for level, kind, value in ancillary if level == socket.SOL_SOCKET and kind == STAMP]
            sec, ns = struct.unpack("=qq", stamp)
            left, right = bracket()
            wall = sec * 10**9 + ns
            result = super().reply()
            verified = time.monotonic_ns()
            samples[i] = [wall + min(lo, left), wall + max(hi, right), peek, verified]
            if paused and len(samples) == 8:
                time.sleep(1.05)
            return result

    output = StringIO()
    client = Timed if name.endswith("_trace") else run.Client
    with patch.object(run, "sleep", sleep), patch.object(run, "Client", client), redirect_stdout(output):
        child(folder, name)
    row = json.loads(output.getvalue())
    row.update(phase=phase, paused=paused, kernel=[samples[i] for i in sorted(samples)])
    print(json.dumps(row))


def collect(folder, point):
    result = subprocess.check_output([sys.executable, "-B", "-m", __spec__.name, folder,
                                      "--child", json.dumps(point)], text=True)
    *lines, last = result.splitlines()
    row = json.loads(last)
    ports = row.pop("ports")
    row["events"] = []
    for line in lines:
        tag, *values = line.split()
        fields = list(map(int, values))
        if tag == "A":
            port = fields[2]
            fields[2] = ports.index(port) if port in ports else -1
        row["events"].append([tag, *fields])
    return row


def series(folder, reverse):
    failed = False
    for point in schedule(reverse):
        row = collect(folder, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                   or any(end - start >= WINDOW for start, _, end in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0,1 with assertions")
    folder = Path(sys.argv[1]).resolve()
    if sys.argv[2] == "--child":
        measure(folder, *json.loads(sys.argv[3]))
    else:
        require(sys.argv[2] in ("first", "reverse"), "unknown order")
        sys.exit(series(folder, sys.argv[2] == "reverse"))
