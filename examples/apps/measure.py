"""Observe a live Linux server across repeated full-size jobs with a paused reader."""
import argparse
import csv
import os
from pathlib import Path
import sys

from . import check


def sample(pid):
    proc = Path("/proc") / str(pid)
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    # Fields 14 and 15 are user and system ticks. The suffix starts at field 3.
    cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    memory = {}
    for line in (proc / "status").read_text().splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            key, amount, unit = line.split()
            assert unit == "kB"
            memory[key] = int(amount)
    return cpu, memory["VmRSS:"], memory["VmHWM:"]


def measure(name, out, jobs):
    with check.server(check.HOSTS[name]) as (port, pid):
        check.board(port)
        check.jobs(port)
        start, rss, peak = sample(pid)
        out.writerow((name, 0, 0, rss, peak))
        for index in range(1, jobs + 1):
            check.paused_observer(port)
            if index % 50 == 0 or index == jobs:
                cpu, rss, peak = sample(pid)
                out.writerow((name, index, round((cpu - start) * 1000), rss, peak))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for the application checks")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=200)
    parser.add_argument("--host", choices=check.HOSTS)
    args = parser.parse_args()
    if args.jobs <= 0:
        parser.error("--jobs must be positive")
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(("host", "jobs", "cpu_ms", "rss_kib", "peak_kib"))
    for name in ([args.host] if args.host else check.HOSTS):
        measure(name, out, args.jobs)
