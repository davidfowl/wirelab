"""Measure the first GET after quiet on a single persistent native connection."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import subprocess
from time import monotonic_ns, sleep

from bench.library import memory, process_clock
from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal, reply
from ..report import require
from .compare import HERE, PINS
from ..room.eight.refund.parked import capture as credit

ARMS = ("ordinary", "idle")
DELAYS_NS = (0, 250_000_000, 800_000_000)
LIMIT = run.LARGEST
BODY = (run.PATTERN * 2)[:LIMIT]
SUM = b"%d %d" % (LIMIT, run.checksum(BODY))
SMALL = b"GET /bytes/3 HTTP/1.1\r\nHost: a\r\n\r\n"
OK = {"status": 200, "length": 3}


def plan(arms=ARMS):
    # Cross arm order with work order. Use a fresh process even for the control.
    for pair, (swap, reverse) in enumerate(((0, 0), (1, 1), (1, 0), (0, 1)), 1):
        for work in (("get", "fixed") if reverse else ("fixed", "get")):
            for arm in arms[::-1] if swap else arms:
                yield pair, work, arm


def measure(port, proc, work):
    clock = process_clock(proc.pid)
    with ExitStack() as stack:
        peer = credit.connect(stack, port, proc)
        sock, reader = peer
        equal(credit.available(peer), LIMIT, "initial credit")
        baseline = memory(proc.pid, "status", "VmRSS")
        start = credit.stamp()
        active = clock()
        if work == "fixed":
            sock.sendall(credit.POST % (b"Content-Length: %d" % LIMIT))
            reply(reader, {"status": 100})
            sock.sendall(BODY)
            wanted = SUM
        else:
            sock.sendall(SMALL)
            wanted = BODY[:3]
        reply(reader, {"status": 200, "length": len(wanted)}, wanted)
        equal(credit.available(peer), LIMIT, "refunded credit")
        refund = monotonic_ns()
        quiet = clock()
        settled = credit.stamp()
        samples = []
        for delay in DELAYS_NS:
            deadline = refund + delay
            while (remaining := deadline - monotonic_ns()) > 0:
                sleep(remaining / 1e9)
            before = monotonic_ns()
            rss = memory(proc.pid, "status", "VmRSS")
            samples.append([before, monotonic_ns(), rss])

        # Keep /proc reads and CPU sampling outside the timed request.
        ready = credit.stamp()
        wake = clock()
        sent = monotonic_ns()
        sock.sendall(SMALL)
        reply(reader, OK, BODY[:3])
        verified = monotonic_ns()
        end = clock()
        finish = credit.stamp()
        sock.shutdown(socket.SHUT_WR)
        equal(reader.read(1), b"", "successor EOF")
        return dict(baseline_kib=baseline, samples=samples, refund_ns=refund,
                    send_ns=sent, verified_ns=verified, response=wanted.hex(),
                    server_ns=[active, quiet, wake, end], client=[start, settled, ready, finish])


def trial(binary, work):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(binary.resolve()), str(port), "1", str(LIMIT)]
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        row = measure(port, proc, work)
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    return dict(**row, drained=True)


def verify(rows, pins=None, arms=ARMS):
    pins = {} if pins is None else pins.copy()
    previous = 0
    for (pair, work, arm), row in zip(plan(arms), rows, strict=True):
        equal((row["pair"], row["work"], row["arm"]), (pair, work, arm), "schedule")
        digest = row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        equal(pins.setdefault(arm, digest), digest, "changed binary")
        equal(row["response"], (SUM if work == "fixed" else BODY[:3]).hex(), "response")
        require(row["drained"] is True and type(row["baseline_kib"]) is int
                and row["baseline_kib"] > 0, "startup or drain")
        stamps, cpu = row["client"], row["server_ns"]
        require(len(stamps) == len(cpu) == 4 and all(len(s) == 3 for s in stamps), "clocks")
        for series in (cpu, *zip(*stamps)):
            require(all(type(v) is int and v >= 0 for v in series)
                    and list(series) == sorted(series), "clock regression")
        start, settled, ready, finish = [s[0] for s in stamps]
        refund, sent, end = row["refund_ns"], row["send_ns"], row["verified_ns"]
        require(all(type(value) is int for value in (refund, sent, end))
                and previous < start < refund <= settled < ready <= sent < end <= finish, "order")
        previous = finish
        last = settled
        for delay, (before, after, rss) in zip(DELAYS_NS, row["samples"], strict=True):
            require(all(type(v) is int for v in (before, after, rss)) and rss > 0
                    and last <= before <= after <= ready and before >= refund + delay, "RSS sample")
            last = after
        require(all(sample[1] < refund + deadline for sample, deadline in
                    zip(row["samples"][:-1], DELAYS_NS[1:])), "missed quiet window")
        require(cpu[1] > cpu[0], "missing active CPU")
        yield dict(pair=pair, work=work, arm=arm, baseline_kib=row["baseline_kib"],
                   rss_kib=[s[2] for s in row["samples"]],
                   late_ns=[s[0] - refund - d for s, d in zip(row["samples"], DELAYS_NS)],
                   active_cpu_ns=cpu[1]-cpu[0], quiet_cpu_ns=cpu[2]-cpu[1],
                   get_cpu_ns=cpu[3]-cpu[2], idle_ns=sent-refund, get_ns=end-sent,
                   client_cpu_ns=[b[1]-a[1] for a, b in zip(stamps, stamps[1:])],
                   queued_ns=[b[2]-a[2] for a, b in zip(stamps, stamps[1:])])
    require(len(set(pins.values())) == 2, "identical arms")


def capture(binaries, arms=ARMS, *, output=None):
    pins = {k: credit.pins("Rattle", v)[0] for k, v in binaries.items()}
    require(len(set(pins.values())) == 2, "identical arms")
    rows = []
    for pair, work, arm in plan(arms):
        result = trial(binaries[arm], work)
        equal(credit.pins("Rattle", binaries[arm]), [pins[arm]], "changed binary")
        rows.append(dict(pair=pair, work=work, arm=arm, sha256=pins[arm], **result))
    list(verify(rows, pins, arms))
    for row in rows:
        print(json.dumps(row, separators=(",", ":")), file=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", nargs=2, type=Path, metavar=("ORDINARY", "IDLE"))
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(dict(zip(ARMS, args.capture, strict=True)))
    else:
        with args.replay.open() as source:
            pins = PINS if args.replay.resolve() == (HERE / "wake.jsonl").resolve() else None
            for result in list(verify(map(json.loads, source), pins)):
                print(*(f"{k}={v}" for k, v in result.items()))
