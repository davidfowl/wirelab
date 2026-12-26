"""Preserve paired schedstat counters alongside the restore sleep samples."""
import json

from tests.server.admission.receipt_order import report as receipt
from tests.server.admission.resume_delay import report as restore


def _wait(pair, previous):
    # Linux can account for a wait that began before the first read.
    if (type(pair) is not list or len(pair) != 2 or
            any(type(n) is not int for n in pair) or not previous <= pair[0] <= pair[1]):
        raise ValueError("invalid or decreasing runqueue counters")
    return pair[1]


def record(folder, settings, name, case, arm):
    row = receipt.record(folder, settings, name, case)
    trace = json.loads((folder / "clients.json").read_text())
    if arm not in ("restore", "queue"):
        raise ValueError("unknown arm")
    waits = {}
    for i, peer in enumerate(trace["clients"]):
        previous = 0
        # Validate every read before collect drops short and trailing sleeps.
        for j, marker in enumerate(peer.get("markers", []), 2):
            if type(marker) is not list or len(marker) != (8 if arm == "queue" else 6):
                raise ValueError("wrong marker for arm")
            if arm == "queue":
                pair = marker[6:]
                previous = _wait(pair, previous)
                waits[i, j] = pair
                del marker[6:]
    restore.collect(trace, row, "restore")
    row["waits"] = [waits[i, j] for i, j, *_ in row["retained"]] if arm == "queue" else []
    return row


def check(row, name, arm):
    claims = list(receipt.check(row, name))
    restore.validate(row, "restore")
    if arm not in ("restore", "queue") or type(row.get("waits")) is not list:
        raise ValueError("invalid arm or missing runqueue counters")
    previous = {}
    samples = row["retained"] if arm == "queue" else []
    for (i, *_), pair in zip(samples, row["waits"], strict=True):
        previous[i] = _wait(pair, previous.get(i, 0))
    return claims
