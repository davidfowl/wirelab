"""Check service on a new connection while one of two workers holds cleanup."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import select
import socket
import subprocess
from time import monotonic

from conformance.run import HOST, TIMEOUT, child, equal
from ..report import require
from ..room.eight.refund.parked import capture as credit

STARTS = range(1, 5)
ARCHIVE = Path(__file__).with_name("race.jsonl")
PIN = "65c86c51d0e4466f03acfc1b706716c850d6d0c04b9d110b09dc71a88c028bea"


def event(stream):
    # Unbuffered pipe. A partial line must not defeat the deadline.
    until = monotonic() + TIMEOUT
    raw = bytearray()
    while len(raw) < 32:
        remaining = until - monotonic()
        if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
            raise TimeoutError(f"worker event incomplete: {raw!r}")
        byte = stream.read(1)
        require(byte, "unexpected worker EOF")
        if byte == b"\n":
            if raw == b"stopped":
                return ["stopped"]
            name, index = raw.decode("ascii").split(" ")
            require(index in ("0", "1") and name != "expired", f"worker event: {raw!r}")
            return [name, int(index)]
        raw.extend(byte)
    raise ValueError("oversized worker event")


def check(events):
    # These are controller observations. Pipe output can precede reading a reply.
    require(len(events) == 14, "incomplete schedule")
    first, second = events[2][1], events[5][1]
    require({first, second} == {0, 1}, "workers did not both arm")
    claims = dict(events[6:8])
    require(set(claims) == {"held", "kept"} and set(claims.values()) == {0, 1}, "cleanup owners")
    expected = []
    for i, owner in enumerate((first, second), 1):
        expected.extend([["open", i], ["free", i, credit.LARGEST], ["armed", owner]])
    expected.extend(events[6:8])
    expected.extend([["open", 3], ["free", 3, credit.LARGEST], ["served", claims["kept"]],
                     ["released", claims["held"]], ["closed"], ["stopped"]])
    equal(events, expected, "worker handoff")


def trial(binary):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(binary.resolve()), str(port), "2", str(credit.LARGEST)]
    events = []
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin:
        with ExitStack() as stack:
            sockets = []
            for number in (1, 2, 3):
                peer = credit.connect(stack, port, proc)
                sockets.append(peer[0])
                events.append(["open", number])
                amount = credit.available(peer)
                equal(amount, credit.LARGEST, "free credit")
                events.append(["free", number, amount])
                names = (("armed",), ("armed", "held", "kept"), ("served", "released"))[number - 1]
                observed = [event(proc.stdout) for _ in names]
                if number == 2:
                    equal(observed[0][0], "armed", "second barrier")
                    equal(sorted(e[0] for e in observed[1:]), ["held", "kept"], "both decisions")
                    require(not select.select([proc.stdout], [], [], 0)[0], "early handoff")
                else:
                    equal(tuple(e[0] for e in observed), names, "worker order")
                events.extend(observed)
            require(not select.select(sockets, [], [], 0)[0], "unexpected data or early EOF")
        events.append(["closed"])
        proc.stdin.close()
        events.append(event(proc.stdout))
        equal(proc.wait(timeout=TIMEOUT), 0, "server exit")
        require(select.select([proc.stdout], [], [], TIMEOUT)[0], "missing worker EOF")
        equal(proc.stdout.read(1), b"", "extra worker output")
    check(events)
    return events


def verify(rows, pin=None):
    for start, row in zip(STARTS, rows, strict=True):
        equal(row["start"], start, "fresh process order")
        digest = row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        if pin is None:
            pin = digest
        equal(digest, pin, "diagnostic build")
        check(row["events"])


def capture(binary, pin=None):
    digest, = credit.pins("Rattle", binary)
    if pin is not None:
        equal(digest, pin, "diagnostic build")
    for start in STARTS:
        events = trial(binary)
        equal(credit.pins("Rattle", binary), [digest], "changed binary")
        print(json.dumps(dict(start=start, sha256=digest, events=events), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, args.sha256)
    else:
        if args.replay.resolve() == ARCHIVE.resolve():
            require(args.sha256 in (None, PIN), "wrong archive pin")
            args.sha256 = PIN
        with args.replay.open() as source:
            verify(map(json.loads, source), args.sha256)
