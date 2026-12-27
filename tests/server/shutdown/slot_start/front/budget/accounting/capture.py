"""Pause the disposable host outside each batch and observe the same process."""
from pathlib import Path
import sys
from time import monotonic_ns

from .. import capture as budget

# CPU and allocated bytes have already been sampled. Refresh again for memory.
CHANGES = [
    ("    batches.Add(new Batch", """    Console.WriteLine("before");
    Expect("read");
    long begin = Stopwatch.GetTimestamp();
    process.Refresh();
    batches.Add(new Batch"""),
    ("process.PeakWorkingSet64));", """process.PeakWorkingSet64));
    long end = Stopwatch.GetTimestamp();
    Console.WriteLine("after");
    Expect("resume");
    Console.WriteLine(begin);
    Console.WriteLine(end);"""),
]


def kib(path, fields):
    values = {}
    for line in path.read_text().splitlines():
        name, _, value = line.partition(":")
        if name in fields:
            number, unit = value.split()
            if unit != "kB" or name in values:
                raise ValueError("unexpected proc units or duplicate field")
            values[name] = int(number) * 1024
    if set(values) != set(fields):
        raise ValueError("missing process field")
    return values


def identity(proc, root):
    stat = (root / "stat").read_text()
    # Field 2 may itself contain spaces and right parentheses.
    pid = int(stat.split(" ", 1)[0])
    fields = stat.rsplit(")", 1)[1].split()
    if proc.poll() is not None or pid != proc.pid or fields[0] == "Z":
        raise ValueError("server no longer live")
    return [pid, int(fields[19])]  # starttime, field 22


def barrier(proc, queued, start):
    root = Path("/proc") / str(proc.pid)

    def status(phase, signal):
        if proc.stdout.readline() != phase + "\n":
            raise ValueError("wrong memory phase")
        result = dict(enter=monotonic_ns() - start, identity=identity(proc, root))
        result.update(kib(root / "status", ("VmHWM", "VmRSS")))
        result["stamp"] = monotonic_ns() - start
        if phase == "after":
            result.update(kib(root / "smaps_rollup", ("Rss", "Pss")))
            result["rollup"] = monotonic_ns() - start
        if identity(proc, root) != result["identity"]:
            raise ValueError("process changed during observation")
        proc.stdin.write(signal + "\n")
        proc.stdin.flush()
        return result

    before = status("before", "read")
    after = status("after", "resume")
    begin, end = (int(proc.stdout.readline()) - start for _ in range(2))
    return dict(queued=queued, before=before, begin=begin, end=end, after=after)


def measure(folder, point):
    windows = []

    def observe(proc, queued, start):
        windows.append(barrier(proc, queued, start))

    return dict(budget.measure(folder, point, after_batch=observe), windows=windows)


if __name__ == "__main__":
    action, path = sys.argv[1:]
    folder = Path(path).resolve()
    if action == "build":
        budget.build(folder, changes=CHANGES)
    elif action == "run":
        budget.capture(folder, False, schedule=budget.schedule, measure=measure,
                       files=budget.JIT, timeout=180)
    else:
        raise SystemExit("expected build|run folder")
