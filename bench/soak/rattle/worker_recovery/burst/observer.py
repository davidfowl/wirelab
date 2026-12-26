"""Sample Linux process memory during a burst. Retain one numeric row per period."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from time import monotonic_ns, thread_time_ns

INTERVAL = .010


def _read(path, *fields):
    values = {}
    with path.open("rb") as stream:
        for line in stream:
            name, _, value = line.partition(b":")
            if name in fields:
                parts = value.split()
                if len(parts) != 2 or not parts[0].isdigit() or parts[1] != b"kB":
                    raise ValueError("invalid memory observation")
                values[name] = int(parts[0])
    if len(values) != len(fields):
        raise ValueError("missing memory observation")
    return tuple(values[name] for name in fields)


def _sample(pid, period, ready, stop):
    proc = Path("/proc") / str(pid)
    cpu = thread_time_ns()
    start = monotonic_ns()
    row = dict(period=period, samples=0, rss_kib=0, hwm_kib=0, rollup_kib=0,
               virtual_kib=0, rss_ns=0, rollup_ns=0, gap_ns=0)
    # These reads are sequential. Timestamp each at completion, retaining
    # the first occurrence of each peak and the worst gap on either clock.
    last_rss = last_rollup = 0
    final = False
    while True:
        rss, hwm, size = _read(proc / "status", b"VmRSS", b"VmHWM", b"VmSize")
        rss_at = monotonic_ns() - start
        rollup, = _read(proc / "smaps_rollup", b"Rss")
        rollup_at = monotonic_ns() - start
        if rss > row["rss_kib"]:
            row.update(rss_kib=rss, rss_ns=rss_at)
        if rollup > row["rollup_kib"]:
            row.update(rollup_kib=rollup, rollup_ns=rollup_at)
        row["hwm_kib"] = max(row["hwm_kib"], hwm)
        row["virtual_kib"] = max(row["virtual_kib"], size)
        row["gap_ns"] = max(row["gap_ns"], rss_at - last_rss, rollup_at - last_rollup)
        last_rss, last_rollup = rss_at, rollup_at
        row["samples"] += 1
        if final:
            break
        ready.set()
        final = stop.wait(INTERVAL)
    row["span_ns"] = last_rollup
    row["gap_ns"] = max(row["gap_ns"], last_rollup - last_rss)
    row["observer_cpu_ns"] = thread_time_ns() - cpu
    return row


class Observe:
    def __init__(self):
        self.rows = []

    @contextmanager
    def __call__(self, pid, period, traffic):
        ready, stop = Event(), Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(_sample, pid, period, ready, stop)
            # Signal initial read errors only once future.result() can report them.
            future.add_done_callback(lambda _: ready.set())
            try:
                ready.wait()
                if future.done():
                    future.result()
                yield
            finally:
                stop.set()
                row = future.result()
        self.rows.append(row)
