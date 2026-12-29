"""Portable graceful-stop schedules with an out-of-band host control pipe."""
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from run import CASES, HOST, TIMEOUT, child, equal, fetch, read_exact, reply

CONTINUE = (b"POST /echo HTTP/1.1\r\nHost: example.org\r\n"
            b"Expect: 100-continue\r\nContent-Length: 4\r\n\r\n")
NEXT = fetch(b"/next")
LENGTH = 16 * 1024 * 1024
PULL = b"POST /pull HTTP/1.1\r\nHost: example.org\r\n"
# Prefix, progress byte, remainder and trailer count at the verified end.
READS = {
    "read": (PULL + b"Content-Length: 4\r\n\r\nd", b"o", b"ne", 0),
    "trailers": (PULL + b"Transfer-Encoding: chunked\r\n\r\n1\r\nd\r\n0\r\nX-End: y", b"e", b"s\r\n\r\n", 1),
}
BODY_MS = 1000
STOP_SLACK = 1.0  # Existing scheduling allowance after the grace deadline, in seconds.


class ShortWrite(ValueError):
    def __init__(self, count):
        # The serialized-writer control checks this exact diagnostic.
        super().__init__(f"graceful write length expected {LENGTH}, got {count}")
        self.count = count
        self.observation = None


def body_prefix(reader, expire, fill=b"w"):
    count = 0
    # On a buffered reader read1 hands over what came before a reset. read would lose it.
    read = getattr(reader, "read1", reader.read)
    while True:
        try:
            data = read(65536)
        except ConnectionResetError:
            # A server that gives up on a reply may tell the client so (#436).
            # After a whole one it may not, and a short one is reported below.
            if count == LENGTH:
                raise
            break
        if not data:
            break
        count += len(data)
        if count > LENGTH or data != fill * len(data):
            raise ValueError("unexpected output after fixed-length prefix")
    if expire:
        if not 0 < count < LENGTH:
            raise ValueError(f"expected truncated body, got {count} bytes")
    elif count != LENGTH:
        raise ShortWrite(count)
    return count


def read_writer(reader, writer, expire, start, grace, draining):
    # All times are client observations relative to sending stop. EOF can
    # be observed after the server has already finished or cancelled a write.
    resumed = time.monotonic() - start
    try:
        count = body_prefix(reader, expire, str(writer).encode("ascii"))
    except ShortWrite as error:
        error.observation = dict(writer=writer, received_bytes=error.count, expected_bytes=LENGTH, grace_ms=grace,
                                 draining_ms=round(draining * 1000, 1), resume_ms=round(resumed * 1000, 1),
                                 eof_ms=round((time.monotonic() - start) * 1000, 1))
        raise
    return count, round((time.monotonic() - start) * 1000, 1)


def signal(proc, command):
    proc.stdin.write(command.encode("ascii") + b"\n")
    proc.stdin.flush()


def control_line(proc, expected, *, deadline=None):
    result = bytearray()
    if deadline is None:
        deadline = time.monotonic() + TIMEOUT
    while len(result) < 128:
        if not select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
            raise TimeoutError(f"waiting for {expected}")
        byte = proc.stdout.read(1)
        if not byte or byte == b"\n":
            break
        result.extend(byte)
    if byte != b"\n":
        raise ValueError("incomplete host event")
    return bytes(result)


def observe(proc, expected):
    equal(control_line(proc, expected), expected.encode("ascii"), "host control")


class WriterMismatch(ValueError):
    def __init__(self, message, observation):
        super().__init__(message)
        self.observation = observation


def mixed_report(proc, writer, received, eof, start, grace):
    expected = f"written {writer}"
    line = control_line(proc, expected)
    try:
        equal(line, expected.encode("ascii"), "host control")
    except ValueError as error:
        # A full body plus EOF does not determine the producer outcome (#235).
        # Preserve the first failure. Read only the remaining writer reports
        # and stop line within the original allowance. Never resume a peer.
        deadline = start + grace / 1000 + STOP_SLACK
        reports = []
        remaining = {1, 2, 3} - (received.keys() - {writer})
        statuses = {f"{kind} {i}".encode("ascii"): i for i in remaining
                    for kind in ("written", "interrupted")}
        while True:
            now = time.monotonic()
            stopped = line == b"stopped TimedOut 0"
            if not stopped and statuses.get(line) not in remaining:
                break
            reports.append([line.decode("ascii"), round((now - start) * 1000, 1)])
            if stopped or now >= deadline:
                break
            remaining.remove(statuses[line])
            try:
                line = control_line(proc, "remaining reports", deadline=deadline)
            except (ValueError, OSError):
                break
        detail = dict(writer=writer, received_bytes=received[writer], eof_ms=eof[writer],
                      grace_ms=grace, reports=reports)
        raise WriterMismatch(str(error), detail) from error


def interruptions(proc, ids):
    # Transport cancellation callbacks from independent workers may race.
    remaining = {f"interrupted {i}".encode("ascii") for i in ids}
    while remaining:
        line = control_line(proc, sorted(remaining))
        if line not in remaining:
            raise ValueError(f"expected one of {sorted(remaining)}, got {line!r}")
        remaining.remove(line)


def sockets(pid):
    # Linux diagnostic for the adapter process only. Never emit descriptor
    # numbers, socket identifiers or peer addresses in the report.
    result = []
    for item in (Path("/proc") / str(pid) / "fd").iterdir():
        try:
            target = os.readlink(item)
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            result.append(target)
    return result


def socket_report(samples):
    # The runtime can own unrelated sockets, even before the first accept.
    # Identify the additional sockets at the three-client barrier.
    acquired = set(samples["paused"]) - set(samples["ready"])
    if len(acquired) != 3:
        raise ValueError("could not identify three live client sockets")
    if acquired.intersection(samples["stopped"]):
        raise ValueError("an accepted socket survived the stopped report")
    return {name: {"descriptors": len(values), "distinct": len(set(values))}
            for name, values in samples.items()}


def check_grace(waiting, status, duration, stage="waiting", origin=None, expires=None):
    # Check all peers together. Serial EOF checks would miss a worker
    # canceled early if another worker waited until the real deadline.
    # expires is the earliest instant at which the host may legitimately
    # finish. An observer descheduled past it cannot order the two events.
    start = time.monotonic()
    ready = select.select([*waiting, status], [], [], max(0, duration))[0]
    if ready:
        now = time.monotonic()
        signals = ["host" if item is status else f"peer {waiting.index(item) + 1}" for item in ready]
        since = "" if origin is None else f", {(now - origin) * 1000:.1f} ms since origin"
        detail = (f"({', '.join(signals)}, waited {(now - start) * 1000:.1f} ms "
                  f"of {max(0, duration) * 1000:.1f} ms{since})")
        if expires is not None and now >= expires:
            raise TimeoutError(f"inconclusive: observer resumed {(now - expires) * 1000:.1f} ms after the "
                               f"deadline during {stage} {detail}")
        raise ValueError(f"readable before release or deadline during {stage} {detail}")


def send_queues(writers):
    # Sample all server halves from one Linux TCP table read. These sockets
    # use only IPv4 loopback. Match both endpoints and require ESTABLISHED.
    rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    result = []
    for sock, _, _ in writers:
        local = f"0100007F:{sock.getpeername()[1]:04X}"
        remote = f"0100007F:{sock.getsockname()[1]:04X}"
        sizes = [int(row[4].split(":")[0], 16) for row in rows
                 if row[1:3] == [local, remote] and row[3] == "01"]
        if len(sizes) != 1 or not sizes[0]:
            raise ValueError("expected queued output for each pending writer")
        result.append(sizes[0])
    return result


def pause(proc, sock, reader, phase, index=None):
    if phase == "write":
        path = b"/write" if index is None else f"/write/{index}".encode("ascii")
        sock.sendall(fetch(path) + NEXT)
        reply(reader, {"status": 200, "length": LENGTH, "data": ""})
        observe(proc, "writing")
        # A host can signal just before entering a blocking send. Ensure
        # progress on the actual socket without opening its receive window.
        fill = b"w" if index is None else str(index).encode("ascii")
        equal(sock.recv(1, socket.MSG_PEEK), fill, "pending writer prefix")
    elif phase == "stream":
        sock.sendall(fetch(b"/stream") + NEXT)
        reply(reader, {"status": 200, "coding": "chunked", "data": "1\r\nd\r\n"})
    elif phase == "held":
        sock.sendall(fetch(b"/held") + NEXT)
        observe(proc, "entered")
    elif phase in READS:
        sock.sendall(READS[phase][0])
        observe(proc, "reading")
    elif phase == "continue":
        sock.sendall(CONTINUE)
        reply(reader, {"status": 100})
    else:
        raise ValueError(f"unknown phase {phase}")


class WaitingPeerError(ValueError):
    """A waiting connection failed its EOF check before the active exchange."""


def expect_eof(reader, stage):
    try:
        equal(reader.read(1), b"", stage)
    except ConnectionResetError as error:
        raise ValueError(f"Connection reset while waiting for {stage}") from error


def finish(sock, reader, phase, expire):
    if phase == "write":
        # Keep the TCP window shut through expiry. Read the queued prefix
        # only after the host reports completion.
        if not expire:
            body_prefix(reader, False)
        return
    if not expire:
        if phase == "stream":
            final = b"3\r\none\r\n0\r\n\r\n"
            equal(read_exact(reader, len(final)), final, "chunk completion")
        else:
            if phase == "continue":
                sock.sendall(b"done" + NEXT)
            reply(reader, {"status": 200, "length": 4, "data": "done",
                           "fields": {"connection": "close"}})
    if expire and phase == "stream":
        # The reply was begun and is cut off, so a reset is as good (#436).
        try:
            equal(reader.read(1), b"", "stream response EOF")
        except ConnectionResetError:
            pass
        return
    expect_eof(reader, f"{phase} response EOF")


def read_result(proc, sock, phase, failed):
    _, progress, tail, count = READS[phase]
    if failed:
        observe(proc, "failed")
    else:
        sock.sendall(progress + tail + NEXT)
        observe(proc, f"complete {count}")


class LateReport(TimeoutError):
    def __init__(self, message, observation):
        super().__init__(message)
        self.observation = observation


class LateReadReport(LateReport):
    """The observer missed its cutoff for checking the failed read report."""


def check_read_report(start, draining, waiting, observed, grace):
    # #337. Use the original stop clock and unrounded cutoff. Neither the
    # host timer nor the application catch is visible on the control pipe.
    elapsed = (observed - start) * 1000
    if elapsed >= grace * 1.35:
        raise LateReadReport(
            f"checked failed read report at {elapsed:.3f} ms since stop (required below {grace * 1.35:g} ms)",
            dict(grace_ms=grace, draining_ms=round(draining * 1000, 3),
                 report_wait_start_ms=round((waiting - start) * 1000, 3),
                 report_checked_ms=round(elapsed, 3)))


# The first reader spends half its budget before the next two start.
# Each reader must still respect its own clock during the shared grace.
STAGGERED = {
    "olderFixed": ("read", "trailers", "read"),
    "olderTrailers": ("trailers", "read", "trailers"),
}
READ_BUDGET_MS, READ_AGE_MS, READ_GRACE_MS = 2400, 1200, 1800
EARLY_SLACK, LATE_SLACK = .05, .30  # observer tolerances in seconds


def reader_barrier(proc, connect, kinds):
    def begin(kind):
        sock, reader = connect()
        sent = time.monotonic()
        pause(proc, sock, reader, kind)
        return (sock, reader, kind), sent

    old, middle, last = kinds
    first, sent = begin(old)
    # Bound the start of the body clock between send and the first
    # successful read. The progress byte must not reset that clock.
    earliest = sent + READ_BUDGET_MS / 1000
    latest = time.monotonic() + READ_BUDGET_MS / 1000
    check_grace([first[0]], proc.stdout, READ_AGE_MS / 1000, "aging oldest reader", sent, earliest)
    first[0].sendall(READS[old][1])
    second, younger_sent = begin(middle)
    third, _ = begin(last)
    # Reader 2 started before reader 3. A delay opening the last slot
    # must not turn the test into another race against a body timeout.
    bounds = earliest, latest, younger_sent + READ_BUDGET_MS / 1000
    return (first, second, third), bounds


def check_reader_windows(start, draining, bounds):
    earliest, latest, younger = bounds
    grace = start + READ_GRACE_MS / 1000
    if (start >= earliest - EARLY_SLACK or latest + LATE_SLACK >= grace - EARLY_SLACK
            or grace + draining + LATE_SLACK >= younger):
        raise TimeoutError("inconclusive: reader setup consumed the deadline separation")
    return grace


def check_survivors(proc, peers, cutoff):
    # An unnumbered "failed" event alone cannot tell us which reader died.
    # Demand silence on *each* younger socket, then verify its own reply.
    ready = select.select([*peers, proc.stdout], [], [], .10)[0]
    if time.monotonic() >= cutoff:
        raise TimeoutError("inconclusive: no observation window between body and grace deadlines")
    for item in ready:
        if item is proc.stdout:
            failed = control_line(proc, "quiet younger readers") == b"failed"
        else:
            failed = item.recv(1, socket.MSG_PEEK) == b""
        if failed:
            raise ValueError("younger reader failed at the older body deadline")
        raise ValueError("unexpected output from a paused younger reader")


def staggered_result(proc, active, expire, start, draining, bounds):
    first, second, third = active
    grace = check_reader_windows(start, draining, bounds)
    earliest, latest, _ = bounds

    def complete(peer):
        sock, reader, phase = peer
        read_result(proc, sock, phase, False)
        finish(sock, reader, phase, False)

    def fail(peer, waiting, lower, upper, label):
        sock, reader, phase = peer
        check_grace([p[0] for p in waiting], proc.stdout, lower - EARLY_SLACK - time.monotonic(),
                    label, start, lower)
        read_result(proc, sock, phase, True)
        finish(sock, reader, phase, True)
        now = time.monotonic()
        if now > upper + LATE_SLACK:
            raise TimeoutError(f"{label} exceeded its observation window by {(now - upper) * 1000:.1f} ms")
        return round((now - start) * 1000, 1)

    # In one plan a younger reader leaves before the older one. In the other
    # both younger readers must remain independently usable at first expiry.
    if not expire:
        check_grace([p[0] for p in active], proc.stdout, .30, "before first completion", start, earliest)
        complete(second)
    first_ms = fail(first, active if expire else (first, third), earliest, latest, "old body deadline")
    survivors = (second, third) if expire else (third,)
    check_survivors(proc, [p[0] for p in survivors], grace - EARLY_SLACK)
    if expire:
        complete(second)
        third[0].sendall(READS[third[2]][1])
        fail(third, (third,), grace, grace + draining, "shared grace deadline")
    else:
        complete(third)
    return first_ms


def writer_plan(phase, expire, resume):
    if phase not in ("writers", "mixed"):
        if resume is not None:
            raise ValueError("unexpected writer schedule")
        return ()
    if not isinstance(resume, list) or any(type(i) is not int for i in resume):
        raise ValueError("expected a list of writer IDs")
    expected = [2, 3] if phase == "mixed" else ([] if expire else [1, 2, 3])
    if sorted(resume) != expected:
        raise ValueError("invalid writer schedule")
    return tuple(i for i in (1, 2, 3) if i not in resume)


class PeerOutcomes:
    """Optional diagnostics for the two waiting peers and one active exchange."""

    def __init__(self):
        self.peers = {}
        self.first_error = None
        self.control_error = None

    def waiting(self, readers, cutoff):
        # The same clock bounds both peers. A reset is final for that socket
        # but must not end the observation of the other connections (#116).
        pending = dict(zip(readers, (("idle", "idle EOF"), ("partialHead", "partial head EOF")), strict=True))
        while pending:
            remaining = cutoff - time.monotonic()
            if remaining <= 0:
                break
            ready, _, _ = select.select(list(pending), [], [], remaining)
            if not ready:
                self.first_error = self.first_error or "waiting peer still open at the stop observation limit"
                return
            if time.monotonic() >= cutoff:
                break
            for reader in ready:
                name, stage = pending.pop(reader)
                try:
                    expect_eof(reader, stage)
                    self.peers[name] = "eof"
                except ValueError as error:
                    self.peers[name] = "reset" if isinstance(error.__cause__, ConnectionResetError) else "data"
                    self.first_error = self.first_error or str(error)
        if pending:
            for name, _ in pending.values():
                self.peers[name] = "unobserved"
            self.first_error = self.first_error or "inconclusive: sampled waiting peers after the stop limit"

    def result(self, error=None):
        if not self.peers:
            return {}
        result = dict(peers=self.peers)
        if self.peers["active"] == "observing":
            self.peers["active"] = "failed"
            result["activeError"] = error
        elif error:
            self.control_error = error
        if self.control_error:
            result["controlError"] = self.control_error
        return result


def schedule(command, phase, expire, measure=False, port=0, resume=None, deadline=False, *, outcomes=None):
    blocked = writer_plan(phase, expire, resume)
    with socket.socket() as reserve:
        reserve.bind((HOST, port))
        address = reserve.getsockname()
    staggered = phase in STAGGERED
    grace = READ_GRACE_MS if staggered else (1000 if expire else 5000)
    port = address[1]
    args = [str(port), str(grace)]
    if staggered:
        args.append(str(READ_BUDGET_MS))
    elif phase in READS:
        args.append(str(BODY_MS if deadline else 2 * grace))
    with child(command + args, port, stdin=subprocess.PIPE,
               stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin, ExitStack() as stack:
        def connect(small_window=False):
            sock = stack.enter_context(socket.socket())
            sock.settimeout(TIMEOUT)
            if small_window:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32768)
            sock.connect(address)
            return sock, stack.enter_context(sock.makefile("rb", buffering=0))

        observe(proc, "ready")
        samples = {}
        if measure:
            samples["ready"] = sockets(proc.pid)
        idle = []
        active = []
        numbered = phase in ("writers", "mixed")
        if staggered:
            active, bounds = reader_barrier(proc, connect, STAGGERED[phase])
        elif not numbered and phase not in ("empty", "full"):
            # A completed round trip distinguishes an idle slot from a TCP
            # connection waiting in the kernel backlog.
            for suffix in (b"", b"GET /next HTTP/1.1\r\nHost:"):
                sock, reader = connect()
                sock.sendall(fetch(b"/probe") + suffix)
                reply(reader, {"status": 200, "length": 2, "data": "ok"})
                idle.append(reader)
        if not staggered and phase != "empty":
            phases = {"full": ("stream",) * 3, "writers": ("write",) * 3,
                      "mixed": ("write",) * 3}.get(phase, (phase,))
            for i, kind in enumerate(phases, 1):
                sock, reader = connect(kind == "write")
                sent = time.monotonic()
                pause(proc, sock, reader, kind, i if numbered else None)
                paused = time.monotonic()
                active.append((sock, reader, kind))
        queues = {}
        if measure:
            samples["paused"] = sockets(proc.pid)
            if numbered:
                queues["beforeStop"] = send_queues(active)

        if deadline:
            # Put half a body budget between admission and stop. A timer
            # restarted on either progress or stop will now finish too late.
            check_grace([active[0][0]], proc.stdout, BODY_MS / 2000, "before progress", sent,
                        sent + BODY_MS / 1000)
            active[0][0].sendall(READS[phase][1])
        start = time.monotonic()
        signal(proc, "stop")
        observe(proc, "draining")
        draining = time.monotonic() - start
        try:
            with socket.create_connection(address, TIMEOUT):
                raise ValueError("listener still accepting TCP connections")
        except ConnectionRefusedError:
            pass
        expires = sent + BODY_MS / 1000 if deadline else start + grace / 1000
        tracking = outcomes is not None and bool(idle)
        if tracking:
            # Diagnostic run only. Release on the host's draining signal. Both
            # waiting sockets stay connected while we check the active one.
            # Sample their terminal states before ExitStack closes the readers,
            # even on failure, sharing the original stop allowance below.
            outcomes.peers = dict(idle="open", partialHead="open", active="unobserved")
            pending_peers = stack.enter_context(ExitStack())
            pending_peers.callback(outcomes.waiting, idle, start + grace / 1000 + STOP_SLACK)
        else:
            for other, stage in zip(idle, ("idle EOF", "partial head EOF")):
                try:
                    expect_eof(other, stage)
                except (OSError, ValueError) as error:
                    raise WaitingPeerError(str(error)) from error
        waiting = [sock for sock, _, kind in active if kind != "write"]
        check_grace(waiting, proc.stdout, 0, "after idle EOF", sent if deadline else start, expires)

        if measure and numbered:
            queues["draining"] = send_queues(active)
        signal(proc, "wait" if expire or deadline else "release")
        received = {}
        eof = {}
        if staggered:
            first_ms = staggered_result(proc, active, expire, start, draining, bounds)
        elif numbered:
            # Only open one window at a time. A worker waiting for an
            # earlier connection to make progress cannot pass this check.
            for i in resume:
                received[i], eof[i] = read_writer(active[i-1][1], i, False, start, grace, draining)
                if phase == "mixed":
                    mixed_report(proc, i, received, eof, start, grace)
                else:
                    observe(proc, f"written {i}")
            if phase == "mixed" and time.monotonic() - start >= grace / 1000:
                raise TimeoutError("readable peers did not finish during grace")
            if measure and phase == "mixed":
                queues["afterTwoFinished"] = send_queues(active[:1])
        if deadline:
            check_grace(waiting, proc.stdout, expires - 0.05 - time.monotonic(),
                        "body deadline", sent, expires)
        if expire and not staggered:
            if phase in READS:
                check_grace(waiting, proc.stdout, start + grace / 2000 - time.monotonic(),
                            "before progress in grace", start, expires)
                active[0][0].sendall(READS[phase][1])
            check_grace(waiting, proc.stdout, expires - 0.05 - time.monotonic(),
                        "grace deadline", start, expires)
        stream_expiry = phase == "stream" and expire
        if numbered:
            interruptions(proc, blocked)
        elif not staggered:
            for sock, reader, kind in active:
                if tracking and not (kind == "write" and expire):
                    outcomes.peers["active"] = "observing"
                if kind in READS:
                    if expire:
                        report_wait = time.monotonic()
                    read_result(proc, sock, kind, expire or deadline)
                    observed = time.monotonic()
                    read_ms = (observed - paused) * 1000
                    if expire:
                        check_read_report(start, draining, report_wait, observed, grace)
                    if deadline and read_ms >= BODY_MS * 1.35:
                        raise TimeoutError(f"body deadline extended to {read_ms:.1f} ms")
                # Bracket the observer's EOF check. The host may have closed earlier.
                if stream_expiry:
                    before_eof = time.monotonic() - start
                finish(sock, reader, kind, expire or deadline)
                if stream_expiry:
                    after_eof = time.monotonic() - start
                if tracking and not (kind == "write" and expire):
                    outcomes.peers["active"] = "interrupted" if expire or deadline else "complete"
        expected_stop = "stopped TimedOut 0" if expire else "stopped Drained 0"
        stopped = control_line(proc, expected_stop)
        elapsed = time.monotonic() - start
        if tracking:
            # Do not mistake the later restart or process exit for a timely close.
            pending_peers.close()
        try:
            equal(stopped, expected_stop.encode("ascii"), "host control")
        except ValueError as error:
            if not (tracking and phase == "write" and expire and stopped.startswith(b"stopped ")):
                raise
            # The host has stopped. Keep the mismatch and also read the paused prefix.
            outcomes.control_error = str(error)
        if measure:
            samples["stopped"] = sockets(proc.pid)
        if numbered:
            for i in blocked:
                received[i], eof[i] = read_writer(active[i-1][1], i, True, start, grace, draining)
        elif phase == "write" and expire:
            if tracking:
                outcomes.peers["active"] = "observing"
            body_prefix(active[0][1], True)
            if tracking:
                outcomes.peers["active"] = "interrupted"
                if outcomes.control_error:
                    raise ValueError(outcomes.control_error)
        if expire and elapsed < grace / 1000 - 0.05:
            raise ValueError("shutdown expired prematurely")
        if stream_expiry:
            stream_stop = dict(draining_ms=round(draining * 1000, 3),
                               before_eof_ms=round(before_eof * 1000, 3),
                               eof_ms=round(after_eof * 1000, 3),
                               stopped_ms=round(elapsed * 1000, 3))
        if elapsed > grace / 1000 + STOP_SLACK:
            message = (f"shutdown exceeded grace and scheduling allowance of {grace + 1000} ms "
                       f"(draining after {draining * 1000:.1f} ms, stopped after {elapsed * 1000:.1f} ms)")
            if stream_expiry:
                raise LateReport(message, {"streamStop": stream_stop})
            raise TimeoutError(message)

        signal(proc, "restart")
        observe(proc, "ready")
        fresh, result = connect()
        fresh.sendall(fetch(b"/probe"))
        reply(result, {"status": 200, "length": 3, "data": "new"})
        signal(proc, "stop")
        expect_eof(result, "restarted idle EOF")
        observe(proc, "stopped Drained 0")
        equal(proc.wait(timeout=TIMEOUT), 0, "adapter exit")
        equal(proc.stdout.read(1), b"", "unexpected host events")
        report = {"stop_ms": round(elapsed * 1000, 1), "restart": True}
        if stream_expiry:
            report["streamStop"] = stream_stop
        if staggered:
            report["old_failure_ms"] = first_ms
        if phase in READS:
            report["read_ms"] = round(read_ms, 1)
        if numbered:
            report["bodyBytes"] = [received[i] for i in (1, 2, 3)]
            report["reader_eof_ms"] = [eof[i] for i in (1, 2, 3)]
            if measure:
                report["queuedBytes"] = queues
        if measure and phase != "empty":
            report["sockets"] = socket_report(samples)
        return report


def observe_cases(cases, command, port, measure=False, *, collect_peers=False):
    for case in cases:
        outcomes = PeerOutcomes() if collect_peers else None
        try:
            phase, expire = case["phase"], case["expire"]
            if type(expire) is not bool or (phase == "empty" and expire) or (phase == "mixed" and not expire):
                raise ValueError("invalid shutdown outcome")
            deadline = case.get("deadline", False)
            if type(deadline) is not bool or (deadline and (expire or phase not in READS)):
                raise ValueError("invalid body deadline schedule")
            ending = "deadline" if deadline else "expire" if expire else "finish"
            equal(case["id"], f"shutdown.{phase}.{ending}", "schedule")
            report = schedule(command, phase, expire, measure, port, case.get("resume"), deadline,
                              outcomes=outcomes)
        except Exception as exc:
            if isinstance(exc, WriterMismatch):
                yield dict(id=case["id"], passed=False, error=str(exc), **exc.observation)
                return
            if isinstance(exc, ShortWrite) and exc.observation:
                detail = exc.observation
                message = (f"writer {detail['writer']} delivered {detail['received_bytes']} of "
                           f"{detail['expected_bytes']} bytes, EOF {detail['eof_ms']} ms since stop "
                           f"(grace {detail['grace_ms']} ms, draining at {detail['draining_ms']} ms, "
                           f"resumed at {detail['resume_ms']} ms)")
                yield dict(id=case["id"], passed=False, error=message, **detail)
                return
            details = outcomes.result(str(exc)) if outcomes else {}
            if isinstance(exc, LateReport):
                details.update(exc.observation)
            if isinstance(exc, WaitingPeerError):
                details["waitingPeerError"] = True
            yield dict(id=case["id"], passed=False, error=(outcomes and outcomes.first_error) or str(exc), **details)
            return
        if outcomes:
            report.update(outcomes.result())
            if outcomes.first_error:
                yield dict(id=case["id"], passed=False, error=outcomes.first_error, **report)
                return
        yield dict(id=case["id"], passed=True, schedules=1, **report)


if __name__ == "__main__":
    args = sys.argv[1:]
    measure = args[:1] == ["--sockets"]
    if measure:
        args = args[1:]
    if len(args) < 2 or args[0] != "--":
        sys.exit("usage: python conformance/shutdown.py [--sockets] -- ADAPTER [ARG ...]")
    cases = [c for c in json.loads(CASES.read_text())["cases"] if c["id"].startswith("shutdown.")]
    if not cases:
        sys.exit("missing shutdown schedules")
    for result in observe_cases(cases, args[1:], 0, measure):
        print(json.dumps(result), flush=True)
        if not result["passed"]:
            sys.exit(1)
