"""One downstream TCP connection, one relay and a saturated public listener."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import io
import json
from pathlib import Path
import re
import select
import socket
from time import monotonic_ns as now, sleep

from tests.interop import server
from tests.library import idle_slots as idle
from tests.library.consumers import request, response

FIRST = idle.GET
SECOND = request(b"GET", b"/second", b"Connection: close\r\n")
CLOSE = request(b"GET", b"/", b"Connection: close\r\n")
PREFIX = SECOND[:1]
MODES = ("hold", "forward", "stale")
MS = 1_000_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_reply(reader, second=False, close=False):
    expected = b"Not found" if second else idle.HELLO
    lines = []
    while True:
        line = reader.readline(8192)
        require(line.endswith(b"\r\n") and len(lines) < 64, "missing or oversized head")
        lines.append(line)
        if line == b"\r\n":
            break
    wire = b"".join(lines) + reader.read(len(expected))
    check_reply(wire, second, close)
    return wire


def check_reply(wire, second, close):
    head, separator, _ = wire.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    require(separator and len(lines) < 63 and all(
        b"\r" not in line and b"\n" not in line and len(line) <= 8190 for line in lines
    ), "wrong head boundaries")
    reader = io.BytesIO(wire)
    fields = response(reader, 404 if second else 200, b"Not found" if second else idle.HELLO)
    require(not reader.read(), "extra response bytes")
    options = [value.lower() for value in fields.get_all("Connection", [])]
    require(options == ["close"] if close else options in ([], ["keep-alive"]), "wrong persistence")


def connect(stack, port):
    peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), 4))
    return peer, stack.enter_context(peer.makefile("rb"))


def finish(peer, reader, suffix):
    peer.sendall(suffix)
    peer.shutdown(socket.SHUT_WR)
    wire = read_reply(reader, close=True)
    require(reader.read(1) == b"", "missing close")
    return wire


def observe(waiter):
    # Never consume the reply here. Readiness can also mean EOF. Only
    # the complete response check below establishes successful delivery.
    start = now()
    require(select.select([waiter], [], [], 4)[0], "waiter never readable")
    return start, now()


def exercise(port, slots, mode):
    events = []

    def mark(event, data=b""):
        events.append([event, now(), data.hex()])

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.settimeout(4)
        client, downstream = connect(stack, listener.getsockname()[1])
        relay = stack.enter_context(listener.accept()[0])
        relay.settimeout(4)
        source = stack.enter_context(relay.makefile("rb"))

        pins = [connect(stack, port) for _ in range(slots - 1)]
        for peer, reader in pins:
            peer.sendall(FIRST + PREFIX)
            read_reply(reader)
        sleep(idle.SETTLE)
        old, previous = connect(stack, port)
        client.sendall(FIRST + PREFIX)
        beginning = source.read(len(FIRST) + 1)
        require(beginning == FIRST + PREFIX, "wrong downstream prefix")
        mark("downstream", beginning)
        cut = len(FIRST) + int(mode == "forward")
        mark("upstream", beginning[:cut])
        old.sendall(beginning[:cut])
        first = read_reply(previous)
        relay.sendall(first)
        require(read_reply(downstream) == first, "changed first response")
        mark("first", first)

        def waiter_reply():
            started, readable = observer.result()
            receipt.update(started=started, readable=readable, read=now())
            wire = read_reply(waiting, close=True)
            mark("admitted", wire)
            require(waiting.read(1) == b"", "waiter did not close")
            receipt["eof"] = now()
            waiting.close()
            waiter.close()

        mark("queued")
        waiter, waiting = connect(stack, port)
        waiter.sendall(CLOSE)
        waiter.shutdown(socket.SHUT_WR)
        mark("waiter_sent")
        receipt = {}
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        observer = pool.submit(observe, waiter)
        if mode == "forward":
            require(not select.select([waiter, old], [], [], idle.SETTLE)[0], "premature progress or EOF")
            mark("quiet")
        else:
            require(previous.read(1) == b"", "expected EOF on idle upstream")
            mark("retired")
            if mode == "hold":
                previous.close()
                old.close()
            waiter_reply()

        client.sendall(SECOND[1:])
        suffix = source.read(len(SECOND) - 1)
        require(suffix == SECOND[1:], "wrong downstream suffix")
        mark("suffix", suffix)
        wire = beginning[cut:] + suffix
        if mode == "stale":
            # Negative control. A successful local send after observed EOF
            # cannot bring a second reply back on the retired connection.
            mark("stale", wire)
            try:
                old.sendall(wire)
            except (BrokenPipeError, ConnectionResetError):
                mark("write_failed")
            else:
                require(previous.read(1) == b"", "unexpected stale reply")
                mark("no_reply")
        else:
            if mode == "hold":
                peer, reader = connect(stack, port)
                mark("fresh", wire)
            else:
                peer, reader = old, previous
                mark("same", wire)
            peer.sendall(wire)
            peer.shutdown(socket.SHUT_WR)
            second = read_reply(reader, second=True, close=True)
            require(reader.read(1) == b"", "extra upstream reply")
            relay.sendall(second)
            require(read_reply(downstream, second=True, close=True) == second, "changed second reply")
            mark("second", second)

        relay.shutdown(socket.SHUT_WR)
        require(downstream.read(1) == b"", "extra downstream reply")
        mark("closed")
        if mode == "forward":
            waiter_reply()
        for peer, reader in pins:
            finish(peer, reader, CLOSE[1:])
        mark("recovered")
    return dict(mode=mode, pins=len(pins), events=events, receipt=receipt)


def validate(row, language, *, legacy=False):
    mode = row["mode"]
    names = ["downstream", "upstream", "first", "queued", "waiter_sent"]
    if mode == "forward":
        names += ["quiet", "suffix", "same", "second", "closed", "admitted"]
    else:
        names += ["retired", "admitted", "suffix"]
        if mode == "hold":
            names += ["fresh", "second", "closed"]
        elif mode == "stale":
            outcome = row["events"][-3][0]
            require(outcome in ("write_failed", "no_reply"), "no stale failure")
            names += ["stale", outcome, "closed"]
        else:
            raise ValueError(mode)
    names.append("recovered")
    require(row["pins"] == idle.SLOTS[language] - 1, "wrong slot count")
    require([e[0] for e in row["events"]] == names, "wrong events")
    times = {k: t for k, t, _ in row["events"]}
    require(all(type(t) is int and t >= 0 for t in times.values()) and
            list(times.values()) == sorted(times.values()), "wrong time order")
    data = {k: bytes.fromhex(value) for k, _, value in row["events"] if value}
    expected = dict(downstream=FIRST + PREFIX, upstream=FIRST + (PREFIX if mode == "forward" else b""),
                    suffix=SECOND[1:])
    expected[{"hold": "fresh", "forward": "same", "stale": "stale"}[mode]] = SECOND[1:] if mode == "forward" else SECOND
    check_reply(data.pop("first"), False, False)
    check_reply(data.pop("admitted"), False, True)
    if mode != "stale":
        check_reply(data.pop("second"), True, True)
    require(data == expected, "request bytes or connection differ")
    if mode == "forward":
        require(times["quiet"] - times["waiter_sent"] >= idle.SETTLE * 1e9, "short silence")
    else:
        elapsed = times["retired"] - times["upstream"]
        # A 100-tick difference spans strictly more than 99 ms at
        # millisecond resolution, even across a tick boundary.
        minimum = (idle.IDLE_MS - 1) * MS + 1 if language == "csharp" else idle.IDLE_MS * MS
        require(elapsed >= minimum, "early EOF")
        require(times["admitted"] - times["queued"] < idle.LIMIT * 1e9, "idle admission missed")
    if not legacy:
        receipt = row.get("receipt", {})
        require(set(receipt) == {"started", "readable", "read", "eof"}
                and all(type(t) is int for t in receipt.values()), "missing receipt clocks")
        # The client deliberately reads late. Even if the 300 ms quiet
        # window elapsed, all slots are still pinned until the suffix.
        if mode == "forward":
            require(receipt["started"] <= times["quiet"], "observer started after quiet window")
            require(receipt["readable"] >= times["same"], "waiter readable before suffix")
        before, after = ("closed", "recovered") if mode == "forward" else ("retired", "suffix")
        require(times["waiter_sent"] <= receipt["started"] <= receipt["readable"]
                <= receipt["read"] <= times["admitted"] <= receipt["eof"] <= times[after]
                and times[before] <= receipt["read"], "wrong waiter clock order")
    return (times["admitted"] - times["queued"]) / MS


# Only the two original files predate the independent waiter observation.
LEGACY = {
    "blood": "d0dd4d8c927cb4bf838ce06501889b66efc497c822be33b69d956abb926711c5",
    "csharp": "2018f17c98c2c4aeafe335c073fa0c1011819a7896e77b9567e7049c22a65c41",
}
FILES = {
    "csharp": ("examples/csharp/bin/Release/net11.0/Example.dll",
               "examples/csharp/bin/Release/net11.0/Http11.dll"),
    "blood": ("examples/blood/hello",),
    "rattle": ("src/rattle/bazel-bin/hello", "src/rattle/bazel-bin/hello.verdict"),
}


def build_ids(language):
    files = FILES[language]
    require(idle.EXAMPLES[language][0][-1] == files[0], "unexpected example path")
    if language == "rattle":
        require(Path(files[0]).read_bytes() == Path(files[1]).read_bytes(),
                "native verified Rattle example required")
    return {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in files}


def load(path, *, check_builds=False):
    raw = path.read_bytes()
    artifact = json.loads(raw)
    language = artifact["language"]
    require(language in FILES and path.stem == language, "wrong trace language")
    builds = artifact.get("builds", {})
    require(set(builds) == set(FILES[language]) and all(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
        for value in builds.values()), "wrong build records")
    if language == "rattle":
        require(len(set(builds.values())) == 1, "native verdict differs")
    if check_builds:
        require(builds == build_ids(language), "different local build")
    legacy = hashlib.sha256(raw).hexdigest() == LEGACY.get(language)
    require([row["mode"] for row in artifact["runs"]] == list(MODES), "wrong modes")
    for row in artifact["runs"]:
        validate(row, language, legacy=legacy)
    return artifact


def capture(language):
    command, port = idle.EXAMPLES[language]
    builds = build_ids(language)
    rows = []
    for mode in MODES:
        with server([*command, str(port)], port):
            row = exercise(port, idle.SLOTS[language], mode)
            print(language, mode, round(validate(row, language), 3), "ms", flush=True)
            rows.append(row)
    require(builds == build_ids(language), "binary changed during capture")
    return dict(language=language, builds=builds, runs=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", choices=idle.SLOTS)
    action.add_argument("--replay", type=Path, nargs="+")
    parser.add_argument("--keep", type=Path)
    parser.add_argument("--check-builds", action="store_true", help="compare replay to local binaries")
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.capture):
        parser.error("enable assertions and supply --keep only for capture")
    if args.capture:
        if args.keep.stem != args.capture or args.check_builds:
            parser.error("capture requires --keep PATH/LANGUAGE.json and always checks builds")
        result = capture(args.capture)
        with args.keep.open("x") as out:
            print(json.dumps(result, indent=2), file=out)
    else:
        for path in args.replay:
            result = load(path, check_builds=args.check_builds)
            for row in result["runs"]:
                times = {key: t for key, t, _ in row["events"]}
                print(result["language"], row["mode"], "body ms",
                      round((times["admitted"] - times["queued"]) / MS, 3))
                if "receipt" in row:
                    print("  from queue in ms", {key: round((t - times["queued"]) / MS, 3)
                                                for key, t in row["receipt"].items()})
