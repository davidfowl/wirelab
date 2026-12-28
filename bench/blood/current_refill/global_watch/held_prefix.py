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
MOVE = {"release": vacancy_gate.RELEASE_MOVE, "armed": vacancy_gate.ARMED_MOVE}


def plan(reverse, pins=PINS):
    pairs = [(n, name) for n in ("1", "2", "4") for name in (reversed(pins) if n == "2" else pins)]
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


def capture(path, binaries, reverse, pins=PINS):
    with ExitStack() as stack, path.open("x") as out:
        apps = {k: stack.enter_context(public.hosts(binary.resolve(), pins[k]))
                for k, binary in zip(pins, binaries, strict=True)}
        for n, name in plan(reverse, pins):
            row = dict(watches=n, name=name, sha256=pins[name])
            try:
                check(apps[name][n], row)
            except (AssertionError, ValueError, OSError, RuntimeError) as e:
                row["failure"] = repr(e)
            print(json.dumps(row), file=out, flush=True)


def validate(row, n, name, pins=PINS):
    require("failure" not in row, row.get("failure"))
    require((row["watches"], row["name"], row["sha256"]) == (n, name, pins[name]), "identity")
    require(0 < row["start"] <= row["sent"] <= row["begin"] - 50_000_000 and
            row["begin"] + 200_000_000 <= row["end"] <= row["suffix"] <= row["verified"], "timeline")
    wait = row["verified"] - row["start"]
    require(row["survivors"] == 7 and type(row["announced"]) is bool, "incomplete")
    require(row["server_ns"] >= 0 and min(row["client_ns"], row["peak_kib"]) > 0, "resources")
    require(idle.LIMIT == 1 and row["passed"] is (wait < 10**9), "deadline")
    if pins == MOVE:
        require(row["announced"], "unannounced close")
    return wait


def replay(path, reverse, pins=PINS, trace=None):
    failed = False
    events = []
    for line, (n, name) in zip(path.read_text().splitlines(), plan(reverse, pins), strict=True):
        row = json.loads(line)
        wait = validate(row, n, name, pins)
        failed |= not row["passed"]
        if trace:
            suffix = (row["suffix"] - row["start"]) // 1_000_000
            verdict = "holds" if row["passed"] else "violates partial_admission"
            events.append(f'trace "{name} watches {n}"\n  expect {verdict}\n'
                          f'  partial_wait(1) 0\n  first_suffix(1) {suffix}\n'
                          f'  partial_verified(1) {wait // 1_000_000}\n')
        print(n, name, row["server_ns"], row["client_ns"], row["peak_kib"],
              row["end"] - row["begin"], wait, row["announced"])
    if trace:
        with trace.open("x") as stream:
            stream.writelines(events)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--armed-move", action="store_true")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    pins = MOVE if args.armed_move else PINS
    if args.capture:
        capture(args.path, args.capture, args.reverse, pins)
    raise SystemExit(replay(args.path, args.reverse, pins, args.trace))
