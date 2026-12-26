"""Compare incremental, first-data and capped allocation on the same owning API."""
import argparse
from pathlib import Path

from ..measure import measure

ORDER = ("baseline", "first", "bounded", "bounded", "first", "baseline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for build in dict.fromkeys(ORDER):
        parser.add_argument(build, type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", action="store_true", help="run tiny, paused and mixed traffic")
    args = parser.parse_args()
    builds = {name: getattr(args, name) for name in ORDER}
    return measure(builds, ORDER, args.output, args.extra)


if __name__ == "__main__":
    raise SystemExit(main())
