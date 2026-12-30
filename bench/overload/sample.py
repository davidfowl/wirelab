"""Linux process counters. The load generator and the kernel socket queues are outside this domain."""
import os
from pathlib import Path
from time import monotonic_ns, clock_gettime_ns
from typing import NamedTuple


class Counters(NamedTuple):
    time_ns: int
    cpu_ns: int
    rss_bytes: int


def read(pid):
    # Linux MAKE_PROCESS_CPUCLOCK(pid, CPUCLOCK_SCHED), all the process's threads.
    # This is the same process clock as clock_getcpuclockid, at ns resolution.
    cpu = clock_gettime_ns((~pid << 3) | 2)
    now = monotonic_ns()
    pages = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
    return Counters(now, cpu, pages * os.sysconf("SC_PAGE_SIZE"))


def normalize(previous, current, millicores, memory_bytes, lifetime_ns):
    """Use consecutive intervals only. A missed observation breaks the chain."""
    if previous is None or current is None or min(millicores, memory_bytes) <= 0:
        return None
    elapsed = current.time_ns - previous.time_ns
    used = current.cpu_ns - previous.cpu_ns
    if not 0 < elapsed < lifetime_ns or used < 0 or current.rss_bytes <= 0:
        return None
    cpu = used * 1_000_000 // (elapsed * millicores)
    memory = current.rss_bytes * 1000 // memory_bytes
    return min(1000, cpu), min(1000, memory)
