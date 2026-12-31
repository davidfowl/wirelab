"""Run one paced trial on a prearranged loopback nginx port. Control uses stdio."""
import argparse
import asyncio
import re
import sys
from time import monotonic_ns, sleep

from .. import demand, proxied, replay
from .channel import read, send


def run(reader, writer, port):
    if type(port) is not int or not 0 < port <= 65535:
        raise ValueError("expected a loopback port")
    sent = monotonic_ns()
    send(writer, kind="ping", send_ns=sent)
    reply = read(reader)
    received = monotonic_ns()
    if reply.get("kind") != "stamp" or not replay.integer(reply.get("stamp_ns")):
        raise ValueError("expected an origin clock reading")
    send(writer, kind="exchange", send_ns=sent, stamp_ns=reply["stamp_ns"], receive_ns=received)

    plan = read(reader)
    digest = plan.get("plan_sha256")
    if plan.get("kind") != "start" or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("expected a scheduled start with a plan digest")
    rate = replay.integer(plan.get("rate"))
    seconds = replay.integer(plan.get("seconds"))
    start = replay.integer(plan.get("start_ns"))
    duration = demand.PERIODS * demand.SECONDS
    if rate == demand.STRESS:
        if plan.get("stress") is not True or seconds != duration:
            raise ValueError("stress requires explicit selection and the full duration")
    elif "stress" in plan or rate not in (demand.TARGET // 2, demand.TARGET) or not 3 <= seconds <= duration:
        raise ValueError("outside the origin workload")

    rows = []
    traffic = proxied.Traffic(port, 0, rate, rows.append)
    accepted = monotonic_ns()
    if accepted >= start:
        raise ValueError("missed the scheduled start")
    send(writer, kind="ready", plan_sha256=digest, accepted_ns=accepted)
    try:
        asyncio.run(traffic.run(seconds, start_ns=start))
    except ValueError as error:
        # Paced records the turns before reporting that no small GET succeeded.
        if not rows:
            raise
        traffic.errors.append(str(error))

    # Start the recovery observation before serializing up to 240,000 turns.
    while (elapsed := monotonic_ns() - start) < seconds * replay.SECOND:
        sleep((seconds * replay.SECOND - elapsed) / replay.SECOND)
    send(writer, kind="tail", plan_sha256=digest, tail_ns=elapsed)
    row, = rows
    send(writer, kind="result", plan_sha256=digest, offers=row, errors=traffic.errors,
         burst_checked=traffic.served - row["checked"], burst_refused=traffic.refused - row["refused"],
         cut=traffic.cut, resets=traffic.reset, completed=traffic.completed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int, help="local nginx port on 127.0.0.1")
    run(sys.stdin.buffer, sys.stdout.buffer, parser.parse_args().port)
