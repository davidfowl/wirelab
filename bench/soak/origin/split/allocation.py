"""Score one buffered C# origin's managed allocation between two readings."""
from ... import run
from .. import replay

ALLOWANCE = {100: 96 << 10, 200: 48 << 10}


def score(offers, summary, before, after):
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
    if offers["period"] != 0 or rate not in ALLOWANCE:
        raise ValueError("expected period zero at half or target load")
    checked = replay.integer(summary.get("checked"))
    if not checked or checked != offers["checked"]:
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

    allowance = checked * ALLOWANCE[rate]
    misses = ["managed allocation over budget"] if allocated > payload + allowance else []
    return dict(allocated_bytes=allocated, payload_bytes=payload, checked=checked,
                allowance_bytes=allowance, misses=misses)
