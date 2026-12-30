"""Stop one shared-budget listener while a different host still owes a reply."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from tests.library.body_budget import ADAPTERS, CHUNKS, Peer, Servers, THREE, UPLOAD

CAPACITY = 4
SCHEDULES = ((2, 2), (1, 3))


def fixed(n):
    return UPLOAD % (b"Content-Length: %d" % n)


def finish(peer, size):
    peer.send(b"x" * size)
    status = peer.status()
    with peer.socket.makefile("rb") as reader:
        if reader.read(3) != b"ok":
            raise ValueError("expected exactly the handler's two bytes and EOF")
    return status


def schedule(command, separate_stream, stopped, held):
    events = []

    def record(name, value):
        events.append([name, value])

    with Servers(command, CAPACITY, separate_stream) as servers:
        first, other, host, observer = servers.ports[:4]

        def free():
            return servers.report("free", observer)

        # Hold Expect grants without sending either payload. The observer
        # runs on the fourth port because a custom host serves serially.
        with Peer(host, fixed(held)) as survivor:
            record("survivor grant", survivor.status())
            record("survivor alone", free())
            with Peer(first, fixed(stopped)) as stuck:
                record("stopping grant", stuck.status())
                record("both held", free())
                servers.stop()  # waits for the stopping listener to join
                record("after stop", free())
                if stuck.socket.recv(1):
                    raise ValueError("stopped upload received a response after Continue")
                record("stopped EOF", True)
                refusals = [("fixed three", THREE), ("chunked", CHUNKS)]
                if stopped == 1:
                    refusals.append(("fixed two", fixed(2)))
                for name, request in refusals:
                    with Peer(other, request) as probe:
                        status = probe.status()
                        record(name, status)
                        if status == 503 and probe.socket.recv(1):
                            raise ValueError("unexpected content after refusal")
                record("after refusals", free())
                with Peer(other, fixed(stopped)) as contender:
                    status = contender.status()
                    record("contender grant", status)
                    if status == 100:
                        record("full again", free())
                        record("contender reply", finish(contender, stopped))
                record("after contender EOF", free())
                record("survivor reply", finish(survivor, held))
                record("after survivor EOF", free())
    return events


def expected(stopped, held):
    residual = CAPACITY - held
    return [["survivor grant", 100], ["survivor alone", residual],
            ["stopping grant", 100], ["both held", residual - stopped],
            ["after stop", residual], ["stopped EOF", True],
            ["fixed three", 503], ["chunked", 503],
            *([["fixed two", 503]] if residual == 1 else []), ["after refusals", residual],
            ["contender grant", 100], ["full again", residual - stopped],
            ["contender reply", 200], ["after contender EOF", residual],
            ["survivor reply", 200], ["after survivor EOF", CAPACITY]]


def check(data, name):
    if name not in ADAPTERS or data.get("adapter") != name:
        raise ValueError("invalid adapter")
    for field in (("sha256", "library_sha256") if name == ".NET 11" else ("sha256",)):
        if not isinstance(data.get(field), str) or not re.fullmatch("[0-9a-f]{64}", data[field]):
            raise ValueError(f"invalid {field}")
    for row, (stopped, held) in zip(data["runs"], SCHEDULES, strict=True):
        if (type(row["stopped"]) is not int or type(row["held"]) is not int or
                (row["stopped"], row["held"]) != (stopped, held)):
            raise ValueError("wrong reservation sizes")
        for event, (label, value) in zip(row["events"], expected(stopped, held), strict=True):
            if event != [label, value] or type(event[1]) is not type(value):
                raise ValueError(f"{stopped}+{held}: expected {label} = {value}, got {event}")


def identity(name, command):
    # The adapter immediately precedes --body-budget, even under the dotnet launcher.
    binary = Path(command[-2])
    contents = binary.read_bytes()
    hashes = dict(sha256=sha256(contents).hexdigest())
    if name == ".NET 11":
        hashes["library_sha256"] = sha256(binary.with_name("Http11.dll").read_bytes()).hexdigest()
    elif name == "Native Rattle":
        verdict = binary.with_suffix(".verdict")
        if binary.samefile(verdict) or not contents or verdict.read_bytes() != contents:
            raise ValueError("expected a separate matching native verdict")
    return hashes


def capture(name):
    command = ADAPTERS[name]
    hashes = identity(name, command)
    separate_stream = name in (".NET 11", "Native Rattle")
    runs = [dict(stopped=s, held=h, events=schedule(command, separate_stream, s, h)) for s, h in SCHEDULES]
    if identity(name, command) != hashes:
        raise ValueError("adapter changed during measurement")
    return dict(adapter=name, **hashes, runs=runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", choices=ADAPTERS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.keep:
        data = capture(args.adapter)
        with args.keep.open("x") as output:
            json.dump(data, output, indent=2)
            output.write("\n")
    check(json.loads((args.keep or args.replay).read_text()), args.adapter)
    print(args.adapter, "verified both survivor schedules")


if __name__ == "__main__":
    main()
