"""Control for client feedback. Each owner writes at its own deadline, even if others wait."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns as now, sleep

from bench.blood.announced_turn.capture import MS, listener, require, run


CASES = (("rearm", 0), ("dispatch", 0), ("dispatch", 15), ("rearm", 15))


def schedules(order, candidate="group"):
    if order == "initial":
        return CASES
    require(order in ("first", "reverse"), "order")
    require(candidate in ("group", "ack"), "candidate")
    pairs = tuple((candidate if arm == "dispatch" else arm, delay) for arm, delay in CASES)
    return pairs if order == "first" else pairs[::-1]


def exercise(port, stack, delay):
    def connect():
        peer = run.Client(port)
        stack.callback(peer.close)
        return peer

    owners = []
    for _ in range(8):
        owners.append(connect())
        run.keep(owners[-1].get())
    sleep(.070)
    for i, owner in enumerate(owners):
        run.keep(owner.get())
        if not i:
            start = now()
            sleep(.010)

    def clock():
        return now() - start

    # Clock zero follows the first owner's refresh, as in compressed.trial.
    arrivals, requests = [], []
    for _ in range(8):
        before = clock()
        peer = connect()
        peer.peer.sendall(run.GET)
        requests.append([before, clock()])
        arrivals.append(peer)

    def arrival(peer):
        run.keep(peer.reply())
        return clock()

    def returning(i, peer):
        target = (120 + 12*i + (delay if i == 4 else 0))*MS
        remaining = target - clock()
        if remaining > 0:
            sleep(remaining/1e9)
        attempt = clock()
        peer.peer.sendall(run.GET)
        sent = clock()
        fields = peer.reply()
        verified = clock()
        announced = fields.get("Connection", "").lower() == "close"
        eof = None
        if announced:
            require(peer.reader.read(1) == b"", "missing owner EOF")
            eof = clock()
        # Leave the client write side open through the independent reuse check.
        return [target, attempt, sent, verified, announced, eof]

    # One reader per socket. No read of a reply can pace another scheduled send.
    with ThreadPoolExecutor(max_workers=16) as pool:
        writers = [pool.submit(returning, i, p) for i, p in enumerate(owners)]
        readers = [pool.submit(arrival, p) for p in arrivals]
        returns = [f.result() for f in writers]
        for times, reader in zip(requests, readers, strict=True):
            times.append(reader.result())
    sleep(run.SETTLE)

    def again(peer):
        before = clock()
        if peer.closed():
            return [before, clock(), "closed"]
        try:
            run.keep(peer.get())
        except (OSError, AssertionError, ValueError):
            return [before, clock(), "failed"]
        return [before, clock(), "ok"]

    newcomers = [again(p) for p in arrivals]
    originals = [None if r[4] else again(p) for p, r in zip(owners, returns, strict=True)]
    return dict(requests=requests, returns=returns, newcomers=newcomers, originals=originals)


def check(row):
    require(all(len(row[key]) == 8 for key in ("requests", "returns", "newcomers", "originals")),
            "missing socket")
    previous, finish, passed = 10*MS, 0, True
    for before, sent, verified in row["requests"]:
        require(previous <= before <= sent <= verified, "arrival clock")
        previous = sent
        finish = max(finish, verified)
        passed &= verified-before < run.WINDOW
    require(previous < 120*MS, "late setup")
    for i, (target, attempt, sent, verified, announced, eof) in enumerate(row["returns"]):
        require(target == (120 + 12*i + (row["delay"] if i == 4 else 0))*MS
                and target <= attempt <= sent <= verified, "return clock")
        require(type(announced) is bool and announced == (eof is not None)
                and announced == (row["originals"][i] is None), "announcement")
        end = eof if announced else verified
        require(verified <= end, "early EOF")
        finish = max(finish, end)
        passed &= announced and end-attempt < run.WINDOW
    previous = finish + int(run.SETTLE*1e9)
    for result in row["newcomers"] + [r for r in row["originals"] if r is not None]:
        before, end, status = result
        require(previous <= before <= end and status in ("ok", "failed", "closed"), "reuse")
        previous = end
        passed &= status == "ok"
    return passed


def trial(root, arm, delay):
    binary = root/arm/"blood"
    digest = sha256(binary.read_bytes()).hexdigest()
    os.sched_setaffinity(0, {1})
    with listener(str(binary)) as (proc, port), ExitStack() as stack:
        require(proc.args[-2:] == ["0", "8"], "connection limit")
        os.sched_setaffinity(0, {0})
        result = exercise(port, stack, delay)
        require(proc.poll() is None, "listener exited")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
    return dict(arm=arm, delay=delay, sha256=digest, **result)


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    failed = False
    for arm, delay in schedules(*sys.argv[2:]):
        row = trial(Path(sys.argv[1]).resolve(), arm, delay)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not check(row)
    sys.exit(int(failed))
