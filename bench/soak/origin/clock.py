"""Bound the origin minus driver clock offset through the last planned boundary."""
from . import demand, replay


def bounds(exchange, start):
    """The origin stamped a reply at some driver time between send and receipt."""
    if not isinstance(exchange, dict) or set(exchange) != {
            "send_ns", "stamp_ns", "receive_ns", "drift_ppb", "error_ns"}:
        raise ValueError("expected clock exchange, relative drift and reading error")
    send = demand.count(exchange, "send_ns")
    stamp = demand.count(exchange, "stamp_ns")
    receive = demand.count(exchange, "receive_ns")
    drift = demand.count(exchange, "drift_ppb")
    error = demand.count(exchange, "error_ns")
    if not send <= receive < start or drift >= replay.SECOND:
        raise ValueError("invalid clock exchange order or drift")
    end = start + demand.PERIODS * demand.SECONDS * replay.SECOND

    def allowance(t):
        # One ppb is one ns per second. Round every fractional ns outwards.
        return error + ((end - t) * drift + replay.SECOND - 1) // replay.SECOND

    # Both stamp - t +/- drift * (end - t) decrease with t for drift < 1.
    # Check opposite endpoints. Neither assumes symmetric transit times.
    return stamp - receive - allowance(receive), stamp - send + allowance(send)


def check(plan):
    start = plan["driver_start_ns"]
    origin = plan["origin_start_ns"]
    if "split_driver" in plan and (plan["split_driver"] is not True or "clock_exchange" not in plan):
        raise ValueError("a separate driver requires a clock exchange")
    if "clock_exchange" not in plan:
        if start != origin:
            raise ValueError("different clocks require a pre-start exchange")
        return
    if "candidate" in plan and not plan.get("split_driver"):
        raise ValueError("candidate capture requires one local clock")
    exchange = plan["clock_exchange"]
    low, high = bounds(exchange, start)
    if "candidate" in plan and (not exchange["drift_ppb"] or not exchange["error_ns"]
                               or plan.get("collect_outcomes") is not True or "control_archive" in plan):
        raise ValueError("split candidate requires measured clock bounds and origin outcomes")
    offset = origin - start
    uncertainty = plan["uncertainty_ns"]
    if exchange["stamp_ns"] >= origin - uncertainty:
        raise ValueError("clock exchange must precede the first boundary")
    if offset - uncertainty > low or offset + uncertainty < high:
        raise ValueError("clock uncertainty too small for the full trial")
