"""Match one replayed steady window to nginx completions in any order."""
from ..paced import SIZES
from .replay import LANES


def check_log(text, origin, offers):
    """The caller checks the schedule and counters with replay.check first."""
    observed = {}
    for line in text.splitlines(keepends=True):
        key, _, fields = line.partition(" ")
        if key in observed:
            raise ValueError(f"duplicate nginx offer {key}")
        observed[key] = fields

    counts = dict(checked=0, refused=0)
    for lane in offers["lanes"]:
        for ordinal, outcome, _, _ in lane["turns"]:
            if outcome in ("skipped", "unattempted"):
                continue
            n, index = divmod(ordinal, LANES)
            choice = (index + n + offers["period"]) % LANES
            if outcome not in counts or (outcome == "refused" and choice < 17):
                raise ValueError(f"unexpected outcome on offer {ordinal}: {outcome}")
            if choice < 14:
                request = "GET /echo"
            elif choice < 17:
                request = f"GET /bytes/{SIZES[(n + choice) % len(SIZES)]}"
            else:
                request = "POST /sum"
            status = 200 if outcome == "checked" else 503
            expected = f"{request} PASSED 127.0.0.1:{origin} {status} {status}\n"
            if observed.pop(str(ordinal), None) != expected:
                raise ValueError(f"missing or mismatched nginx attempt for offer {ordinal}")
            counts[outcome] += 1
    if observed:
        raise ValueError("unexpected nginx offers")
    return counts
