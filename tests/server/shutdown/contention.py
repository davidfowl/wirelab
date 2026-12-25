"""Compare shutdown.write.expire with and without one competing runnable task."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from tests.server.shutdown.competition import competition, pairs
from tests.server.shutdown.writer import build, trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=3)
    args = parser.parse_args()
    if args.pairs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one pair")
    missed = False
    with TemporaryDirectory() as tmp:
        app = build(Path(tmp))
        for cpu, pair, busy in pairs(args.pairs):
            with competition(busy):
                row = trial(app, 0)
            print(json.dumps(dict(pair=pair, competing=busy, cpu=cpu, **row)), flush=True)
            missed |= "error" in row["portable"]
    raise SystemExit(int(missed))


if __name__ == "__main__":
    main()
