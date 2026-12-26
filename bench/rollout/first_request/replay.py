"""Check first requests without treating a clean process exit as continuity."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from ..receipts.replay import require
from ..run import valid_marker

SAMPLES = Path(__file__).with_name("samples")
RACES = ("send-first", "stop-first")
MATRIX = [(build, name) for name in ("baseline", "partial", "continued", "drop", *(RACES * 10))
          for build in "on"]


def validate_reply(data, build, schedule):
    head, boundary, body = data.partition("\r\n\r\n")
    fields = head.lower().split("\r\n")[1:]
    require(boundary and head.startswith("HTTP/1.1 200 OK\r\n"), "wrong status or partial reply")
    require(body == build + ("?first1" if schedule == "continued" else "?first0"), "wrong GET result")
    require([f for f in fields if f.startswith("content-length:")] == ["content-length: 8"]
            and not any(f.startswith("transfer-encoding:") for f in fields)
            and "connection: close" in fields, "wrong framing")


def classify(row):
    name, build, ns, calls, wire = (row[k] for k in ("schedule", "build", "ns", "calls", "wire"))
    require(name in (*RACES, "continued", "partial", "baseline", "drop") and build in ("o", "n"),
            "unknown schedule")
    require(type(calls) is int, "invalid handler report")
    if "marker" in row:
        require(valid_marker(row["marker"].encode("ascii"), build), "wrong priming response")
        # The one fully validated readiness GET also ran a handler.
        calls -= 1
    require(calls in (0, 1), "unexpected dispatch count")
    require(isinstance(wire, str), "missing wire observation")
    stop = ["stop", "signalled"]
    order = ["open", "connected", "queued", "launch", "dequeued"]
    if "marker" in row:
        order.insert(0, "marker_sent")
        order += ["marker_read", "marker_first_byte", "marker_eof", "primed"]
    if name == "drop":
        order.append("forward")
    if name == "stop-first":
        order += stop
    order += ["send", "sent" if "sent" in ns else "send_failed"]
    if name in ("send-first", "partial"):
        order += stop
    if name == "continued":
        order += ["continue", *stop, "body", "body_sent"]
    order.append("read")
    if wire:
        order.append("first_byte")
    order.append("eof" if "eof" in ns else "reset")
    if name == "drop":
        order.append("client_eof")
    if name in ("baseline", "drop"):
        order += stop
    order.append("report")
    require(set(order) == set(ns) and all(type(t) is int and t >= 0 for t in ns.values())
            and all(ns[a] <= ns[b] for a, b in zip(order, order[1:])), "missing or out-of-order event")
    if name == "partial":
        require("sent" in ns and calls == 0 and not wire, "partial head was not retired cleanly")
        return "incomplete"
    if wire:
        validate_reply(wire, build, name)
        require("eof" in ns and "sent" in ns and calls == 1, "reply without one complete exchange")
    if name == "drop":
        require(wire, "control failed to obtain a real reply")
    if name == "continued":
        require(wire, "admitted request lost")
    if name == "baseline":
        require(wire, "baseline request lost")
    if wire and "client_eof" not in ns:
        return "answered"
    if calls:
        return "dispatched without reply"
    return "no dispatch" if "sent" in ns else "send failed"


def continuity(result):
    require(result == "answered", f"first GET failed ({result})")


def verify(path):
    with path.open() as file:
        header = json.loads(next(file))
        rows = [json.loads(line) for line in file]
    server, builds = header["server"], header["builds"]
    require(server in ("C#", "Blood", "Rattle") and set(builds) == {"o", "n"} and
            all(isinstance(files, list) and len(files) == (2 if server == "C#" else 1)
                and all(re.fullmatch("[0-9a-f]{64}", digest) for digest in files)
                for files in builds.values()), "incomplete build identity")
    require([(r["build"], r["schedule"]) for r in rows] == MATRIX, "incomplete schedule")
    require(len({"marker" in r for r in rows}) == 1, "mixed startup schedules")
    totals = Counter()
    for row in rows:
        result = classify(row)
        if row["schedule"] == "drop":
            require(result == "dispatched without reply", "missed the suppressed reply")
        totals[row["schedule"], result] += 1
    return server, totals


def report(verified):
    server, totals = verified
    print(server, dict(totals), flush=True)
    for (name, result) in totals:
        if name in RACES:
            continuity(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    report(verify(parser.parse_args().archive))
