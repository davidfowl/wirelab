"""Linux schedstat deltas for a single server, grouped by stable thread name."""
from collections import Counter
from pathlib import Path

from bench.scale.idle.clocks import starttime
from ..threads import GROUPS


def snapshot(pid):
    values = {}
    for task in Path(f"/proc/{pid}/task").iterdir():
        try:
            born = starttime(task)
            name = (task / "comm").read_bytes().removesuffix(b"\n")
            cpu, wait, slices = map(int, (task / "schedstat").read_bytes().split())
            if starttime(task) == born:
                values[pid, int(task.name), born] = name, cpu, wait, slices
        except (FileNotFoundError, ProcessLookupError):
            continue  # Exited during this scan.
    return values


def attribute(pid, before, after, total):
    common = before.keys() & after.keys()
    if not any(process == tid == pid for process, tid, _ in common):
        raise ValueError("server identity changed")
    cpu, wait, slices = Counter(), Counter(), Counter()
    renamed = 0
    for key in common:
        if key[0] != pid:
            raise ValueError("unexpected process identity")
        name, *start = before[key]
        last, *end = after[key]
        ran, waited, turns = (b - a for a, b in zip(start, end, strict=True))
        if min(ran, waited, turns) < 0:
            raise ValueError("thread counter went backwards")
        if last != name:
            renamed += 1
            continue
        role = GROUPS.get(name.decode("ascii", "replace"), "other")
        cpu[role] += ran
        wait[role] += waited
        slices[role] += turns
    # Task scans straddle the process clock. Keep signed skew and churn visible.
    return dict(groups_ns=dict(sorted(cpu.items())), wait_ns=dict(sorted(wait.items())),
                slices=dict(sorted(slices.items())), residual_ns=total - sum(cpu.values()),
                matched=len(common) - renamed, renamed=renamed,
                lost=len(before) - len(common), added=len(after) - len(common))
