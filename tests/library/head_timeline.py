"""Observe #100 on native Linux x86-64 without changing the server binary.

A quiet connection moves between threads (#270), so merge their traces by
time. An accept identifies a connection by the client's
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
PROBE = 100  # #131, milliseconds. A socket timeout here is not head expiry.
AFTER_PROBE = PROBE + PROBE // 2
RETRY = {"interrupted": ("EINTR", INTERRUPT), "probe elapsed": ("EAGAIN", PROBE)}
INJECT = {
    "late return": f"read:delay_exit={DELAY}ms:when=1",
    "after probe": f"read:delay_exit={AFTER_PROBE}ms:when=1",
    "write failure": "sendmsg:error=EPIPE:when=1",
    "early host timeout": "read:error=EAGAIN:when=2",
    "read failure": "read:error=EIO:when=2",
    **{case: f"read:error={errno}:delay_exit={delay}ms:when=2"
       for case, (errno, delay) in RETRY.items()},
}


@dataclass(frozen=True)
class Event:
    us: int
    name: str
    value: int = 0
    entered: int | None = None
    injected: bool = False


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def now():
    # strace -ttt uses wall time. The server has its own monotonic clock.
    return time.time_ns() // 1000


def connection(directory, port):
    """From accept return through SHUT_WR. Later reads only drain the socket."""
    rows = []
    for trace in directory.glob("worker.*"):
        rows.extend((Decimal(line.split(" ", 1)[0]), line) for line in trace.read_text().splitlines()
                    if re.match(r"[\d.]+ \w+\(", line))
    rows.sort(key=lambda row: row[0])
    found = []
    for _, line in rows:
        if f"sin_port=htons({port})" in line:
            result = re.fullmatch(r"([\d.]+) accept4?\(.*\)\s+= (\d+) <([\d.]+)>", line)
            if result:
                found.append(result)
    check(len(found) == 1, f"expected one accept for client port {port}, got {len(found)}")
    [result] = found
    # The first timestamp denotes entry, possibly long before connect.
    returned = Decimal(result[1]) + Decimal(result[3])
    accepted = int(returned * 1_000_000)
    yield Event(accepted, "accepted")
    lines = [line for at, line in rows if at >= returned]
    fd = int(result[2])
    for line in lines:
        watch = re.fullmatch(r"([\d.]+) epoll_ctl\(\d+, EPOLL_CTL_(?:ADD|MOD), (\d+), (\{.*\})\)\s+= 0 .*", line)
        if watch:
            if int(watch[2]) == fd:
                yield Event(int(Decimal(watch[1]) * 1_000_000), "parted")
            continue
        call = re.fullmatch(r"([\d.]+) (\w+)\((\d+)(.*)\)\s+= (-?\d+)(.*)", line)
        if not call:
            continue
        stamp, op, handle, args, count, info = call.groups()
        at = int(Decimal(stamp) * 1_000_000)
        if op == "write" and handle == "1" and quoted(args).rstrip(b"\n").decode("ascii") in outcomes.OUTCOMES:
            report = quoted(args).rstrip(b"\n").decode("ascii")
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
                yield Event(end, info.split()[0], entered=at, injected="(INJECTED)" in info)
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


def drive(host, case, buffered):
    events = []
    with host.connect() as peer:
        port = peer.getsockname()[1]
        events.append(Event(now(), "connected"))
        if case == "read failure" or case in RETRY:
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
        if case in ("prompt", "after probe") or case in RETRY:
            outcomes.read_ok(peer)
            host.expect("Completed")
            peer.shutdown(socket.SHUT_WR)
        elif case == "late return":
            host.expect("HeaderTimeout")
        elif case == "body deadline":
            host.expect("BodyTimeout")
        elif case == "early host timeout" and buffered:
            # Only a wait that ended. The deadline still decides (#291).
            host.expect("BodyTimeout")
        elif case in ("early host timeout", "write failure"):
            host.expect("TransportFailed")
        check(peer.recv(1) == b"", f"{case} received unexpected response bytes")
        events.append(Event(now(), "client EOF"))
    return port, events


def verify_idle(server, budget):
    # A short budget goes directly to the epoll set. A silent peer with a
    # longer budget spends one receive timeout first (#131, #270).
    names = [e.name for e in server]
    # So does any peer when no other worker is free.
    probe = ["armed", "EAGAIN"] if budget > PROBE and names[1:2] != ["parted"] else []
    check(names == ["accepted", *probe, "parted", "FIN"], f"idle close got {names}")
    check(all(a.us <= b.us for a, b in zip(server, server[1:])), "idle clock order changed")
    if probe:
        check(server[1].value == PROBE * 1000, "wrong idle probe timeout")
    fin = server[-1]
    check(fin.us - server[0].us >= budget * 1000, "idle close preceded deadline")
    # The worker may have been descheduled between accept and its first call.
    # The phase starts somewhere in that interval. Require the full budget
    # even from the later marker before treating this trace as a witness,
    # less one millisecond for the tracer between the two.
    check(fin.us - server[1].us >= budget * 1000 - 1000, "inconclusive idle timer origin")


def check_idle_control():
    # A delayed first arm conceals a wait that is far too short. The old
    # accept-to-FIN check alone counted this as a full 300 ms.
    short = [Event(0, "accepted"), Event(207000, "armed", 100000),
             Event(313000, "EAGAIN"), Event(314000, "parted"), Event(316000, "FIN")]
    try:
        verify_idle(short, 300)
    except AssertionError as error:
        if str(error) != "inconclusive idle timer origin":
            raise
    else:
        raise AssertionError("accepted an ambiguous idle wait")


def checked_probes(server, case):
    """Validate receive timers before matching the HTTP events.

    Keep the first arm for the timing checks below. Later probe arms and
    optional early handoffs are consumed here. The raw trace stays intact.
    """
    cap = PROBE * 1000
    installed = None
    events = []
    i = 0
    while i < len(server):
        event = server[i]
        events.append(event)
        i += 1
        # A body wait arms the same socket.
        if event.name == "armed":
            installed = event.value
        fresh = event.name in ("accepted", "Completed")
        retry = case in RETRY and event.name == RETRY[case][0]
        if not fresh and not retry:
            continue

        # The socket keeps its timeout across a handoff, so the next worker
        # may rely on it (#367). It may not rely on a wait that was shortened
        # for an earlier request. Keep the mandatory EAGAIN handoff in the
        # event sequence.
        previous = installed
        moved = i < len(server) and server[i].name == "parted"
        if moved:
            if not fresh:
                events.append(server[i])
            i += 1
        if event.name == "EAGAIN":
            check(moved, "expected handoff after probe")
        check(i < len(server), "missing receive after probe")
        next_call = server[i]
        armed = next_call.name == "armed"
        if armed:
            installed = next_call.value
            if event.name == "accepted":
                events.append(next_call)
            i += 1
        check(installed is not None, "missing first-byte probe setup")
        if fresh:
            # A new GET has its own budget. A shortened wait on the last
            # request cannot stand in for a full probe on this one (#348).
            check(installed == cap or moved and armed and 0 < installed < cap, "wrong first-byte probe timeout")
        else:
            check(previous is not None and 0 < installed <= previous, "wrong repeated probe timeout")
            # strace delays return after the kernel call. If the timeout is
            # reused, measure to the retry read itself. A late first call
            # cannot make a missing delay look like a successful injection.
            check(event.injected, "missing injected error")
            check(event.entered is not None and 0 <= event.entered <= event.us
                  and next_call.us - event.entered >= RETRY[case][1] * 1000, "missing injected delay")
    return events


def verify(case, server, client, buffered=False):
    # Independent checks on the wire, the ten totals and this worker's calls.
    send = next(e for e in client if e.name == "sending")
    if case in ("late client", "early close"):
        verify_idle(server, EARLY if case == "early close" else BUDGET)
        check(server[-1].us < send.us, "client did not miss the idle window")
        if case == "early close":
            check(send.us < server[0].us + BUDGET * 1000, "client missed the early-close window")
        return

    check(all(a.us <= b.us for a, b in zip(server, server[1:])), "clock order changed")
    server = checked_probes(server, case)
    success = ["read", "write", "Completed"]
    expected = {
        "prompt": [*success, "EOF"],
        "after probe": [*success, "EOF"],
        "late return": ["read", "HeaderTimeout"],
        "write failure": ["read", "EPIPE", "TransportFailed"],
        "read failure": [*success, "EIO"],
        "body deadline": ["read", "armed", "EAGAIN", "BodyTimeout"],
        "early host timeout": ["read", "armed", "EAGAIN", "TransportFailed"],
        "interrupted": [*success, "EINTR", *success, "EOF"],
        "probe elapsed": [*success, "EAGAIN", "parted", *success, "EOF"],
    }
    parts = buffered and case in BODY_CASES
    names = [e.name for e in server]
    # With no worker to spare, a buffered upload can park immediately
    # (#291). This cannot witness an injection on the second read.
    direct = parts and case == "body deadline" and names[3:4] == ["parted"]
    if direct:
        expected[case] = ["read", "parted", "parted", "BodyTimeout"]
    elif parts:
        # The server collects this body itself. After a short wait the
        # connection gives its worker back, and the deadline finds another (#291).
        expected[case] = ["read", "armed", "EAGAIN", "parted", "parted", "BodyTimeout"]
    if case == "probe elapsed" and names.count("parted") == 2:
        # strace counts reads per thread. A second worker took over and got
        # its own second read injected, before the client's end.
        again = len(names) - 2 - names[::-1].index("parted")
        check(names[again:] == ["EAGAIN", "parted", "EOF", "FIN"], f"{case} got {names}")
        server = server[:again] + server[again + 2:]
        names = [e.name for e in server]
    check(names == ["accepted", "armed", *expected[case], "FIN"], f"{case} got {names}")
    request = PARTIAL if case in BODY_CASES else GET
    check(all(e.value == len(request) for e in server if e.name == "read"), "expected one fixture write per read")
    limit = BUDGET * 1000
    if direct:
        read, first, report = server[2], server[3], server[5]
        check(first.us - read.us < limit // 2, "worker did not park promptly")
        # Use the later marker, as for idle retirement. The exact start
        # of the body clock lies between read entry and the first park.
        check(report.us - read.us >= limit, "body ended before its deadline")
        check(report.us - first.us >= limit - 1000, "inconclusive body timer origin")
        return
    if case in BODY_CASES:
        armed, error = server[3], server[4]
        early = case == "early host timeout"
        check(error.injected == early, "wrong body timeout source")
        check(error.entered is not None and armed.us <= error.entered <= error.us and
              (error.us - error.entered < armed.value) == early, "wrong body wait duration")
    if parts:
        armed, first, report = server[3], server[5], server[7]
        check(0 < armed.value <= PROBE * 1000, f"unexpected body wait {armed.value}")
        check(report.us - armed.us >= limit - 1000, "body ended before its deadline")
        check(first.us - armed.us < limit // 2, "the worker waited for the whole budget")
    elif case in BODY_CASES:
        armed, report = server[3], server[5]
        check(0 < armed.value <= limit, f"unexpected body timeout {armed.value}")
        check((report.us - armed.us >= armed.value) == (case == "body deadline"),
              f"unexpected time of {report.name} relative to body deadline")
    elif case in ("late return", "after probe"):
        # A read held across just the probe boundary must not time out the head.
        start, armed, read, observed = server[:4]
        check(read.us - start.us < limit and
              next(e for e in client if e.name == "sent").us < armed.us + armed.value,
              "late send cannot demonstrate a late read return")
        if case == "late return":
            check(observed.us - armed.us >= limit, "delayed read did not span expiry")
        else:
            check(observed.us - read.us >= armed.value and observed.us - start.us < limit,
                  "write outside the probe-to-deadline window")
    elif case == "write failure":
        check(server[3].us - server[0].us < limit, "write control did not answer promptly")


def check_probe_controls(case, server, client):
    # Test the actual trace, including paths with no second setsockopt.
    def wrong(index, reason):
        changed = server.copy()
        arm = Event(server[index].us, "armed", BUDGET * 1000)
        if server[index].name == "armed":
            changed[index] = arm
        else:
            changed.insert(index, arm)
        try:
            verify(case, changed, client)
        except AssertionError as error:
            if str(error) != reason:
                raise
        else:
            raise AssertionError(f"missed control: {reason}")

    def after(name):
        i = next(i for i, event in enumerate(server) if event.name == name) + 1
        return i + int(server[i].name == "parted")

    wrong(after("accepted"), "wrong first-byte probe timeout")
    wrong(after("Completed"), "wrong first-byte probe timeout")
    if case in RETRY:
        wrong(after(RETRY[case][0]), "wrong repeated probe timeout")


def run(binary, mode, case, *, single_worker=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        command = ["strace", "-ff", "-ttt", "-T", "-xx", "-s", "16", "-o", str(root / "worker"),
                   "-e", "trace=accept,accept4,epoll_ctl,setsockopt,read,write,sendmsg,shutdown,close"]
        if case in INJECT:
            command.extend(["-e", "inject=" + INJECT[case]])
        command.extend([binary, mode])
        idle_port = None
        options = ({"body": True} if case in BODY_CASES else
                   {"header_ms": EARLY if case == "early close" else BUDGET})
        # A worker waits for the next request only while another is free. The
        # third covers the silent peer. An injected fault counts reads per
        # worker, so those cases keep two.
        workers = 2 if case in INJECT else 3
        if single_worker:
            workers = 1  # Exercise the no-spare-worker path deliberately.
        with outcomes.Server(command, workers, **options) as host:
            if case == "prompt":
                with host.connect() as idle:
                    idle_port = idle.getsockname()[1]
                    check(idle.recv(1) == b"", "expected idle EOF")
            port, client = drive(host, case, mode.endswith("buffered"))
            host.stop("Drained")
        if idle_port is not None:
            idle = list(connection(root, idle_port))
            verify_idle(idle, BUDGET)
        server = list(connection(root, port))
        verify(case, server, client, mode.endswith("buffered"))
        if case == "prompt" or case in RETRY:
            check_probe_controls(case, server, client)
        if single_worker:
            check(not any(e.name == "EAGAIN" for e in server), "expected direct body handoff")
        origin = server[0].us
        timeline = sorted(server + client, key=lambda e: e.us)
        print(mode, case, f"workers={workers}", " ".join(f"{e.name}@{(e.us-origin)/1000:.2f}" for e in timeline), flush=True)
        row = dict(mode=mode, case=case, workers=workers, port=port, events=[asdict(e) for e in timeline])
        if idle_port is not None:
            row.update(idle_port=idle_port, idle=[asdict(e) for e in idle])
        return row


def main():
    check_idle_control()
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
    rows.append(run(path, "--outcomes-buffered", "body deadline", single_worker=True))
    if args.json:
        args.json.write_text(json.dumps(dict(sha256=sha, runs=rows), indent=2) + "\n")


if __name__ == "__main__":
    main()
