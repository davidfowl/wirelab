"""Recheck the timing handoff using the retained plan, CPU opening and turns."""
from .. import demand, recovery, replay
from . import calibration


def recovery_start(plan):
    # clock.bounds covers through the scheduled cutoff. Charge all
    # uncertainty to recovery, plus another five seconds of drift.
    drift = plan["clock_exchange"]["drift_ppb"]
    extra = (drift * recovery.LIMIT_NS + replay.SECOND - 1) // replay.SECOND
    return plan["origin_start_ns"] - plan["uncertainty_ns"] - extra


def check_tail(row, observed, receipt):
    # On the driver clock, no steady turn can finish after the tail.
    latest = max((value for lane in row["lanes"] for turn in lane["turns"]
                  for value in turn[2:] if value is not None), default=0)
    tail = demand.count(receipt, "driver_tail_ns")
    if not max(latest, row["seconds"] * replay.SECOND) <= tail <= observed["tail_ns"]:
        raise ValueError("inconsistent driver and origin tail")
    if demand.count(receipt, "origin_tail_ns") != demand.count(receipt, "recovery_start_ns") + observed["tail_ns"]:
        raise ValueError("inconsistent origin recovery time")


def check(plan, receipt):
    calibration.check_opening(plan, receipt)
    if demand.count(receipt, "recovery_start_ns") != recovery_start(plan):
        raise ValueError("recovery omitted clock uncertainty or drift")
