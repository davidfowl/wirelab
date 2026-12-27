"""Replay a late fifth owner, then check every second GET independently."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns as now, sleep

from ..announced_turn.capture import listener, MS, require, run
from .build import REARM, REUSE


def points():
    block = [(arm, delay) for delay in (0, 15) for arm in (REUSE, REARM)]
    return block + block[::-1] + [case for case in block + block[::-1] if case[1]]


def trial(binary, delay, close):
    os.sched_setaffinity(0, {1})
    with listener(str(binary)) as (proc, port), ExitStack() as stack:
        require(proc.args[-2:] == ["0", "8"], "wrong limits")
        os.sched_setaffinity(0, {0})

        def connect():
            client = run.Client(port)
            stack.callback(client.close)
            return client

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
        requests, fresh, returns = [], [], []
        for _ in range(8):
            begin = now()
            peer = connect()
            peer.peer.sendall(run.GET)
            requests.append([begin, now()])
            fresh.append(peer)
        for i, owner in enumerate(owners):
            target = start + (120 + i*12)*MS
            sleep_ns = target + (delay*MS if i == 4 else 0) - now()
            if sleep_ns > 0:
                sleep(sleep_ns/1e9)
            attempt = now()
            fields = owner.get()
            announced = fields.get("Connection", "").lower() == "close"
            if announced:
                require(owner.reader.read(1) == b"", "missing EOF")
                if close:
                    owner.close()
            returns.append([target, attempt, now(), announced])
        # Read all waiting replies after the owners. This is a conservative
        # application deadline, not a timestamp of kernel delivery.
        for peer, stamps in zip(fresh, requests, strict=True):
            run.keep(peer.reply())
            stamps.append(now())
        sleep(run.SETTLE)
        def again(peer):
            if peer.closed():
                return "closed"
            try:
                run.keep(peer.get())
                return "ok"
            except (OSError, AssertionError):
                return "failed"

        return dict(start=start, returns=returns, requests=requests,
                    newcomers=[again(p) for p in fresh],
                    originals=[("announced" if r[3] else again(p)) for p, r in zip(owners, returns, strict=True)])


def check(row, point, digest):
    arm, delay = point
    require((row["arm"], row["delay"], row["sha256"]) == (arm, delay, digest), "identity")
    require(all(len(row[field]) == 8 for field in ("requests", "returns", "newcomers", "originals")), "count")
    previous = row["start"]
    for begin, sent, verified in row["requests"]:
        require(previous <= begin <= sent <= verified, "request clock")
        previous = sent
    for i, (target, attempt, end, announced) in enumerate(row["returns"]):
        require(target == row["start"] + (120+i*12)*MS and previous <= attempt <= end
                and attempt >= target + (delay*MS if i == 4 else 0), "schedule")
        require((row["originals"][i] == "announced") == announced, "announcement")
        previous = end
    require(all(previous <= end for _, _, end in row["requests"]), "verification clock")
    return (all(r[3] and r[2]-r[1] < run.WINDOW for r in row["returns"])
            and row["newcomers"] == ["ok"]*8
            and all(end-begin < run.WINDOW for begin, _, end in row["requests"]))


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs and enable assertions")
    require(sys.argv[2] in ("hold", "close"), "choose client half-close behavior")
    failed = False
    for arm, delay in points():
        path = Path(sys.argv[1]).resolve()/arm/"blood"
        digest = sha256(path.read_bytes()).hexdigest()
        result = dict(arm=arm, delay=delay, sha256=digest, **trial(path, delay, sys.argv[2] == "close"))
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= not check(result, (arm, delay), digest)
    sys.exit(int(failed))
