"""Repeat the native comparison with and without an in-flight memory sampler."""
import argparse
from contextlib import contextmanager, nullcontext
from pathlib import Path
from time import monotonic

from ..burst.measure import WORK, Tiny, compare
from ..burst.observer import Observe


class Echo(Tiny):
    """Keep the one-byte chunked uploads. Replace the download with a second echo."""

    async def client(self, peer, index):
        marker = b"?%d" % index
        start = monotonic()
        await peer.get(b"/echo" + marker, marker)
        self.small.append(monotonic() - start)
        await peer.get(b"/echo" + marker + b"-2", marker + b"-2")
        self.completed.append(2)
        self.served += 2


CASES = dict(WORK, echo=(Echo, *WORK["tiny"][1:]))
ORDERS = {"sampled": ("baseline", "first", "first", "baseline"),
          "plain": ("first", "baseline", "baseline", "first")}


def scheduler():
    cpu, queued, _ = map(int, Path("/proc/thread-self/schedstat").read_text().split())
    return cpu, queued


class ClientClock:
    def __init__(self, sampled):
        self.rows = []
        self.memory = Observe() if sampled else None

    @contextmanager
    def __call__(self, pid, period, traffic):
        with self.memory(pid, period, traffic) if self.memory else nullcontext():
            cpu, queued = scheduler()
            yield
            end_cpu, end_queued = scheduler()
        row = self.memory.rows[period] if self.memory else {"period": period}
        self.rows.append(dict(row, driver_ns=end_cpu - cpu, queued_ns=end_queued - queued))


def main(baseline, first, folder):
    folder.mkdir()
    failed = False
    for mode, order in ORDERS.items():
        result = compare({"baseline": baseline, "first": first}, folder / mode,
                         order=order, observe=lambda: ClientClock(mode == "sampled"), work=CASES)
        failed |= bool(result)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("first", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.first, args.folder))
