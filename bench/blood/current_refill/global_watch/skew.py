"""One slot free elsewhere, then a full listener with a returning oldest."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic_ns, sleep

from ..queue_full import BODY, Client, GET, batch, hosted, require, run
from ..queue_trial import distribution


def exercise(binary, count, busy):
    n = 512 if busy else 511
    with hosted(binary, count, 512) as (proc, port), ExitStack() as stack:
        run.store(port, BODY)
        sleep(batch.SETTLE)
        owners = []
        for i in range(n):
            peer = stack.enter_context(Client(port))
            batch.keep(peer.get())
            owners.append(peer)
            if i < 2:
                sleep(.020)
        sleep(batch.SETTLE)
        require(not any(c.closed() for c in owners), "premature retirement")
        occupancy = distribution(proc.pid)
        if busy:
            owners[0].peer.sendall(GET[:1])
            sleep(.020)
        start = monotonic_ns()
        new = stack.enter_context(Client(port))
        new.peer.sendall(GET)
        sent = monotonic_ns()
        batch.keep(new.reply())
        received = monotonic_ns()
        sleep(batch.SETTLE)
        closed = [i for i, owner in enumerate(owners) if owner.closed()]
        checks = []
        for i, owner in enumerate([*owners, new]):
            if i not in closed:
                batch.keep(owner.get(GET[1:] if busy and i == 0 else GET))
                checks.append(i)
        require(proc.poll() is None, "store exited")
        return dict(occupancy=occupancy, start=start, sent=sent, received=received,
                    closed=closed, checks=checks)


def plan():
    for busy in (False, True):
        for count in (2, 4, 4, 2):
            yield count, busy


def capture(path, binary, digest):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0,1")
    with path.open("x") as stream:
        for count, busy in plan():
            require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
            row = dict(sha256=digest, count=count, busy=busy)
            try:
                row.update(exercise(binary, count, busy))
            except (OSError, AssertionError, ValueError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")


def replay(lines, digest):
    failed = False
    for line, (count, busy) in zip(lines, plan(), strict=True):
        r = json.loads(line)
        require((r["sha256"], r["count"], r["busy"]) == (digest, count, busy), "different case")
        if "failure" in r:
            failed = True
            print(count, busy, r["failure"])
            continue
        seats = [512 // count] * count
        if not busy:
            seats[0] -= 1
        require(r["occupancy"] == seats, "did not establish pressure")
        require(0 < r["start"] < r["sent"] < r["received"], "unordered clock")
        elapsed = r["received"] - r["start"]
        closed = [1] if busy else []
        expect = [i for i in range(sum(seats)+1) if i not in closed]
        ok = r["closed"] == closed and r["checks"] == expect and elapsed < batch.WINDOW
        print(count, busy, r["closed"], len(r["checks"]), elapsed/1e6, ok)
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve(), args.sha256)
    with args.path.open() as stream:
        raise SystemExit(replay(stream, args.sha256))
