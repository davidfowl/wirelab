"""Read the native child's task counters and mapping totals outside each active interval."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from ..allocation.measure import EXTRA
from ..burst.measure import trial
from ..compare import Small, Reconnect, check_work
from ..fixed_length.measure import ClientClock
from ..live_buffer.body_size.workers.maps.observe import measure
from ..report import require

WORK = {"reuse": (Small, 3, 15), "tiny": EXTRA["tiny"], "reconnect": (Reconnect, 3, 15)}
ORDER = (*WORK, *reversed(WORK))


def roster(pid):
    """Exclude the process leader (stdin and startup reads). No task IDs in the archive."""
    tasks = {}
    for task in sorted(Path(f"/proc/{pid}/task").iterdir()):
        if int(task.name) != pid:
            # /proc stat fields 10 (minflt), 12 (majflt), 22 (starttime).
            stat = (task / "stat").read_text().rsplit(")", 1)[1].split()
            io = dict(line.split(": ") for line in (task / "io").read_text().splitlines())
            tasks[task.name, stat[19]] = [int(io["rchar"]), int(stat[7]), int(stat[9])]
    return tasks


def collect(start, work, digest):
    samples, cuts, probes = [], [], []
    memory, ask = run.memory, run.ask
    identity = pid = None

    def snapshot(rss):
        nonlocal identity
        begin = monotonic_ns()
        tasks = roster(pid)
        ids = tuple(tasks)
        if identity is None:
            identity = ids
        require(ids == identity and len(tasks) == run.WORKERS + 1, "listener roster changed")
        _, end, groups = measure(pid)
        cuts.append(dict(rss=rss, scan_ns=end - begin, tasks=list(tasks.values()),
                         probes=probes.copy(), maps=groups))
        probes.clear()

    async def count(port, path):
        body = await ask(port, path)
        require((path == b"/free" and body.isdigit()) or (path, body) == (b"/settle", b""),
                "unexpected quiet response")
        probes.append(path.decode())
        return body

    def initial(child, file, key):
        nonlocal pid
        value = memory(child, file, key)
        if pid is None:
            require((file, key) == ("status", "VmRSS"), "expected startup reading")
            pid = child
            snapshot(value)
        return value

    def record(row):
        samples.append(dict(work=work, start=start, build="ordinary", **row))
        snapshot(row["quiet_kib"])

    def counts(_, row):
        check_work("fixed" if work == "tiny" else work, row)

    with patch.object(run, "memory", initial), patch.object(run, "ask", count):
        cpu, misses, over = trial(work, record, WORK[work], ClientClock(True), check_counts=counts)
    attempt = dict(work=work, start=start, build="ordinary", sha256=digest,
                   process_cpu_us=cpu, misses=len(misses), over_peak=int(over))
    return dict(attempt=attempt, reasons=misses, samples=samples, cuts=cuts)


def capture(app):
    failed = False
    with patch.dict(run.SERVERS, Rattle=[str(app.resolve())]):
        digest = run.require_native()
        with redirect_stdout(sys.stderr):
            routes.main()
        for start, work in enumerate(ORDER):
            require(run.require_native() == digest, "changed executable")
            row = collect(start, work, digest)
            require(run.require_native() == digest, "changed executable")
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= bool(row["reasons"] or row["attempt"]["over_peak"])
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    raise SystemExit(capture(parser.parse_args().app))
