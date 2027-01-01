"""Independently audit the planned origin-minus-driver offset on a second stream."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from .. import demand, resources, trial
from . import channel, host_clock, receipt

# Spend at most 200 round trips per second. Never catch up after a stall.
INTERVAL_NS = 5_000_000


def envelope(plan, rows):
    """Bound every instant between consecutive remote stamps by monotonicity."""
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("missing timing probes")
    begin = plan["clock_exchange"]["send_ns"]
    start = plan["driver_start_ns"]
    cutoff = start + demand.PERIODS * resources.WINDOW
    offset = plan["origin_start_ns"] - start
    radius = plan["uncertainty_ns"]
    recovery_radius = plan["origin_start_ns"] - receipt.recovery_start(plan)
    worst = None
    gap = rtt = 0
    for index, row in enumerate(rows):
        if (not isinstance(row, list) or len(row) != 4 or row[0] != index
                or any(type(x) is not int or x < 0 for x in row)):
            raise ValueError("invalid timing probe or sequence")
        _, sent, stamp, received = row
        if received < sent:
            raise ValueError("reversed origin clock")
        rtt = max(rtt, received - sent)
        if index == 0:
            if stamp >= begin:
                raise ValueError("missing pre-exchange probe")
            continue
        _, earlier, prior, end = rows[index - 1]
        if stamp <= prior or sent < end:
            raise ValueError("overlapping probes or reversed clock")
        gap = max(gap, stamp - prior)
        # At driver time d between these stamps the origin clock lies in
        # [earlier, received]. Subtract the far endpoints, never the midpoint.
        for left, right, limit in ((max(prior, begin), min(stamp, cutoff), radius),
                                   (max(prior, cutoff), stamp, recovery_radius)):
            if left > right:
                continue
            low, high = earlier - right, received - left
            slack = min(low - (offset - limit), offset + limit - high)
            if worst is None or slack < worst["slack_ns"]:
                worst = dict(interval=index - 1, low_ns=low, high_ns=high, allowed_radius_ns=limit,
                             slack_ns=slack)
    if rows[-1][2] <= cutoff:
        raise ValueError("missing post-cutoff probe")
    return dict(covered=worst["slack_ns"] >= 0, count=len(rows), worst=worst,
                max_gap_ns=gap, max_roundtrip_ns=rtt)


def respond(reader, writer):
    if reader.readline(32) != b"before\n":
        raise ValueError("expected opening clock request")
    channel.send(writer, **host_clock.snapshot("driver", "before"))
    index = 0
    while line := reader.readline(32):
        if line == b"after\n" and index >= 2:
            channel.send(writer, **host_clock.snapshot("driver", "after"))
            return
        stamp = time.monotonic_ns()
        if line != b"%d\n" % index:
            raise ValueError("unexpected timing request")
        channel.send(writer, seq=index, stamp_ns=stamp)
        index += 1
    raise ValueError("missing final clock request")


def observe(clocks, phase, reader, writer):
    # Keep filesystem and time service calls outside the timed probe intervals.
    clocks["origin"].append(host_clock.snapshot("origin", phase))
    writer.write(phase.encode() + b"\n")
    writer.flush()
    clocks["driver"].append(channel.read(reader))


def probe(reader, writer, log, index):
    sent = time.monotonic_ns()
    writer.write(b"%d\n" % index)
    writer.flush()
    reply = channel.read(reader)
    received = time.monotonic_ns()
    if demand.count(reply, "seq") != index:
        raise ValueError("unexpected timing response")
    row = [index, sent, demand.count(reply, "stamp_ns"), received]
    print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    return sent


def capture(results, revision, reader, writer, command):
    """Start the pair only after a reply. Send the final probe after both exit."""
    def expired(*_):
        # Metadata collection treats OS errors (including TimeoutError) as
        # unavailable readings. The stream deadline must always propagate.
        raise ValueError("timing stream stalled")

    cpu = time.process_time_ns()
    previous = signal.signal(signal.SIGALRM, expired)
    try:
        with (results / "witness.jsonl").open("x") as log:
            signal.alarm(30)
            clocks = dict(origin=[], driver=[])
            observe(clocks, "before", reader, writer)
            probe(reader, writer, log, 0)
            signal.alarm(0)
            before = time.monotonic_ns()
            with subprocess.Popen(command, start_new_session=True) as pair:
                try:
                    index = 1
                    while pair.poll() is None:
                        signal.alarm(5)
                        sent = probe(reader, writer, log, index)
                        signal.alarm(0)
                        index += 1
                        remaining = sent + INTERVAL_NS - time.monotonic_ns()
                        if remaining > 0:
                            time.sleep(remaining / resources.SECOND)
                finally:
                    signal.alarm(0)
                    if pair.poll() is None:
                        os.killpg(pair.pid, signal.SIGKILL)
            after = time.monotonic_ns()
            signal.alarm(5)
            probe(reader, writer, log, index)
            signal.alarm(5)
            observe(clocks, "after", reader, writer)
            signal.alarm(0)
            # A failure before planning keeps every probe and the original exit.
            try:
                _, digest = trial.read_plan(results / "trial/plan.json")
            except FileNotFoundError as exc:
                raise ValueError(f"pair exited {pair.returncode} without a plan") from exc
            print(json.dumps(dict(harness=revision, plan_sha256=digest, clocks=clocks,
                                  pair_start_ns=before, pair_end_ns=after,
                                  pair_exit=pair.returncode, count=index + 1,
                                  observer_cpu_ns=time.process_time_ns() - cpu)), file=log)
            return pair.returncode
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def audit(results, revision, *, require_clocks=False):
    root = results / "trial"
    plan, digest = trial.read_plan(root / "plan.json")
    if not plan.get("split_driver") or not plan.get("candidate") or "local_resources" in plan:
        raise ValueError("expected a split-host candidate")
    data = (results / "witness.jsonl").read_bytes()
    status = json.loads((results / "witness-exit.json").read_bytes())
    if demand.count(status, "responder_exit") or status["sha256"] != sha256(data).hexdigest():
        raise ValueError("failed timing responder or different stream")
    rows = list(map(json.loads, data.splitlines()))
    if not rows or not isinstance(rows[-1], dict):
        raise ValueError("missing timing receipt")
    record = rows.pop()
    transport = json.loads((results / "transport.json").read_bytes())
    if (record["plan_sha256"] != digest or record["harness"] != revision or transport["harness"] != revision
            or demand.count(record, "count") != len(rows) or demand.count(transport, "driver_exit")
            or demand.count(record, "pair_exit") != demand.count(transport, "host_exit")
            or transport["host_exit"] not in (0, 1, 3)):
        raise ValueError("mismatched timing receipt")
    report = envelope(plan, rows)
    before, after = (demand.count(record, k) for k in ("pair_start_ns", "pair_end_ns"))
    with (root / "traffic.jsonl").open() as stream:
        offers, summary = (json.loads(line) for line in stream)
    opening = summary["opening"]
    tail = plan["driver_start_ns"] + demand.count(opening, "driver_tail_ns")
    recovery = summary["recovery"]
    end_key = "expired_ns" if "expired_ns" in recovery else "observed_ns"
    recovered = receipt.recovery_start(plan) + demand.count(recovery, end_key)
    if (offers["plan_sha256"] != digest or summary["plan_sha256"] != digest
            or not rows[0][3] <= before < plan["clock_exchange"]["stamp_ns"] < recovered <= after <= rows[-1][1]
            or tail < plan["driver_start_ns"] + demand.PERIODS * resources.WINDOW
            or tail >= rows[-1][2]):
        raise ValueError("probes do not bracket the same trial and recovery")
    if "clocks" in record:
        gaps = host_clock.check(record["clocks"], rows)
    elif require_clocks:
        raise ValueError("missing clock observations")
    else:
        gaps = ["not recorded"]
    return dict(record, clock_gaps=gaps, **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--respond", action="store_true")
    mode.add_argument("--audit", nargs=2, metavar=("RESULTS", "HARNESS"))
    parser.add_argument("--require-clocks", action="store_true")
    args = parser.parse_args()
    if args.respond:
        respond(sys.stdin.buffer, sys.stdout.buffer)
    else:
        report = audit(Path(args.audit[0]), args.audit[1], require_clocks=args.require_clocks)
        print(json.dumps(report, indent=2))
        if not report["covered"] or (args.require_clocks and report["clock_gaps"]):
            raise SystemExit("Timing coverage inconclusive")
