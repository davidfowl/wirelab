"""Measure just the pause with eight held prefixes and one queued request."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path
from select import select
from time import monotonic_ns, process_time_ns, sleep

from bench.library import memory, process_clock
from . import public, vacancy_gate
from ..gates import require
from ..split import listener, idle_slots as idle

PINS = {"reply": vacancy_gate.REPLY, "armed": vacancy_gate.ARMED}


def plan(reverse):
    pairs = [(n, name) for n in ("1", "2", "4") for name in (reversed(PINS) if n == "2" else PINS)]
    return pairs[::-1] if reverse else pairs


def check(app, row):
    with listener(str(app)) as (proc, port), ExitStack() as stack:
        clock = process_clock(proc.pid)
        peers = [stack.enter_context(idle.Client(port)) for _ in range(8)]
        for peer in peers:
            fields = peer.get(idle.GET + idle.GET[:1])
            require(fields.get("Connection", "").lower() != "close", "early close")
        row["start"] = monotonic_ns()
        waiter = stack.enter_context(idle.Client(port))
        waiter.peer.sendall(idle.GET)
        row["sent"] = monotonic_ns()
        sleep(.05)
        row["begin"] = monotonic_ns()
        server, client = clock(), process_time_ns()
        sleep(.2)
        row.update(server_ns=clock()-server, client_ns=process_time_ns()-client, end=monotonic_ns())
        require(not select([p.peer for p in [*peers, waiter]], [], [], 0)[0], "premature reply or EOF")
        row["suffix"] = monotonic_ns()
        fields = peers[0].get(idle.GET[1:])
        row["announced"] = fields.get("Connection", "").lower() == "close"
        waiter.reply()
        row["verified"] = monotonic_ns()
        row["passed"] = row["verified"] - row["start"] < idle.LIMIT * 10**9
        require(peers[0].reader.read(1) == b"", "missing EOF")
        for p in peers[1:]:
            p.get(idle.GET[1:])
        require(proc.poll() is None, "server exit")
        row.update(survivors=7, peak_kib=memory(proc.pid, "status", "VmHWM"))


def capture(path, binaries, reverse):
    with ExitStack() as stack, path.open("x") as out:
        apps = {k: stack.enter_context(public.hosts(binary.resolve(), PINS[k]))
                for k, binary in zip(PINS, binaries, strict=True)}
        for n, name in plan(reverse):
            row = dict(watches=n, name=name, sha256=PINS[name])
            try:
                check(apps[name][n], row)
            except (AssertionError, ValueError, OSError, RuntimeError) as e:
                row["failure"] = repr(e)
            print(json.dumps(row), file=out, flush=True)


def validate(row, n, name):
    require("failure" not in row, row.get("failure"))
    require((row["watches"], row["name"], row["sha256"]) == (n, name, PINS[name]), "identity")
    require(0 < row["start"] <= row["sent"] <= row["begin"] - 50_000_000 and
            row["begin"] + 200_000_000 <= row["end"] <= row["suffix"] <= row["verified"], "timeline")
    wait = row["verified"] - row["start"]
    require(row["survivors"] == 7 and type(row["announced"]) is bool, "incomplete")
    require(row["server_ns"] >= 0 and min(row["client_ns"], row["peak_kib"]) > 0, "resources")
    require(idle.LIMIT == 1 and row["passed"] is (wait < 10**9), "deadline")
    return wait


def replay(path, reverse):
    failed = False
    for line, (n, name) in zip(path.read_text().splitlines(), plan(reverse), strict=True):
        row = json.loads(line)
        wait = validate(row, n, name)
        failed |= not row["passed"]
        print(n, name, row["server_ns"], row["client_ns"], row["peak_kib"],
              row["end"] - row["begin"], wait, row["announced"])
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
