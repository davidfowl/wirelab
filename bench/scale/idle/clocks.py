"""Linux CPU and context-switch counters for an idle interval."""
from pathlib import Path
from time import monotonic_ns

from bench.library import process_clock


def starttime(task):
    # /proc stat field 22. The parenthesized name can contain spaces or ')'.
    return int((task / "stat").read_bytes().rsplit(b")", 1)[1].split()[19])


def threads(pids):
    snapshot = {}
    for pid in pids:
        for task in Path(f"/proc/{pid}/task").iterdir():
            try:
                born = starttime(task)
                fields = dict(line.split(b":", 1) for line in (task / "status").read_bytes().splitlines()
                              if line.startswith((b"voluntary_ctxt_switches:", b"nonvoluntary_ctxt_switches:")))
                if starttime(task) != born:
                    continue
            except (FileNotFoundError, ProcessLookupError):
                continue  # The thread exited during the scan.
            snapshot[pid, int(task.name), born] = (
                int(fields[b"voluntary_ctxt_switches"]), int(fields[b"nonvoluntary_ctxt_switches"]))
    return snapshot


class Clocks:
    """One process clock per PID. Only count switches for matched threads.

    The scans are not atomic. Threads living entirely between them are
    invisible even with zero lost and added, so switches are a lower bound.
    """

    def __init__(self, pids):
        self.pids = tuple(pids)
        if not self.pids or len(set(self.pids)) != len(self.pids):
            raise ValueError("expected distinct server processes")
        self.clocks = [process_clock(pid) for pid in self.pids]
        self.before = None

    def start(self):
        if self.before is not None:
            raise RuntimeError("already measuring")
        self.origin = monotonic_ns()
        self.cpu = [clock() for clock in self.clocks]
        self.before = threads(self.pids)
        return self

    def stop(self):
        if self.before is None:
            raise RuntimeError("not measuring")
        before, self.before = self.before, None
        after = threads(self.pids)
        cpu = [clock() - start for clock, start in zip(self.clocks, self.cpu, strict=True)]
        elapsed = monotonic_ns() - self.origin
        common = before.keys() & after.keys()
        if {pid for pid, tid, _ in common if pid == tid} != set(self.pids):
            raise RuntimeError("server process changed")
        switches = 0
        for key in common:
            for first, last in zip(before[key], after[key], strict=True):
                if last < first:
                    raise RuntimeError("thread counter went backwards")
                switches += last - first
        if min(cpu) < 0 or elapsed <= 0:
            raise RuntimeError("invalid interval")
        return dict(elapsed_ns=elapsed, cpu_ns=sum(cpu), switches=switches,
                    threads_before=len(before), threads_after=len(after),
                    lost=len(before) - len(common), added=len(after) - len(common))
