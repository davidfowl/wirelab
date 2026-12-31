"""Align a separate driver and origin without assuming equal transit times."""
from time import monotonic_ns

from .. import clock, demand


def schedule(exchange, lead_ns):
    """Leave at least lead_ns on the origin clock for setup and the idle sample."""
    from .. import resources

    if type(lead_ns) is not int or lead_ns <= 0:
        raise ValueError("expected a positive setup interval")
    keys = ("send_ns", "stamp_ns", "receive_ns")
    if not isinstance(exchange, dict) or not all(k in exchange for k in keys):
        raise ValueError("missing clock readings")
    send, stamp, receive = (demand.count(exchange, k) for k in keys)
    now = monotonic_ns()
    if stamp > now:
        raise ValueError("origin clock reversed during setup")

    # Use the midpoint only to choose a driver start. Both endpoints
    # remain possible, including all drift during setup and the trial.
    driver = (send + receive) // 2 + (now - stamp) + lead_ns
    low, high = clock.bounds(exchange, driver)
    # Center the interval. Rounding toward the later origin start gives
    # the smallest whole-ns radius and never shortens the setup interval.
    uncertainty = (high - low + 1) // 2
    origin = driver + low + uncertainty
    if uncertainty >= resources.WINDOW // 2:
        raise ValueError("clock uncertainty overlaps consecutive windows")
    if origin - uncertainty - resources.LEAD <= now:
        raise ValueError("too little lead for the opening sample")
    return dict(driver_start_ns=driver, origin_start_ns=origin,
                uncertainty_ns=uncertainty, clock_exchange=exchange.copy())


def check_opening(plan, receipt):
    """Check the two acknowledgments against a validated plan and CPU opening."""
    exchange = plan["clock_exchange"]
    ended = demand.count(receipt["sample"], "ended_ns")
    accepted = demand.count(receipt, "accepted_ns")
    ready = demand.count(receipt, "driver_accepted_ns")
    earliest = plan["origin_start_ns"] - plan["uncertainty_ns"]
    if not exchange["stamp_ns"] < ended <= accepted < earliest:
        raise ValueError("origin approval outside the setup interval")
    if not exchange["receive_ns"] <= ready < plan["driver_start_ns"]:
        raise ValueError("driver approval outside the setup interval")
    # The origin sent permission before the driver received it. Reject
    # reversed order even allowing the largest possible clock offset.
    _, high = clock.bounds(exchange, plan["driver_start_ns"])
    if ready + high < accepted:
        raise ValueError("driver ready before origin approval")
