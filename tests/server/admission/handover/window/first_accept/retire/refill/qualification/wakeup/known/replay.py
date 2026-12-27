"""Check the revised build separately. A timer can expire before a client starts."""
from pathlib import Path
import sys

from .. import replay as base
from ..replay import MS, require

HERE = Path(__file__).parent
BUILDS = dict(base.BUILDS,
              wake="2faa060517db58c1a22cb80571dc495d449a764b66060795e5e123fe2f3beadc",
              wake_trace="5430d6012efd5cd275480cb9998e6de7edbb999ad0f19b40dcf571beca085530")


def observe(row):
    events = row["events"]
    if row["policy"] != "wake_trace" or any(e[0] == "E" for e in events):
        return base.arrival(row)
    first = next(i for i, e in enumerate(events) if e[0] == "N")
    previous = events[first - 1]
    require(first and previous[0] == "P", "missing fallback poll")
    _, scan, sample, due, delay, entered, woke = previous
    require(due == scan + 100*MS and delay == due - sample > 0 and
            entered <= due <= row["start"] <= woke <= events[first][1], "no expired fallback")
    return None


def review(folder=HERE):
    return base.review(folder, BUILDS, observe)


if __name__ == "__main__":
    failed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in failed:
        print("FAIL", *failure)
    sys.exit(int(bool(failed)))
