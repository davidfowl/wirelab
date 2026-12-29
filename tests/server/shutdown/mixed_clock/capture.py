"""Retain the portable verdict and, after the #235 mismatch, drain the reports."""
import argparse
from contextlib import ExitStack, contextmanager
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import time
from time import monotonic_ns
from unittest.mock import patch

from tests.server.shutdown.competition import competition, pairs
from tests.server.shutdown.writer import LATE as LATE_STOP, record, shutdown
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

    read1 = read


LATE = "readable peers did not finish during grace"


def drain_reports(proc, lines, deadline, receive):
    """Keep peers paused. Read at most three writer reports and one stop after draining."""
    while len(lines) < 5 and time.monotonic() < deadline:
        try:
            if receive(proc, "remaining reports", deadline=deadline).startswith(b"stopped "):
                break
        except (ValueError, OSError):
            break


def trial(app, hold):
    reads, lines = {}, []
    signal, control, read_writer = shutdown.signal, shutdown.control_line, shutdown.read_writer
    start = host = deadline = None

    def send(proc, command):
        nonlocal start, host
        if command == "stop" and start is None:
            host = proc
            start = monotonic_ns()
        return signal(proc, command)

    def read(reader, writer, expire, sent, grace, draining):
        nonlocal deadline
        deadline = sent + grace / 1000 + shutdown.STOP_SLACK
        events = reads[str(writer)] = dict(resume=monotonic_ns())
        try:
            result = read_writer(Progress(reader, events), writer, expire, sent, grace, draining)
        except shutdown.ShortWrite as error:
            events["bytes"] = error.count
            raise
        events["bytes"] = result[0]
        return result

    def receive(proc, expected, **kwargs):
        line = control(proc, expected, **kwargs)
        if start is not None:
            lines.append([line.decode("ascii"), monotonic_ns()])
        return line

    @contextmanager
    def keep_peers():
        # The portable driver unwinds the sockets before it kills the child.
        # Collect the stop dump before either action can change the outcome.
        with ExitStack() as peers:
            try:
                yield peers
            except (shutdown.ShortWrite, TimeoutError) as error:
                if isinstance(error, shutdown.ShortWrite) or str(error) == LATE:
                    drain_reports(host, lines, deadline, receive)
                raise

    with (TemporaryFile(mode="w+") as log,
          patch.object(shutdown, "ExitStack", keep_peers),
          patch.object(shutdown, "child", partial(shutdown.child, stderr=log)),
          patch.object(shutdown, "signal", send), patch.object(shutdown, "control_line", receive),
          patch.object(shutdown, "read_writer", read)):
        failure = None
        try:
            verdict = shutdown.schedule(["dotnet", str(app), hold], "mixed", True, resume=[2, 3])
        except (shutdown.WriterMismatch, shutdown.ShortWrite, TimeoutError) as error:
            # The elapsed-stop check fires after all reports and the paused
            # reader. Keep the complete dump without crediting a restart.
            late_stop = isinstance(error, TimeoutError) and str(error).startswith(LATE_STOP)
            if isinstance(error, TimeoutError) and str(error) != LATE and not late_stop:
                raise
            # A diagnostic is never a replacement verdict.
            failure = error
            verdict = dict(error=str(error))
            if late_stop:
                verdict["type"] = "TimeoutError"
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
    extra = {"observation": failure.observation} if hasattr(failure, "observation") else {}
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
