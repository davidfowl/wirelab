"""Rebuild the two reported percentiles and the missed windows from individual turns."""
from collections import Counter

LANES = 20
SECOND = 1_000_000_000
OUTCOMES = ("checked", "refused", "failed", "skipped", "unattempted")


def integer(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def percentile(samples):
    # Nearest rank. Discard the largest complete hundredth.
    if not samples:
        return None
    rank = len(samples) - len(samples) // 100
    return sorted(samples)[rank - 1]


def check(row, *, start_ns=None):
    period = integer(row["period"])
    rate, seconds = integer(row["rate"]), integer(row["seconds"])
    if not rate or rate % LANES or not seconds or len(row["lanes"]) != LANES:
        raise ValueError("invalid window")
    ready = 0
    if "start_ns" in row or "ready_ns" in row or start_ns is not None:
        start = integer(row.get("start_ns"))
        ready = integer(row.get("ready_ns")) - start
        if not start or ready < 0 or (start_ns is not None and start != integer(start_ns)):
            raise ValueError("invalid or shifted offer clock")
    end = seconds * SECOND
    count = seconds * rate // LANES
    lag, latency = [], []
    result = dict(busy=0, late=0, slowest_get_ns=0)
    totals = Counter()
    for index, lane in enumerate(row["lanes"]):
        turns = lane["turns"]
        if not isinstance(turns, list) or len(turns) != count:
            raise ValueError("missing or extra turns")
        counts = Counter()
        available = 0
        observed = ready
        for n, turn in enumerate(turns):
            if not isinstance(turn, list) or len(turn) != 4:
                raise ValueError("invalid turn")
            ordinal, outcome, decision, finish = turn
            if integer(ordinal) != n * LANES + index or outcome not in OUTCOMES:
                raise ValueError("wrong offer or outcome")
            counts["scheduled"] += 1
            if counts["failed"]:
                if outcome != "unattempted" or decision is not None or finish is not None:
                    raise ValueError("activity after failure")
                counts["unattempted"] += 1
                continue

            due = ordinal * SECOND // rate
            expires = min(end, (ordinal + LANES) * SECOND // rate)
            if integer(decision) < max(observed, due):
                raise ValueError("early or overlapping turn")
            counts[outcome] += 1
            if outcome == "skipped":
                if decision < expires or finish is not None:
                    raise ValueError("invalid skip")
                observed = decision
                # Several windows can expire during the same exchange.
                result["busy" if available >= expires else "late"] += 1
                continue

            if decision >= expires or outcome == "unattempted" or integer(finish) < decision:
                raise ValueError("invalid attempt")
            choice = (index + n + period) % LANES
            if outcome == "refused" and choice < 17:
                raise ValueError("only an upload can be refused")
            available = observed = finish
            counts["attempted"] += 1
            lag.append(decision - due)
            if outcome == "checked":
                latency.append(finish - due)
                if choice < 14:
                    result["slowest_get_ns"] = max(result["slowest_get_ns"], finish - decision)
        for key in (*OUTCOMES, "scheduled", "attempted"):
            if integer(lane[key]) != counts[key]:
                raise ValueError(f"lane {index} disagrees on {key}")
        totals.update(counts)
    for key in (*OUTCOMES, "scheduled", "attempted"):
        if integer(row[key]) != totals[key]:
            raise ValueError(f"period disagrees on {key}")
    for key, samples in (("start_lag_p99_ns", lag), ("due_to_check_p99_ns", latency)):
        reported = row[key]
        if reported is not None:
            integer(reported)
        if reported != percentile(samples):
            raise ValueError(f"cannot reproduce {key}")
    return result
