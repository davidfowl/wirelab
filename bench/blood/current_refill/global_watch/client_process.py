"""Change only the executor for a second observation of the split gate on Linux."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import gzip
import json
from multiprocessing import get_context
from pathlib import Path
import resource
import subprocess
from threading import Barrier
from time import monotonic_ns
from unittest.mock import patch

from tests.library import idle_slots
from .. import dispatch, split
from ..gates import require
from . import public, vacancy_gate

PIN = vacancy_gate.PARK
MS = dispatch.MS
BUSY = idle_slots.busy


def owner(pipes, tasks, index, trace):
    for i, (parent, child) in enumerate(pipes):
        parent.close()
        if i != index:
            child.close()
    pipe = pipes[index][1]
    # Forked after all eight initial replies and before any threads.
    # Drop *both* the reader and the socket for every other owner.
    for i, (_, client) in enumerate(tasks):
        if i != index:
            client.close()
    work, client = tasks[index]
    row = trace["clients"][index]
    require(client.peer.getsockname()[1] == row["port"], "owner")
    require(all(c.peer.fileno() == -1 for i, (_, c) in enumerate(tasks) if i != index),
            "retained another socket")
    with pipe:
        pipe.send("ready")
        require(pipe.recv() == "go", "start")
        try:
            longest = work(index, client)
            pipe.send((row, longest, None))
        except Exception as error:
            pipe.send((row, None, repr(error)))


def receive(pipe):
    require(pipe.poll(35), "owner timeout")
    return pipe.recv()


class Job:
    def __init__(self, pipe, row):
        self.pipe, self.row = pipe, row
        self.initial = (row["port"], row["sends"][0], row["replies"][0])

    def result(self):
        row, longest, failure = receive(self.pipe)
        require(self.initial == (row["port"], row["sends"][0], row["replies"][0]), "owner changed")
        self.row.update(row)
        require(failure is None, f"owner failed: {failure}")
        return longest


class Owners:
    """Adapter specific to idle_slots.busy. The waiter stays in a thread."""
    def __init__(self, trace, size):
        require(size == 9 and len(trace["clients"]) == 8, "eight incumbents")
        self.trace = trace
        self.ctx = get_context("fork")
        self.tasks = []
        self.pipes = []
        self.children = []

    def __enter__(self):
        return self

    def submit(self, fn, *args):
        n = len(self.tasks)
        if n == 8:
            require(not args, "waiter")
            self.waiter = ThreadPoolExecutor(1)
            return self.waiter.submit(fn)
        index, client = args
        require(n == index, "submission order")
        self.tasks.append((fn, client))
        parent, child = self.ctx.Pipe()
        self.pipes.append((parent, child))
        if len(self.tasks) == 8:
            require(len(list(Path("/proc/self/task").iterdir())) == 1, "fork only before threads")
            for i, (_, end) in enumerate(self.pipes):
                proc = self.ctx.Process(target=owner, args=(self.pipes, self.tasks, i, self.trace))
                proc.start()
                self.children.append(proc)
                end.close()
            for pipe, _ in self.pipes:
                require(receive(pipe) == "ready", "owner setup")
            for _, peer in self.tasks:
                peer.close()
            self.trace["release"] = monotonic_ns()
            for pipe, _ in self.pipes:
                pipe.send("go")
        return Job(parent, self.trace["clients"][n])

    def __exit__(self, exc_type, *_):
        if hasattr(self, "waiter"):
            self.waiter.shutdown()
        for pair in self.pipes:
            for end in pair:
                end.close()
        for _, peer in self.tasks:
            peer.close()
        for proc in self.children:
            proc.join(1)
            if proc.is_alive():
                proc.terminate()
                proc.join()
        if exc_type is None:
            require(len(self.children) == 8 and all(c.exitcode == 0 for c in self.children),
                    "child exit")


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (usage.ru_utime + usage.ru_stime) * 1000


class Together(ThreadPoolExecutor):
    """Control for waiting until all eight workers are ready to start."""
    def __init__(self, trace, size):
        super().__init__(size)
        self.barrier = Barrier(size, lambda: trace.update(release=monotonic_ns()), timeout=15)

    def submit(self, fn, *args):
        if not args:
            return super().submit(fn)

        def task():
            self.barrier.wait()
            return fn(*args)

        job = super().submit(task)
        if args[0] == 7:
            self.barrier.wait()
        return job


def separate(executor, port, slots, *, trace, split):
    require(trace.get("measure_reuse") and split and slots == 8, "split only")
    start = child_cpu()
    with patch.object(idle_slots, "ThreadPoolExecutor", partial(executor, trace)):
        result = BUSY(port, slots, trace=trace, split=split)
    # The server is still alive. Only the eight joined processes contribute.
    if executor is Owners:
        trace["children_ms"] = child_cpu() - start
    return result


def order(reverse):
    pairs = [(str(n), driver) for n in (1, 2, 4) for driver in ("threads", "together", "processes")]
    return pairs[::-1] if reverse else pairs


def capture(binary, path, reverse):
    with public.hosts(binary.resolve(), PIN) as apps, gzip.open(path, "xt") as stream:
        for n, driver in order(reverse):
            row = dict(name=n, driver=driver, sha256=PIN)
            busy = {"threads": BUSY, "together": partial(separate, Together),
                    "processes": partial(separate, Owners)}[driver]
            with patch.object(idle_slots, "busy", busy):
                try:
                    row.update(split.trial(apps[n], True, analyze=lambda trace: {"trace": trace}))
                    row["parent_ms"] = row["client_cpu_ms"]
                    row["client_cpu_ms"] += row["trace"].get("children_ms", 0)
                except (AssertionError, OSError, RuntimeError, ValueError, EOFError) as error:
                    row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, driver, row.get("waiter_ms"), row.get("failure", ""), flush=True)


def score(row, n, driver):
    require("failure" not in row and (row["name"], row["driver"], row["sha256"]) == (n, driver, PIN),
            "launch or order")
    trace = row["trace"]
    parts = dispatch.path(trace)
    require(idle_slots.LIMIT * 1e9 == dispatch.LIMIT == 1_000_000_000
            and row["passed"] is (parts["elapsed"] < dispatch.LIMIT)
            and round(row["waiter_ms"] * MS) == parts["elapsed"], "deadline")
    children = trace.get("children_ms", 0)
    require(("children_ms" in trace) == (driver == "processes") == (children > 0)
            and row["client_cpu_ms"] == row["parent_ms"] + children
            and min(row["parent_ms"], row["server_cpu_ms"], row["peak_kib"]) > 0, "CPU or memory")
    clients = trace["clients"]
    initial = max(c["replies"][0] for c in clients)
    first = [c["sends"][1] for c in clients]
    waiter = trace["waiter"]["start"]
    release = trace.get("release", initial)
    require(("release" in trace) == (driver != "threads")
            and initial <= release <= min(first) <= max(first) <= waiter
            and waiter - release >= 200 * MS, "start order")
    attempts = []
    vectors = []
    for c in clients:
        sent = c["sends"]
        lead = waiter - sent[1]
        attempt = sent[-1] - waiter
        fixed = sent[-1] - sent[1] - 200 * MS
        attempts.append(fixed)
        vectors.append(",".join(map(str, (attempt, lead, fixed))))
    actual = parts["elapsed"] - parts["tail"]
    extra = max(first) - min(first)
    earliest = min(attempts)
    return (parts["elapsed"], parts["head_start"], extra, parts["excess"], parts["send"],
            parts["reply"], parts["rest"], actual, earliest, parts["tail"]), vectors


def replay(path, reverse):
    failed = False
    evidence = []
    with gzip.open(path, "rt") as stream:
        for line, (n, driver) in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            values, vectors = score(row, n, driver)
            failed |= not row["passed"]
            evidence.extend(vectors)
            print(n, driver, *(round(v/MS, 3) for v in values), round(row["server_cpu_ms"], 3),
                  round(row["client_cpu_ms"], 3), row["peak_kib"])
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("ClientLead.lean"),
                    *evidence], check=True)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, args.path, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
