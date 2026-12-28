"""How much of the GET gap remains with independent watches on one listener?"""
from argparse import ArgumentParser
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .share import PINS, nginx_command, report, run, metrics, require

QUEUE = "e56f323d770d24499fe68876a0d940fb1ed9378b79f662372951bc144859632e"
COUNTS = {"one": 1, "two": 2, "four": 4}
ORDER = ("one", "Hyper", "two", "shipping", "nginx x4", "four")


def plan(reverse=False):
    if reverse:
        yield from reversed(list(plan()))
        return
    for i in range(6):
        order = ORDER[i:] + ORDER[:i]
        for size in ((1000, 100) if i % 2 else (100, 1000)):
            for arm in order:
                yield i+1, size, arm


@contextmanager
def hosted(binary, count, cap, port=0, *, workers=None, output=None, observe_listener=None):
    with ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.bind(("127.0.0.1", port))
        listener.setblocking(False)
        listener.listen(128)
        if observe_listener is not None:
            observe_listener(listener)
        port = listener.getsockname()[1]
        descriptors = [listener.fileno()] + [
            stack.enter_context(listener.dup()).fileno() for _ in range(count-1)]
        options = [] if workers is None else [str(workers)]
        proc = subprocess.Popen([binary, str(cap), *options, *map(str, descriptors)], pass_fds=descriptors, stdout=output)
    try:
        yield proc, port
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def distribution(pid):
    # Count only TCP peers in each epoll set. Exclude the inherited listener
    # (level triggered), wakers and other runtime registrations.
    path = Path("/proc") / str(pid)
    counts = []
    for info in (path/"fdinfo").iterdir():
        try:
            if (path/"fd"/info.name).readlink().name != "anon_inode:[eventpoll]":
                continue
            peers = 0
            for line in info.read_text().splitlines():
                if not line.startswith("tfd:"):
                    continue
                parts = line.split()
                if int(parts[3], 16) & 0x80000000 and (
                        path/"fd"/parts[1]).readlink().name.startswith("socket:["):
                    peers += 1
            if peers:
                counts.append(peers)
        except FileNotFoundError:
            continue
    return sorted(counts)


def measure(proc, load, port, size, engine):
    occupancy = []
    resident = run.resident
    seen = 0

    def sample(pids):
        nonlocal seen
        seen += 1
        if seen == 2 and engine == "Blood":
            occupancy.extend(distribution(proc.pid))
        return resident(pids)

    with patch.object(run, "resident", sample):
        result = run.measure(proc, load, port, size, engine)
    return dict(result=result, occupancy=occupancy)


def trial(arm, size, bins):
    if arm in COUNTS:
        with hosted(bins["queue"], COUNTS[arm], run.listener("Blood", size)["pool"]["connections"]) as (proc, port):
            return measure(proc, bins["active"], port, size, "Blood")
    engine = "Blood" if arm == "shipping" else arm
    with TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cmd = (nginx_command(bins[arm], Path(tmp), port) if engine == "nginx x4"
               else [str(bins[arm]), str(port)])
        with run.server(run.command(engine, cmd, Path(tmp), size), port) as proc:
            return measure(proc, bins["active"], port, size, engine)


def capture(path, folder, nginx, hyper, reverse=False):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "use CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    bins = {"nginx x4": nginx, "Hyper": hyper, "active": folder/"active",
            "queue": folder/"stores/queue", "shipping": folder/"stores/shipping"}
    pins = {**PINS, "queue": QUEUE}

    def verify():
        for key, binary in bins.items():
            require(sha256(binary.read_bytes()).hexdigest() == pins[key], key)

    verify()
    with path.open("x") as stream:
        for number, size, arm in plan(reverse):
            data = trial(arm, size, bins)
            name = "queue" if arm in COUNTS else arm
            print(json.dumps(dict(arm=arm, clients=size, round=number, sha256=pins[name],
                                  driver=PINS["active"], **data)), file=stream, flush=True)
    verify()


def read(lines, reverse=False):
    groups = {(size, arm): [] for size in (100, 1000) for arm in ORDER}
    samples = []
    for line, (number, size, arm) in zip(lines, plan(reverse), strict=True):
        data = json.loads(line)
        engine = arm if arm in ("Hyper", "nginx x4") else "Blood"
        require((data["round"], data["clients"], data["arm"]) == (number, size, arm), "order")
        require(data["sha256"] == (QUEUE if arm in COUNTS else PINS[arm])
                and data["driver"] == PINS["active"], "different build")
        r = dict(server=engine, clients=size, round=number, **run.listener(engine, size), **data["result"])
        report.check(r)
        require(r["status"] == "ok", "incomplete trial")
        counts = data["occupancy"]
        if engine == "Blood":
            k = COUNTS.get(arm, 1)
            capacity = r["pool"]["connections"] // k
            # Only nonempty epoll sets were recorded. At 100 clients
            # an entire watch can be idle. Do not drop that trial.
            require(len(counts) <= k and sum(counts) == size and counts == sorted(counts)
                    and all(type(x) is int and 0 < x <= capacity for x in counts), "partition")
            samples.append((size, k, *counts))
        else:
            require(counts == [], "unexpected occupancy")
        groups[size, arm].append(metrics(r))
    return groups, samples


def bounds(samples):
    args = [",".join(map(str, row)) for row in samples]
    answers = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                       Path(__file__).with_name("Queue.lean"), *args], text=True)
    floors = [max(0, size - (k-1) * (run.listener("Blood", size)["pool"]["connections"] // k))
              for size, k, *_ in samples]
    require(list(map(int, answers.splitlines())) == floors, "partition floor")


def decision(groups):
    med = {key: list(map(median, zip(*rows))) for key, rows in groups.items()}
    for key, values in med.items():
        print(*key, *(round(x, 3) for x in values))
    missed = False
    for size in (100, 1000):
        for arm in ("two", "four"):
            candidate = med[size, arm]
            for control in ("one", "shipping"):
                base = med[size, control]
                if candidate[0] <= base[0] or candidate[1] > base[1] or candidate[4] >= base[4]:
                    print("miss", size, arm, control)
                    missed = True
    return int(missed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--capture", type=Path, nargs=3, metavar=("OUT", "NGINX", "HYPER"))
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *(p.resolve() for p in args.capture), reverse=args.reverse)
    with args.path.open() as stream:
        groups, samples = read(stream, args.reverse)
    bounds(samples)
    raise SystemExit(decision(groups))
