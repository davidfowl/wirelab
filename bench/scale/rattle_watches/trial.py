"""Share one Rattle store and socket across concurrent calls to Server::serve."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
from statistics import median
from unittest.mock import patch

from bench.scale.active import report, run
from bench.scale.run import pool

PINS = {
    "release": "e4890e57fe5d9422de2e26b2726aa907464347aa2192c3873cd5930d52d7a6b8",
    "serial": "e8eaaa82de00972705fbfec4aea48f2460b471e45527969d14b58cee403ef2c8",
    "refill": "b43615074d1f19f68d1496ec0bcb755fdaaffc12657a38d7ec26298fb72e9a91",
    "retain": "2f31b7aedb3bbed3ad6bee164acaa12e99b8f3775fc67ed0940a4f77b5a8d4b7",
    "balance": "6a9ecc3a5b4ef679fe8d82499c9ff647c7f3091bd129370ea3a7c04586d9b77d",
    "commit": "499978b295de10dfab3f65a99153d4e97a62b5759018ad508463ea04462a149e",
    "stock": "71ef719c600db68bd826b3a3731c1c6b092cb26f9fb0b0353f656be36b126691",
    "watches": "7a9801320f29885bcf0887b0b0f194721391f525133ddc877c088d0b85bedb9a",
    "oldest": "5e82cf371e22ce6d5a4e8eed0de5d4cc85c9d185c8a258c0a793e91c2b2ebcad",
    "sibling": "e533584bcec1defd0bbc990de2e90cbe418f2c1841c8c502ff5a66a3d9b7b555",
    "active": "f2536e6854922f6abdedc710c3fa130cdd69bd2172ac08479f350baa2e328ade",
    "Hyper": "a7db59a6cfd6e5c05b07472924de0e5cb3feac00436e40f83b7bf8e86b1e3094",
}
WATCHES = {"stock": 1, "one": 1, "two": 2, "four": 4, "eight": 8}
ORDER = ("stock", "four", "Hyper", "one", "eight", "two")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def program(arm, direct=False, variant="sibling"):
    if arm in ("stock", "Hyper"):
        return arm
    if direct:
        return "watches"
    return variant


def schedule(reverse=False, direct=False):
    if reverse:
        yield from reversed(list(schedule()))
        return
    for i in range(1 if direct else len(ORDER)):
        for size in ((1000, 100) if i % 2 else (100, 1000)):
            for arm in ORDER[i:] + ORDER[:i]:
                yield i+1, size, arm


def verify(bins):
    for name, binary in bins.items():
        pin = PINS[name]
        require(hashlib.sha256(binary.read_bytes()).hexdigest() == pin, name)
        if name not in ("active", "Hyper"):
            require(bins[name].read_bytes() == bins[name].with_suffix(".verdict").read_bytes(), "verdict")


def occupancy(pid):
    # Rattle's epoll data uses u64::MAX for the shared listener and
    # u64::MAX - 1 for the shutdown bell. Keep even empty rooms.
    counts = []
    limit = (1 << 64) - 1
    for info in (Path("/proc") / str(pid) / "fdinfo").iterdir():
        try:
            registrations = [int(line.split()[5], 16) for line in info.read_text().splitlines()
                             if line.startswith("tfd:")]
        except FileNotFoundError:
            continue
        if limit in registrations:
            counts.append(sum(data < limit - 1 for data in registrations))
    return sorted(counts)


def trial(bins, arm, size, direct=False, variant="sibling"):
    engine = "Hyper" if arm == "Hyper" else "Rattle"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    cmd = [str(bins[program(arm, direct, variant)]), str(port)]
    if arm in WATCHES:
        cmd = run.command(engine, cmd, None, size)
        if arm != "stock":
            cmd.append(str(WATCHES[arm]))
    slots = []
    resident = run.resident
    sample = 0

    def memory(pids):
        nonlocal sample
        sample += 1
        if sample == 2 and engine == "Rattle":
            slots.extend(occupancy(pids[0]))
        return resident(pids)

    with run.server(cmd, port) as proc, patch.object(run, "resident", memory):
        result = run.measure(proc, bins["active"], port, size, engine)
    return dict(registrations=slots, result=result)


def capture(path, folder, driver, hyper, reverse, direct, variant="sibling"):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1, 2, 3}, "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    bins = dict(stock=folder/"stock", active=driver, Hyper=hyper)
    adapter = program("one", direct, variant)
    bins[adapter] = folder/adapter
    verify(bins)
    with path.open("x") as stream:
        for number, size, arm in schedule(reverse, direct):
            print(number, size, arm, flush=True)
            data = trial(bins, arm, size, direct, variant)
            row = dict(round=number, clients=size, arm=arm, sha256=PINS[program(arm, direct, variant)],
                       driver=PINS["active"], **data)
            print(json.dumps(row), file=stream, flush=True)
    verify(bins)


def read(lines, reverse=False, direct=False, variant="sibling"):
    groups = {(n, arm): [] for n in (100, 1000) for arm in ORDER}
    for line, (number, size, arm) in zip(lines, schedule(reverse, direct), strict=True):
        data = json.loads(line)
        require((data["round"], data["clients"], data["arm"]) == (number, size, arm), "schedule")
        require(data["sha256"] == PINS[program(arm, direct, variant)] and data["driver"] == PINS["active"], "binary")
        engine = "Hyper" if arm == "Hyper" else "Rattle"
        row = dict(round=number, clients=size, server=engine, **data["result"])
        report.check(row)
        counts = data["registrations"]
        if arm in WATCHES and row["status"] == "ok":
            require(counts == sorted(counts) and len(counts) == WATCHES[arm], "missing room")
            require(all(type(x) is int and 0 <= x <= pool(size)["connections"] // WATCHES[arm]
                        for x in counts), "room capacity")
        if engine == "Hyper":
            require(counts == [], "unexpected peer readings")
        groups[size, arm].append(row)
    return groups


def metrics(row):
    n, cpu, wall = row["checked"], row["cpu_ns"], row["wall_ns"]
    return (n * 1e9 / wall, cpu / n / 1e3, cpu / wall,
            row["dispatch_us"][1]/1000, row["exchange_us"][1]/1000, row["release_us"][1]/1000,
            row["end_kib"])


def summarize(groups):
    failed = False
    for key, rows in groups.items():
        misses = [r["status"] for r in rows if r["status"] != "ok"]
        if misses:
            print(*key, misses)
            failed = True
        else:
            print(*key, *(round(median(values), 3) for values in zip(*map(metrics, rows))))
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--direct", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    for name in ("oldest", "commit", "balance", "retain", "release"):
        modes.add_argument("--" + name, dest="variant", action="store_const", const=name)
    parser.set_defaults(variant="sibling")
    parser.add_argument("--capture", type=Path, nargs=3, metavar=("BIN", "ACTIVE", "HYPER"))
    args = parser.parse_args()
    if args.reverse and args.direct:
        parser.error("the direct pilot has one forward block")
    if args.capture:
        capture(args.path, *(p.resolve() for p in args.capture), args.reverse, args.direct, args.variant)
    with args.path.open() as stream:
        raise SystemExit(summarize(read(stream, args.reverse, args.direct, args.variant)))
