"""Observe one opt-in sample without stopping or restarting the application."""
import argparse
from concurrent.futures import Future
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import signal
from threading import Event, Thread
from time import monotonic, monotonic_ns, sleep

from ..trial import BODY, HOST
from .watch import MAX_LINE, REST_SECONDS, reason, watch


def request(origin, budget):
    client = HTTPConnection(HOST, origin, timeout=budget)
    try:
        client.request("GET", "/", headers={"Host": "wirelab.example", "Connection": "close"})
        response = client.getresponse()
        body = response.read(len(BODY) + 1)
        if (response.version, response.status, body) != (11, 200, BODY) or response.length not in (0, None):
            return "wrong-response"
    except TimeoutError:
        return "slow"
    except (OSError, HTTPException):
        return "unavailable"
    finally:
        client.close()


class Probe:
    """At most one outstanding direct GET. Keep polling the edge log during a read."""

    def __init__(self, origin, interval, budget):
        self.origin = origin
        self.interval_ns = int(interval * 1e9)
        self.budget = budget
        self.pending = None
        self.next_ns = self.checks = self.peak_ns = 0
        self.failure = None

    def start(self):
        future = self.pending = Future()
        self.start_ns = monotonic_ns()

        def get():
            try:
                future.set_result((request(self.origin, self.budget), monotonic_ns()))
            except Exception as error:
                future.set_exception(error)

        # The wall clock covers the entire GET, even if individual reads keep
        # completing inside their socket timeouts. Never join a late reader.
        Thread(target=get, daemon=True).start()

    def finish(self, *, wait):
        remaining = self.budget - (monotonic_ns() - self.start_ns) / 1e9
        if not wait and not self.pending.done() and remaining > 0:
            return
        try:
            failure, end = self.pending.result(timeout=max(0, remaining))
        except TimeoutError:
            failure, end = "slow", monotonic_ns()
        self.pending = None
        elapsed = end - self.start_ns
        self.peak_ns = max(self.peak_ns, elapsed)
        self.failure = "slow" if elapsed > self.budget * 1e9 else failure
        if not self.failure:
            self.checks += 1
            self.next_ns = end + self.interval_ns

    def poll(self):
        if self.pending is not None:
            self.finish(wait=False)
        if not self.failure and self.pending is None and monotonic_ns() >= self.next_ns:
            self.start()
        return bool(self.failure)


def scan(stream, length, counts, *, after=False):
    """Consume a fixed byte range of whole records, even if more rows arrive."""
    digest = sha256()
    while length:
        line = stream.readline(min(length, MAX_LINE + 1))
        if not line or len(line) > MAX_LINE:
            raise ValueError("invalid")
        digest.update(line)
        length -= len(line)
        # After disarm nginx still evaluates the sample bit for logging.
        # Only the flag could have allowed a selected request to forward.
        if after and line.startswith(b"local 1 "):
            line = line.replace(b"local 1 ", b"local 0 ", 1)
        if reason(line) == "invalid":
            raise ValueError("invalid")
        counts[line.split()[0].decode("ascii")] += 1
    return digest.hexdigest()


def whole(stream, size):
    """Extend a size that ends inside a record to the end of it. See REST_SECONDS."""
    if size:
        stream.seek(size - 1)
        last = stream.read(1)
        until = monotonic() + REST_SECONDS
        while last != b"\n" and monotonic() < until:
            last = stream.read(1)
            if last:
                size += 1
            else:
                sleep(.001)
        stream.seek(0)
    return size


def file_id(stat):
    return sha256(f"{stat.st_dev}:{stat.st_ino}".encode("ascii")).hexdigest()


def account(log, identity, counts):
    """Count only the log prefix visible when the switch is off."""
    try:
        with log.open("rb") as stream:
            current = os.fstat(stream.fileno())
            if not os.path.samestat(current, identity):
                return "log-lost"
            size = whole(stream, current.st_size)
            digest = scan(stream, size, counts)
            counts["snapshot"] = dict(file=file_id(current), bytes=size, sha256=digest)
    except ValueError:
        return "invalid"
    except OSError:
        return "log-lost"
    if counts["fallback"]:
        return "fallback"


def observe(directory: Path, *, origin: int, window: float, interval: float, budget: float, cancelled=None):
    if not 1 <= origin <= 65535 or not all(math.isfinite(t) and t > 0 for t in (window, interval, budget)):
        raise ValueError("expected a loopback port and finite positive times")
    log = directory / "attempts.log"
    identity = log.stat()
    if identity.st_size or (directory / "enabled").exists():
        raise ValueError("start with a fresh empty log and sampling off")
    counts = dict(local=0, candidate=0, fallback=0)
    probe = Probe(origin, interval, budget)

    def stopped():
        return cancelled is not None and cancelled()

    if stopped():
        return dict(stop="manual", outcome="inconclusive", checks=0, peak_ns=0, **counts)
    probe.start()
    probe.finish(wait=True)
    if probe.failure or stopped():
        stop = probe.failure or "manual"
    else:
        stop = watch(directory, window=window, cancelled=lambda: stopped() or probe.poll())
        # The helper has disarmed. Finish any last probe before judging the run.
        if probe.pending is not None:
            probe.finish(wait=True)
        problem = account(log, identity, counts)
        if stop in ("manual", "deadline"):
            stop = probe.failure or problem or stop
    outcome = "failed"
    if stop in ("manual", "deadline"):
        sampled = stop == "deadline" and counts["candidate"] and probe.checks > 1
        outcome = "sampled" if sampled else "inconclusive"
    return dict(stop=stop, outcome=outcome, checks=probe.checks, peak_ns=probe.peak_ns, **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="fresh dedicated nginx prefix")
    parser.add_argument("--arm", action="store_true", required=True, help="enable the one-shot sample")
    parser.add_argument("--origin", type=int, required=True, help="loopback port of the Hello World example")
    parser.add_argument("--window", type=float, required=True, help="maximum sampling time in seconds")
    parser.add_argument("--interval", type=float, required=True, help="seconds between direct GETs")
    parser.add_argument("--budget-ms", type=float, required=True, help="wall time budget per direct GET")
    args = parser.parse_args()
    cancelled = Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: cancelled.set())
    result = observe(args.directory, origin=args.origin, window=args.window, interval=args.interval,
                     budget=args.budget_ms / 1000, cancelled=cancelled.is_set)
    print(json.dumps(result))
    if result["outcome"] != "sampled":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
