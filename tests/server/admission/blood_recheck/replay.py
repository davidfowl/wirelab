"""Check the recorded one-slot outcomes and both clock domains."""
import json
from pathlib import Path
import re
import sys

from tests.library.idle_slots import GET, IDLE_MS, LIMIT


def replay(lines):
    rows = iter(map(json.loads, lines))
    builds = set()
    for old, short in ((False, False), (True, False), (False, True)):
        build = next(rows)
        if (build["old"] is not old or build["short"] is not short or
                not re.fullmatch("[a-f0-9]{64}", build["sha256"])):
            raise ValueError("wrong build")
        builds.add(build["sha256"])
        cases = [(len(GET), False)] if short else [(0, False), (1, False), (len(GET), False)]
        if not old and not short:
            cases.append((len(GET), True))
        for count, late in cases:
            row = next(rows)
            if row["old"] is not old or row["count"] != count or row["late"] is not late:
                raise ValueError("wrong case")
            if (not all(type(row[k]) is int for k in ("idle_ns", "selection_ns", "waiter_ns", "count"))
                    or row["idle_ns"] < IDLE_MS * 1_000_000
                    or not 0 <= row["selection_ns"] <= row["waiter_ns"]):
                raise ValueError("wrong elapsed times")
            if not count and row["waiter_ns"] >= LIMIT * 1e9:
                raise ValueError("silent admission miss")
            n = row["received"]
            if count and not old and not late:
                if row["result"] != "200" or type(n) is not int or not 1 <= n <= count or (short and n != 1):
                    raise ValueError("lost input")
            elif n is not None or row["result"] not in (("EOF", "reset") if count else ("EOF",)):
                raise ValueError("unexpected disposition")
            print("old" if old else "short" if short else "recheck", count, "late" if late else "early",
                  row["result"], n, row["idle_ns"] / 1e6, row["waiter_ns"] / 1e6)
    if list(rows) or len(builds) != 3:
        raise ValueError("expected three distinct builds and eight cases")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).with_name("results.jsonl")
    with path.open() as stream:
        replay(stream)
