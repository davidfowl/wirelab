"""Observe a reused connection alongside a paused native Rattle response."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import select
from pathlib import Path
import socket
from time import monotonic_ns, sleep

from bench.library import memory, process_clock
from bench.occupancy.run import p99
from conformance.run import HOST, TIMEOUT, equal, read_exact, reply
from conformance.writer_pressure import PROBE_SECONDS, WINDOW, WRITE_SECONDS, queued
from tests.library import outcomes as host
from tests.server.writer_pressure.check import identity
from tests.server.writer_pressure.producer import CHUNK, prefix

NS = 10**9
REQUESTS = 1000
RATE = 1024
GET = host.GET % b"/ok"
MODES = ("control", "stream", "pieces", "tight")


def reports(server, pressure):
    # Timestamp the observer independently of when the client reads each reply.
    expired = None
    completed = 0
    for _ in range(REQUESTS - 1 + pressure):
        line = server.next()
        if line == "ResponseTimeout" and pressure and expired is None:
            expired = monotonic_ns()
        else:
            equal(line, "Completed", "exchange report")
            completed += 1
    equal(completed, REQUESTS - 1, "observed probe replies")
    return expired


def stalled(stack, server, mode):
    peer = stack.enter_context(socket.socket())
    peer.settimeout(TIMEOUT)
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
    peer.connect((HOST, server.port))
    reader = stack.enter_context(peer.makefile("rb", buffering=0))
    sent = monotonic_ns()
    peer.sendall(host.GET % f"/{mode}/endless".encode() + GET)
    reply(reader, {"status": 200, "coding": "chunked"}, b"")
    equal(read_exact(reader, 8), CHUNK[:8], "first chunk")
    head = monotonic_ns()
    sleep(.1)
    return reader, sent, head, (server.port, peer.getsockname()[1])


def probes(peer, reader, start, ports, row):
    samples = []
    for n in range(REQUESTS - 1):
        due = start + n * NS // RATE
        delay = due - monotonic_ns()
        if delay > 0:
            sleep(delay / NS)
        sent = monotonic_ns()
        peer.sendall(GET)
        if n == 0:
            row["first_sent_ns"] = sent - start
            # Check the live socket independently of the outcome observer.
            if not select.select([peer], [], [], PROBE_SECONDS)[0]:
                row["unreadable_ns"] = monotonic_ns() - sent
                if ports:
                    row["pending_tx"] = queued(ports)
        fields = reply(reader, {"status": 200, "length": 2}, b"ok")
        end = monotonic_ns()
        samples.append((sent - due, end - sent, end - due))
    # RFC 9112 §9.3. The configured lifetime ends with the thousandth reply.
    equal(fields.get(b"connection"), [b"close"], "last Connection")
    equal(reader.read(1), b"", "probe EOF")
    return samples, end


def trial(binary, workers, mode, *, pending_bytes=None):
    slow = mode != "control"
    command = [binary, "--outcomes"]
    budget = 4 if mode in ("tight", "tight_stream") else host.MEMORY
    limits = budget if pending_bytes is None else f"{budget}:{pending_bytes}"
    with host.Server(command, workers=workers, memory=limits,
                     write_ms=WRITE_SECONDS * 1000) as server, ExitStack() as stack:
        peer = stack.enter_context(server.connect(GET))
        reader = stack.enter_context(peer.makefile("rb"))
        reply(reader, {"status": 200, "length": 2}, b"ok")
        server.expect("Completed")
        events = ["warm"]
        row = dict(mode=mode, workers=workers, requests=REQUESTS, rate=RATE, budget=budget, events=events)
        if pending_bytes is not None:
            row["pending_bytes"] = pending_bytes
        ports = None
        if slow:
            producer = {"tight": "pieces", "tight_stream": "stream"}.get(mode, mode)
            stream, sent, head, ports = stalled(stack, server, producer)
            row["queued"] = queued(ports)
            events.append("queued")
        cpu = process_clock(server.child.pid)
        with ThreadPoolExecutor(1) as pool:
            outcomes = pool.submit(reports, server, slow)
            before = cpu()
            start = monotonic_ns()
            samples, last = probes(peer, reader, start, ports, row)
            row["eof_ns"] = monotonic_ns() - start
            row.update(cpu_ns=cpu() - before, rss_kib=memory(server.child.pid, "smaps_rollup", "Rss"))
            if slow and "unreadable_ns" not in row:
                row["still_queued"] = queued(ports)
                row["verified_ns"] = monotonic_ns() - start
            expired = outcomes.result()
        first = start + samples[0][2]
        if slow:
            row.update(expiry_from_start_ns=expired - start, expiry_from_send_ns=expired - sent,
                       expiry_from_head_ns=expired - head)
            if expired < first:
                events.append("timeout")
        events.extend(("first", "last", "eof"))
        if "still_queued" in row:
            events.append("stillQueued")
        if slow and expired >= first:
            if expired < last or row.get("verified_ns", 0) >= expired - start:
                raise RuntimeError("writer expired during the probe sequence")
            events.append("timeout")
        lag, service, due = zip(*samples)
        row.update(first_ns=first - start, last_ns=last - start, lag_p99_ns=p99(lag),
                   service_max_ns=max(service),
                   service_p99_ns=p99(service), due_p99_ns=p99(due), max_due_ns=max(due),
                   missed=sum(d > PROBE_SECONDS * NS for d in due))
        restart = monotonic_ns()
        server.sentinel()
        row["recovery_ns"] = monotonic_ns() - restart
        events.append("recovered")
        if slow:
            row["prefix_bytes"] = prefix(stream, CHUNK[:8], reset=True)
            events.append("prefix")
        server.stop("Drained")
        events.append("drained")
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions")
    binary = args.binary.resolve(strict=True)
    build = identity("Rattle", binary)
    cases = [(w, m) for w in (1, 2) for m in MODES]
    for block in range(2):
        for workers, mode in cases if not block else reversed(cases):
            row = trial(binary, workers, mode)
            equal(identity("Rattle", binary), build, "unchanged native build")
            print(json.dumps(dict(block=block + 1, builds=build, **row)), flush=True)
