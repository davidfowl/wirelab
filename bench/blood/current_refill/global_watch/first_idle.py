"""Park eight partial requests, then verify that the sole idle return wakes admission."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path
from time import sleep

from . import public, vacancy_gate
from ..gates import require
from ..split import listener, idle_slots as idle


WITHOUT_RING = "9d84ea3dcc79f4f1c418feb6064ce680dee368b9d057d62d01bcbe9c0f185696"


def run(app):
    with listener(str(app)) as (proc, port), ExitStack() as stack:
        clients = [stack.enter_context(idle.Client(port)) for _ in range(8)]
        for peer in clients:
            fields = peer.get(idle.GET + idle.GET[:1])
            require(fields.get("Connection", "").lower() != "close", "initial close")
        sleep(.15)
        # No waiter exists yet. This is the only candidate for the watch.
        fields = clients[0].get(idle.GET[1:])
        require(fields.get("Connection", "").lower() != "close", "no waiter")
        sleep(.03)
        require(not any(peer.closed() for peer in clients), "early retirement")
        trace = {}
        admitted = idle.admitted(port, trace)
        require(clients[0].reader.read(1) == b"", "wrong retirement")
        for peer in clients[1:]:
            peer.get(idle.GET[1:])
        require(proc.poll() is None, "listener exited")
        return dict(trace=trace, passed=admitted < idle.LIMIT, survivors=len(clients)-1)


def capture(path, binary, digest):
    with public.hosts(binary.resolve(), digest) as apps, path.open("x") as out:
        for n, app in apps.items():
            row = dict(name=n, sha256=digest)
            try:
                row.update(run(app))
            except (OSError, AssertionError, ValueError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)


def replay(path, digest):
    failed = False
    for line, n in zip(path.read_text().splitlines(), public.pins(digest), strict=True):
        row = json.loads(line)
        require((row["sha256"], row["name"]) == (digest, n), "arm")
        if "failure" in row:
            print(n, row["failure"])
            failed = True
            continue
        t = row["trace"]
        require(0 < t["start"] <= t["connected"] <= t["sent"] <= t["received"], "time")
        elapsed = t["received"] - t["start"]
        require(idle.LIMIT == 1 and row["survivors"] == 7 and row["passed"] is (elapsed < 10**9), "waiter")
        print(n, elapsed/10**6, row["passed"])
        failed |= not row["passed"]
    return int(failed)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path)
    variant = p.add_mutually_exclusive_group()
    variant.add_argument("--without-ring", dest="pin", action="store_const", const=WITHOUT_RING)
    variant.add_argument("--prefix-mirror", dest="pin", action="store_const", const=vacancy_gate.MIRROR)
    variant.add_argument("--drain-scratch", dest="pin", action="store_const", const=vacancy_gate.DRAIN)
    variant.add_argument("--guard-park", dest="pin", action="store_const", const=vacancy_gate.PARK)
    variant.add_argument("--occupancy", dest="pin", action="store_const", const=vacancy_gate.OCCUPANCY)
    variant.add_argument("--reply-spare", dest="pin", action="store_const", const=vacancy_gate.REPLY)
    variant.add_argument("--armed-idle", dest="pin", action="store_const", const=vacancy_gate.ARMED)
    variant.add_argument("--armed-move", dest="pin", action="store_const", const=vacancy_gate.ARMED_MOVE)
    variant.add_argument("--worker-buffers", dest="pin", action="store_const", const=vacancy_gate.WORKER_BUFFERS)
    variant.add_argument("--lone-head", dest="pin", action="store_const", const=vacancy_gate.LONE_HEAD)
    variant.add_argument("--head-spare", dest="pin", action="store_const", const=vacancy_gate.HEAD)
    variant.add_argument("--parent-watch", dest="pin", action="store_const", const=vacancy_gate.PARENT)
    args = p.parse_args()
    digest = args.pin or public.QUIET
    if args.capture:
        capture(args.file, args.capture, digest)
    raise SystemExit(replay(args.file, digest))
