"""Attribute Linux scheduled CPU to threads present at both boundaries."""
from collections import Counter
from pathlib import Path

from bench.scale.idle.clocks import starttime


GROUPS = {".NET TP Worker": "pool", ".NET Sockets": "sockets", ".NET Tiered JIT": "jit",
          ".NET Server GC": "gc", ".NET BGC": "gc"}


def snapshot(pids):
    values = {}
    for pid in pids:
        for task in Path(f"/proc/{pid}/task").iterdir():
            try:
                born = starttime(task)
                name = (task / "comm").read_bytes().rstrip(b"\n")
                cpu = int((task / "schedstat").read_bytes().split()[0])
                if starttime(task) == born:
                    values[pid, int(task.name), born] = (name, cpu)
            except (FileNotFoundError, ProcessLookupError):
                continue
    return values


def attribute(pids, before, after, total):
    common = before.keys() & after.keys()
    if {pid for pid, tid, _ in common if pid == tid} != set(pids):
        raise ValueError("server identity changed")
    cpu = Counter()
    renamed = 0
    for key in common:
        name, start = before[key]
        last, end = after[key]
        if end < start:
            raise ValueError("thread clock went backwards")
        if last != name:
            renamed += 1
            continue
        cpu[GROUPS.get(name.decode('ascii', 'replace'), 'other')] += end - start
    # The process clock is authoritative. The task scans are not atomic
    # and a short-lived thread may be absent at both ends.
    return dict(groups_ns=dict(sorted(cpu.items())), residual_ns=total - sum(cpu.values()),
                matched=len(common)-renamed, renamed=renamed,
                lost=len(before)-len(common), added=len(after)-len(common))
