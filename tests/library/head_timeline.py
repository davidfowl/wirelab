"""Observe #100 on native Linux x86-64 without changing the server binary.

Use one trace per worker. An accept identifies a connection by the client's
ephemeral port, not by a descriptor number that the next accept can reuse.
Only the disposable loopback fixture runs under strace.
"""
import argparse
from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import socket
import struct
import tempfile
import time

from tests.library import outcomes

GET = outcomes.GET % b"/ok"
PARTIAL = outcomes.POST % b"/ok" + outcomes.FIXED + b"\r\nab"
BODY_CASES = ("body deadline", "early host timeout")
BUDGET = outcomes.SHORT
EARLY = BUDGET // 10
DELAY = BUDGET + BUDGET // 2
INTERRUPT = BUDGET // 6
INJECT = {
    "late return": f"read:delay_exit={DELAY}ms:when=1",
    "write failure": "sendmsg:error=EPIPE:when=1",
    "early host timeout": "read:error=EAGAIN:when=2",
    "read failure": "read:error=EIO:when=2",
    "interrupted": f"read:error=EINTR:delay_exit={INTERRUPT}ms:when=2",
}


@dataclass(frozen=True)
class Event:
    us: int
    name: str
    value: int = 0


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def now():
    # strace -ttt uses wall time. The server has its own monotonic clock.
    return time.time_ns() // 1000


def connection(directory, port):
    """From accept return through SHUT_WR. Later reads only drain the socket."""
    found = []
    for trace in directory.glob("worker.*"):
        lines = trace.read_text().splitlines()
        for i, line in enumerate(lines):
            if f"sin_port=htons({port})" not in line:
                continue
            result = re.fullmatch(r"([\d.]+) accept4?\(.*\)\s+= (\d+) <([\d.]+)>", line)
            if result:
                found.append((lines[i+1:], result))
    check(len(found) == 1, f"expected one accept for client port {port}, got {len(found)}")
    lines, result = found[0]
    # The first timestamp denotes entry, possibly long before connect.
    accepted = int((Decimal(result[1]) + Decimal(result[3])) * 1_000_000)
    yield Event(accepted, "accepted")
    fd = int(result[2])
    for line in lines:
        poll = re.fullmatch(
            r"([\d.]+) poll\(\[\{fd=(\d+), events=POLLIN\}\], 1, (\d+)\)\s+= (\d+) .*<([\d.]+)>", line)
        if poll and int(poll[2]) == fd:
            start, ms, result, elapsed = Decimal(poll[1]), int(poll[3]), int(poll[4]), Decimal(poll[5])
            check(result in (0, 1) and ms > 0, f"bad readiness wait {line}")
            yield Event(int(start * 1_000_000), "poll", ms * 1000)
            yield Event(int((start + elapsed) * 1_000_000), "ready" if result else "idle expiry")
            continue
        call = re.fullmatch(r"([\d.]+) (\w+)\((\d+)(.*)\)\s+= (-?\d+)(.*)", line)
        if not call:
            continue
        stamp, op, handle, args, count, info = call.groups()
        at = int(Decimal(stamp) * 1_000_000)
        if op == "write" and handle == "1":
            report = quoted(args).rstrip(b"\n").decode("ascii")
            check(report in outcomes.OUTCOMES, f"unexpected worker report {report}")
            yield Event(at, report)
        if int(handle) != fd:
            continue
        n = int(count)
        if op == "setsockopt" and "SO_RCVTIMEO" in args:
            check(n == 0, "timeout setup failed")
            sec, us = struct.unpack("<qq", quoted(args))
            yield Event(at, "armed", sec * 1_000_000 + us)
        elif op == "read":
            if n < 0:
                # strace timestamps entry. Place errno at the estimated
                # syscall exit. A deliberate exit delay is extra time.
                elapsed = re.search(r"<([\d.]+)>$", info)
                check(elapsed, f"missing syscall duration {line}")
                end = at + int(Decimal(elapsed[1]) * 1_000_000)
                yield Event(end, info.split()[0])
            else:
                yield Event(at, "read" if n else "EOF", n)
        elif op == "sendmsg":
            yield Event(at, "write" if n > 0 else info.split()[0], n)
        elif op == "shutdown" and "SHUT_WR" in args:
            check(n == 0, "shutdown failed")
            yield Event(at, "FIN")
            return
        elif op == "close":
            break
    raise AssertionError("missing shutdown on accepted descriptor")


def quoted(args):
    # -xx prints even printable bytes as hex, including the timeval.
    return bytes.fromhex(args.split('"')[1].replace("\\x", ""))


def drive(host, case):
    events = []
    with host.connect() as peer:
        port = peer.getsockname()[1]
        events.append(Event(now(), "connected"))
        if case in ("read failure", "interrupted"):
            peer.sendall(GET)
            outcomes.read_ok(peer)
            host.expect("Completed")
        if case == "late client":
            time.sleep(DELAY / 1000)
        elif case == "early close":
            time.sleep(BUDGET / 2000)
        events.append(Event(now(), "sending"))
        try:
            peer.sendall(PARTIAL if case in BODY_CASES else GET)
            events.append(Event(now(), "sent"))
        except BrokenPipeError:
            events.append(Event(now(), "broken pipe"))
        if case in ("prompt", "interrupted"):
            outcomes.read_ok(peer)
            host.expect("Completed")
            peer.shutdown(socket.SHUT_WR)
        elif case == "late return":
            host.expect("HeaderTimeout")
        elif case == "body deadline":
            host.expect("BodyTimeout")
        elif case in ("early host timeout", "write failure"):
            host.expect("TransportFailed")
        check(peer.recv(1) == b"", f"{case} received unexpected response bytes")
        events.append(Event(now(), "client EOF"))
    return port, events


def verify_idle(server, budget):
    # #131. An idle expiry no longer waits for a blocking read to return
    # EAGAIN. Check the duration of the actual poll and the ensuing FIN.
    names = [e.name for e in server]
    check(names == ["accepted", "poll", "idle expiry", "FIN"], f"idle close got {names}")
    accepted, poll, expired, fin = server
    check(accepted.us <= poll.us and expired.us <= fin.us, "idle clock order changed")
    check(0 < poll.value <= budget * 1000, "wrong idle timeout")
    check(expired.us - poll.us >= poll.value, "poll ended before timeout")
    check(fin.us - accepted.us >= budget * 1000, "idle close preceded deadline")


def verify(case, server, client):
    # Independent checks on the wire, the ten totals and this worker's calls.
    names = [e.name for e in server]
    send = next(e for e in client if e.name == "sending")
    if case in ("late client", "early close"):
        verify_idle(server, EARLY if case == "early close" else BUDGET)
        check(server[-1].us < send.us, "client did not miss the idle window")
        if case == "early close":
            check(send.us < server[0].us + BUDGET * 1000, "client missed the early-close window")
        return

    # Only an unbuffered first byte uses poll. Subsequent refills still
    # arm the read timeout directly. Verify both stages before isolating
    # the read and write calls for the original #100 checks below.
    header_us = (outcomes.LONG if case in BODY_CASES else BUDGET) * 1000
    for i, event in enumerate(server):
        if event.name != "poll":
            continue
        check(names[i+1:i+3] == ["ready", "armed"], f"{case} got {names}")
        check(0 < event.value <= header_us, "poll exceeded the header budget")
        if names[i-1] == "EINTR":
            # The injected delay spends the previous read budget. poll
            # rounds the residual time up to the next whole millisecond.
            check(names[i-2] == "armed", "missing interrupted read budget")
            residual = server[i-2].value - INTERRUPT * 1000
            check(event.value <= ((residual + 999) // 1000) * 1000, "interruption renewed poll")
        duration = server[i+1].us - event.us
        armed = server[i+2].value
        # strace timestamps and SO_RCVTIMEO have microsecond precision.
        check(0 < armed <= event.value and duration + armed <= event.value + 2,
              "read exceeded readiness budget")
    after = [names[i-1] for i, name in enumerate(names) if name == "poll"]
    wanted = ["accepted"]
    if case in ("prompt", "read failure", "interrupted"):
        wanted.append("Completed")
    if case == "interrupted":
        wanted.extend(["EINTR", "Completed"])
    check(after == wanted, f"{case} readiness waits after {after}")
    check(all(a.us <= b.us for a, b in zip(server, server[1:])), "clock order changed")
    server = [e for e in server if e.name not in ("poll", "ready")]
    names = [e.name for e in server]
    success = ["read", "write", "Completed", "armed"]
    expected = {
        "prompt": [*success, "EOF"],
        "late return": ["read", "HeaderTimeout"],
        "write failure": ["read", "EPIPE", "TransportFailed"],
        "read failure": [*success, "EIO"],
        "body deadline": ["read", "armed", "EAGAIN", "BodyTimeout"],
        "early host timeout": ["read", "armed", "EAGAIN", "TransportFailed"],
        "interrupted": [*success, "EINTR", "armed", *success, "EOF"],
    }
    check(names == ["accepted", "armed", *expected[case], "FIN"], f"{case} got {names}")
    request = PARTIAL if case in BODY_CASES else GET
    check(all(e.value == len(request) for e in server if e.name == "read"), "expected one fixture write per read")
    start, armed = server[:2]
    limit = BUDGET * 1000
    if case in BODY_CASES:
        armed = server[3]
        report = server[5]
        check((report.us - armed.us >= armed.value) == (case == "body deadline"),
              f"unexpected time of {report.name} relative to body deadline")
    check(0 < armed.value <= limit, f"unexpected read timeout {armed.value}")
    if case == "late return":
        check(server[2].us - start.us < limit and server[3].us - armed.us >= armed.value,
              "delayed read did not span expiry")
        check(next(e for e in client if e.name == "sent").us < armed.us + armed.value,
              "late send cannot demonstrate a late read return")
    elif case == "interrupted":
        before, after = server[5], server[7]
        check(0 < after.value <= before.value - INTERRUPT * 1000,
              f"interruption renewed the budget {before.value} -> {after.value}")
    elif case == "write failure":
        check(server[3].us - start.us < limit, "write control did not answer promptly")


def check_poll_controls(server, client):
    # Keep the observed read budget intact. Checking SO_RCVTIMEO alone
    # would miss both an oversized wait and renewal after interruption.
    retry = next(i + 1 for i, event in enumerate(server) if event.name == "EINTR")
    for index, ms, reason in ((1, outcomes.LONG, "poll exceeded the header budget"),
                              (retry, BUDGET, "interruption renewed poll")):
        changed = server.copy()
        changed[index] = Event(server[index].us, "poll", ms * 1000)
        try:
            verify("interrupted", changed, client)
        except AssertionError as error:
            if str(error) != reason:
                raise
        else:
            raise AssertionError(f"missed control: {reason}")


def run(binary, mode, case):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        command = ["strace", "-ff", "-ttt", "-T", "-xx", "-s", "16", "-o", str(root / "worker"),
                   "-e", "trace=accept,accept4,poll,setsockopt,read,write,sendmsg,shutdown,close"]
        if case in INJECT:
            command.extend(["-e", "inject=" + INJECT[case]])
        command.extend([binary, mode])
        idle_port = None
        options = ({"body": True} if case in BODY_CASES else
                   {"header_ms": EARLY if case == "early close" else BUDGET})
        with outcomes.Server(command, **options) as host:
            if case == "prompt":
                with host.connect() as idle:
                    idle_port = idle.getsockname()[1]
                    check(idle.recv(1) == b"", "expected idle EOF")
            port, client = drive(host, case)
            host.stop("Drained")
        if idle_port is not None:
            idle = list(connection(root, idle_port))
            verify_idle(idle, BUDGET)
        server = list(connection(root, port))
        verify(case, server, client)
        if case == "interrupted":
            check_poll_controls(server, client)
        origin = server[0].us
        timeline = sorted(server + client, key=lambda e: e.us)
        print(mode, case, " ".join(f"{e.name}@{(e.us-origin)/1000:.2f}" for e in timeline), flush=True)
        row = dict(mode=mode, case=case, port=port, events=[asdict(e) for e in timeline])
        if idle_port is not None:
            row.update(idle_port=idle_port, idle=[asdict(e) for e in idle])
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", default=Path("src/rattle/bazel-bin/handler_checks"))
    parser.add_argument("--json", type=Path, help="save the observed event order and timings")
    args = parser.parse_args()
    path = args.binary.resolve(strict=True)
    data = path.read_bytes()
    check(data == path.with_suffix(".verdict").read_bytes(), "binary differs from native verdict")
    sha = hashlib.sha256(data).hexdigest()
    print("Native handler SHA-256", sha, flush=True)
    rows = [run(path, mode, case) for mode in ("--outcomes", "--outcomes-buffered")
            for case in ("prompt", "early close", "late client", "body deadline", *INJECT)]
    if args.json:
        args.json.write_text(json.dumps(dict(sha256=sha, runs=rows), indent=2) + "\n")


if __name__ == "__main__":
    main()
