"""Pair the native mixed-writer shutdown schedule on one Linux CPU."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

from tests.server.shutdown.competition import competition, pairs

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "conformance"))
import shutdown


def interval(path):
    # -ttt reports wall time. Use trace order so a clock adjustment on
    # restart cannot replace the original listener shutdown.
    start = None
    for line in path.read_text().splitlines():
        call = re.search(r"shutdown\(\d+, (SHUT_RD|SHUT_RDWR)\)", line)
        if not call:
            continue
        stamp = re.match(r"\s*\d+\s+(\d+(?:\.\d+)?)\s+", line)
        if not stamp:
            raise ValueError(f"invalid shutdown timestamp: {line}")
        if call[1] == "SHUT_RD":
            if start is None:
                start = Decimal(stamp[1])
            continue
        if start is None:
            raise ValueError("SHUT_RDWR before listener shutdown")
        end = Decimal(stamp[1])
        if end < start:
            raise ValueError("reversed shutdown timestamps")
        return float(1000 * (end - start))
    raise ValueError("missing shutdown calls")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--traces", type=Path, help="new directory for strace output")
    args = parser.parse_args()
    if args.pairs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one pair")
    if args.traces:
        args.traces.mkdir()
    [case] = [c for c in json.loads(shutdown.CASES.read_text())["cases"]
              if c["id"] == "shutdown.mixed.expire"]
    missed = False
    for cpu, pair, busy in pairs(args.pairs):
        command = [str(args.adapter), "--shutdown"]
        if args.traces:
            path = args.traces / f"{pair}-{int(busy)}.trace"
            command = ["strace", "--kill-on-exit", "-f", "-qq", "-ttt", "-T",
                       "-e", "trace=shutdown", "-o", str(path), *command]
        with competition(busy):
            [row] = shutdown.observe_cases([case], command, 0)
        if args.traces:
            try:
                row["interrupt_ms"] = interval(path)
            except (OSError, ValueError) as exc:
                row["trace_error"] = str(exc)
                missed = True
        print(json.dumps(dict(pair=pair, cpu=cpu, competing=busy, **row)), flush=True)
        missed |= not row["passed"]
    raise SystemExit(int(missed))


if __name__ == "__main__":
    main()
