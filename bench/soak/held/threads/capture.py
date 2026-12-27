"""Bracket the existing quiet thread count on the .NET 11 public adapter."""
import argparse
from contextlib import ExitStack
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.csharp.cpu.threads import GROUPS, snapshot
from .. import capture as held

# Balance framing order across pairs of fresh processes.
ORDER = ("fixed", "chunks", "chunks", "fixed") * 2
BATCHES = 2
FILES = (*held.FILES, "tasks")
ROLES = ("main", "pool", "sockets", "jit", "gc", "runtime", "unknown")


def role(leader, name):
    if leader:
        return "main"
    return GROUPS.get(name.decode("ascii", "replace"),
                      "runtime" if name.startswith(b".NET ") else "unknown")


def scan(pid):
    # Discard CPU counters, which can change even for a stable task set.
    return {key: name for key, (name, _) in snapshot([pid]).items()}


class Census:
    def __init__(self, start):
        self.start = start
        self.rows = []
        self.ids = {}
        self.period = 0
        self.holding = held.run.holding
        self.quiet = held.run.quiet

    def bracket(self, pid):
        begin = monotonic_ns()
        before = scan(pid)
        observed = self.holding(pid)
        after = scan(pid)
        stable = len(before) == observed["threads"] and before == after
        self.last = (before, after)
        self.polls += 1
        return dict(**observed, scan_begin=begin, scan_end=monotonic_ns(),
                    polls=self.polls, stable_scan=int(stable))

    def sample(self, pid, port, first):
        self.polls = 0
        result = self.quiet(pid, port, first)
        # Only the last poll is used by run.quiet. Never log OS IDs or names.
        for side, tasks in enumerate(self.last):
            for identity, name in sorted(tasks.items()):
                key = self.ids.setdefault(identity, len(self.ids))
                label = role(identity[1] == pid, name)
                self.rows.append(dict(start=self.start, period=self.period, side=side,
                                      task=key, role=ROLES.index(label)))
        self.period += 1
        return result


def capture(folder):
    pin = held.digest("C#")
    held.measure.payloads()
    held.measure.payloads(1)
    folder.mkdir()
    status = 0
    with ExitStack() as stack:
        files = {k: held.recorder(stack.enter_context((folder / f"{k}.csv").open("x"))) for k in FILES}
        for start, work in enumerate(ORDER):
            census = Census(start)
            periods = []

            def record(row):
                periods.append(row)
                files["periods"](row)

            with (patch.object(held.run, "holding", census.bracket),
                  patch.object(held.run, "quiet", census.sample)):
                status |= held.trial(dict(files, periods=record), start, "C#", work, pin, batches=BATCHES)
            for row in census.rows:
                files["tasks"](row)
            # The ordinary six-period test compares two maxima. Keep the
            # original three-period checks and the cold baseline as well.
            rss = [r["quiet_kib"] for r in periods]
            held.require(len(rss) == 6, "incomplete periods")
            for batch in (rss, rss[:3], rss[3:]):
                status |= int(max(batch[1:]) > batch[0] * held.run.GROWTH)
            status |= int(any(not r["stable_scan"] for r in periods))
    (folder / "status").write_text(f"{status}\n")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    raise SystemExit(capture(parser.parse_args().folder))
