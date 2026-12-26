"""Try every nonempty GET prefix and keep the incumbent open after its reply."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .run import GET, IDLE_MS, build, check


def capture(short):
    with tempfile.TemporaryDirectory() as temp:
        app = build(Path(temp), old=False, short=short)
        print(json.dumps(dict(sha256=hashlib.sha256(app.read_bytes()).hexdigest(),
                              short=short, request=GET.decode("ascii"))))
        for cut in range(1, len(GET) + 1):
            row = check(app, False, cut, short=short, stay_open=True)
            print(json.dumps(row), flush=True)


def replay(lines):
    records = iter(map(json.loads, lines))
    hashes = set()
    for short in (False, True):
        header = next(records)
        if (header["short"] is not short or header["request"] != GET.decode("ascii") or
                not re.fullmatch("[0-9a-f]{64}", header["sha256"])):
            raise ValueError("unexpected build or GET")
        hashes.add(header["sha256"])
        waits = []
        for cut in range(1, len(GET) + 1):
            row = next(records)
            if (row["old"] is not False or row["late"] is not False or
                    type(row["count"]) is not int or row["count"] != cut or row["result"] != "200"):
                raise ValueError("incomplete prefix schedule or wrong response")
            n = row["received"]
            if type(n) is not int or not 1 <= n <= cut or (short and n != 1):
                raise ValueError("invalid prefix read")
            # The second idle age starts after the client receives the
            # selection notice and sends the prefix. It must fit wholly
            # within the remaining client interval on this loopback host.
            if (any(type(row[k]) is not int for k in
                    ("idle_ns", "second_idle_ns", "waiter_ns", "selection_ns")) or
                    min(row["idle_ns"], row["second_idle_ns"]) < IDLE_MS * 1_000_000 or
                    not 0 <= row["selection_ns"] <= row["waiter_ns"] - row["second_idle_ns"]):
                raise ValueError("invalid idle or admission times")
            waits.append(row["waiter_ns"])
        print("short" if short else "ordinary", len(waits), "prefixes, waiter ms",
              min(waits) / 1e6, max(waits) / 1e6)
    if list(records) or len(hashes) != 2:
        raise ValueError("expected two distinct builds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--replay", type=Path)
    action.add_argument("--capture", choices=["ordinary", "short"])
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.capture:
        capture(args.capture == "short")
    else:
        with args.replay.open() as stream:
            replay(stream)
