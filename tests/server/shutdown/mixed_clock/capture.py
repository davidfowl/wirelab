"""Retain the portable verdict and, after the #235 mismatch, drain the reports."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic_ns
from unittest.mock import patch

from tests.server.shutdown.competition import competition, pairs
from tests.server.shutdown.writer import record, shutdown
from .probe import build
from .replay import MISMATCH, check


class Progress:
    def __init__(self, reader, events):
        self.reader = reader
        self.events = events

    def read(self, size):
        data = self.reader.read(size)
        now = monotonic_ns()
        if data:
            self.events.setdefault("first", now)
            self.events["last"] = now
        else:
            self.events["eof"] = now
        return data


def trial(app, hold):
    reads, lines = {}, []
    signal, control, read_writer = shutdown.signal, shutdown.control_line, shutdown.read_writer
    original_observe = shutdown.observe
    start = None

    def send(proc, command):
        nonlocal start
        if command == "stop" and start is None:
            start = monotonic_ns()
        return signal(proc, command)

    def read(reader, writer, *args):
        events = reads[str(writer)] = dict(resume=monotonic_ns())
        result = read_writer(Progress(reader, events), writer, *args)
        events["bytes"] = result[0]
        return result

    def receive(proc, expected):
        line = control(proc, expected)
        if start is not None:
            lines.append([line.decode("ascii"), monotonic_ns()])
        return line

    def observe(proc, expected):
        try:
            original_observe(proc, expected)
        except ValueError:
            # The portable child context kills the adapter on error. Once the
            # comparison has failed, collect the two other statuses and stop
            # before unwinding. Never retry the comparison or resume reader 3.
            if expected == "written 2" and lines and lines[-1][0] == "interrupted 3":
                for _ in range(3):
                    receive(proc, "remaining writer or stop")
            raise

    with (TemporaryFile(mode="w+") as log,
          patch.object(shutdown, "child", partial(shutdown.child, stderr=log)),
          patch.object(shutdown, "signal", send), patch.object(shutdown, "control_line", receive),
          patch.object(shutdown, "observe", observe), patch.object(shutdown, "read_writer", read)):
        try:
            verdict = shutdown.schedule(["dotnet", str(app), hold], "mixed", True, resume=[2, 3])
        except ValueError as error:
            if str(error) != MISMATCH:
                raise
            verdict = dict(error=str(error))
        log.seek(0)
        header, *writers = log.read().splitlines()
    clock = record(header, "clock", ("frequency", "arm", "armed", "callback"))
    stamps = [record(line, "writer", ("transport", "sent", "returning", "cancelled",
                                     "observed", "written", "printing", "printed"))
              for line in writers]
    return dict(hold=hold, start=start, clock=clock, writers=stamps, reads=reads, lines=lines, verdict=verdict)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=3)
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("need at least one pair")
    with TemporaryDirectory() as work:
        app = build(Path(work))
        for cpu, pair, busy in pairs(args.pairs):
            with competition(busy):
                for hold in ("none", "report", "check"):
                    row = trial(app, hold)
                    print(json.dumps(dict(cpu=cpu, pair=pair, busy=busy, **row)), flush=True)
                    check(row)


if __name__ == "__main__":
    main()
