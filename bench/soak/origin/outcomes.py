"""Aggregate terminal exchange counts from a successfully drained load host."""
import re

from . import demand

COMMON = {"Completed", "Rejected", "Overloaded", "ApplicationFailed", "TransportFailed",
          "Cancelled", "HeaderTimeout", "BodyTimeout", "ResponseTimeout", "HandoffTimeout"}


def validate(server, totals):
    names = COMMON | {"HandlerTimeout"} if server == "C#" else COMMON
    if not isinstance(totals, dict) or totals.keys() != names:
        raise ValueError("expected every origin outcome exactly once")
    for name in names:
        demand.count(totals, name)
    return totals


def parse(server, output):
    lines = output.split(b"\n")
    if lines[-2:] != [b"stopped", b""]:
        raise ValueError("missing final drain signal")
    totals = {}
    for line in lines[:-2]:
        match = re.fullmatch(rb"total ([A-Za-z]+) (0|[1-9][0-9]*)", line)
        if not match or match[1].decode() in totals:
            raise ValueError("unexpected or duplicate origin outcome")
        totals[match[1].decode()] = int(match[2])
    return validate(server, totals)


def admission(totals):
    # Five /free GETs, the original upload and the fresh upload complete.
    # The busy POST reaches the origin, which refuses its body reservation.
    if any(value != {"Completed": 7, "Overloaded": 1}.get(name, 0)
           for name, value in totals.items()):
        raise ValueError("expected seven completions and one origin refusal")


def reconcile(summary):
    totals = validate(summary["server"], summary["outcomes"])
    # The same process also serves recovery checks and untimed lanes.
    # Only successful replies and refusals with an upstream status provide
    # lower bounds. Never infer origin overload from a local nginx 503.
    for name, key in (("Completed", "checked"), ("Overloaded", "refused")):
        if totals[name] < demand.count(summary, key) + demand.count(summary, "burst_" + key):
            raise ValueError(f"too few origin outcomes for {name}")
    return totals
