"""Score one buffered C# origin's managed allocation between two readings."""
from ... import run
from .. import demand, replay

ALLOWANCE = {100: 96 << 10, 200: 48 << 10}


def score(offers, summary, before, after, *, stress=False):
    """The caller establishes process identity, counter coverage and trial duration."""
    allocated = replay.integer(after) - replay.integer(before)
    if allocated < 0:
        raise ValueError("managed allocation counter decreased")
    if not isinstance(offers, dict) or not isinstance(summary, dict):
        raise ValueError("expected offers and summary")
    try:
        replay.check(offers)
    except (KeyError, TypeError) as error:
        raise ValueError("incomplete steady offers") from error
    rate = offers["rate"]
    rates = (demand.STRESS,) if stress is True else ALLOWANCE
    if type(stress) is not bool or offers["period"] != 0 or rate not in rates:
        raise ValueError("expected period zero at the selected load")
    checked = replay.integer(summary.get("checked"))
    if checked != offers["checked"] or (not checked and not stress):
        raise ValueError("missing or inconsistent checked steady replies")

    # proxied.Traffic.burst waits one second after each batch. Its last
    # start must precede the final two seconds of the offer clock.
    bursts = replay.integer(summary.get("burst_checked"))
    refused = replay.integer(summary.get("burst_refused", 0))
    if bursts + refused > run.BURST * max(0, offers["seconds"] - 2):
        raise ValueError("too many burst replies")

    # Replay paced.Paced.exchange. Only a checked POST earns a private
    # body array. Every other allocation stays in the measured overhead.
    payload = bursts * run.LARGEST
    for index, lane in enumerate(offers["lanes"]):
        for n, (_, outcome, _, _) in enumerate(lane["turns"]):
            choice = (index + n) % replay.LANES
            if choice >= 17 and outcome == "checked":
                data, _ = run.UPLOADS[(n + choice) % len(run.UPLOADS)]
                payload += len(data)
    if allocated < payload:
        raise ValueError("allocation counter does not cover the checked upload payloads")

    # Twice the target rate measures degradation. It has no allocation budget.
    allowance = None if stress else checked * ALLOWANCE[rate]
    misses = []
    if allowance is not None and allocated > payload + allowance:
        misses.append("managed allocation over budget")
    return dict(allocated_bytes=allocated, payload_bytes=payload, checked=checked,
                allowance_bytes=allowance, misses=misses)
