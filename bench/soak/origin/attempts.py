"""Match one replayed steady window to nginx completions in any order."""
from ..paced import SIZES
from .replay import LANES


def check_log(text, origin, offers):
    """The caller checks the schedule and counters with replay.check first."""
    if not isinstance(text, str) or type(origin) is not int or not 1 <= origin <= 65535:
        raise ValueError("invalid nginx log or origin port")
    observed = {}
    duplicates = set()
    for line in text.splitlines(keepends=True):
        key, _, fields = line.partition(" ")
        if not key.isascii() or not key.isdecimal() or len(key) > 1 and key.startswith("0"):
            raise ValueError("invalid nginx offer ID")
        if key in observed:
            duplicates.add(int(key))
        observed[key] = fields

    if duplicates or len(observed) != offers["attempted"] or offers["failed"]:
        expected = {ordinal for lane in offers["lanes"] for ordinal, outcome, _, _ in lane["turns"]
                    if outcome not in ("skipped", "unattempted")}
        actual = set(map(int, observed))
        if duplicates or actual != expected:
            raise ValueError(f"nginx offers: missing {sorted(expected - actual)}, "
                             f"duplicate {sorted(duplicates)}, unexpected {sorted(actual - expected)}")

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
