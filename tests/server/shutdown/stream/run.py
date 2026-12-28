"""Distinguish a late observer from a paused .NET shutdown host on Linux."""
import argparse
import array
import fcntl
import json
from pathlib import Path
import select
import signal
import sys
import termios
import time
from unittest.mock import patch

from tests.server.shutdown.competition import competition, pairs

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "conformance"))
import shutdown

CASE = next(c for c in json.loads(shutdown.CASES.read_text())["cases"]
            if c["id"] == "shutdown.stream.expire")
STOP = "stopped TimedOut 0"


def delayed(command, side):
    """Hold just one side. The portable observer still judges the original limit."""
    send, guard, line = shutdown.signal, shutdown.check_grace, shutdown.control_line
    evidence = {}

    def control(proc, action):
        nonlocal host
        if action == "wait":
            host = proc
            if side == "host":
                proc.send_signal(signal.SIGSTOP)
        send(proc, action)

    def grace(waiting, status, duration, stage="waiting", origin=None, expires=None):
        nonlocal start
        guard(waiting, status, duration, stage, origin, expires)
        if stage != "grace deadline":
            return
        start = origin
        if side == "host":
            # Watch both channels without consuming either. A late read alone
            # cannot establish that the server had yet to close the stream.
            try:
                peers = [*waiting, status]
                timeout = max(0, start + 2.1 - time.monotonic())
                ready, _, _ = select.select(peers, [], [], timeout)
                stamp = time.monotonic()
                if ready or select.select(peers, [], [], 0)[0]:
                    raise ValueError("host control became readable while paused")
                evidence["silent_ms"] = (stamp - start) * 1000
            finally:
                host.send_signal(signal.SIGCONT)

    def read(proc, expected, **kwargs):
        if side == "observer" and expected == STOP:
            # EOF has already been consumed. Check the entire line is queued
            # in the unbuffered pipe, then delay only its consumption.
            size = array.array("i", [0])
            while time.monotonic() < start + 2:
                fcntl.ioctl(proc.stdout, termios.FIONREAD, size, True)
                if size[0] == len(STOP) + 1:
                    evidence["queued_ms"] = (time.monotonic() - start) * 1000
                    break
                time.sleep(.001)
            time.sleep(max(0, start + 2.1 - time.monotonic()))
        return line(proc, expected, **kwargs)

    start = host = None
    with patch.object(shutdown, "signal", control), patch.object(shutdown, "check_grace", grace), \
            patch.object(shutdown, "control_line", read):
        row, = shutdown.observe_cases([CASE], command, 0)
    return dict(row, delayed=side, **evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path, help="Release build of tests/library/csharp/Checks.dll")
    args = parser.parse_args()
    command = ["dotnet", str(args.dll.resolve(strict=True)), "--shutdown"]
    ok = True
    for cpu, pair, busy in pairs(3):
        with competition(busy):
            row, = shutdown.observe_cases([CASE], command, 0)
        print(json.dumps(dict(row, cpu=cpu, pair=pair, competing=busy)), flush=True)
        ok &= row["passed"] and row["restart"] and "streamStop" in row

    for side in ("host", "observer"):
        row = delayed(command, side)
        print(json.dumps(row), flush=True)
        marks = row.get("streamStop", {})
        ok &= not row["passed"] and "allowance of 2000 ms" in row.get("error", "")
        ok &= marks.get("stopped_ms", 0) > 2000
        if side == "host":
            ok &= row.get("silent_ms", 0) > 2000
        else:
            ok &= marks.get("eof_ms", 2000) <= row.get("queued_ms", 2000) < 2000
    raise SystemExit(int(not ok))


if __name__ == "__main__":
    main()
