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
from .replay import check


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

    def receive(proc, expected, **kwargs):
        line = control(proc, expected, **kwargs)
        if start is not None:
            lines.append([line.decode("ascii"), monotonic_ns()])
        return line

    with (TemporaryFile(mode="w+") as log,
          patch.object(shutdown, "child", partial(shutdown.child, stderr=log)),
          patch.object(shutdown, "signal", send), patch.object(shutdown, "control_line", receive),
          patch.object(shutdown, "read_writer", read)):
        failure = None
        try:
            verdict = shutdown.schedule(["dotnet", str(app), hold], "mixed", True, resume=[2, 3])
        except shutdown.WriterMismatch as error:
            # Keep the clocks for a mismatch at either writer. check decides
            # which one a control was supposed to produce.
            failure = error
            verdict = dict(error=str(error))
        try:
            log.seek(0)
            header, *writers = log.read().splitlines()
            if len(writers) != 3:
                raise ValueError("incomplete writer trace")
            clock = record(header, "clock", ("frequency", "arm", "armed", "callback"))
            stamps = [record(line, "writer", ("transport", "sent", "returning", "cancelled",
                                              "observed", "written", "printing", "printed"))
                      for line in writers]
        except (OSError, ValueError):
            # The host may be killed before its diagnostic dump completes.
            if failure is not None:
                raise failure from None
            raise
    extra = {"observation": failure.observation} if failure is not None else {}
    return dict(hold=hold, start=start, clock=clock, writers=stamps, reads=reads, lines=lines, verdict=verdict, **extra)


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
