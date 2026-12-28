"""External observation of unchanged Native AOT stores and the paced Go driver."""
from contextlib import ExitStack
from itertools import permutations
import json
import os
from pathlib import Path
import resource
import select
import sys
import time
from unittest.mock import patch

from bench.scale.idle.clocks import starttime
from .. import run
from ..run import base, pace, require, WAVES, PEERS

HERE = Path(__file__).parent
POLL = .004
now = time.monotonic_ns


def schedule():
    for batch, order in enumerate(permutations(("stock", "library2", "repeat")), 1):
        for arm in order:
            yield batch, arm, PEERS


def tasks(pid):
    result = {}
    for path in Path(f"/proc/{pid}/task").iterdir():
        try:
            born = starttime(path)
            name = (path / "comm").read_bytes()
            if born == starttime(path):
                result[path, born, name] = path / "schedstat"
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result


class Meter:
    def __init__(self, pid, stack):
        self.pid = pid
        self.cpu = base.process_clock(pid)
        self.files = {}
        self.initial = tasks(pid)
        for key, path in self.initial.items():
            try:
                self.files[key] = stack.enter_context(path.open("rb", buffering=0))
            except (FileNotFoundError, ProcessLookupError):
                continue
        self.readings = []

    def read(self):
        cpu = self.cpu()
        sample = {}
        for key, file in self.files.items():
            try:
                ran, waited, _ = map(int, os.pread(file.fileno(), 128, 0).split())
                sample[key] = ran, waited
            except (FileNotFoundError, ProcessLookupError):
                continue
        self.readings.append((cpu, sample))

    def finish(self):
        # Use the same warmed threads across the entire group. Keep the
        # process clock independent so work by new threads is still visible.
        final = tasks(self.pid)
        stable = self.initial.keys() & final.keys()
        for _, sample in self.readings:
            stable.intersection_update(sample)
        for (_, a), (_, b) in zip(self.readings, self.readings[1:]):
            stable = {k for k in stable if a[k][0] <= b[k][0] and a[k][1] <= b[k][1]}
        require(bool(stable), "no stable threads")
        totals = [(cpu, sum(s[k][0] for k in stable), sum(s[k][1] for k in stable))
                  for cpu, s in self.readings]
        return ([len(self.initial), len(final), len(stable)],
                [[t - zero for t, zero in zip(values, totals[0])] for values in totals])


def measure(server, client):
    with ExitStack() as stack:
        meters = [Meter(pid, stack) for pid in (server, client.pid)]
        scans = []

        def scan():
            a = now()
            for meter in meters:
                meter.read()
            scans.append((a, now()))

        scan()
        cost = time.process_time_ns()
        start = now()
        client.stdin.write("go\n")
        client.stdin.flush()
        while not select.select([client.stdout], [], [], POLL)[0]:
            scan()
            if now() - start > 60_000_000_000:
                raise TimeoutError("driver")
        require(client.stdout.readline().strip() == "done", "missing replies")
        done = now()
        scan()
        cost = time.process_time_ns() - cost
        (st, s), (ct, c) = [m.finish() for m in meters]
        zero = scans[0][0]
        samples = [[a - zero, b - zero, *x, *y]
                   for (a, b), x, y in zip(scans, s, c, strict=True)]
        return dict(go=start - zero, done=done - zero, observer_ns=cost,
                    threads=[st, ct], scans=samples, cpu_ns=s[-1][0], client_cpu_ns=c[-1][0])


def cycle(root, proc, ids, sample, lanes, last, probe):
    require(lanes == PEERS and not last and not probe, "ordinary workload")
    cmd = pace.command(["env", f"WIRELAB_SENDERS={lanes}", root / "client",
                        str(base.PORT), str(PEERS), str(WAVES), "4"])
    with base.run.child(cmd) as driver:
        require(base.run.line(driver) == "ready", "warmup")
        pace.check_affinity(ids, driver.pid, root / "client")
        warm = sample()
        result = measure(proc.pid, driver)
        result.update(warm=warm, end=sample())
        pace.check_affinity(ids, driver.pid, root / "client")
        trace = json.loads(driver.stdout.readline())
        driver.stdin.close()
        require(driver.wait(timeout=25) == 0 and proc.poll() is None
                and base.identity(proc.pid) == ids, "reuse or identity")
    result.update(final_checked=PEERS, drained=sample(empty=True))
    result.update(base.active.summarize(trace, PEERS, WAVES))
    result.update(run.deadlines(trace, PEERS, WAVES, lanes=lanes))
    pace.clocks.check(result)
    return result


def capture(root, output):
    require(__debug__ and os.sched_getaffinity(0) == pace.SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "4", "server affinity")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    pins = run.artifacts(root)
    with (output.open("x") as log, patch.object(run.retained, "cycle", cycle),
          patch.object(pace.clocks, "WAVES", WAVES)):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm, lanes in schedule():
            print(batch, arm, flush=True)
            trial = dict(batch=batch, arm=arm)
            try:
                trial.update(run.measure(root, arm, False, pins, lanes))
            except Exception as error:
                print(json.dumps(dict(trial, failed=type(error).__name__)), file=log, flush=True)
                raise
            print(json.dumps(trial, separators=(",", ":")), file=log, flush=True)
    require(run.artifacts(root) == pins, "builds changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
