"""Recount a dedicated nginx trial after the operator has drained the route."""
import argparse
import json
import os
from pathlib import Path

from .observe import file_id, scan


def reconcile(directory: Path, observation: dict, *, expected=None):
    """Read once, with the route quiescent. Never switch traffic or change a log."""
    flag = directory / "enabled"
    log = directory / "attempts.log"
    if flag.exists():
        raise ValueError("sampling is still enabled")
    prefix = observation["snapshot"]
    before = dict(local=0, candidate=0, fallback=0)
    late = before.copy()
    with log.open("rb") as stream:
        start = os.fstat(stream.fileno())
        size = prefix["bytes"]
        if (file_id(start) != prefix["file"] or type(size) is not int or not 0 <= size <= start.st_size):
            raise ValueError("log replaced or shortened")
        if scan(stream, size, before) != prefix["sha256"]:
            raise ValueError("recorded prefix changed")
        if any(type(observation[k]) is not int or observation[k] != n for k, n in before.items()):
            raise ValueError("observation counts disagree")
        scan(stream, start.st_size - size, late, after=True)
        end = log.stat()
        if (not os.path.samestat(start, end) or start.st_size != end.st_size
                or start.st_mtime_ns != end.st_mtime_ns or flag.exists()):
            raise ValueError("route or log changed during recount")
    total = {k: n + late[k] for k, n in before.items()}
    if expected is not None and sum(total.values()) != expected:
        raise ValueError("edge count differs from expected replies")
    original = observation["outcome"]
    if original not in ("failed", "inconclusive", "sampled"):
        raise ValueError("unknown outcome")
    if original == "sampled" and (observation["stop"] != "deadline" or before["candidate"] == 0
                                  or type(observation["checks"]) is not int or observation["checks"] < 2):
        raise ValueError("missing sample evidence")
    return dict(original=original, outcome="failed" if total["fallback"] else original,
                before=before, late=late, total=total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="the original dedicated nginx prefix")
    parser.add_argument("observation", type=Path, help="JSON saved from observe")
    parser.add_argument("--drained", action="store_true", required=True,
                        help="confirm traffic has stopped and all in-flight replies have been logged")
    parser.add_argument("--expected", type=int, help="independent reply count for the entire log")
    args = parser.parse_args()
    try:
        result = reconcile(args.directory, json.loads(args.observation.read_text()), expected=args.expected)
    except (KeyError, TypeError, OSError, ValueError) as error:
        message = str(error) if type(error) is ValueError else "missing or unreadable observation or log"
        result = dict(outcome="failed", reason=message)
    print(json.dumps(result))
    if result["outcome"] != "sampled":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
