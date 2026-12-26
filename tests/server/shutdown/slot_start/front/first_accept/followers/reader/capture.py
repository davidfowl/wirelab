"""Add reader-thread schedstat brackets to the same 36 listener processes."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from time import monotonic_ns, thread_time_ns
from types import SimpleNamespace
from unittest.mock import patch

from .... import placement, registration
from ....placement import exchange, response
from ...measure import ORDER
from ..capture import broadcasts
from ..variant import candidate

STAT = Path("/proc/thread-self/schedstat")


def snapshot(thread=False):
    before = monotonic_ns()
    data = STAT.read_bytes()
    extra = (thread_time_ns(),) if thread else ()
    after = monotonic_ns()
    execution, runnable, slices = map(int, data.split())
    return before, after, execution, runnable, slices, *extra


class Sample(list):
    """Keep each pair with the exchange that made it. Warmups are discarded."""

    def __init__(self, values, start, readings):
        super().__init__(values)
        self.clock = [[a - start, b - start, *counts] for a, b, *counts in readings]


def observe(child, arm, queued, phases, *, thread=False):
    # placement.exchange first calls the clock for armed. The next call
    # marks receive. Do no extra I/O between that marker and MSG_WAITALL.
    readings = []
    stamps = []
    receiving = False

    def clock():
        if not readings:
            readings.append(snapshot(thread))
            stamps.append(monotonic_ns())
            return stamps[0]
        stamp = monotonic_ns()
        if receiving and len(readings) == 1:
            # placement.response has just stamped the complete front reply.
            # Sample before Date validation, follower reads and shutdown.
            readings.append(snapshot(thread))
            stamps.append(stamp)
        return stamp

    def read(peer):
        nonlocal receiving
        receiving = True
        return response(peer)

    with (patch.object(placement, "monotonic_ns", clock),
          patch.object(placement, "response", read)):
        values = exchange(child, arm, queued, phases)
    # Verify the hooks still point at the original timestamps. Keep raw
    # counters even if a delta exceeds the elapsed time between reads.
    armed, reply = stamps
    start = armed - values[len(placement.COLUMNS) + placement.BRACKETS.index("armed")]
    if reply - values[placement.COLUMNS.index("reply")] != start:
        raise ValueError("reader hooks disagree on listener start")
    return Sample(values, start, readings)


def encode(row, **options):
    return json.dumps(dict(row, readerClock=[s.clock for s in row["samples"]]), **options)


@contextmanager
def instrument(thread=False):
    def measured(*args):
        return observe(*args, thread=thread)

    # Only placement.measure's output needs the extra column. Keep its
    # subprocess protocol, warmups, measured loops and affinity unchanged.
    codec = SimpleNamespace(loads=json.loads, dumps=encode)
    with patch.object(placement, "exchange", measured), patch.object(placement, "json", codec):
        yield


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", action="store_true", help="also sample the direct thread CPU clock")
    args = parser.parse_args()
    with candidate(), patch.object(registration, "counters", broadcasts), instrument(args.thread):
        placement.capture(ORDER, True, registration=True)
