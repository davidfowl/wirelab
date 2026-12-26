"""Compare cleanup on workers that delivered a full buffered body with ordinary retirement."""
import argparse
from pathlib import Path

from ..burst.measure import WORK, compare
from ..compare import Reconnect
from ..fixed_length.measure import ClientClock, Echo
from ..long_run.measure import PLAN, measure

ORDER = ("baseline", "targeted", "targeted", "baseline")
SCHEDULE = tuple((work, build)
                 for pair, works in ((ORDER[:2], PLAN), (ORDER[2:], reversed(PLAN)))
                 for work in works for build in pair)
EXTRA = {"tiny": (Echo, *WORK["tiny"][1:]), "reconnect": (Reconnect, *WORK["tiny"][1:]),
         "mixed": WORK["mixed"]}


def main(baseline, targeted, output, *, extra=False):
    builds = {"baseline": baseline, "targeted": targeted}
    if extra:
        return compare(builds, output, order=ORDER, work=EXTRA,
                       observe=lambda: ClientClock(sampled=True))
    return measure(builds, SCHEDULE, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("targeted", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", action="store_true")
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.targeted, args.output, extra=args.extra))
