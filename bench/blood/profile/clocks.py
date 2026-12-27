"""Bracket a verified client window with Linux process and thread CPU samples."""
from collections import Counter
import os
from pathlib import Path

from bench.csharp.cpu.runnable.clocks import attribute, snapshot
from bench.library import process_clock


def _ids(pids):
    result = tuple(pids)
    if (not result or any(type(pid) is not int or pid <= 0 for pid in result)
            or len(set(result)) != len(result)):
        raise ValueError("expected distinct positive process IDs")
    return tuple(sorted(result))


def _scan(pid):
    # Process stat fields 14, 15 and 22. Ignore child CPU. Each worker
    # process is counted separately, while this file includes all its threads.
    fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
    user, system, born = (int(fields[i]) for i in (11, 12, 19))
    tasks = snapshot(pid)
    if (pid, pid, born) not in tasks:
        raise ValueError("process changed during scan")
    return user, system, tasks


def begin(pids):
    """Call after warmup, just before releasing the client."""
    clocks = {pid: process_clock(pid) for pid in _ids(pids)}
    outer = {pid: clock() for pid, clock in clocks.items()}
    before = {pid: _scan(pid) for pid in clocks}
    inner = {pid: clock() for pid, clock in clocks.items()}
    return clocks, outer, before, inner


def end(state, pids):
    """Call on completion, keeping the client and all server processes alive.

    The inner process clocks give total CPU. Ticks and task samples include
    some work in the outer margins. Runnable wait excludes sleeping threads.
    Tasks born and gone between samples are invisible to task counters.
    """
    clocks, outer, before, inner = state
    finished = {pid: clock() for pid, clock in clocks.items()}
    after = {pid: _scan(pid) for pid in clocks}
    stopped = {pid: clock() for pid, clock in clocks.items()}
    if tuple(clocks) != _ids(pids):
        raise ValueError("process set changed")

    totals = Counter()
    for pid in clocks:
        if not outer[pid] <= inner[pid] <= finished[pid] <= stopped[pid]:
            raise ValueError("process clock went backwards")
        cpu = finished[pid] - inner[pid]
        user, system, tasks = before[pid]
        u, s, final = after[pid]
        if u < user or s < system:
            raise ValueError("process ticks went backwards")
        sample = attribute(pid, tasks, final, cpu)
        totals.update(cpu_ns=cpu, outer_ns=stopped[pid] - outer[pid],
                      user_ticks=u - user, system_ticks=s - system,
                      run_ns=sum(sample["groups_ns"].values()),
                      wait_ns=sum(sample["wait_ns"].values()), slices=sum(sample["slices"].values()))
        totals.update({key: sample[key] for key in ("matched", "lost", "added", "renamed")})
    # Keep signed skew. A non-atomic scan can include more CPU than the window.
    return dict(totals, hz=os.sysconf("SC_CLK_TCK"), processes=len(clocks),
                residual_ns=totals["cpu_ns"] - totals["run_ns"])
