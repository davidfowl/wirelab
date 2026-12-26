"""Preserve paired schedstat counters alongside the restore sleep samples."""
import json
import math

from tests.library import busy_progress as progress
from tests.server.admission.receipt_order import report as receipt
from tests.server.admission.resume_delay import report as restore


def _wait(pair, previous):
    # Linux can account for a wait that began before the first read.
    if (type(pair) is not list or len(pair) != 2 or
            any(type(n) is not int for n in pair) or not previous <= pair[0] <= pair[1] < 2**63):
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
    for key in ("pause_ms", "sleep_overshoot_ms", "reply_ms"):
        values = [row[key][q] for q in ("50", "99", "100")]
        if (any(type(v) not in (float, int) or not math.isfinite(v) for v in values)
                or not 0 <= values[0] <= values[1] <= values[2]):
            raise ValueError(f"invalid {key} distribution")
    for cpu in (row["client_cpu_ns"], row["server"]["cpu_ns"]):
        if type(cpu) is not int or cpu < 0:
            raise ValueError("invalid CPU time")
    claims = list(receipt.check(row, name))
    restore.validate(row, "restore")
    # Each success, including the last, entails one more sleep. A failed
    # attempt ends the loop immediately. Even omitted sleeps must fit.
    failed = {m["index"]: m["number"] for m in row["misses"]}
    for i, j, _, _, attempt in row["retained"]:
        remaining = failed.get(i, progress.ROUNDS + 1) - j
        if attempt + remaining * progress.PAUSE > row["after"][0]:
            raise ValueError("insufficient time for remaining sleeps")
    if arm not in ("restore", "queue") or type(row.get("waits")) is not list:
        raise ValueError("invalid arm or missing runqueue counters")
    previous = {}
    samples = row["retained"] if arm == "queue" else []
    for (i, *_), pair in zip(samples, row["waits"], strict=True):
        previous[i] = _wait(pair, previous.get(i, 0))
    return claims
