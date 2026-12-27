"""Keep a delayed gate in the scheduled latency of every GET in its wave."""
import math

from bench.scale.active.run import quantiles
from ...conserve.run import PEERS, WAVES

INTERVAL_NS = 50_000_000


def summarize(trace, size, waves):
    """Extend active.run.summarize after it has validated the raw trace."""
    lag, scheduled = [], []
    for i, release, group in zip(range(waves), trace["released_ns"], trace["waves"], strict=True):
        due = i * INTERVAL_NS
        if type(release) is not int or release < due or len(group) != size:
            raise ValueError("early gate or incomplete wave")
        lag.append(release - due)
        scheduled.extend(end - due for _, _, end in group)
    return dict(release_lag_ns=lag, scheduled_us=quantiles(scheduled))


def check(row):
    """Check the archived bounds. The individual GETs are absent after capture."""
    lag, spans, wall = row["release_lag_ns"], row["wave_ns"], row["wall_ns"]
    if (len(lag) != WAVES or len(spans) != WAVES or row["checked"] != WAVES * PEERS
            or type(wall) is not int):
        raise ValueError("incomplete paced run")
    previous, costs = 0, []
    for i, (delay, span) in enumerate(zip(lag, spans)):
        if type(delay) is not int or delay < 0 or type(span) is not int or span <= 0:
            raise ValueError("invalid wave timing")
        gate = i * INTERVAL_NS + delay
        finish = gate + span
        if gate < previous or finish > wall:
            raise ValueError("overlap or completion beyond wall")
        previous = finish
        costs.append(delay + span)

    released, scheduled = row["release_us"], row["scheduled_us"]
    for times, maxima in ((released, spans), (scheduled, costs)):
        if (len(times) != 3 or not all(type(t) in (int, float) and math.isfinite(t)
                                      and t >= 0 and round(t, 2) == t for t in times)
                or times != sorted(times)):
            raise ValueError("invalid quantiles")
        bounds = quantiles(maxima)
        if times[-1] != bounds[-1] or any(t > bound for t, bound in zip(times, bounds)):
            raise ValueError("inconsistent wave maximum")
    # Equal wave sizes let us compare ranks to the repeated gate delays.
    # Same-rank requests can differ. The two rounded columns together
    # introduce at most 10 ns error in their difference.
    for r, s, d in zip(released, scheduled, quantiles(lag)):
        delta = (round(s * 100) - round(r * 100)) * 10
        if s < max(r, d) or not min(lag) - 10 <= delta <= max(lag) + 10:
            raise ValueError("inconsistent scheduled latency")
    return sum(cost > INTERVAL_NS for cost in costs)
